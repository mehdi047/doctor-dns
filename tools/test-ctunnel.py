#!/usr/bin/env python3
"""C-Tunnel, the second engine the installer can put on the relay's tunnel.

The installer's functions are lifted out and run in bash, as test-tunnel does
for BackPack: the spec the pairing token carries, the engine's settings for
each end, the firewall rule that keeps the forwarded ports on loopback, and
the service drop-in that picks the engine. The relay's sync, the admin panel
and smartdns-tunnel are held to treating it as a tunnel like BackPack's.
"""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
LOGIC = open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:600]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def function(name):
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % re.escape(name), LOGIC, re.S | re.M)
    if not m:
        m = re.search(r"^%s\(\) \{[^\n]*\}\n" % re.escape(name), LOGIC, re.M)
    return m.group(0) if m else ""


def sync_direct_faketcp():
    s = load("templates/smartdns-sync", "sync0").clean_tunnel(
        {"on": True, "engine": "ctunnel", "transport": "faketcp", "direction": "direct", "port": 8461})
    return bool(s) and s["direction"] == "reverse"


print("the pins")
check("C-Tunnel's engine is pinned to v2.2.2 with the hashes its release published",
      'CTUNNEL_VERSION="v2.2.2"' in LOGIC
      and "ef1fb548ac77fadbe1adc48e221ba3e2b65ea9f08d9825ddfdad6fef991d2c13" in LOGIC
      and "4346e7d7e476dd13ff2f4c97fb8cbcb447c61632236ed641e34c81e08114f9ae" in LOGIC)
install = function("install_ctunnel")
check("only the engine binary is fetched, from its own release, and refused on a wrong hash",
      "releases/download/$CTUNNEL_VERSION/ctunnel-engine-linux-$arch" in install
      and "does not match the hash pinned" in install and "install.sh" not in install)

BASH = shutil.which("bash")
if BASH is None:
    print("bash not available - skipping the rest")
    sys.exit(1 if fails else 0)


def posix(path):
    path = os.path.abspath(path)
    if len(path) > 1 and path[1] == ":":
        path = "/" + path[0].lower() + path[2:]
    return path.replace("\\", "/")


tmp = tempfile.mkdtemp()
variables = "\n".join(re.findall(
    r"^(?:CTUNNEL_\w+|TUNNEL_(?:DIR|NFT|LOCAL_HTTPS|LOCAL_HTTP|LOCAL_API|LOCAL_SPOTIFY|"
    r"LOCAL_BLIZZARD|REVERSE_TRANSPORTS|DIRECT_TRANSPORTS|L3_TRANSPORTS|L3_REMOVED|DROPIN))=.*$",
    LOGIC, re.M))
names = ["tunnel_on", "ctunnel_transport_ok", "ctunnel_l4", "ctunnel_userspace", "ctunnel_kernel_port", "ctunnel_legacy",
         "ctunnel_quic_key", "ctunnel_pinned",
         "ctunnel_needs_port", "tunnel_transport_ok", "tunnel_preset_ok", "tunnel_port_problem",
         "parse_tunnel_spec", "tunnel_token", "ctunnel_env", "ask_ctunnel", "l3_block",
         "ctunnel_wg_keys", "ctunnel_profile_lines", "ctunnel_iface_env", "ctunnel_bridge_text", "ctunnel_bridge"]
bodies = [function(n) for n in names]
check("the functions are in the installer", all(bodies), [n for n, b in zip(names, bodies) if not b])
HARNESS = os.path.join(tmp, "harness.sh")
with open(HARNESS, "w", newline="\n", encoding="utf-8") as fh:
    fh.write('set -u\nB=""; N=""\ninfo() { :; }\nwarn() { :; }\nnote_file() { :; }\n'
             'die() { echo "DIE $*"; exit 1; }\n'
             # Windows calls it python; a server has python3.
             'python3 -c "" >/dev/null 2>&1 || python3() { python "$@"; }\n')
    fh.write(variables + "\n" + "\n".join(bodies) + "\n")
    fh.write('eval "$1"\n')


