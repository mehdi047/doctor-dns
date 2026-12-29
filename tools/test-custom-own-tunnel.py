#!/usr/bin/env python3
"""The custom tunnel: the operator's own tool carries the relay's traffic.

The installer offers it as the fourth answer on the exit, installs nothing
for it, and lists the ports the tool must carry - each a TCP port on the
relay's loopback reaching the same service on the exit's. The relay learns
it from the pairing token, sends nginx to those ports first, keeps them to
itself, and never fails the run for a tunnel not set up yet. The panel, the
admin panel and the relay's sync leave it as the installer's.
"""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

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
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % re.escape(name), LOGIC, re.S | re.M) or \
        re.search(r"^%s\(\) \{[^\n]*\}\n" % re.escape(name), LOGIC, re.M)
    return m.group(0) if m else ""


BASH = shutil.which("bash")


def posix(path):
    path = os.path.abspath(path)
    if len(path) > 1 and path[1] == ":":
        path = "/" + path[0].lower() + path[2:]
    return path.replace("\\", "/")


tmp = tempfile.mkdtemp()
variables = "\n".join(re.findall(r"^(?:TUNNEL_LOCAL_\w+|CTUNNEL_\w+)=.*$", LOGIC, re.M))
names = ["tunnel_on", "tunnel_engine", "custom_tunnel_ports", "ctunnel_transport_ok", "ctunnel_l4",
         "ctunnel_userspace", "ctunnel_kernel_port", "ctunnel_needs_port", "tunnel_transport_ok",
         "tunnel_preset_ok", "tunnel_port_problem", "parse_tunnel_spec", "ask_ctunnel", "ask_tunnel",
         "drop_panel_tunnel"]
bodies = [function(n) for n in names]
check("the functions are in the installer", all(bodies), [n for n, b in zip(names, bodies) if not b])
HARNESS = os.path.join(tmp, "h.sh")
with open(HARNESS, "w", newline="\n", encoding="utf-8") as fh:
    fh.write('set -u\nB=""; N=""\ninfo() { :; }\nwarn() { :; }\ndie() { echo "DIE $*"; exit 1; }\n')
    fh.write(variables + "\n" + "\n".join(bodies) + '\neval "$1"\n')


def sh(code, answers=None):
    r = subprocess.run([BASH, posix(HARNESS), code], capture_output=True, timeout=60,
                       input=answers.encode() if answers is not None else None)
    return r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()


print("on the exit")
menu = sh("ask_tunnel; echo; echo \"TUNNEL=$TUNNEL\"", "4\n")
check("the fourth answer is a custom tunnel", "4) custom tunnel" in menu and menu.endswith("TUNNEL=custom"),
      menu[-300:])
check("and it lists every port the tool must carry, all TCP",
      all(("127.0.0.1:%s" % lp) in menu and ("127.0.0.1:%s " % rp) in menu
          for lp, rp in (("18443", 443), ("18843", 8443), ("18080", 80), ("14070", 4070), ("11119", 1119)))
      and len([l for l in menu.splitlines() if "->" in l]) == 5
      and all(" TCP " in l for l in menu.splitlines() if "->" in l) and "nothing on UDP" in menu, menu)
check("nothing of BackPack's or C-Tunnel's is asked after it",
      "Which end" not in menu and "Transport" not in menu and "method" not in menu)
check("the pairing token says custom, and the relay reads it",
      'TUNNEL_SPEC="custom"' in LOGIC
      and sh('parse_tunnel_spec custom && echo "$TUNNEL"') == "custom")
check("TUNNEL=custom works unattended too", 'custom|own) TUNNEL=custom' in LOGIC)

menu = sh('PANEL_TUNNEL="BackPack, stealth, port 8444"; ASK_TUNNEL=1; ask_tunnel; echo;'
          ' echo "TUNNEL=$TUNNEL ask=$ASK_TUNNEL drop=${DROP_PANEL_TUNNEL:-}"', "\n")
