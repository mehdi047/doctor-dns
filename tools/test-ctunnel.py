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


print("the pins")
check("C-Tunnel's engine is pinned to v2.2.0 with the hashes its release published",
      'CTUNNEL_VERSION="v2.2.0"' in LOGIC
      and "afcaec3753571b225a6ce7b0f539b3f11156480a3d5e3b0e1efc25edc33f9d0f" in LOGIC
      and "03d17ef3ee8337c9cebc3111c6af50257f3b7045af4b9b2711e2bac33cd4dcf0" in LOGIC)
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
names = ["tunnel_on", "ctunnel_transport_ok", "tunnel_transport_ok", "tunnel_preset_ok",
         "tunnel_port_problem", "parse_tunnel_spec", "tunnel_token", "ctunnel_env", "ask_ctunnel"]
bodies = [function(n) for n in names]
check("the functions are in the installer", all(bodies), [n for n, b in zip(names, bodies) if not b])
HARNESS = os.path.join(tmp, "harness.sh")
with open(HARNESS, "w", newline="\n", encoding="utf-8") as fh:
    fh.write('set -u\nB=""; N=""\ninfo() { :; }\nwarn() { :; }\ndie() { echo "DIE $*"; exit 1; }\n')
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
check("the exit writes the spec that way",
      'TUNNEL_SPEC="ct-$TUNNEL_TRANSPORT-$TUNNEL_PORT-r"' in LOGIC)

print("the questions on the exit")
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_DIRECTION $TUNNEL_TRANSPORT $TUNNEL_PORT"', "\n\n")
check("enter twice: wssmux, reverse, on 8444", got == "reverse wssmux 8444", got)
got = sh('ask_ctunnel >/dev/null; echo "$TUNNEL_TRANSPORT $TUNNEL_PORT"', "7\n9555\n")
check("the seventh method is pck", got == "pck 9555", got)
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
      'env.get("TUNNEL") not in ("backpack", "ctunnel")' in admin_src)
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