def sh(code, answers=None):
    r = subprocess.run([BASH, posix(HARNESS), code], capture_output=True, timeout=60,
                       input=answers.encode() if answers is not None else None)
    return r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()


print("the pairing token")
check("ct-METHOD-PORT-r is C-Tunnel, reverse, that method and port",
      sh('parse_tunnel_spec ct-tcpmux-8444-r && echo "$TUNNEL $TUNNEL_DIRECTION $TUNNEL_TRANSPORT $TUNNEL_PORT"')
      == "ctunnel reverse tcpmux 8444")
check("a method it does not have is refused", sh("parse_tunnel_spec ct-stealth-8444-r || echo no") == "no")
check("a BackPack spec still reads as BackPack",
      sh('parse_tunnel_spec bp-stealth-8444-r && echo "$TUNNEL"') == "backpack")
check("the exit writes the spec that way, its direction's first letter last",
      'TUNNEL_SPEC="ct-$TUNNEL_TRANSPORT-$TUNNEL_PORT-$(printf \'%.1s\' "$TUNNEL_DIRECTION")$(' in LOGIC)
check("  and a profile other than ECO after it, which the relay reads",
      sh('parse_tunnel_spec ct-pck-8460-r-turbo && echo "$TUNNEL $TUNNEL_TRANSPORT $TUNNEL_PORT $CTUNNEL_PROFILE"')
      == "ctunnel pck 8460 turbo"
      and sh('parse_tunnel_spec ct-pck-8460-r && echo "$CTUNNEL_PROFILE"') == "eco"
      and sh('parse_tunnel_spec ct-pck-8460-r-warp || echo no') == "no")

print("the questions on the exit")
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_DIRECTION $TUNNEL_TRANSPORT $TUNNEL_PORT"', "\n\n")
check("enter twice: wssmux, reverse, on 8444", got == "reverse wssmux 8444", got)
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_TRANSPORT $TUNNEL_PORT"', "7\n9555\n")
check("the seventh method is udp", got == "udp 9555", got)
check("and it is the third choice of the first question",
      "3) TUNNEL=ctunnel" in function("ask_tunnel") and "ask_ctunnel; return 0" in function("ask_tunnel"))

print("each end's settings")
env = ('TUNNEL_TRANSPORT=wssmux; TUNNEL_PORT=8444; RELAY_IP=198.51.100.1; EXIT_IP=203.0.113.2; ')
relay = sh(env + "ROLE=relay; ctunnel_env secret123")
exit_ = sh(env + "ROLE=exit; ctunnel_env secret123")
token = sh("tunnel_token secret123")
check("the relay listens (iran) and names the exit", "ROLE=iran" in relay
      and "REMOTE_IP=203.0.113.2" in relay and "REVERSE=1" in relay, relay)
check("the exit dials (kharej) and names the relay", "ROLE=kharej" in exit_
      and "REMOTE_IP=198.51.100.1" in exit_, exit_)
check("both on the same method, port and token - the one BackPack derives",
      all(("KIND=wssmux" in e and "PORT=8444" in e and "SECRET=%s" % token in e) for e in (relay, exit_))
      and len(token) == 48)
check("the five local ports, each to the exit's own port",
      'FORWARDS="18443=443 18080=80 18843=8443 14070=4070 11119=1119"' in relay)

print("every method")
l4_all = sh('echo $CTUNNEL_L4').split()
iface = sh('echo $CTUNNEL_IFACE').split()
legacy = sh('echo $CTUNNEL_LEGACY').split()
l4 = [m for m in l4_all if m not in legacy]
check("C-Tunnel 2.2.2's 23 IPv4 methods: 12 forward ports, 11 make a network", len(l4) == 12 and len(iface) == 11
      and not set(l4) & set(iface), (len(l4), len(iface)))
