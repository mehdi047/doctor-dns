#!/usr/bin/env python3
"""A tunnel to every relay, set from the admin panel.

What has to hold: the relay's nginx reaches the exit through upstreams kept in
a file of their own, so the tunnel can be turned on and off without the
installer; the installer and smartdns-sync write that file, the tunnel's
config and its firewall rule the same to the byte, so neither undoes the
other; the panel tells each relay what the admin set - and nothing for the
first relay while the installer tunnels to it; the relay's sync sets up or
takes down its end and keeps sync.env in step for the installer's next run;
the exit runs one BackPack per relay from its own directory; and the admin
panel refuses a port that is taken or not a port at all.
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

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:600]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def load(name, rel):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, rel)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def func(text, name):
    start = text.index(name + "() {")
    return text[start:text.index("\n}\n", start) + 3]


tmp = tempfile.mkdtemp()
logic = read("tools/installer-logic.sh")
sync = load("sync", "templates/smartdns-sync")
sync.log = sync.log_exception = lambda *a, **k: None

print("the relay's nginx")
conf = read("templates/relay-nginx.conf")
check("reaches the exit through the upstreams in their own file",
      conf.count("include /etc/nginx/smartdns-exit.conf;") == 1 and "__EXIT_" not in conf
      and not re.search(r"^\s*upstream ", conf, re.M))
check("  on every port it passes on",
      all(("proxy_pass ${to_exit}_%s;" % n) in conf for n in ("http", "spotify", "blizzard"))
      and "1       ${to_exit}_https;" in conf and "default       $share_out;" in conf
      and "proxy_pass $share_out;" in conf)
check("the installer writes that file on a relay, before its nginx",
      logic.index('if [ "$ROLE" = relay ]; then exit_upstreams; ctunnel_bridge; fi')
      < logic.index("install_payload RELAY_NGINX /etc/nginx/nginx.conf && NGINX_CHANGED=1"))

bash = shutil.which("bash")
consts = "\n".join(l for l in logic.splitlines() if re.match(r"TUNNEL_LOCAL_\w+=\d+$", l))


def installer(script):
    # From a file: Windows passes a long `bash -c` argument on mangled.
    path = os.path.join(tmp, "installer-part.sh")
    with open(path, "w", newline="\n", encoding="utf-8") as fh:
        fh.write(script)
    unix = path.replace("\\", "/")
    if len(unix) > 1 and unix[1] == ":":
        unix = "/" + unix[0].lower() + unix[2:]
    r = subprocess.run([bash, unix], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else "rc=%d %s" % (r.returncode, r.stderr)


if bash:
    body = func(logic, "tunnel_on") + func(logic, "exit_upstreams")
    for tunnel in (True, False):
        out = os.path.join(tmp, "exit.conf").replace("\\", "/")
        if len(out) > 1 and out[1] == ":":
            out = "/" + out[0].lower() + out[2:]
        got = installer(consts + "\nnote_file() { :; }\ninfo() { :; }\n"
                        + body.replace('EXIT_CONF"', 'OUT"').replace("$EXIT_CONF", out)
                        + "\nOUT=%s\nEXIT_CONF=%s\nEXIT_IP=203.0.113.9\nTUNNEL=%s\nexit_upstreams\ncat %s\n"
                        % (out, out, "backpack" if tunnel else "off", out))
        check("the installer's and the sync's way to the exit agree, %s" %
              ("through the tunnel" if tunnel else "straight"),
              got == sync.exit_conf_text("203.0.113.9", tunnel), got)
    toml = func(logic, "tunnel_toml") + func(logic, "tunnel_tuning")
    tok = func(logic, "tunnel_token") + func(logic, "tunnel_pair_token")
    for direction, transport in (("reverse", "stealth"), ("reverse", "tcp"), ("reverse", "kcp")):
        got = installer(consts + "\n" + tok + toml + "\nROLE=relay\nEXIT_IP=203.0.113.9\n"
                        "TUNNEL_DIRECTION=%s\nTUNNEL_TRANSPORT=%s\nTUNNEL_PORT=8444\n"
                        "tunnel_toml s3cret\n" % (direction, transport))
        want = sync.tunnel_toml_text({"direction": direction, "transport": transport,
                                      "port": 8444}, "203.0.113.9", "s3cret")
        check("  and the tunnel's config, %s %s" % (direction, transport), got == want,
              "\n" + got + "\n---\n" + want)
nft = sync.tunnel_nft_text("8444", "203.0.113.9")
block = logic[logic.index('cat > "$TUNNEL_NFT" <<EOF\n') + 26:]
block = block[:block.index("\nEOF\n") + 1]
# Less the lines only a C-Tunnel relay gets (test-ctunnel holds those).
block = block[:block.index("$(if [ \"$TUNNEL\" = ctunnel ]")] + block[block.index("fi)\n") + 4:]
check("  and the firewall rule on the listening end",
      block.replace("$TUNNEL_PORT", "8444").replace("$peer", "203.0.113.9") == nft,
      block + "---\n" + nft)

print("the installer")
check("BackPack on every relay and exit, quietly when nobody asked for a tunnel yet",
      'BACKPACK_QUIET=1 install_backpack || true' in logic
      and '[ "$TUNNEL" != backpack ] && [ "$ROLE" != single ]' in logic)
check("the relay's unit always, and the exit's one-per-relay unit",
      "install_payload TUNNEL_SERVICE /etc/systemd/system/smartdns-tunnel.service && changed=1 || true\n"
      in logic and "        install_payload TUNNEL_INSTANCE /etc/systemd/system/smartdns-tunnel@.service"
      " || true\n        systemctl daemon-reload\n    elif" in logic
      and "install_payload TUNNEL_INSTANCE /etc/systemd/system/smartdns-tunnel@.service" in logic
      and '("TUNNEL_INSTANCE", "templates/smartdns-tunnel@.service")' in read("tools/build-installer.py"))
unit = read("templates/smartdns-tunnel@.service")
check("  each relay's from a directory of its own, with its own firewall file",
      "/etc/smart-dns/relay-tunnels/%i/tunnel.toml" in unit
      and "/etc/nftables.d/41-smartdns-tunnel-%i.conf" in unit)
check("uninstall stops them too", "smartdns-tunnel@*" in logic
      and "41-smartdns-tunnel-*.conf" in logic)

print("the panel's word to each relay")
panel = load("panel", "templates/smartdns-panel")
panel.print = lambda *a, **k: None
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
relays = ("198.51.100.1", "198.51.100.2")
check("nothing for the first relay while the installer tunnels to it",
      panel.relay_tunnel(store, "198.51.100.1", relays, "backpack") is None)
check("  nor for a machine that is not a relay",
      panel.relay_tunnel(store, "192.0.2.7", relays, "off") is None)
check("off for one the admin set nothing for - the first too, with no installer tunnel",
      panel.relay_tunnel(store, "198.51.100.2", relays, "backpack") == {"on": False}
      and panel.relay_tunnel(store, "198.51.100.1", relays, "off") == {"on": False})
store.set_setting("relay_tunnel:198.51.100.2", json.dumps(
    {"transport": "stealth", "direction": "reverse", "port": 9000, "exit": "203.0.113.9"}))
check("and what the admin set", panel.relay_tunnel(store, "198.51.100.2", relays, "off")
      == {"on": True, "transport": "stealth", "direction": "reverse", "port": 9000,
          "exit": "203.0.113.9"})
src = read("templates/smartdns-panel")
check("  sent with every sync, and the relay's report kept",
      '"tunnel": tunnel_sent(self.store, who, relay_tunnel(' in src
      and '"relay_tunnel_state:" + who' in src)

print("the relay's sync")
check("None leaves it alone; off; a good one; nonsense refused",
      sync.clean_tunnel(None) is None and sync.clean_tunnel({"on": False}) == {}
      and sync.clean_tunnel({"on": True, "direction": "reverse", "transport": "kcp", "port": "9000"})
      == {"direction": "reverse", "transport": "kcp", "port": 9000}
      and all(sync.clean_tunnel({"on": True, "direction": d, "transport": t, "port": 9000}) is None
              for d, t in (("l3", "kcp"), ("direct", "tcp"), ("l3", "udp"), ("l3", "quic")))
      and sync.clean_tunnel({"on": True, "direction": "reverse", "transport": "tcp", "port": 70000}) is None)

etc = os.path.join(tmp, "relay")
os.makedirs(etc)
sync.CONFIG = os.path.join(etc, "sync.env")
sync.TUNNEL_DIR = os.path.join(etc, "tunnel")
sync.TUNNEL_TOML = os.path.join(sync.TUNNEL_DIR, "tunnel.toml")
sync.TUNNEL_NFT = os.path.join(etc, "nft", "40-smartdns-tunnel.conf")
sync.TUNNEL_UNIT_FILE = os.path.join(etc, "smartdns-tunnel.service")
sync.BACKPACK_BIN = os.path.join(etc, "backpack")
sync.EXIT_CONF = os.path.join(etc, "smartdns-exit.conf")
sync.PANEL_ENV_HERE = os.path.join(etc, "panel.env")
with open(sync.CONFIG, "w") as fh:
    fh.write("PANEL_HOST=203.0.113.9\nSYNC_SECRET=s3cret\nSYNC_FINGERPRINT=ab\n"
             "SELF_IP=198.51.100.2\nTUNNEL=off\n")
with open(sync.EXIT_CONF, "w") as fh:
    fh.write(sync.exit_conf_text("203.0.113.9", False))
sync.CFG = sync.load_config()
ran = []
active = {"smartdns-tunnel": False}


class R:
    def __init__(self, rc=0):
        self.returncode, self.stdout, self.stderr = rc, "", ""


def fake_sh(*args):
    ran.append(args)
    if args[:2] == ("systemctl", "is-active"):
        return R(0 if active["smartdns-tunnel"] else 3)
    if args[:2] == ("systemctl", "restart"):
        active["smartdns-tunnel"] = True
    if args[:2] == ("systemctl", "disable"):
        active["smartdns-tunnel"] = False
    return R(0)


sync.sh = fake_sh
sync.nft = lambda *a: fake_sh("nft", *a)
spec = {"on": True, "direction": "reverse", "transport": "stealth", "port": 9000,
        "exit": "203.0.113.9"}
sync.apply_tunnel(spec)
check("with no BackPack here it stays off, and says why",
      sync.TUNNEL_REPORT["state"]["on"] is False and "BackPack" in sync.TUNNEL_REPORT["state"]["error"]
      and not os.path.exists(sync.TUNNEL_TOML))
for path in (sync.BACKPACK_BIN, sync.TUNNEL_UNIT_FILE):
    open(path, "w").close()
    os.chmod(path, 0o755)
ran.clear()
sync.apply_tunnel(spec)
env = open(sync.CONFIG).read()
check("on: its config, its firewall rule, the service started, nginx through the tunnel",
      open(sync.TUNNEL_TOML).read() == sync.tunnel_toml_text(spec, "203.0.113.9", "s3cret")
      and open(sync.TUNNEL_NFT).read() == sync.tunnel_nft_text(9000, "203.0.113.9")
      and ("systemctl", "restart", "smartdns-tunnel") in ran
      and open(sync.EXIT_CONF).read() == sync.exit_conf_text("203.0.113.9", True)
      and ("nginx", "-t") in ran and ("systemctl", "reload", "nginx") in ran, repr(ran))
check("  and sync.env says so, for the API's way in and the installer's next run",
      "TUNNEL=backpack" in env and "TUNNEL_PORT=9000" in env and "TUNNEL_DIRECTION=reverse" in env
      and "SYNC_SECRET=s3cret" in env and sync.CFG["TUNNEL"] == "backpack"
      and sync.api_endpoints()[0] == ("127.0.0.1", sync.API_TUNNEL_PORT))
check("  reported running", sync.TUNNEL_REPORT["state"] == {"on": True, "error": "", "running": True})
ran.clear()
sync.apply_tunnel(spec)
check("the same again changes nothing and restarts nothing",
      ("systemctl", "restart", "smartdns-tunnel") not in ran and ("nginx", "-t") not in ran, repr(ran))
spec2 = dict(spec, direction="l3", transport="pck", port=9100)
sync.apply_tunnel(spec2)
check("direct: the relay dials the exit, and nothing listens here to guard",
      'addr = "203.0.113.9:9100"' in open(sync.TUNNEL_TOML).read()
      and not os.path.exists(sync.TUNNEL_NFT))
ran.clear()
sync.apply_tunnel({"on": False})
check("off: the service stopped, its files gone, nginx straight to the exit",
      ("systemctl", "disable", "--now", "smartdns-tunnel") in ran
      and not os.path.exists(sync.TUNNEL_TOML)
      and open(sync.EXIT_CONF).read() == sync.exit_conf_text("203.0.113.9", False)
      and "TUNNEL=off" in open(sync.CONFIG).read())
ran.clear()
sync.apply_tunnel({"on": False})
check("  and off again touches nothing", not any(a[:2] == ("systemctl", "disable") for a in ran)
      and ("nginx", "-t") not in ran)
sync.apply_tunnel(None)
open(sync.PANEL_ENV_HERE, "w").close()
ran.clear()
sync.apply_tunnel(spec)
check("a single machine, and a relay the installer tunnels, are left alone",
      not ran and not os.path.exists(sync.TUNNEL_TOML))

print("the exit's admin panel")
admin = load("admin", "templates/smartdns-admin")
admin.log = lambda *a, **k: None
admin.PANEL_ENV = os.path.join(tmp, "admin-panel.env")
admin.INSTALL_STATE = os.path.join(tmp, "install-state")
admin.RELAY_TUNNELS = os.path.join(tmp, "relay-tunnels")
admin.BACKPACK_BIN = sync.BACKPACK_BIN
admin.TUNNEL_INSTANCE_UNIT = sync.TUNNEL_UNIT_FILE
admin.tunnel_nft_path = lambda ip: os.path.join(tmp, "41-%s.conf" % ip)
admin.CFG = {"ADMIN_PORT": "2053"}
with open(admin.PANEL_ENV, "w") as fh:
    fh.write("SYNC_SECRET=s3cret\nRELAY_IP=198.51.100.1,198.51.100.2,198.51.100.3\n"
             "TUNNEL=backpack\nTUNNEL_TRANSPORT=pck\nTUNNEL_DIRECTION=l3\nTUNNEL_PORT=8444\n")
with open(admin.INSTALL_STATE, "w") as fh:
    fh.write("exit-ip 203.0.113.9\n")
admin.STORE = admin.Store(db)
exits = []


def fake_run(cmd, **kw):
    exits.append(tuple(cmd))
    return R(0)


admin.subprocess.run = fake_run
check("ports: not a port, one of ours, this panel's, the installer's own direct one",
      admin.tunnel_port_problem(0, "198.51.100.2", "reverse")
      and admin.tunnel_port_problem(8443, "198.51.100.2", "reverse")
      and admin.tunnel_port_problem(2053, "198.51.100.2", "reverse")
      and admin.tunnel_port_problem(5301, "198.51.100.2", "reverse")
      and admin.tunnel_port_problem(8444, "198.51.100.2", "l3")
      and not admin.tunnel_port_problem(8444, "198.51.100.2", "reverse"))


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def delivered(ip, ago=60):
    """The relay has fetched what it is sent now, `ago` seconds back."""
    admin.STORE.run("INSERT INTO settings (key, value) VALUES (?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    ("relay_tunnel_sent:" + ip,
                     json.dumps({"spec": admin.tunnel_wire(ip), "at": int(admin.time.time()) - ago})))


def act(**form):
    """Saved in the form, then fetched by the relay - this end follows it."""
    r = Rec()
    admin.Admin.action(r, "relay-tunnel", {k: [v] for k, v in form.items()})
    if form.get("ip") and admin.handover_pending(form["ip"]):
        delivered(form["ip"])
        admin.handover_tick()
    return r.to


_handed = []
_release = admin.release_installer_tunnel
admin.release_installer_tunnel = lambda: _handed.append(1)
check("a bad form for the installer's relay leaves its tunnel the installer's",
      act(ip="198.51.100.1", on="1", direction="reverse", transport="stealth",
          port="x").startswith("nodes?m=!") and not _handed)
check("a good one hands the installer's tunnel to the panel, then saves it",
      not act(ip="198.51.100.1", on="1", direction="reverse", transport="stealth",
              port="9000").startswith("nodes?m=!") and _handed == [1]
      and admin.relay_tunnel("198.51.100.1").get("port") == 9000)
admin.STORE.run("DELETE FROM settings WHERE key = 'relay_tunnel:198.51.100.1'")
admin.release_installer_tunnel = _release
check("a direct transport there is none of is refused",
      act(ip="198.51.100.2", on="1", direction="l3", transport="kcp",
          port="9000").startswith("nodes?m=!"))
check("a kind BackPack no longer has is not taken",
      all(act(ip="198.51.100.2", on="1", direction=d, transport=t, port="9000").startswith("nodes?m=!")
          for d, t in (("direct", "stealth"), ("l3", "udp"), ("l3", "quic"))))
got = act(ip="198.51.100.2", on="1", direction="l3", transport="xdi", port="9000")
saved = admin.relay_tunnel("198.51.100.2")
where = os.path.join(admin.RELAY_TUNNELS, "198.51.100.2")
check("a good one is saved, with this exit's address for the relay",
      not got.startswith("nodes?m=!") and saved == {"transport": "xdi", "direction": "l3",
                                                       "port": 9000, "exit": "203.0.113.9"}, got)
toml = open(os.path.join(where, "tunnel.toml")).read()
check("  this end: listening for that relay, on the token of this relay and this exit",
      'mode = "listen"' in toml and 'addr = "0.0.0.0:9000"' in toml
      and 'token = "%s"' % sync.tunnel_token("s3cret", {"transport": "xdi"}, "198.51.100.2",
                                             "203.0.113.9") in toml)
check("  its port answering that relay only",
      "ip saddr != 198.51.100.2 drop" in open(admin.tunnel_nft_path("198.51.100.2")).read())
check("  and its own BackPack started",
      ("systemctl", "restart", "smartdns-tunnel@198.51.100.2.service") in exits)
check("another relay may not take the same port on this exit",
      "9000" in act(ip="198.51.100.3", on="1", direction="l3", transport="pck", port="9000"))
act(ip="198.51.100.3", on="1", direction="reverse", transport="kcp", port="9000")
check("  but a reverse one may - that port is on the relay",
      '[client]\nremote_addr = "198.51.100.3:9000"' in
      open(os.path.join(admin.RELAY_TUNNELS, "198.51.100.3", "tunnel.toml")).read())
cell = admin.tunnel_cell("p", "198.51.100.2")
check("the card shows it, with the relay's word on it",
      "xdi، مستقیم، درگاه 9000" in cell and "رله هنوز نگرفته است" in cell
      and "action='/p/relay-tunnel'" in cell and "<option value='direct'" not in cell.split("ct_direction")[0]
      and admin.TUNNEL_KIND_GONE not in cell)
admin.STORE.run("UPDATE settings SET value = ? WHERE key = 'relay_tunnel:198.51.100.2'",
                (json.dumps({"transport": "stealth", "direction": "direct", "port": 9000,
                             "exit": "203.0.113.9"}),))
before_toml = open(os.path.join(where, "tunnel.toml")).read()
check("one kept from before BackPack dropped it: said on its card, and never written or started",
      admin.TUNNEL_KIND_GONE in admin.tunnel_cell("p", "198.51.100.2")
      and admin.exit_tunnel_problem("198.51.100.2") == admin.TUNNEL_KIND_GONE
      and admin.apply_exit_tunnel("198.51.100.2") == admin.TUNNEL_KIND_GONE
      and open(os.path.join(where, "tunnel.toml")).read() == before_toml)
act(ip="198.51.100.2", on="1", direction="l3", transport="xdi", port="9000")
admin.STORE.run("INSERT INTO settings (key, value) VALUES ('relay_tunnel_state:198.51.100.2', ?)",
                (json.dumps({"on": True, "running": True, "error": ""}),))
check("  and both ends up once they are",
      "روشن در هر دو سر" in admin.tunnel_cell("p", "198.51.100.2"))
check("  the installer's own shown as it runs, with the form to change it here",
      "--tunnel" not in admin.tunnel_cell("p", "198.51.100.1")
      and "relay-tunnel" in admin.tunnel_cell("p", "198.51.100.1"))
exits.clear()
act(ip="198.51.100.2", on="0")
check("off: its BackPack stopped and its files gone",
      admin.relay_tunnel("198.51.100.2") == {} and not os.path.exists(where)
      and ("systemctl", "disable", "--now", "smartdns-tunnel@198.51.100.2.service") in exits)
with open(admin.PANEL_ENV, "w") as fh:
    fh.write("SYNC_SECRET=s3cret\nRELAY_IP=198.51.100.1,198.51.100.2\n")
admin.apply_exit_tunnels()
check("a relay no longer served loses its tunnel when the panel starts",
      not os.path.exists(os.path.join(admin.RELAY_TUNNELS, "198.51.100.3"))
      and admin.relay_tunnel("198.51.100.3") == {})

print("a changed tunnel: this exit's end follows the relay's")
exits.clear()
r = Rec()
admin.Admin.action(r, "relay-tunnel", {k: [v] for k, v in dict(
    ip="198.51.100.2", on="1", direction="reverse", transport="tcp", port="9200").items()})
check("saved, but this end is left as it runs until the relay has the new setting",
      admin.handover_pending("198.51.100.2") and not [c for c in exits if "restart" in c]
      and "منتظر رله" in admin.tunnel_cell("p", "198.51.100.2"), exits)
admin.apply_exit_tunnels()
check("  a restart of the panel leaves it so too",
      admin.handover_pending("198.51.100.2") and not [c for c in exits if "restart" in c])
delivered("198.51.100.2", ago=2)
admin.handover_tick()
check("  the relay just fetched it: a few seconds more, for its end to come up",
      admin.handover_pending("198.51.100.2"))
delivered("198.51.100.2", ago=60)
admin.handover_tick()
check("  then this end follows, and nothing is waiting any more",
      not admin.handover_pending("198.51.100.2")
      and ("systemctl", "restart", "smartdns-tunnel@198.51.100.2.service") in exits
      and 'transport = "tcp"' in open(os.path.join(admin.RELAY_TUNNELS, "198.51.100.2",
                                                    "tunnel.toml")).read(), exits)
psrc = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
panel_mod = load("panel2", "templates/smartdns-panel")
pstore = panel_mod.Store(os.path.join(tmp, "p2.db"))
panel_mod.tunnel_sent(pstore, "198.51.100.2", {"on": True, "transport": "tcp"})
first = json.loads(pstore.setting("relay_tunnel_sent:198.51.100.2"))
panel_mod.tunnel_sent(pstore, "198.51.100.2", {"on": True, "transport": "tcp"})
check("the panel notes when a relay was first sent a setting, not every sync",
      json.loads(pstore.setting("relay_tunnel_sent:198.51.100.2")) == first
      and json.loads(first["spec"]) == {"on": True, "transport": "tcp"})

print("another program on the tunnel's ports")
_real_run = sync.subprocess.run
sync.subprocess.run = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": (
    'LISTEN 0 8192 127.0.0.1:18443 0.0.0.0:* users:(("ctunnel-engine",pid=11,fd=9))\n'
    'LISTEN 0 8192 127.0.0.1:18843 0.0.0.0:* users:(("backpack",pid=22,fd=9))\n'
    'LISTEN 0 8192 *:8444 *:* users:(("backpack",pid=22,fd=6))\n')})()
sync.process_cgroup = lambda pid: {"11": "0::/system.slice/my-own-tunnel.service\n",
                                   "22": "0::/system.slice/smartdns-tunnel.service\n"}[pid]
check("a port held outside our tunnel's unit is named, with what holds it; ours are not",
      sync.foreign_port_holders() == {18443: "ctunnel-engine"})
sync.subprocess.run = _real_run
ssrc = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("  and the relay tells the panel, in the tunnel's state",
      "held = foreign_port_holders() if running else {}" in ssrc
      and "دست برنامهٔ دیگری است" in ssrc)

print("BackPack v2.1.0: encryption, splash, Stripe and the experimental transports")
spec21 = {"transport": "tcpmux", "direction": "reverse", "port": 9100, "encryption": "stealth+",
          "splash": True, "stripe": 8}
relay_toml = sync.tunnel_toml_text(spec21, "203.0.113.9", "s3cret")
exit_toml = admin.exit_tunnel_toml("198.51.100.2", dict(spec21), "s3cret")
want = 'encryption = "stealth+"\nsplash = true\nspeed = "stripe"\nstripe_conns = 8\n'
check("both ends write the same encryption, splash and Stripe, in their own table",
      want in relay_toml and want in exit_toml and relay_toml.index("[server]") < relay_toml.index(want)
      and exit_toml.index("[client]") < exit_toml.index(want), relay_toml + exit_toml)
led = sync.tunnel_toml_text(dict(spec21, transport="ledger", encryption="", stripe=0,
                                 splash=False), "203.0.113.9", "s3cret")
check("Ledger is tcpmux with encryption = ledger, and tcpmux's mux tuning",
      'transport = "tcpmux"' in led and 'encryption = "ledger"' in led and "ledger\"\n" in led
      and 'transport = "ledger"' not in led)
plain = sync.tunnel_toml_text({"transport": "tcp", "direction": "reverse", "port": 9100},
                              "203.0.113.9", "s3cret")
check("a tunnel without them writes none of their keys - v2.0.0 reads it as before",
      "encryption" not in plain and "splash" not in plain and "speed" not in plain)
bad = [("ws", {"encryption": "scrap"}), ("tcp", {"splash": True}), ("tide", {"stripe": 8}),
       ("ws", {"stripe": 8}), ("kcp", {"encryption": "stealth"}), ("tcp", {"stripe": 5})]
check("BackPack's own rules: scrap off ws, splash needs wss or an encryption, no Stripe on Tide or ws",
      all(sync.bp21_problem(dict({"transport": tr, "direction": "reverse"}, **w))
          and admin.bp21_problem(dict({"transport": tr, "direction": "reverse"}, **w))
          for tr, w in bad)
      and not sync.bp21_problem({"transport": "wss", "direction": "reverse", "splash": True})
      and not sync.bp21_problem({"transport": "tcp", "direction": "reverse", "encryption": "scrap",
                                 "stripe": 16}))
check("the relay takes them from the panel, and refuses a mix BackPack would",
      sync.clean_tunnel(dict(spec21, on=True)) == spec21
      and sync.clean_tunnel({"on": True, "transport": "ws", "direction": "reverse", "port": 9100,
                             "encryption": "scrap"}) is None)
with open(sync.BACKPACK_BIN + ".version", "w") as fh:
    fh.write("v2.0.0 abc\n")
if os.path.exists(sync.PANEL_ENV_HERE):
    os.unlink(sync.PANEL_ENV_HERE)          # a relay again, not a single machine
sync.apply_tunnel(dict(spec21, on=True, exit="203.0.113.9"))
check("a relay still on v2.0.0 does not start a tunnel it cannot run, and says why",
      "2.1.0" in (sync.TUNNEL_REPORT["state"] or {}).get("error", ""), sync.TUNNEL_REPORT["state"])
with open(sync.BACKPACK_BIN + ".version", "w") as fh:
    fh.write("v2.1.0 40085b14\n")
check("  and reports which BackPack it has",
      sync.backpack_version(sync.BACKPACK_BIN) == (2, 1, 0)
      and 'payload["backpack"] = "%d.%d.%d" % have' in open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read())
psrc = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
check("the panel keeps it per relay", '"relay_backpack:" + who' in psrc)
admin.STORE.run("DELETE FROM settings WHERE key = 'relay_backpack:198.51.100.2'")
to = act(ip="198.51.100.2", on="1", direction="reverse", transport="tcpmux", port="9100",
         encryption="stealth", stripe="8")
check("the admin panel refuses them until the relay says it has v2.1.0",
      to.startswith("nodes?m=!") and "2.1.0" in to, to)
admin.STORE.run("INSERT INTO settings (key, value) VALUES ('relay_backpack:198.51.100.2', '2.1.0')")
to = act(ip="198.51.100.2", on="1", direction="reverse", transport="tcpmux", port="9100",
         encryption="stealth", stripe="8", splash="1")
got = admin.relay_tunnel("198.51.100.2")
check("  then saves them, and the exit's end has them",
      not to.startswith("nodes?m=!") and got.get("encryption") == "stealth"
      and got.get("stripe") == 8 and got.get("splash") is True
      and 'encryption = "stealth"' in open(os.path.join(admin.RELAY_TUNNELS, "198.51.100.2",
                                                         "tunnel.toml")).read(), to)
check("  a mix BackPack refuses is refused here too",
      act(ip="198.51.100.2", on="1", direction="reverse", transport="tide", port="9100",
          stripe="8").startswith("nodes?m=!"))
cell = admin.tunnel_cell("p", "198.51.100.2")
check("the form offers them, with the four experimental transports, and shows them in the summary",
      "name='encryption'" in cell and "name='stripe'" in cell and "value='chameleon'" in cell
      and "Stripe ×8" in cell and "fieldset class='bp21'>" in cell)
admin.STORE.run("DELETE FROM settings WHERE key = 'relay_backpack:198.51.100.2'")
check("  greyed out, saying why, while one end is older",
      "fieldset class='bp21' disabled" in admin.tunnel_cell("p", "198.51.100.2"))
check("the quick setup offers none of the experimental transports",
      "value='ledger'" not in admin.quick_tunnel_fields())

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
