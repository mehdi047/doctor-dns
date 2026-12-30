#!/usr/bin/env python3
"""A watch that shows addresses, with real packets.

Network namespaces on one Linux machine, nothing of the machine's own touched.
Needs root, nftables and iproute2; anywhere else it says so and passes. What
has to hold: with the real locks loaded, nobody gets through; during a trace
only the one customer does, never to a private network or port 25; what they
opened is counted; their speed mark survives; it closes by the clock alone,
connections that were open included; and untrace leaves nothing.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
IPWAY = os.path.join(ROOT, "templates", "smartdns-ipway")
if os.name != "posix" or os.geteuid() or not all(map(shutil.which, ("ip", "nft"))):
    print("skipped: needs root on Linux with nftables")
    raise SystemExit(0)

fails = []
PRE = "ddt%d" % (os.getpid() % 100000)
R, F = PRE + "r", PRE + "f"
FWD = "/tmp/%s.fwd" % PRE
# interface on the relay: (customer's namespace, their address)
SIDES = {"wg0": (PRE + "a", "10.66.0.2"), "ovpn-udp": (PRE + "b", "10.67.0.2"),
         "ppp0": (PRE + "c", "10.68.0.2")}
OTHER = "10.66.0.3"            # a second customer on wg0
GAME = "34.107.5.23"


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + (" - %s" % (detail,) if not cond else ""))
    if not cond:
        fails.append(label)


def sh(cmd, ns=None, data=None, ok=False):
    r = subprocess.run((["ip", "netns", "exec", ns] if ns else []) + ["sh", "-ec", cmd],
                       input=data, capture_output=True, text=True, timeout=60)
    if r.returncode and not ok:
        raise RuntimeError("%s: %s: %s" % (ns, cmd, r.stderr.strip()))
    return r


def way(verb, spec=None):
    r = sh("SMARTDNS_TRACE_FWD=%s SMARTDNS_IPWAY_SYSCTL=/nonexistent python3 %s %s"
           % (FWD, IPWAY, verb), R, json.dumps(spec or {}), ok=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": r.stdout + r.stderr}


def tcp(ns, ip, port=7000, src="0.0.0.0"):
    """The address the other side sees us come from; '' for no answer."""
    return sh("python3 -c \"import socket;s=socket.socket();s.settimeout(1.5);s.bind(('%s',0));"
              "s.connect(('%s',%d));print(s.recv(99).decode())\"" % (src, ip, port),
              ns, ok=True).stdout.strip()


def udp(ns, ip, port=15021):
    return sh("python3 -c \"import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
              "s.settimeout(1.5);s.sendto(b'x'*500,('%s',%d));print(len(s.recv(2000)))\""
              % (ip, port), ns, ok=True).stdout.strip()


SERVER = """
import socket, socketserver, threading, time
class H(socketserver.BaseRequestHandler):
    def handle(self): self.request.sendall(self.client_address[0].encode())
class Slow(socketserver.BaseRequestHandler):
    def handle(self):
        while True: self.request.sendall(self.request.recv(10) or b'')