check("  what is offered is just those", set(sh('echo $CTUNNEL_OFFERED').split()) == set(l4 + iface))
# pkg/catalog in v2.2.2: these carry Legacy: true (sit, ipip6, ip6ip6 and
# ip6gretap too, IPv6 and never here).
LEGACY_222 = {"6to4", "xgre-ip", "wg-stealth", "rudp-fec", "icmp", "pck", "udpmux",
              "game-dtls", "6to4-gre", "xfrm-ipsec", "fou-gre", "gue-ipip", "ecmp-lanes",
              "bareudp", "gretap", "geneve", "l2tpv3", "etherip", "quic-v1", "srtp-direct",
              "dnscrypt-udp", "ntp-direct", "openvpn-dco", "stun-turn", "gtp-u", "esp-udp"}
check("  none of the ones C-Tunnel marks legacy is offered", not LEGACY_222 & set(l4 + iface),
      sorted(LEGACY_222 & set(l4 + iface)))
check("  they are kept apart, for a tunnel that already runs one", set(legacy) == LEGACY_222,
      sorted(set(legacy) ^ LEGACY_222))
check("  and none of the IPv6 ones",
      not {"sit", "ip6ip6", "ip6gre", "ipip6", "ip6gretap"} & set(l4 + iface) and "quic-datagram" in l4)
menu = sh("ask_ctunnel", "\n\n")
check("  every one is in the menu", all(re.search(r"\) %s " % re.escape(t), menu) for t in l4 + iface),
      [t for t in l4 + iface if not re.search(r"\) %s " % re.escape(t), menu)])
check("  and no legacy one", not [t for t in legacy if re.search(r"\) %s " % re.escape(t), menu)])
old_menu = sh("CUR_TRANSPORT=quic-v1; ask_ctunnel", "\n\n")
check("  a tunnel on a legacy method is told so", "runs quic-v1" in old_menu and "legacy" in old_menu,
      old_menu[:300])
check("a method with a dash in its name reads from the token",
      sh('parse_tunnel_spec ct-stealth-tcp-8444-r && echo "$TUNNEL_TRANSPORT $TUNNEL_DIRECTION $TUNNEL_PORT"')
      == "stealth-tcp reverse 8444")
check("a kernel tunnel run direct needs no port",
      sh('parse_tunnel_spec ct-gre-0-d && echo "$TUNNEL_TRANSPORT $TUNNEL_DIRECTION $TUNNEL_PORT"')
      == "gre direct 0")
check("a port-forwarding method is refused direct", sh("parse_tunnel_spec ct-pck-8444-d || echo no") == "no")
def num(name):
    m = re.search(r"^\s*(\d+)\) %s " % re.escape(name), menu, re.M)
    return m.group(1) if m else "0"
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_TRANSPORT $TUNNEL_DIRECTION $TUNNEL_PORT"', num("faketcp") + "\n9556\n")
check("faketcp: ports now, reverse without asking", got == "faketcp reverse 9556", got)
check("  one paired direct before C-Tunnel 2.2.1 is read as reverse",
      sh('parse_tunnel_spec ct-faketcp-8444-d && echo "$TUNNEL_TRANSPORT $TUNNEL_DIRECTION"') == "faketcp reverse"
      and sync_direct_faketcp())
check("icmp still needs no port", sh("ctunnel_needs_port icmp reverse && echo y || echo n") == "n")
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_TRANSPORT $TUNNEL_DIRECTION $TUNNEL_PORT"', num("gre") + "\n2\n")
check("gre direct: no port asked either", got == "gre direct 0", got)

print("a network method's settings")
base = 'RELAY_IP=198.51.100.1; EXIT_IP=203.0.113.2; TUNNEL_PORT=8444; TUNNEL_DIRECTION=reverse; '
def env(method, role, extra=""):
    out = sh(base + extra + "TUNNEL_TRANSPORT=%s; ROLE=%s; ctunnel_iface_env s3cret" % (method, role))
    return dict(re.findall(r'^([A-Z0-9_]+)="(.*)"$', out, re.M))