check("a tunnel of the admin panel's is named, not called direct TCP, and enter keeps it",
      "now: BackPack, stealth, port 8444 - set in the admin panel" in menu
      and "now: direct" not in menu and menu.endswith("TUNNEL=off ask= drop="), menu[-200:])
menu = sh('PANEL_TUNNEL=x; ask_tunnel; echo; echo "TUNNEL=$TUNNEL drop=${DROP_PANEL_TUNNEL:-}"', "1\n")
check("direct TCP, picked, takes it down", menu.endswith("TUNNEL=off drop=1"), menu[-200:])

print("on the relay")
check("nginx goes to the local ports first, as for a tunnel of ours",
      sh('TUNNEL=custom; tunnel_on && echo y') == "y"
      and "if tunnel_on; then\n                printf 'upstream to_exit_%s {" in function("exit_upstreams"))
check("but no engine is run for it", sh('TUNNEL=custom; tunnel_engine || echo none') == "none")
apply = function("apply_tunnel")
check("the five local ports answer the relay itself only",
      'if [ "${TUNNEL:-off}" = custom ]; then' in apply
      and 'iif != "lo" tcp dport { %s } drop' in apply
      and 'lp="$TUNNEL_LOCAL_HTTPS, $TUNNEL_LOCAL_HTTP, $TUNNEL_LOCAL_API' in apply)
check("a tunnel not set up yet is a warning, never a failed run",
      'warn "your tunnel is not carrying anything yet' in LOGIC
      and 'if tunnel_engine; then\n    check "the tunnel service is running"' in LOGIC)
check("the summary lists the ports again", 'elif [ "${TUNNEL:-off}" = custom ]; then\n    custom_tunnel_ports' in LOGIC)

print("the rest of doctor dns")
sync = load("templates/smartdns-sync", "sync")
sync.log = lambda *a, **k: None
sync.CFG = {"TUNNEL": "custom"}
check("the relay's sync tries the tunnel's port for the panel too", sync.tunnel_engine_on())
panel = load("templates/smartdns-panel", "panel")
panel.print = lambda *a, **k: None
store = panel.Store(os.path.join(tmp, "p.db"))
check("the panel leaves the installer's own engines alone",
      panel.relay_tunnel(store, "198.51.100.1", ["198.51.100.1"], "backpack") is None)
told = panel.relay_tunnel(store, "198.51.100.1", ["198.51.100.1", "198.51.100.2"], "custom")
check("a custom tunnel picked in the installer is told to the relay, whose old engine then stops",
      sync.clean_tunnel(told) == {"engine": "custom"}, str(told))
check("  that relay only", panel.relay_tunnel(
    store, "198.51.100.2", ["198.51.100.1", "198.51.100.2"], "custom") == {"on": False})
admin = read("templates", "smartdns-admin")
check("the admin panel knows the installer's tunnel, and no longer sends you to --tunnel",
      'env.get("TUNNEL") not in ("backpack", "ctunnel", "custom")' in admin
      and "تونل دلخواه خود ادمین — از نصب‌کننده" not in admin
      and "<code>--tunnel</code> عوض می‌شود" not in admin)
tun = read("templates", "smartdns-tunnel")
check("smartdns-tunnel status lists the ports and says whether they carry",
      'if [ "$(get TUNNEL)" = custom ]; then' in tun and "through your tunnel" in tun)

print("a relay switched to your own tunnel stops ours, and says whether yours carries")
import tempfile as _tf
_d = _tf.mkdtemp()
sync.TUNNEL_TOML = os.path.join(_d, "tunnel.toml")
sync.TUNNEL_ENV = os.path.join(_d, "tunnel.env")
sync.TUNNEL_DROPIN = os.path.join(_d, "engine.conf")
sync.CTUNNEL_ENV = os.path.join(_d, "ddns.env")
sync.is_single = lambda: False
_ran, _active = [], {"on": True}


class _R:
    def __init__(self, rc):
        self.returncode, self.stdout, self.stderr = rc, "", ""