class S(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
for p, h in ((25, H), (7000, H), (7001, Slow)):
    threading.Thread(target=S(('0.0.0.0', p), h).serve_forever).start()
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.bind(('34.107.5.23', 15021))
while True:
    d, a = u.recvfrom(2000); u.sendto(d * 2, a)
"""
KEEP = """
import socket, sys, time
s = socket.socket(); s.settimeout(1.5); s.connect(('%s', 7001))
while True:
    s.sendall(b'x')
    try: s.recv(10)
    except OSError: print('cut'); break
    print('ok', flush=True); time.sleep(.5)
""" % GAME

loader = importlib.machinery.SourceFileLoader("sync", os.path.join(ROOT, "templates", "smartdns-sync"))
sync = importlib.util.module_from_spec(importlib.util.spec_from_loader("sync", loader))
loader.exec_module(sync)
procs = []
try:
    for ns in [R, F] + [n for n, _ in SIDES.values()]:
        sh("ip netns add %s" % ns)
        sh("ip link set lo up", ns)
    # Made inside the relay's namespace: this machine may have a wg0 of its own.
    sh("ip link add wan type veth peer name net0 netns %s" % F, R)
    sh("ip addr add 203.0.113.1/24 dev wan; ip link set wan up; ip route add default via 203.0.113.2", R)
    sh("ip addr add 203.0.113.2/24 dev net0; ip link set net0 up; ip addr add %s/32 dev lo;"
       " ip addr add 192.168.77.1/32 dev lo" % GAME, F)
    for dev, (ns, addr) in SIDES.items():
        sh("ip link add %s type veth peer name eth netns %s" % (dev, ns), R)
        gw = addr.rsplit(".", 1)[0] + ".1"
        sh("ip addr add %s/24 dev %s; ip link set %s up" % (gw, dev, dev), R)
        sh("ip addr add %s/24 dev eth; ip link set eth up; ip route add default via %s" % (addr, gw), ns)
    A, B, C = (SIDES[d][0] for d in ("wg0", "ovpn-udp", "ppp0"))
    sh("ip addr add %s/24 dev eth" % OTHER, A)
    sh("sysctl -qw net.ipv4.ip_forward=0", R)
    procs.append(subprocess.Popen(["ip", "netns", "exec", F, "python3", "-c", SERVER]))
    time.sleep(1)

    print("the locks, as the relay loads them")
    for text in (sync.wg_nft_text(51820), sync.ovpn_nft_text(), sync.l2tp_nft_text()):
        sh("nft -f -", R, text)
    # A customer's speed limit: a mark on what goes back to them, looked at last.
    sh("nft -f -", R, "table inet speed {\n counter good { }\n counter bad { }\n"
       " chain a { type filter hook forward priority -150;\n  ip daddr 10.66.0.2 meta mark set 12\n }\n"
       " chain z { type filter hook forward priority 20;\n  ip daddr 10.66.0.2 meta mark 12 counter name good\n"
       "  ip daddr 10.66.0.2 meta mark != 12 counter name bad\n"
       "  ip saddr 10.66.0.2 meta mark != 0 counter name bad\n }\n}\n")
    sh("sysctl -qw net.ipv4.ip_forward=1", R)
    check("forwarding on by something else: still nobody gets through",
          not any(tcp(ns, GAME) for ns in (A, B, C)))
    sh("sysctl -qw net.ipv4.ip_forward=0", R)

    print("one customer at a time")
    for dev, (ns, addr) in SIDES.items():
        res = way("trace", {"addrs": [addr], "seconds": 60})
        check("%s: opened" % dev, res.get("on"), res)
        check("%s: reaches the game, from the relay's address" % dev,
              tcp(ns, GAME) == "203.0.113.1", tcp(ns, GAME))
        check("%s: and over UDP" % dev, udp(ns, GAME) == "1000")
        check("%s: not a private network, not port 25" % dev,
              not tcp(ns, "192.168.77.1") and not tcp(ns, GAME, 25))
        check("%s: and nobody else" % dev,
              not any(tcp(n, GAME) for n, _ in SIDES.values() if n != ns)
              and not tcp(A, GAME, src=OTHER))
        rows = {(r[0], r[1], r[2]): r for r in way("traced").get("rows") or []}
        got = rows.get((GAME, 15021, "udp"))
        check("%s: counted, both ways, with port and protocol" % dev,
              got and got[3] >= 1500 and got[4] is False and (GAME, 7000, "tcp") in rows, rows)
        check("%s: what was refused is not in it" % dev,
              not any(k[0].startswith("192.168") or k[1] == 25 for k in rows), rows)
        way("untrace")
        check("%s: closed" % dev, not tcp(ns, GAME))
    check("forwarding is off again, and nothing is left",
          sh("sysctl -n net.ipv4.ip_forward", R).stdout.strip() == "0"
          and "smartdns_trace" not in sh("nft list tables", R).stdout and not os.path.exists(FWD))
    marks = sh("nft list counters table inet speed", R).stdout
    check("the speed limit's mark came through as it was, and ours stayed behind",
          "counter bad {\n\t\tpackets 0 " in marks and "counter good {\n\t\tpackets 0 " not in marks, marks)

    print("it closes by the clock alone")
    way("trace", {"addrs": ["10.66.0.2"], "seconds": 5})
    keep = subprocess.Popen(["ip", "netns", "exec", A, "python3", "-c", KEEP],
                            stdout=subprocess.PIPE, text=True)
    procs.append(keep)
    time.sleep(2)
    way("trace", {"addrs": ["10.66.0.2"], "seconds": 60})
    time.sleep(6)
    check("asked again it did not get longer", not tcp(A, GAME))
    said = keep.communicate(timeout=15)[0]
    check("a connection that was open is cut too", "ok" in said and said.strip().endswith("cut"), said)
    way("trace", {"addrs": ["10.68.0.2"], "seconds": 60})
    check("another address in its place", tcp(C, GAME) == "203.0.113.1" and not tcp(A, GAME))
    # Another L2TP line sending as the watched customer: dropped on the way in.
    sh("ip link add ppp1 type veth peer name eth1 netns %s" % B, R)
    sh("ip link set ppp1 up", R)
    sh("ip addr add 10.68.0.2/32 dev eth1; ip link set eth1 up; ip route add 10.68.0.1/32 dev eth1;"
       " ip route add %s/32 via 10.68.0.1 dev eth1 src 10.68.0.2" % GAME, B)
    before = sum(r[3] for r in way("traced").get("rows") or [])
    udp(B, GAME)
    check("an L2TP line that sends from the watched customer's address is not let out",
          sum(r[3] for r in way("traced").get("rows") or []) == before)
    check("what was counted is kept", way("traced").get("rows"))
    check("no more than ten minutes, and only a customer's address",
          way("trace", {"addrs": ["10.66.0.2"], "seconds": 601}).get("error")
          and way("trace", {"addrs": ["8.8.8.8", "10.1.1.1"], "seconds": 60}).get("open") == [])
    way("untrace")
finally:
    for p in procs:
        p.kill()
    for ns in [R, F] + [n for n, _ in SIDES.values()]:
        sh("ip netns del %s" % ns, ok=True)
    if os.path.exists(FWD):
        os.unlink(FWD)

print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