r, e = env("stealth-tcp", "relay"), env("stealth-tcp", "exit")
l3 = sh('l3_block 198.51.100.1; echo "$L3_RELAY $L3_EXIT"').split()
check("the relay is iran, the exit kharej, each naming the other",
      r["ROLE"] == "iran" and e["ROLE"] == "kharej" and r["REMOTE_IP"] == "203.0.113.2"
      and e["REMOTE_IP"] == "198.51.100.1", (r, e))
check("on the pair of addresses BackPack's direct tunnel has - the exit and the panel know them",
      r["TUN_LOCAL4"] == l3[0] and r["TUN_REMOTE4"] == l3[1]
      and e["TUN_LOCAL4"] == l3[1] and e["TUN_REMOTE4"] == l3[0], (r, l3))
check("the same 64-character token, method, port and MTU at both ends",
      r["SECRET"] == e["SECRET"] and len(r["SECRET"]) == 64 and re.fullmatch(r"[0-9a-f]{64}", r["SECRET"])
      and r["KIND"] == e["KIND"] == "stealth-tcp" and r["PORT"] == e["PORT"] == "8444"
      and r["MTU"] == "1280" and r["REVERSE"] == "1" and r["NAME"] == "ddns" and r["DEV"] == "ct-ddns")
check("the encrypted ones pad, as C-Tunnel's own do", r.get("PADDING") == "16")
g = env("gre", "relay", "TUNNEL_PORT=0; TUNNEL_DIRECTION=direct; ")
check("gre direct: no port, not reverse, one lane", g["PORT"] == "0" and g["REVERSE"] == "0" and g["LANES"] == "1")
x = env("xgre", "relay")
check("xgre: four keyed lanes", x["LANES"] == "4" and x["GRE_KEY"] == "16")
v1, v2 = env("vxlan", "relay"), env("vxlan", "exit")
check("vxlan: the same VNI at both ends", v1["VNI"] == v2["VNI"] and 1000 <= int(v1["VNI"]) < 16001000)
s1, s2 = env("6to4", "relay"), env("6to4", "exit")
check("6to4: its IPv6 carrier addresses, mirrored",
      s1["CARRIER_LOCAL6"] == s2["CARRIER_REMOTE6"] and s1["CARRIER_REMOTE6"] == s2["CARRIER_LOCAL6"])
w1, w2 = env("wireguard", "relay"), env("wireguard", "exit")
check("wireguard: each end's private key, and the other's public one that matches it",
      w1["WG_PRIVATE"] != w2["WG_PRIVATE"]
      and sh('ctunnel_wg_keys "%s|iran" | cut -d" " -f2' % r["SECRET"]) == w2["WG_PEER_PUBLIC"]
      and sh('ctunnel_wg_keys "%s|kharej" | cut -d" " -f2' % r["SECRET"]) == w1["WG_PEER_PUBLIC"])
i1, i2 = env("xfrm-ipsec", "relay"), env("xfrm-ipsec", "exit")
check("xfrm-ipsec: what one sends the other receives, keys of 36 bytes",
      i1["IPSEC_SPI_OUT"] == i2["IPSEC_SPI_IN"] and i1["IPSEC_KEY_OUT"] == i2["IPSEC_KEY_IN"]
      and len(i1["IPSEC_KEY_OUT"]) == 2 + 72 and int(i1["IPSEC_SPI_OUT"], 16) > 255)

print("the relay's bridge")
# (defined just below)

bridge_file = os.path.join(tmp, "bridge.conf").replace("\\", "/")
if len(bridge_file) > 1 and bridge_file[1] == ":":
    bridge_file = "/" + bridge_file[0].lower() + bridge_file[2:]
b = sh(base + "CTUNNEL_BRIDGE=%s; TUNNEL=ctunnel; TUNNEL_TRANSPORT=icmp; ctunnel_bridge; cat %s"
       % (bridge_file, bridge_file))
check("a network method: nginx carries each local port to the exit's own, inside the tunnel",
      all(("listen 127.0.0.1:%s;" % lp) in b and ("proxy_pass ct_bridge_%s;" % rp) in b
          and ("server %s:%s max_fails=1" % (l3[1], rp)) in b
          for lp, rp in (("18443", 443), ("18080", 80), ("18843", 8443), ("14070", 4070), ("11119", 1119))), b)