def _sh(*a):
    _ran.append(a)
    if a[:2] == ("systemctl", "is-active"):
        return _R(0 if _active["on"] else 3)
    if a[:2] == ("systemctl", "disable"):
        _active["on"] = False
    return _R(0)


sync.sh = _sh
open(sync.TUNNEL_TOML, "w").write('[reverse]\n')
sync.custom_tunnel_carries = lambda: False
check("BackPack still running after the switch is stopped, its config gone",
      sync.check_custom_tunnel() is False
      and ("systemctl", "disable", "--now", "smartdns-tunnel") in _ran
      and not os.path.exists(sync.TUNNEL_TOML), str(_ran))
check("  and the panel hears the tunnel carries nothing yet",
      sync.CUSTOM_REPORT["state"] == {"carries": False})
_ran.clear()
sync.custom_tunnel_carries = lambda: True
check("once yours carries, nothing of ours is touched and the panel hears so",
      sync.check_custom_tunnel() is True and sync.CUSTOM_REPORT["state"] == {"carries": True}
      and not [a for a in _ran if a[:2] == ("systemctl", "disable")], str(_ran))
sync.CFG = {"TUNNEL": "backpack"}
_ran.clear()
check("a relay on BackPack is left alone and reports nothing of this",
      sync.check_custom_tunnel() is None and not _ran and sync.CUSTOM_REPORT["state"] is None)
sync.CFG = {"TUNNEL": "custom"}
check("a closed local port is not a carrying tunnel",
      load("templates/smartdns-sync", "sync2").custom_tunnel_carries() is False)
ssrc = read("templates", "smartdns-sync")
check("the report rides along with the sync", 'payload["custom_tunnel"] = CUSTOM_REPORT["state"]' in ssrc)
psrc = read("templates", "smartdns-panel")
check("the panel keeps it per relay", '"relay_custom_tunnel:" + who' in psrc)
check("the admin panel shows it beside your own tunnel, not a bare label",
      "custom_tunnel_state(ip)" in admin and "تونل شما هنوز چیزی نمی‌برد" in admin
      and "سایت‌ها از تونل شما می‌روند" in admin)
check("and names the installer's C-Tunnel as C-Tunnel, not BackPack",
      '"C-Tunnel" if spec.get("engine") == "ctunnel" else "BackPack"' in admin)

print("your own tunnel picked in the admin panel's nodes card")
check("the relay reads the panel's custom tunnel",
      sync.clean_tunnel({"on": True, "engine": "custom", "transport": "custom"})
      == {"engine": "custom"})
sync.TUNNEL_NFT = os.path.join(_d, "42-tunnel.conf")
sync.CONFIG = os.path.join(_d, "sync.env")
open(sync.CONFIG, "w").write("TUNNEL=backpack\nTUNNEL_TRANSPORT=tcp\n")
sync.CFG = {"TUNNEL": "backpack", "SYNC_SECRET": "x"}
sync.nft = lambda *a: _R(0)
_ways = []
sync.point_exit_nginx = lambda ip, tunnel: _ways.append((ip, tunnel)) or True
open(sync.TUNNEL_TOML, "w").write('[reverse]\n')
_active["on"] = True
_ran.clear()
sync.custom_tunnel_carries = lambda: False
sync.apply_tunnel({"on": True, "engine": "custom", "transport": "custom", "exit": "203.0.113.9"})
check("picking it stops BackPack/C-Tunnel and takes their config away",
      ("systemctl", "disable", "--now", "smartdns-tunnel") in _ran
      and not os.path.exists(sync.TUNNEL_TOML), str(_ran))
check("  the five local ports answer this relay only",
      os.path.exists(sync.TUNNEL_NFT) and 'iif != "lo" tcp dport { 18443, 18080, 18843, 14070, 11119 }'
      in open(sync.TUNNEL_NFT).read())
check("  and sync.env says custom, so the installer run again keeps it",
      "TUNNEL=custom" in open(sync.CONFIG).read().split("\n") and sync.CFG["TUNNEL"] == "custom")
