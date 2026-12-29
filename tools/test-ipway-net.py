#!/usr/bin/env python3
"""A template's IP addresses, with real packets: customer, relay, exits, game.

Network namespaces on one Linux machine, nothing of the machine's own touched.
Needs root, wireguard-tools, nftables and iproute2; anywhere else it says so
and passes. What has to hold: a customer reaches an address their template
lists, by the exit, and nothing else; nothing once their plan has ended; the
other exit when the first is down; the exit finds the port with the shortest way; L2TP carrying everything reaches a listed
address by the exit and the rest by the relay, and no private address, port 25
or other customer; counted; and `off` leaves nothing.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
IPWAY = os.path.join(ROOT, "templates", "smartdns-ipway")
if os.name != "posix" or os.geteuid() or not all(map(shutil.which, ("ip", "wg", "nft", "ping"))):
    print("skipped: needs root on Linux with wireguard-tools and nftables")
    raise SystemExit(0)

fails = []
PRE = "ddt%d" % (os.getpid() % 100000)
R, E, F, C, I = (PRE + x for x in "refci")
TMP = tempfile.mkdtemp(prefix="ddipt-")
GAME, OTHER, ELSE = "34.107.5.23", "34.107.200.9", "35.1.1.1"


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + (" - %s" % (detail,) if not cond else ""))
    if not cond:
        fails.append(label)


def sh(cmd, ns=None, data=None, ok=False):
    r = subprocess.run((["ip", "netns", "exec", ns] if ns else []) + ["sh", "-c", cmd],
                       input=data, capture_output=True, text=True, timeout=90)
    if r.returncode and not ok:
        raise RuntimeError("%s: %s: %s" % (ns, cmd, r.stderr.strip()))
    return r


def ping(ns, ip, src=None):
    return sh("ping -c1 -W1 %s %s" % ("-I " + src if src else "", ip), ns, ok=True).returncode == 0


def key():
    priv = sh("wg genkey").stdout.strip()
    return priv, sh("wg pubkey", data=priv).stdout.strip()


def ipway(ns, verb, spec=None):
    d = os.path.join(TMP, ns)
    env = "SMARTDNS_IPWAY_DIR=%s/way SMARTDNS_NFT_D=%s/nft SMARTDNS_IPWAY_SYSCTL=%s/ctl" % (d, d, d)
    r = sh("%s python3 %s %s" % (env, IPWAY, verb), ns, json.dumps(spec) if spec else "", ok=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": r.stdout + r.stderr}


def seen_from(ns, ip, src=None):
    """The address `ip` sees us come from, asked over TCP; '' for no answer."""
    code = ("import socket;s=socket.socket();s.settimeout(2);"
            "s.bind(('%s',0));s.connect(('%s',%d));print(s.recv(99).decode())")
    r = sh('python3 -c "%s"' % (code % (src or "0.0.0.0", ip, 7000)), ns, ok=True)
    return r.stdout.strip()


def port(ns, ip, n):
    return sh('python3 -c "import socket;s=socket.socket();s.settimeout(2);'
              's.connect((\'%s\',%d))"' % (ip, n), ns, ok=True).returncode == 0


def load_sync():
    loader = importlib.machinery.SourceFileLoader("sync", os.path.join(
        ROOT, "templates", "smartdns-sync"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("sync", loader))
    loader.exec_module(m)
    return m


SERVER = """
import socketserver
class H(socketserver.BaseRequestHandler):
    def handle(self): self.request.sendall(self.client_address[0].encode())
class S(socketserver.ThreadingTCPServer): allow_reuse_address = True
import threading
for p in (25, 7000):
    threading.Thread(target=S(('0.0.0.0', p), H).serve_forever).start()