check("  and the exit's own address when the tunnel does not connect - nginx's own port never refuses",
      all(("server 203.0.113.2:%s backup;" % rp) in b for rp in (443, 80, 8443, 4070, 1119))
      and "proxy_connect_timeout 4s;" in b, b)
b = sh(base + "CTUNNEL_BRIDGE=%s; TUNNEL=ctunnel; TUNNEL_TRANSPORT=pck; ctunnel_bridge; cat %s"
       % (bridge_file, bridge_file))
check("  a port-forwarding method or BackPack: empty, they listen there themselves", "server {" not in b)
check("relay-nginx.conf includes it", "include /etc/nginx/smartdns-ctunnel-bridge.conf;" in read("templates", "relay-nginx.conf"))
apply = function("apply_tunnel")
check("the service brings the interface up first and down after, with no engine for a direct kernel tunnel",
      "ExecStartPre=%s up %s" in apply and "ExecStopPost=%s down %s" in apply
      and 'run="/bin/sleep infinity"' in apply and "Environment=CT_DIR=%s" in apply)
check("C-Tunnel's interface script is fetched from the same release and checked",
      "CTUNNEL_KERNEL_SHA=\"8fd20c2996544aebd32345264afdd8fa702b43cbd686e368c68733df2ac12820\"" in LOGIC
      and "ctunnel-kernel.sh" in function("install_ctunnel_kernel"))

print("quic-datagram")
q = sh(env_line := 'TUNNEL_TRANSPORT=quic-datagram; TUNNEL_PORT=8444; RELAY_IP=198.51.100.1; EXIT_IP=203.0.113.2; ROLE=exit; ctunnel_env secret123')
pin = re.search(r"^STREAM_PIN=([0-9a-f]+)$", q, re.M)
check("quic-datagram: pinned TLS, a 64-digit pin", "STREAM_TLS=1" in q and pin and len(pin.group(1)) == 64, q)
pem = sh('ctunnel_quic_key "$(tunnel_token secret123)" pem')
import base64 as _b64
der = _b64.b64decode("".join(pem.strip().splitlines()[1:-1]))
P256 = 2**256 - 2**224 + 2**192 + 2**96 - 1
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
x, y = int.from_bytes(der[-64:-32], "big"), int.from_bytes(der[-32:], "big")
import hashlib as _h
spki = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200") + der[-65:]
check("  the key the relay's identity is made from is on P-256",
      (y * y - (x ** 3 - 3 * x + B)) % P256 == 0)
check("  and the exit's pin is that key's public half, the way C-Tunnel pins it",
      pin and _h.sha256(spki).hexdigest() == pin.group(1))
for m in ("atlas", "helios"):
    a = sh(env_line.replace("quic-datagram", m))
    check("%s: the same pin, and none of QUIC's or FEC's options, which it refuses" % m,
          "STREAM_TLS=1" in a and pin and "STREAM_PIN=" + pin.group(1) in a and "KIND=" + m in a
          and "QUIC_" not in a and "FEC_" not in a, a)
check("  a method with no pin has none", "STREAM_" not in sh(env_line.replace("quic-datagram", "faketcp")))
check("the relay writes its identity beside the engine's settings, owner-only",
      'install -m 600 "$tmp/id.pem" "$TUNNEL_DIR/transport-identity.pem"' in function("apply_tunnel"))

print("set from the admin panel")
import subprocess as _sp
chk = _sp.run([sys.executable, os.path.join(HERE, "build-ctunnel-helper.py"), "--check"], capture_output=True, text=True)
check("the helper the panel and the relay write through is the installer's own functions",
      chk.returncode == 0, chk.stdout + chk.stderr)