sync.check_custom_tunnel()
check("while yours carries nothing, nginx goes straight to the exit",
      _ways[-1:] == [("203.0.113.9", False)]
      and sync.TUNNEL_REPORT["state"]["running"] is False, str(_ways))
sync.custom_tunnel_carries = lambda: True
sync.TUNNEL_DOWN["down"] = False
sync.check_custom_tunnel()
check("once data goes through it, nginx goes through it and the panel hears connected",
      _ways[-1:] == [("203.0.113.9", True)] and sync.TUNNEL_REPORT["state"]["running"] is True
      and sync.CUSTOM_REPORT["state"] == {"carries": True}, str(_ways))
sync.apply_tunnel({"on": False, "exit": "203.0.113.9"})
check("switched off again: the port rule goes, sync.env says off, nothing points at yours",
      not os.path.exists(sync.TUNNEL_NFT) and sync.CFG["TUNNEL"] == "off"
      and sync.PANEL_CUSTOM["exit"] is None)
store.set_setting("relay_tunnel:198.51.100.2",
                  '{"engine": "custom", "transport": "custom", "port": 0, "direction": ""}')
check("the panel sends it to a relay that is not the installer's",
      (panel.relay_tunnel(store, "198.51.100.2", ["198.51.100.1", "198.51.100.2"], "custom")
       or {}).get("engine") == "custom")
check("the admin panel offers it beside BackPack and C-Tunnel, with the ports",
      "name='on' value='custom'" in admin and "custom_choice(custom)))" in admin and "custom_ports_help() if main else" in admin
      and all("(%d, %d," % pr in admin for pr in ((18443, 443), (18843, 8443), (18080, 80),
                                                    (14070, 4070), (11119, 1119))))
check("  saving it keeps nothing of ours on the exit",
      'if not spec or spec.get("engine") == "custom":' in admin
      and 'if one("on") == "custom":' in admin)
check("  and the card says connected once the relay saw data go through",
      "تونل متصل است — سایت‌ها از تونل شما می‌روند" in admin
      and "رله هنوز گزارشی از آن نداده" not in admin)

print("the installer's tunnel changed from the admin panel")
adm = load("templates/smartdns-admin", "adm")
adm.log = lambda *a, **k: None
_ad = tempfile.mkdtemp()
adm.PANEL_ENV = os.path.join(_ad, "panel.env")
open(adm.PANEL_ENV, "w").write("SYNC_SECRET=s\nRELAY_IP=198.51.100.1\nTUNNEL=backpack\n"
                               "TUNNEL_TRANSPORT=tcp\nTUNNEL_DIRECTION=reverse\nTUNNEL_PORT=8444\n")
adm.INSTALLER_TUNNEL_DIR = os.path.join(_ad, "tunnel")
os.makedirs(adm.INSTALLER_TUNNEL_DIR)
adm.INSTALLER_TUNNEL_NFT = os.path.join(_ad, "40.conf")
open(adm.INSTALLER_TUNNEL_NFT, "w").write("x")
adm.INSTALLER_TUNNEL_DROPIN = os.path.join(_ad, "engine.conf")
adm.CTUNNEL_DIR = os.path.join(_ad, "ct")
adm.relay_list = lambda: ["198.51.100.1"]
_cmds = []
adm.subprocess.run = lambda a, **k: _cmds.append(tuple(a)) or _R(3)
adm.systemctl = lambda *a: _cmds.append(("systemctl",) + a)
mine = adm.installer_tunnel()
check("the form opens on the installer's tunnel as it runs",
      adm.installer_spec(mine) == {"transport": "tcp", "direction": "reverse", "port": 8444}
      and adm.installer_spec({"engine": "custom"})["engine"] == "custom")
adm.STORE = adm.Store(os.path.join(tmp, "p.db"))          # the panel made its tables
REL = "198.51.100.1"
adm.panel_mod = lambda: panel
adm.RELAY_TUNNELS = os.path.join(_ad, "relay-tunnels")
os.makedirs(os.path.join(adm.RELAY_TUNNELS, REL))
adm.tunnel_nft_path = lambda ip: os.path.join(_ad, "r.conf")
adm.STORE.run("INSERT INTO settings (key, value) VALUES (?, ?)", ("relay_tunnel:" + REL,
              '{"direction": "reverse", "port": 8444, "transport": "stealth"}'))