"""
RESOLVER = """
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('203.0.113.2', 5300))
while True: s.sendto(b'template', s.recvfrom(99)[1])
"""


def asks(ns, ip):
    return sh('python3 -c "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);'
              's.settimeout(2);s.bind((\'10.66.0.2\',0));s.connect((\'%s\',53));s.send(b\'q\');'
              'print(s.recv(99).decode())"' % ip, ns, ok=True).stdout.strip()


server = None
try:
    sync = load_sync()
    for ns in (R, E, F, C, I):
        sh("ip netns add " + ns)
        # A new namespace takes this from the machine; a server has it off.
        sh("ip link set lo up; sysctl -qw net.ipv4.ip_forward=0", ns)
        os.makedirs(os.path.join(TMP, ns, "nft"))
    for ns, net in ((R, "203.0.113"), (E, "198.51.100"), (F, "45.10.10"), (C, "46.20.20")):
        n = "to-" + ns[-1]
        sh("ip link add wan netns %s type veth peer name %s netns %s" % (ns, n, I))
        sh("ip addr add %s.2/24 dev wan; ip link set wan up; ip route add default via %s.1"
           % (net, net), ns)
        sh("ip addr add %s.1/24 dev %s; ip link set %s up" % (net, n, n), I)
    sh("sysctl -qw net.ipv4.ip_forward=1; ip addr add 1.1.1.1/32 dev lo; "
       "ip addr add 192.168.77.1/32 dev lo; " +
       "; ".join("ip addr add %s/32 dev lo" % a for a in (GAME, OTHER, ELSE)), I)
    server = subprocess.Popen(["ip", "netns", "exec", I, "python3", "-c", SERVER])

    print("the relay as it is without this")
    ck, cp = key()
    k2, p2 = key()
    wk, wp = key()
    sh("nft -f -", R, open(os.path.join(ROOT, "templates", "nftables-smartdns.conf"),
                           encoding="utf-8").read())
    sh("nft add element inet smartdns allowed '{ 10.66.0.2, 10.66.0.3, 10.68.0.2, 10.68.0.3 }'", R)
    sh("nft -f -", R, sync.wg_nft_text(None))
    sh("nft -f -", R, sync.l2tp_nft_text(False, True))
    sh("ip link add wg0 type wireguard; wg set wg0 private-key /dev/stdin listen-port 51820 "
       "peer %s allowed-ips 10.66.0.2/32 peer %s allowed-ips 10.66.0.3/32; "
       "ip addr add 10.66.0.1/16 dev wg0; ip link set wg0 up" % (cp, p2), R, wk)
    # The customer's app told to send everything: what is refused, is refused
    # by the relay and not by the config.
    sh("ip link add wgc type wireguard; wg set wgc private-key /dev/stdin peer %s "
       "endpoint 203.0.113.2:51820 allowed-ips 0.0.0.0/0; ip addr add 10.66.0.2/32 dev wgc; "
       "ip link set wgc mtu 1280 up; wg set wgc fwmark 7; ip rule add from 10.66.0.2 table 6; "
       "ip route add default dev wgc table 6" % wp, C, ck)
    # An L2TP customer: a wire named as pppd names it.
    sh("ip link add ppp0 type veth peer name l0 netns %s" % C, R)
    sh("ip addr add 10.68.0.1/32 dev ppp0; ip link set ppp0 up; ip route add 10.68.0.2 dev ppp0", R)
    sh("ip addr add 10.68.0.2/32 dev l0; ip link set l0 up; ip route add 10.68.0.1 dev l0; "
       "ip route add default via 10.68.0.1 dev l0 table 5; ip rule add from 10.68.0.2 table 5; "
       "sysctl -qw net.ipv4.conf.all.rp_filter=0 net.ipv4.conf.l0.rp_filter=0", C)
    check("the customer's tunnel is up", ping(C, "10.66.0.1", "10.66.0.2"))
    check("and goes nowhere", not ping(C, GAME, "10.66.0.2"))

    # Their template's own resolver listens on the relay's address alone.
    sync.nft = lambda *a: sh("nft -f -", R, " ".join(a) + "\n", ok=True)
    sync.apply_redirects({"3": 5300}, {"10.66.0.2": "3"}, {})
    dns = subprocess.Popen(["ip", "netns", "exec", R, "python3", "-c", RESOLVER])
    time.sleep(1)
    check("their DNS reaches their template's resolver", asks(C, "203.0.113.2") == "template")
    dns.kill()

    rk, rp = key()
    e0, ep0 = key()
    e1, ep1 = key()
    relay = {"role": "relay", "priv": rk, "addr": "10.69.0.1", "order": [0, 1],
             "links": [{"slot": 0, "port": 51830, "peer": ep0},
                       {"slot": 1, "port": 51831, "peer": ep1}],
             "lists": {"3": ["34.107.0.0/17"], "4": ["34.107.200.0/24"]},
             "clients": {"10.66.0.2": "3", "10.68.0.2": "3"}, "custom": {},
             "through": ["10.68.0.2"]}
    exits = {ns: {"role": "exit", "priv": k, "addr": "10.69.255.%d" % (n + 1),
                  "relays": [{"ip": "203.0.113.2", "addr": "10.69.0.1", "pub": rp,
                              "port": 51830 + n}],
                  "nets": ["34.107.0.0/17", "34.107.200.0/24"]}
             for ns, k, n in ((E, e0, 0), (F, e1, 1))}
    res = [ipway(R, "apply", relay)] + [ipway(ns, "apply", s) for ns, s in exits.items()]
    check("both ends go up", all(r.get("on") for r in res), res)
    time.sleep(6)
    res = ipway(R, "apply", relay)
    check("the relay sees both exits", all(isinstance(a, int) for a in res["links"].values()), res)
    check("applying it again changes nothing", ipway(E, "apply", exits[E]).get("on"))

    print("WireGuard")
    check("a listed address answers, by the exit",
          seen_from(C, GAME, "10.66.0.2") == "198.51.100.2", seen_from(C, GAME, "10.66.0.2"))
    check("and a ping", ping(C, GAME, "10.66.0.2"))
    check("another template's address does not", not ping(C, OTHER, "10.66.0.2"))
    check("nor any other", not ping(C, ELSE, "10.66.0.2"))
    check("nor the way between the servers", not ping(C, "10.69.255.1", "10.66.0.2"))
    check("nor another customer", not ping(C, "10.66.0.3", "10.66.0.2"))
    down = sh("nft list set inet smartdns down", R).stdout
    check("it is counted", "10.66.0.2" in down, down)
    check("nobody on the internet uses the relay or an exit as a router",
          all('iifname "wan" oifname "wan" drop' in
              sh("nft list table inet smartdns_ipway", ns).stdout for ns in (R, E)))

    print("the port with the shortest way")
    # Between the two, odd ports of the exit's are near and even ones far.
    far = sh("tc qdisc add dev to-%(r)s root handle 1: prio bands 3 priomap 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1"
             " && tc qdisc add dev to-%(r)s parent 1:2 handle 20: netem delay 40ms"
             " && tc filter add dev to-%(r)s parent 1: protocol ip u32 match ip protocol 17 0xff"
             " match ip sport 1 0x0001 flowid 1:1" % {"r": R[-1]}, I, ok=True)
    if far.returncode:
        print("  skipped: no netem here - %s" % far.stderr.strip())
    else:
        # Applying it started one by itself: that one first.
        for _ in range(40):
            if ipway(E, "tune --due").get("why") != "already trying":
                break
            time.sleep(1)
        sh("wg set ddip listen-port 60002", E)
        got = ipway(E, "tune")
        check("it is found", got.get("tuned") and got["port"] % 2 == 1 and got["ms"] < 20, got)
        here = lambda: int(sh("wg show ddip listen-port", E).stdout)
        check("and used", here() == got["port"], here())
        check("the customer is still carried", ping(C, GAME, "10.66.0.2"))
        ipway(E, "apply", exits[E])
        check("applied again, it stays", here() == got["port"], here())
        sh("ip link del ddip", E)
        ipway(E, "apply", exits[E])
        check("started again, it is back", here() == got["port"], here())
        check("asked again soon, nothing is tried", ipway(E, "tune --due").get("why") == "not yet")
        time.sleep(3)
        check("and it carries", ping(C, GAME, "10.66.0.2") or ping(C, GAME, "10.66.0.2"))

    print("a filter that shuts a pair of ports begun by WireGuard")
    sh("nft -f -", I, """table ip filt {
    set good { type inet_service . inet_service; flags dynamic; }
    set bad { type inet_service . inet_service; flags dynamic; }
    chain f { type filter hook forward priority 0; policy accept;
        ip saddr 198.51.100.2 udp dport 51830 jump look; }
    chain look {
        udp sport . udp dport @bad counter drop
        udp sport . udp dport @good accept
        @th,64,8 1 add @bad { udp sport . udp dport } drop
        add @good { udp sport . udp dport }
    }
}
""")
    shook = lambda: sh("wg show ddip latest-handshakes", E).stdout.split()[1] != "0"
    kept_port = os.path.join(TMP, E, "way", "tune.json")
    sh("ip link del ddip", E)
    ipway(E, "apply", exits[E])
    time.sleep(3)
    check("a link that starts gets through", shook())
    # The filter forgets, and sees WireGuard's first: as a day-old link broke.
    sh("nft flush set ip filt good; nft add element ip filt bad '{ %s . 51830 }'"
       % sh("wg show ddip listen-port", E).stdout.strip(), I)
    sh("ip link del ddip", E)
    was = json.load(open(kept_port))["port"]
    ipway(E, "apply", exits[E])
    time.sleep(3)
    check("shut, it is down", not shook())
    with open(os.path.join(TMP, E, "way", "retry.json"), "w") as fh:
        json.dump({"since": int(time.time()) - 60, "tries": 0}, fh)
    ipway(E, "apply", exits[E])
    time.sleep(3)
    check("a minute later it has moved, and is up", shook() and json.load(open(kept_port))["port"] != was)
    sh("nft delete table ip filt", I)
    ipway(R, "apply", relay)
    check("the customer is carried again", ping(C, GAME, "10.66.0.2") or ping(C, GAME, "10.66.0.2"))

    print("L2TP carrying everything")
    check("a listed address goes by the exit",
          seen_from(C, GAME, "10.68.0.2") == "198.51.100.2", seen_from(C, GAME, "10.68.0.2"))
    check("the rest goes by the relay",
          seen_from(C, ELSE, "10.68.0.2") == "203.0.113.2", seen_from(C, ELSE, "10.68.0.2"))
    check("a private address is closed", not ping(C, "192.168.77.1", "10.68.0.2"))
    check("so is port 25", "25" not in sh(
        'python3 -c "import socket;s=socket.socket();s.settimeout(2);s.bind((\'10.68.0.2\',0));'
        's.connect((\'%s\',25));print(25)"' % ELSE, C, ok=True).stdout)
    check("and a WireGuard customer", not ping(C, "10.66.0.3", "10.68.0.2"))
    sh("ip addr add 10.68.0.3/32 dev l0; ip rule add from 10.68.0.3 table 5", C)
    check("an address that is not theirs is dropped", not ping(C, ELSE, "10.68.0.3"))

    print("the first exit goes down")
    ipway(E, "off")
    sh("wg set ddip0 peer %s remove; wg set ddip0 peer %s allowed-ips 0.0.0.0/0" % (ep0, ep0), R)
    res = ipway(R, "apply", relay)
    check("the relay picks the other", res.get("pick") == 1, res)
    check("and the address answers by it",
          seen_from(C, GAME, "10.66.0.2") == "45.10.10.2", seen_from(C, GAME, "10.66.0.2"))

    print("the plan ends")
    ended = dict(relay, clients={}, through=[])
    check("applied", ipway(R, "apply", ended).get("on"))
    check("WireGuard's way is closed", not ping(C, GAME, "10.66.0.2"))
    check("L2TP's is too", not ping(C, GAME, "10.68.0.2") and not ping(C, ELSE, "10.68.0.2"))

    print("taken away")
    ipway(R, "off")
    ipway(F, "off")
    left = sh("ip -o link; ip rule; nft list tables; sysctl -n net.ipv4.ip_forward", R).stdout
    check("nothing is left on the relay", "ddip" not in left and "dd00" not in left
          and "smartdns_ipway" not in left and left.strip().endswith("0"), left)
    check("nor in its folder", not os.listdir(os.path.join(TMP, R, "nft"))
          and not os.path.exists(os.path.join(TMP, R, "way")))
finally:
    if server:
        server.kill()
    for ns in (R, E, F, C, I):
        sh("ip netns del " + ns, ok=True)
    shutil.rmtree(TMP, ignore_errors=True)

print("\n%s" % ("%d FAILED" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