admin = load("templates/smartdns-admin", "admin")
admin.log = lambda *a, **k: None
sync = load("templates/smartdns-sync", "sync")
sync.log = lambda *a, **k: None
check("the three method lists agree: installer, admin panel, relay",
      list(admin.CTUNNEL_L4) == l4_all == list(sync.CTUNNEL_L4)
      and list(admin.CTUNNEL_IFACE) == iface == list(sync.CTUNNEL_IFACE)
      and list(admin.CTUNNEL_LEGACY) == legacy == list(sync.CTUNNEL_LEGACY)
      and list(sync.CTUNNEL_PINNED) == sh("echo $CTUNNEL_PINNED").split()
      and list(admin.CTUNNEL_USERSPACE) == sh("echo $CTUNNEL_USERSPACE").split() == list(sync.CTUNNEL_USERSPACE))
fresh = admin.ctunnel_fields({})
kept = admin.ctunnel_fields({"engine": "ctunnel", "transport": "udpmux", "direction": "reverse"})
check("the admin panel offers no legacy method to a new tunnel",
      not [m for m in legacy if "value='%s'" % m in fresh])
check("  but shows the one a tunnel already runs, selected",
      kept.count("value='udpmux' selected") == 1 and "value='quic-v1'" not in kept)
spec = {"on": True, "engine": "ctunnel", "transport": "icmp", "direction": "direct"}
check("the relay keeps a legacy tunnel the panel still names", sync.clean_tunnel(spec) not in (None, {}),
      str(sync.clean_tunnel(spec)))
idx =[admin.ctunnel_index("198.51.100.%d" % i) for i in range(1, 60)]
check("each relay's index: the same at both ends, never the installer's 1",
      all(admin.ctunnel_index("198.51.100.%d" % i) == sync.ctunnel_index("198.51.100.%d" % i)
          for i in range(1, 60)) and min(idx) >= 2 and max(idx) <= 241)
check("the exit's name for it fits C-Tunnel's names",
      re.fullmatch(r"[a-z0-9][a-z0-9-]{0,9}", admin.ctunnel_name("198.51.100.7")) is not None)
for m in l4_all + iface + legacy:
    for d in ("reverse", "direct"):
        want = sh("ctunnel_needs_port %s %s && echo y || echo n" % (m, d)) == "y"
        if admin.ctunnel_needs_port(m, d) != want:
            check("the admin panel knows when %s %s takes a port" % (m, d), False)
            break
check("the admin panel knows when each method takes a port, as the installer does", True)
good = sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "faketcp",
                          "direction": "reverse", "port": 8461})
check("the relay takes a C-Tunnel tunnel from the panel",
      good == {"engine": "ctunnel", "direction": "reverse", "transport": "faketcp", "port": 8461}, good)
check("  a kernel tunnel direct with no port",
      sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "gre", "direction": "direct"})
      == {"engine": "ctunnel", "direction": "direct", "transport": "gre", "port": 0})
check("  and refuses a method it does not know, a port-forwarding one direct, or no port where one is needed",
      sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "ip6gre", "direction": "direct"}) is None
      and sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "pck", "direction": "direct",
                             "port": 8444}) is None
      and sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "faketcp",
                             "direction": "reverse"}) is None)

HELPER = posix(os.path.join(ROOT, "templates", "smartdns-ctunnel"))
def run_helper(env, cmd, *args):
    e = dict(os.environ, **env)
    r = _sp.run([BASH, HELPER, cmd] + list(args), capture_output=True, timeout=60, env=e)
    return r.stdout.decode().replace("\r\n", "\n")
sync.CFG = {"SELF_IP": "198.51.100.1", "SYNC_SECRET": "s3cret"}
calls = []
sync.ctunnel_helper = (lambda cmd, spec, exit_ip, *args: type("R", (), {
    "returncode": 0, "stderr": "", "stdout": run_helper({
        "ROLE": "relay", "RELAY_IP": "198.51.100.1", "EXIT_IP": exit_ip,
        "TUNNEL_TRANSPORT": spec["transport"], "TUNNEL_DIRECTION": spec["direction"],
        "TUNNEL_PORT": str(spec["port"]), "CTUNNEL_NAME": "ddns",
        "CTUNNEL_INDEX": str(sync.ctunnel_index("198.51.100.1"))}, cmd, *args)})())