_env = open(adm.PANEL_ENV).read()
open(adm.PANEL_ENV, "w").write("SYNC_SECRET=s\nRELAY_IP=198.51.100.1\nTUNNEL=custom\n")
adm.apply_exit_tunnels()
check("custom picked in the installer over a tunnel of the panel's: this end waits for the relay",
      os.path.isdir(os.path.join(adm.RELAY_TUNNELS, REL)) and adm.handover_pending(REL)
      and not adm.setting("relay_tunnel:" + REL))
panel.tunnel_sent(store, REL, panel.relay_tunnel(store, REL, [REL], "custom"))
adm.handover_tick(now=time.time() + 60)
check("  told, it goes here too", not os.path.isdir(os.path.join(adm.RELAY_TUNNELS, REL))
      and not adm.handover_pending(REL)
      and ("systemctl", "disable", "--now", "smartdns-tunnel@%s.service" % REL) in _cmds, str(_cmds))
os.makedirs(os.path.join(adm.RELAY_TUNNELS, REL))
open(adm.PANEL_ENV, "w").write("SYNC_SECRET=s\nRELAY_IP=198.51.100.1\nTUNNEL=off\n")
adm.STORE.run("INSERT INTO settings (key, value) VALUES (?, ?)", ("relay_tunnel:" + REL,
              '{"direction": "reverse", "port": 8444, "transport": "stealth"}'))
code = re.search(r"<<'PY'[^\n]*\n(.*?)^PY$", function("drop_panel_tunnel"), re.S | re.M).group(1)
_argv, sys.argv = sys.argv, ["-", os.path.join(tmp, "p.db"), REL]
exec(compile(code, "drop", "exec"), {})
sys.argv = _argv
panel.tunnel_sent(store, REL, panel.relay_tunnel(store, REL, [REL], "off"))
adm.handover_tick(now=time.time() + 60)
check("direct picked there: the panel's tunnel is off at both ends",
      panel.relay_tunnel(store, REL, [REL], "off") == {"on": False}
      and not os.path.isdir(os.path.join(adm.RELAY_TUNNELS, REL)) and not adm.handover_pending(REL))
open(adm.PANEL_ENV, "w").write(_env)
_cmds.clear()
adm.release_installer_tunnel()
env = open(adm.PANEL_ENV).read().split("\n")
check("handing it over leaves the installer's end running - the relay may reach the panel only through it",
      ("systemctl", "disable", "--now", "smartdns-tunnel.service") not in _cmds
      and os.path.exists(adm.INSTALLER_TUNNEL_DIR) and adm.setting("installer_tunnel_teardown"),
      str(_cmds))
adm.teardown_installer_tunnel()
check("  until the relay has its new setting: then stopped, its config gone",
      ("systemctl", "disable", "--now", "smartdns-tunnel.service") in _cmds
      and not os.path.exists(adm.INSTALLER_TUNNEL_DIR)
      and not os.path.exists(adm.INSTALLER_TUNNEL_NFT)
      and not adm.setting("installer_tunnel_teardown"), str(_cmds))
check("  panel.env says no installer tunnel, the rest of it kept",
      "TUNNEL=off" in env and "TUNNEL_PORT=" in env and "SYNC_SECRET=s" in env
      and adm.installer_tunnel() is None, str(env))
check("  and the panel restarts, so the relay's next sync takes it from the panel",
      ("systemctl", "restart", "smartdns-panel") in _cmds
      and panel.relay_tunnel(store, "198.51.100.1", ["198.51.100.1"], "off") == {"on": False})
check("the form is offered for the installer's relay too, handed over only once it is good",
      "taking = bool(mine and ip == mine[\"relay\"])" in admin
      and admin.count("if taking:\n") == 4
      and "تونل این رله مال نصب‌کننده است" not in admin)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
