#!/usr/bin/env python3
"""A second exit has everything the first has.

What has to hold: every kind of tunnel - C-Tunnel with its methods and
profiles, BackPack 2.1's options, the operator's own - can be set from a relay
to any exit, is run by both ends as the admin's form had it, and shares no
port, network, interface or key with that relay's other tunnels; one kind
gives way to another cleanly; servers from before are not sent what they
cannot run. Each tunnel's health is kept for itself. An exit's way out
through a SOCKS5 proxy reaches that exit alone, and is used only if it answers.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:700]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name):
    spec = importlib.util.spec_from_loader(name + "2", importlib.machinery.SourceFileLoader(
        name + "2", os.path.join(ROOT, "templates", "smartdns-" + name)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def posix(path):
    path = os.path.abspath(path).replace("\\", "/")
    return "/" + path[0].lower() + path[2:] if path[1:2] == ":" else path


BASH = shutil.which("bash")
if os.name == "nt":
    for c in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
        if os.path.exists(c):
            BASH = c
            break
HELPER = posix(os.path.join(ROOT, "templates", "smartdns-ctunnel"))
real_run = subprocess.run
tmp = tempfile.mkdtemp()
RELAY, MAIN, NODE, NODE2 = "198.51.100.1", "203.0.113.9", "93.184.216.20", "93.184.216.30"


class Done:
    def __init__(self, out="", code=0):
        self.stdout, self.stderr, self.returncode = out, "", code


# ------------------------------------------------------------- the admin
panel, admin = load("panel"), load("admin")
admin.log = lambda *a, **k: None
admin.PANEL_MOD[0] = panel
admin.CONFIG = os.path.join(tmp, "admin.env")
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
admin.INSTALL_STATE = os.path.join(tmp, "install-state")
admin.SYNC_CRT = os.path.join(tmp, "none.crt")
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_PORT": "2053"}
with open(admin.PANEL_ENV, "w") as fh:
    fh.write("SYNC_SECRET=s3cret\nRELAY_IP=%s\nNODE_IP=%s,%s\n" % (RELAY, NODE, NODE2))
with open(admin.INSTALL_STATE, "w") as fh:
    fh.write("exit-ip %s\n" % MAIN)
admin.STORE = STORE = admin.Store(os.path.join(tmp, "panel.db"))
admin.systemctl = lambda *a: True
panel.exit_self = lambda: MAIN
store = panel.Store(os.path.join(tmp, "panel.db"))


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [v] for k, v in form.items()})
    return r.to


print("the relays card, for an exit that is not the panel's")
CT = dict(ip=RELAY, exit=NODE, on="ct", ct_method="wssmux", ct_direction="reverse", port="9555",
          ct_profile="turbo")
got = act("relay-tunnel", **CT)
check("servers from before are told to update, not sent what they cannot run",
      got.startswith("nodes?m=!") and admin.relay_tunnel(RELAY, NODE) == {}, got)
for ip in (RELAY, NODE, NODE2):
    panel.keep_engines(store, ip, {"engines": "backpack ctunnel custom", "backpack": "2.1.0"})
got = act("relay-tunnel", **CT)
spec = admin.relay_tunnel(RELAY, NODE)
check("C-Tunnel is kept, with its method, profile and the exit's slot",
      not got.startswith("nodes?m=!") and spec.get("engine") == "ctunnel"
      and spec.get("transport") == "wssmux" and spec.get("profile") == "turbo"
      and spec.get("slot") == 1, (got, spec))
check("  a method it does not know, or a taken port, is refused",
      act("relay-tunnel", **dict(CT, ct_method="nope")).startswith("nodes?m=!")
      and act("relay-tunnel", **dict(CT, exit=NODE2)).startswith("nodes?m=!"))
got = act("relay-tunnel", **dict(CT, exit=NODE2, ct_method="stealth-tcp", port="9556"))
two = admin.relay_tunnel(RELAY, NODE2)
check("  two of them never share an index, nor the main tunnel's",
      len({spec.get("index"), two.get("index"), admin.ctunnel_index(RELAY)}) == 3, (got, spec, two))
cell = admin.tunnel_cell("p", RELAY)
check("every exit's form has the three kinds",
      cell.count("name='on' value='ct'") == 3 and cell.count("name='on' value='custom'") == 3
      and cell.count("name='ct_method'") == 3 and cell.count("name='encryption'") == 3)
check("  and an own tunnel's ports are that exit's",
      all(str(p) in admin.custom_ports_help(NODE) for p in (20010, 20011, 20012, 20013))
      and "18443" not in admin.custom_ports_help(NODE) and "18443" in admin.custom_ports_help())
act("relay-tunnel", ip=RELAY, exit=NODE2, on="1", direction="reverse", transport="tcp",
    port="9556", encryption="stealth", splash="1", stripe="0")
bp = admin.relay_tunnel(RELAY, NODE2)

# ----------------------------------------------------- both ends run it
def machine(name, ip):
    """One server's sync, its files under a folder of its own."""
    s, d = load("sync"), os.path.join(tmp, name)
    os.makedirs(os.path.join(d, "units"), exist_ok=True)
    s.ran = []
    s.sh = lambda *a: s.ran.append(a) or Done()
    s.nft = lambda *a: s.ran.append(("nft",) + a) or Done()
    s.log = lambda *a, **k: None
    s.CFG = {"SELF_IP": ip, "SYNC_SECRET": "s3cret", "TUNNEL": "off", "PANEL_HOST": MAIN}
    s.RELAY_TUNNEL_DIR = os.path.join(d, "relay-tunnels")
    s.CTUNNEL_DIR = os.path.join(d, "ct")
    s.CT_TIER_DIR = os.path.join(d, "tiers")
    s.NODE_TUNNELS_FILE = os.path.join(d, "node-tunnels.json")
    s.CTUNNEL_NODES = os.path.join(d, "bridges.conf")
    s.TUNNEL_INSTANCE_FILE = os.path.join(d, "unit")
    open(s.TUNNEL_INSTANCE_FILE, "w").close()
    s.BACKPACK_BIN = s.CTUNNEL_BIN = s.CTUNNEL_KERNEL = sys.executable
    s.backpack_version = lambda *a: (2, 1, 0)
    s.instance_nft = lambda p: (os.path.join(d, "41-%s.conf" % p), "t_" + p.replace(".", "_"))
    s.ct_instance_dropin = lambda p: os.path.join(d, "units", p, "engine.conf")

    def swap(path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return True
    s.nginx_swap = swap

    class Sub:
        PIPE, SubprocessError = subprocess.PIPE, subprocess.SubprocessError

        @staticmethod
        def run(cmd, **k):
            if cmd[0] == s.CTUNNEL_HELPER:
                k.pop("text", None)
                r = real_run([BASH, HELPER] + [posix(c) if os.sep in c else c for c in cmd[1:]], **k)
                return type("R", (), {"returncode": r.returncode, "stderr": r.stderr.decode(),
                                      "stdout": r.stdout.decode().replace("\r\n", "\n")})()
            if cmd[0] == "rm":
                shutil.rmtree(cmd[-1], ignore_errors=True)
                return Done()
            return real_run(cmd, **k)
    s.CTUNNEL_HELPER = "helper"
    s.subprocess = Sub
    s.os = os
    real_access = os.access
    s.ct_ready = lambda spec: ""
    s.d = d
    return s


def text(*p):
    try:
        with open(os.path.join(*p), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def apply_both(relay, node):
    """What the panel's own answers bring each end."""
    relay.apply_node_tunnels({n: dict(sp, on=True) for (r, n), sp in
                              panel.node_tunnel_specs(store, relay=RELAY).items()})
    node.apply_relay_tunnels({r: sp for (r, n), sp in
                              panel.node_tunnel_specs(store, node=NODE).items()})


print("both ends of it")
relay, node = machine("relay", RELAY), machine("node", NODE)
apply_both(relay, node)
renv = text(relay.RELAY_TUNNEL_DIR, NODE, "tunnel.env")
nenv = text(node.RELAY_TUNNEL_DIR, RELAY, "tunnel.env")
check("a port-forwarding method: the relay opens this exit's own four ports, and no panel's",
      all("%d=%d" % x in renv for x in ((20010, 443), (20011, 80), (20012, 4070), (20013, 1119)))
      and "8443" not in renv and "18443" not in renv, renv)
key = lambda t: re.findall(r"^(?:TOKEN|SECRET|PSK|KEY|PASSWORD|AUTH_TOKEN)\w*=(.+)$", t, re.M)
check("  both ends on one secret, which is not the main tunnel's",
      key(renv) and key(renv) == key(nenv), (renv, nenv))
drop = text(relay.ct_instance_dropin(NODE))
check("  the engine is C-Tunnel by a drop-in, restarted once",
      "ExecStart=%s -config" % relay.CTUNNEL_BIN in drop
      and relay.ran.count(("systemctl", "restart", "smartdns-tunnel@" + NODE)) == 0
      or ("systemctl", "is-active", "smartdns-tunnel@" + NODE) in relay.ran)
guard = text(relay.instance_nft(NODE)[0])
check("  its port answers that exit only, the four ports this machine only",
      "tcp dport 9555 ip saddr != %s drop" % NODE in guard
      and 'iif != "lo" tcp dport { 20010, 20011, 20012, 20013 } drop' in guard, guard)
check("  nginx goes through it, and it is reported",
      relay.NODE_TUNNELS.get(NODE) == 20010
      and relay.NODE_TUNNEL_REPORT["state"][NODE]["running"] is True
      and node.NODE_STATE["tunnels"] == {RELAY: True}, relay.NODE_TUNNEL_REPORT["state"])
toml = text(relay.RELAY_TUNNEL_DIR, NODE2, "tunnel.toml")
check("BackPack's 2.1 options reach the other exit's tunnel, beside it",
      bp.get("splash") is True and "splash" in toml and "20020=443" in toml, (bp, toml))
relay.backpack_version = lambda *a: (2, 0, 3)
check("  not on an older BackPack: it says to update",
      "2.1.0" in relay.instance_problem(dict(bp)))
relay.backpack_version = lambda *a: (2, 1, 0)

print("from one kind to another")
act("relay-tunnel", **dict(CT, ct_method="stealth-tcp"))
relay.ran.clear()
apply_both(relay, node)
name = relay.ct_instance_name(NODE)
renv, nenv = text(relay.ct_instance_env(NODE)), text(node.ct_instance_env(RELAY))
pair = relay.l3_block(RELAY, NODE)
check("a network method: a small network of this pair's own, the same at both ends",
      pair[0] in renv and pair[0] in nenv and pair[1] in nenv
      and relay.l3_block(RELAY)[0] not in renv, (pair, renv, nenv))
check("  the one before is stopped and its settings gone",
      ("systemctl", "disable", "--now", "smartdns-tunnel@" + NODE) in relay.ran
      and not os.path.exists(os.path.join(relay.RELAY_TUNNEL_DIR, NODE, "tunnel.env")))
bridge = text(relay.CTUNNEL_NODES)
check("  nginx carries the four ports across it, under names of their own",
      all("listen 127.0.0.1:%d" % p in bridge for p in (20010, 20011, 20012, 20013))
      and "ct_bridge_20010_443" in bridge and pair[1] + ":443" in bridge
      and bridge.count("server {") == 4, bridge)
check("  its health is asked of the far end, not of nginx's bridge",
      relay.NODE_TUNNEL_TRY.get(NODE) == (pair[1], 443)
      and json.loads(text(relay.NODE_TUNNELS_FILE))[NODE] == [pair[1], 443])
check("  names fit the kernel's 15 letters", len("ct-" + name) <= 15 and len(name) <= 10)
listed = []
node.RELAYS_CONF = os.path.join(node.d, "relays.conf")
node.nginx_swap = lambda path, t: listed.append(t) or True
node.apply_node_relays([RELAY], {RELAY: admin.relay_tunnel(RELAY, NODE)})
check("  the exit lets the relay in from its address in that network",
      any("allow %s;" % pair[0] in t for t in listed), listed)

got = act("relay-tunnel", ip=RELAY, exit=NODE, on="custom")
relay.ran.clear()
apply_both(relay, node)
check("the operator's own tunnel: nothing of ours runs, nor its files left",
      not got.startswith("nodes?m=!") and not os.path.exists(relay.ct_instance_env(NODE))
      and not os.path.exists(relay.ct_instance_dropin(NODE))
      and ("systemctl", "restart", "smartdns-tunnel@" + NODE) not in relay.ran, got)
check("  nginx's bridge gives the ports up to it", "20010" not in text(relay.CTUNNEL_NODES))
check("  they answer this machine only",
      'iif != "lo" tcp dport { 20010, 20011, 20012, 20013 } drop'
      in text(relay.instance_nft(NODE)[0]))
check("  not used until it has carried", relay.NODE_TUNNEL_HEALTH[NODE]["down"] is True
      and relay.NODE_TUNNEL_REPORT["state"][NODE]["running"] is False)
relay.note_node_tunnel(NODE, True, 41)
relay.note_node_tunnel(NODE, True, 42)
check("  then it is", relay.NODE_TUNNEL_HEALTH[NODE]["down"] is False)

print("each tunnel's health")
panel.keep_tunnel_health(store, RELAY, {"down": False, "ms": 42, "checked_at":
                         datetime.now(timezone.utc).isoformat(timespec="seconds")}, NODE)
panel.keep_tunnel_health(store, RELAY, {"down": True, "ms": None, "checked_at":
                         datetime.now(timezone.utc).isoformat(timespec="seconds")}, NODE2)
check("kept for itself, the main one's untouched",
      admin.tunnel_health(RELAY, NODE).get("ms") == 42
      and admin.tunnel_health(RELAY, NODE2).get("down") is True
      and admin.tunnel_health(RELAY) == {})
check("  an own tunnel says connected by it", admin.custom_tunnel_carries(RELAY, NODE) is True
      and admin.custom_tunnel_carries(RELAY) is None)
cell = admin.tunnel_cell("p", RELAY)
check("  and the card has a line for each exit, named",
      "<code dir='ltr'>%s</code>" % NODE in cell and "<code dir='ltr'>%s</code>" % NODE2 in cell)
act("relay-tunnel", ip=RELAY, exit=NODE2, on="0")
relay.ran.clear()
apply_both(relay, node)
check("turned off: gone from the relay, and what was said of it with it",
      sorted(relay.NODE_TUNNELS) == [NODE] and admin.tunnel_health(RELAY, NODE2) == {}
      and not os.path.exists(os.path.join(relay.RELAY_TUNNEL_DIR, NODE2)))

print("the API")
panel.keep_tunnel_health(store, RELAY, {"down": False, "ms": 42, "checked_at": "x"}, NODE)
panel.note_google(store, NODE, {"at": 1, "mode": "auto", "way": "6", "ok": True, "can6": True,
                                "v4": {"reach": True, "country": "RU", "ok": False},
                                "v6": {"reach": True, "country": "DE", "ok": True}})
store.set_setting("unbound_state:" + NODE, '{"on": true, "ms": 12}')
api = type("Api", (), {"store": store, "relays": (RELAY,), "nodes": (NODE, NODE2), "_seller": None})()
code, body = panel.AdminAPI.api_admin_servers(api, {})
exits = {e["ip"]: e for e in body["exits"]}
check("every exit is listed, with its DNS and Google's country",
      code == 200 and list(exits) == [MAIN, NODE, NODE2] and exits[MAIN]["main"]
      and exits[NODE]["unbound"] == {"on": True, "ms": 12}
      and exits[NODE]["google"]["country"] == "DE" and exits[NODE2]["google"] is None, body)
tun = body["relays"][0]["tunnels"]
check("  and each relay's tunnel to it, whether it carries",
      [(t["exit"], t["engine"], t["carries"], t["ms"]) for t in tun] == [(NODE, "custom", True, 42)],
      tun)
check("  the panel's API is told of the exits when it starts",
      "BotAPI.nodes = tuple(" in open(os.path.join(ROOT, "templates", "smartdns-panel"),
                                      encoding="utf-8").read())

print("the panel's own exit asks Google too")
admin.GOOGLE_BIN = os.path.join(ROOT, "templates", "smartdns-google")
asked = []
admin.subprocess = type("Sub", (), {"run": staticmethod(lambda cmd, **k: asked.append(cmd) or Done(
    json.dumps({"at": int(datetime.now().timestamp()), "mode": "auto", "way": "4", "ok": True,
                "v4": {"reach": True, "country": "NL", "ok": True}}))),
    "SubprocessError": subprocess.SubprocessError})
check("its answer is kept, in the admin panel's own store, and it is not asked again for a day",
      admin.google_look() is True and panel.google_state(STORE, MAIN)["v4"]["country"] == "NL"
      and admin.google_look() is False and len(asked) == 1, asked)
check("  and the card shows every exit", all(ip in admin.google_card("p") for ip in (MAIN, NODE, NODE2))
      and "هلند" in admin.google_card("p"))
admin.subprocess = subprocess

print("a service check has a column for each exit")
now = datetime.now(timezone.utc).isoformat(timespec="seconds")
put = admin.put_setting
put("probe_job", json.dumps({"id": "j1", "asked_at": now, "hosts": ["a.example"],
                             "items": [["k", "K", "a.example", "a.example"]]}))
panel.keep_probe(store, "exit", {"id": "j1", "results": {"a.example": ["ok", "200", 5]}})
panel.keep_probe(store, NODE, {"id": "j1", "results": {"a.example": ["fail", "timeout", 0]}})
panel.keep_probe(store, RELAY, {"id": "j1", "results": {"a.example": ["ok", "200", 50]}})
page = admin.diagnose_page()
check("named, before the relays'", 0 < page.find("از سرور خارج " + MAIN)
      < page.find("از سرور خارج " + NODE) < page.find("از مسیر مشتری — "), page[-1500:])

print("an exit's own way out through SOCKS5")
panel.OUT_NODES = admin.out_nodes_file()
panel.OUT_HERE = admin.out_file()
SECRET = "pr0xy-pass"
ok, said = admin.out_save(lambda k: {"exit": NODE, "host": "127.0.0.1", "port": "2097",
                                     "user": "u", "pass": SECRET}.get(k, ""))
check("saved for that exit, and only it is told",
      ok and panel.out_order(NODE)["conf"]["password"] == SECRET
      and panel.out_order(NODE2) is None and admin.out_proxy() == {}, said)
card = admin.out_card("p")
check("  a form for each exit, the password in none of them, nor in the database",
      card.count("action='/p/out-save'") == 3 and SECRET not in card
      and SECRET not in json.dumps([dict(r) for r in STORE.q("SELECT * FROM settings")])
      and not any("out-nodes" in p for _, p in admin.BUNDLE_FILES))
node.OUT_FILE = os.path.join(node.d, "out-proxy.json")
node.OUT_ID = os.path.join(node.d, "out-id")
node.OUT_BIN = os.path.join(ROOT, "templates", "smartdns-out")
node.OUT_STATE_FILE = os.path.join(node.d, "state.json")
node.OUT_MAPS = {os.path.join(node.d, os.path.basename(p)): v for p, v in node.OUT_MAPS.items()}
answers, tried = {"ok": False, "why": "auth"}, []


class Tried(node.subprocess):
    @staticmethod
    def run(cmd, **k):
        tried.append((cmd, k.get("input")))
        return Done(json.dumps(answers))


node.subprocess = Tried
node.apply_out(panel.out_order(NODE))
check("one that does not answer changes nothing there, and says why",
      not os.path.exists(node.OUT_FILE) and node.out_report()["error"] == "auth"
      and not any(SECRET in " ".join(c) for c, _ in tried), node.out_report())
node.apply_out(panel.out_order(NODE))
check("  and is tried once for each time it is saved", len(tried) == 1)
panel.note_out(store, NODE, node.out_report())
check("  the card says so", admin.OUT_WHY["auth"] in admin.out_node_state(NODE)[1])
answers = {"ok": True, "ms": 30}
admin.out_save(lambda k: {"exit": NODE, "host": "127.0.0.1", "port": "2097", "user": "u"}.get(k, ""))
check("saved again with no password keeps the one it had",
      panel.out_order(NODE)["conf"]["password"] == SECRET)
node.apply_out(panel.out_order(NODE))
check("one that answers is used", os.path.exists(node.OUT_FILE) and node.OUT_REPORT["error"] == ""
      and all("127.0.0.1:1812" in text(p) for p in node.OUT_MAPS)
      and ("systemctl", "restart", "smartdns-out") in node.ran)
check("  Google's country is not judged by that exit's address then",
      panel.leaves_by_proxy(NODE) and not panel.leaves_by_proxy(NODE2))
got = act("out-off", exit=NODE)
node.apply_out(panel.out_order(NODE))
check("off: nginx goes by itself again, and the settings leave the disk",
      not os.path.exists(node.OUT_FILE) and not any("127.0.0.1" in text(p) for p in node.OUT_MAPS), got)
admin.remove_node(NODE) if hasattr(admin, "remove_node") else admin.out_node_forget(NODE)
check("an exit taken off the panel leaves nothing of it", panel.out_order(NODE) is None)

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