for name in ("TUNNEL_DIR", "TUNNEL_ENV", "CTUNNEL_ENV", "TUNNEL_DROPIN", "CTUNNEL_BRIDGE", "TUNNEL_TOML",
             "CTUNNEL_DIR"):
    pass
d2 = tempfile.mkdtemp()
sync.TUNNEL_DIR = d2; sync.TUNNEL_ENV = os.path.join(d2, "tunnel.env")
sync.TUNNEL_TOML = os.path.join(d2, "tunnel.toml")
sync.CTUNNEL_DIR = os.path.join(d2, "ct"); sync.CTUNNEL_ENV = os.path.join(d2, "ct", "tunnels", "ddns.env")
sync.TUNNEL_DROPIN = os.path.join(d2, "engine.conf"); sync.CTUNNEL_BRIDGE = os.path.join(d2, "bridge.conf")
sync.CTUNNEL_BIN = sync.CTUNNEL_HELPER = sync.CTUNNEL_KERNEL = sys.executable
sync.sh = lambda *a: calls.append(a) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
changed, why = sync.apply_ctunnel({"engine": "ctunnel", "transport": "stealth-tcp", "direction": "reverse",
                                   "port": 8462}, "203.0.113.2")
inst_env = sh('RELAY_IP=198.51.100.1; EXIT_IP=203.0.113.2; TUNNEL_TRANSPORT=stealth-tcp; '
              'TUNNEL_DIRECTION=reverse; TUNNEL_PORT=8462; ROLE=relay; CTUNNEL_INDEX=%d; '
              'ctunnel_iface_env s3cret' % sync.ctunnel_index("198.51.100.1"))
got_env = open(sync.CTUNNEL_ENV).read().strip() if os.path.exists(sync.CTUNNEL_ENV) else ""
check("the relay's end, set from the panel, is the installer's to the byte (index aside)",
      changed and not why and got_env == inst_env.strip(), (why, got_env[:200], inst_env[:200]))
drop = open(sync.TUNNEL_DROPIN).read()
check("  its interface up before the engine, down after",
      "ExecStartPre=%s up ddns" % sync.CTUNNEL_KERNEL in drop and "-config %s/tunnels/ddns.env" % sync.CTUNNEL_DIR in drop)
check("  and nginx carries the local ports across it", "proxy_pass " in open(sync.CTUNNEL_BRIDGE).read())
changed, why = sync.apply_ctunnel({"engine": "ctunnel", "transport": "pck", "direction": "reverse",
                                   "port": 8460}, "203.0.113.2")
check("a port-forwarding method set from the panel: its layer-4 settings, no network left behind",
      not why and os.path.exists(sync.TUNNEL_ENV) and not os.path.exists(sync.CTUNNEL_ENV)
      and "KIND=pck" in open(sync.TUNNEL_ENV).read() and "server {" not in open(sync.CTUNNEL_BRIDGE).read())
nft_text = sync.tunnel_nft_text(8460, "203.0.113.2", (18443, 18080))
check("  its local ports answer loopback only", 'iif != "lo" tcp dport { 18443, 18080 } drop' in nft_text)

src = read("templates", "smartdns-admin")
check("the admin panel's tunnel card offers C-Tunnel, every method, for every exit",
      "value='ct'" in src and "ctunnel_fields(dict(spec, relay=ip if main else \"\"))" in src and "name='ct_method'" in src)
form = admin.ctunnel_fields({})
check("  all 23 methods in the form", all(("<option value='%s'" % m) in form for m in l4 + iface))
check("the exit's end through the same helper, the engine picked for that relay by a drop-in",
      'ctunnel_helper("l4" if l4 else "iface", ip, spec, secret)' in src
      and "smartdns-tunnel@%s.service.d/engine.conf" in src)
check("an upgrade brings the interface script first, then restarts each tunnel on C-Tunnel, its own or the kernel's",
      install.count('install_ctunnel_kernel || ctunnel_l4 "${TUNNEL_TRANSPORT:-}" || return 1') == 2
      and install.rindex("install_ctunnel_kernel") < install.index("systemctl restart")
      and 'grep -q -e "$CTUNNEL_BIN" -e "$CTUNNEL_KERNEL" "$d"' in install)
check("the installer puts C-Tunnel and the helper on every relay and exit",
      "payload SMARTDNS_CTUNNEL > /usr/local/lib/smart-dns/smartdns-ctunnel" in LOGIC
      and '{ install_ctunnel && install_ctunnel_kernel; } >/dev/null 2>&1' in LOGIC)

print("the firewall and the service")
apply = function("apply_tunnel")
check("on the relay, the forwarded ports answer loopback only - C-Tunnel opens them everywhere",
      'iif != "lo" tcp dport { %s } drop' in apply and 'iif != "lo" udp dport { %s } drop' in apply
      and 'lp="$TUNNEL_LOCAL_HTTPS, $TUNNEL_LOCAL_HTTP, $TUNNEL_LOCAL_API' in apply)
check("the same service, C-Tunnel's engine picked by a drop-in",
      "ExecStart=\\nExecStart=%s -config %s/tunnel.env" in apply and "$TUNNEL_DROPIN" in apply)
check("and BackPack again takes the drop-in away", 'rm -f "$TUNNEL_DROPIN"; changed=1' in apply)
check("no tunnel takes it away too", 'if [ -f "$TUNNEL_DROPIN" ]; then rm -f "$TUNNEL_DROPIN"; systemctl daemon-reload; fi'
      in apply)
check("nginx goes through it first, like BackPack's",
      "if tunnel_on; then\n                printf 'upstream to_exit_%s {" in function("exit_upstreams"))

print("the relay's sync, the admin panel, smartdns-tunnel")
sync = load("templates/smartdns-sync", "sync")
sync.log = lambda *a, **k: None
sync.CFG = {"TUNNEL": "ctunnel"}
check("the sync counts it as a tunnel", sync.tunnel_engine_on())
sync.CFG = {"TUNNEL": "off"}
check("  and off as none", not sync.tunnel_engine_on())
d = tempfile.mkdtemp()
sync.TUNNEL_DROPIN = os.path.join(d, "engine.conf")
sync.TUNNEL_ENV = os.path.join(d, "tunnel.env")
for p in (sync.TUNNEL_DROPIN, sync.TUNNEL_ENV):
    open(p, "w").close()
calls = []
sync.sh = lambda *a: calls.append(a) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
check("a tunnel set from the admin panel puts the service back on BackPack",
      sync.drop_ctunnel() and not os.path.exists(sync.TUNNEL_DROPIN)
      and not os.path.exists(sync.TUNNEL_ENV) and ("systemctl", "daemon-reload") in calls)
panel = load("templates/smartdns-panel", "panel")
panel.print = lambda *a, **k: None
pstore = panel.Store(os.path.join(tempfile.mkdtemp(), "panel.db"))
check("the panel leaves the installer's C-Tunnel alone - read as none, the relay's sync switched it off",
      panel.relay_tunnel(pstore, "198.51.100.1", ["198.51.100.1"], "ctunnel") is None
      and panel.relay_tunnel(pstore, "198.51.100.1", ["198.51.100.1"], "backpack") is None
      and panel.relay_tunnel(pstore, "198.51.100.1", ["198.51.100.1"], "off") == {"on": False})
admin_src = read("templates", "smartdns-admin")
check("the admin panel knows the installer's tunnel on either engine",
      'env.get("TUNNEL") not in ("backpack", "ctunnel", "custom")' in admin_src)
tun = read("templates", "smartdns-tunnel")
check("smartdns-tunnel reads it, says which engine, and turns it back on as it was",
      '[ -f "$ETC/tunnel/tunnel.env" ]' in tun and "C-Tunnel" in tun
      and 'set_key TUNNEL "$(engine)"' in tun)
readme = read("README.md")
check("the README credits it the way its licence asks",
      "Based on C-Tunnel by CIAUB" in readme and "https://github.com/CIAUB/C-Tunnel" in readme)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
