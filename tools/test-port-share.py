#!/usr/bin/env python3
"""Port sharing: the operator's own service - a VPN, say - beside ours.

On the exit, 443 and 80 move to ports the admin panel picks: nginx listens
there, and nftables sends exactly the relays' addresses (and this machine's
own connections, which is how the tunnel's end comes in) on to them, so
everybody else reaching 443 and 80 reaches the operator's service. Nodes do
the same from the panel's word.

On a relay, 443 and 80 stay the customers', shared by name: a name the admin
listed goes to its port on the relay - on 443 for anybody, through the gate's
door for an address not let in, the PROXY line taken off again; on 80 by Host
for addresses not let in. Shared traffic is nobody's usage.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    return open(os.path.join(ROOT, path), encoding="utf-8").read()


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
sync = load("templates/smartdns-sync", "sync")
admin.log = panel.log = sync.log = lambda *a, **k: None
panel.print = lambda *a, **k: None
tmp = tempfile.mkdtemp()

print("the exit's doors")
check("left where they were, no table at all",
      admin.exit_ports_nft_text(443, 80, ["198.51.100.1"]) is None)
text = admin.exit_ports_nft_text(8444, 8081, ["198.51.100.1", "10.10.0.2"])
check("moved: the relays' 443 and 80 sent on to the new ports",
      "ip saddr @relays tcp dport 443 redirect to :8444" in text
      and "ip saddr @relays tcp dport 80 redirect to :8081" in text
      and "elements = { 198.51.100.1, 10.10.0.2 }" in text, text)
check("  and the machine's own connections - the tunnel's end",
      "fib daddr type local tcp dport 443 redirect to :8444" in text
      and "type nat hook output" in text)
check("  nobody else: no rule without the relays' set",
      all("@relays" in line or "fib daddr type local" in line
          for line in text.splitlines() if "redirect" in line))
only = admin.exit_ports_nft_text(8444, 80, [])
check("only 443 moved: 80 untouched, an empty set still valid",
      "dport 80" not in only and "elements" not in only and "dport 443" in only)
check("the table replaces itself whole",
      text.startswith("table ip smartdns_exitports\ndelete table ip smartdns_exitports\n"))
doors = admin.exit_door_texts(8444, 8081)
check("nginx's listen lines, IPv6 for 80 as before",
      doors["https"] == "listen 8444 backlog=4096;\n" and "listen [::]:8081;" in doors["http"]
      and "default_server" in doors["http_default"])
check("the node's copy is the admin panel's",
      sync.exit_ports_nft_text(8444, 8081, ["198.51.100.1"])
      == admin.exit_ports_nft_text(8444, 8081, ["198.51.100.1"])
      and sync.exit_door_texts(1, 2) == admin.exit_door_texts(1, 2))
exitconf = read("templates/exit-nginx.conf")
check("the exit's nginx takes its 443 and 80 from those files",
      "include /etc/nginx/smartdns-exit-https.conf;" in exitconf
      and "include /etc/nginx/smartdns-exit-http.conf;" in exitconf
      and "include /etc/nginx/smartdns-exit-http-default.conf;" in exitconf
      and not re.search(r"^\s*listen (443|80)\b", exitconf, re.M))
logic = read("tools/installer-logic.sh")
check("the installer writes them when missing, before nginx, and never over the admin's",
      "door_includes() {" in logic and "[ ! -s /etc/nginx/smartdns-exit-https.conf ]" in logic
      and logic.index("\ndoor_includes\nif [ \"$ROLE\" = relay ]; then\n    install_payload RELAY_NGINX")
      > 0 and "nft delete table ip smartdns_exitports" in logic)

print("moving them from the admin panel")
db = os.path.join(tmp, "panel.db")
panel.Store(db).ensure_default_template([])
admin.STORE = admin.Store(db)
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_PORT": "9443"}
admin.one_server = lambda: False
listening = set()
admin.port_listened = lambda port: port in listening
applied = []
admin.apply_exit_ports = lambda https, http: applied.append((https, http)) or ""


class Rec:
    one = staticmethod(admin.Admin.one)

    def redirect(self, where, headers=None):
        self.to = where


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [v] for k, v in form.items()})
    return r.to


got = act("exit-ports", https="8444", http="8081")
check("saved and applied", not got.startswith("settings?m=!") and applied[-1] == (8444, 8081)
      and admin.exit_ports() == (8444, 8081), got)
check("  a port the service has: refused", act("exit-ports", https="8443", http="8081")
      .startswith("settings?m=!"))
check("  the admin panel's own: refused", act("exit-ports", https="9443", http="8081")
      .startswith("settings?m=!"))
listening.add(8500)
check("  one something already listens on: refused",
      act("exit-ports", https="8500", http="8081").startswith("settings?m=!"))
check("  under 1024: refused", act("exit-ports", https="999", http="8081").startswith("settings?m=!"))
check("  both the same: refused", act("exit-ports", https="8444", http="8444").startswith("settings?m=!"))
listening.add(443)
got = act("exit-ports", https="443", http="80")
check("back to 443 while the operator's service still holds it: refused",
      got.startswith("settings?m=!") and admin.exit_ports() == (8444, 8081), got)
listening.discard(443)
got = act("exit-ports", https="443", http="80")
check("  and once it is let go", not got.startswith("settings?m=!") and applied[-1] == (443, 80))
admin.CFG["ADMIN_PORT"] = "443"
check("an admin panel on 443 cannot have 443 moved from under it",
      act("exit-ports", https="8444", http="80").startswith("settings?m=!"))
admin.CFG["ADMIN_PORT"] = "9443"
admin.one_server = lambda: True
check("a single machine's are its customers'",
      act("exit-ports", https="8444", http="8081").startswith("settings?m=!"))
admin.one_server = lambda: False
admin.STORE.run("UPDATE settings SET value = '8444' WHERE key = 'exit_https_port'")
store = panel.Store(db)
check("the nodes are told", panel.exit_ports_spec(store) == {"https": 8444, "http": 80})

print("the wait before \"has not reported\" (#28)")
check("six minutes until the admin says", admin.silent_minutes() == 6)
got = act("alert-silent", minutes="10")
check("  set from the servers page", got.startswith("nodes?m=") and not got.startswith("nodes?m=!")
      and admin.silent_minutes() == 10
      and panel.silent_after(panel.Store(db)) == 600, got)
check("  held to its range", act("alert-silent", minutes="1").startswith("nodes?m=!")
      and act("alert-silent", minutes="500").startswith("nodes?m=!"))
admin.relay_list = admin.node_list = lambda: []
admin.exit_address = lambda: ""
check("  the card offers it", "alert-silent" in admin.alerts_card()
      and "alert-silent" not in admin.alerts_card(always=False))

print("sharing the relays' 443 and 80")
got = act("port-shares", tls="vpn.example.com 2083\nReality.Example.org:2053", http="ws.example.com 8080")
shares = json.loads(admin.setting("port_shares"))
check("saved: names lowered, name:port read too",
      not got.startswith("settings?m=!") and shares == [
          {"kind": "tls", "name": "vpn.example.com", "port": 2083},
          {"kind": "tls", "name": "reality.example.org", "port": 2053},
          {"kind": "http", "name": "ws.example.com", "port": 8080}], (got, shares))
check("  a relay port of the service's own: refused",
      act("port-shares", tls="vpn.example.com 5297", http="").startswith("settings?m=!"))
check("  no port: refused", act("port-shares", tls="vpn.example.com", http="").startswith("settings?m=!"))
check("  not a name: refused", act("port-shares", tls="bad_name 9000", http="").startswith("settings?m=!"))
admin.STORE.run("INSERT OR REPLACE INTO settings (key, value) VALUES ('doh_name', 'dns.example.com')")
check("  the service's own DoH name: refused",
      act("port-shares", tls="dns.example.com 9000", http="").startswith("settings?m=!"))
check("the relays are told", panel.share_spec(store) == shares)
page = admin.ports_card("p")
check("the card shows what is set", "vpn.example.com 2083" in page and "ws.example.com 8080" in page
      and "exit-ports" in page and "port-shares" in page)
check("  emptied, it is off", act("port-shares", tls="", http="") == "settings?m=اشتراک پورت خاموش شد")

print("on the relay")
got = sync.wanted_shares([{"kind": "tls", "name": "vpn.example.com", "port": 2083},
                          {"kind": "tls", "name": "x.example.com", "port": 5297},
                          {"kind": "tls", "name": "bad name", "port": 9000},
                          {"kind": "ssh", "name": "y.example.com", "port": 9000},
                          {"kind": "http", "name": "ws.example.com", "port": 8080}, "junk"])
check("only what the relay accepts", got == [("tls", "vpn.example.com", 2083),
                                             ("http", "ws.example.com", 8080)], got)
texts = sync.share_texts(got)
check("443: the name to its port; the gate's copy to the door that takes the PROXY line off",
      "vpn.example.com 127.0.0.1:2083;" in texts[sync.SHARE_TLS_MAP]
      and "vpn.example.com 127.0.0.1:5293;" in texts[sync.SHARE_GATE_MAP])
check("80: by Host, with WebSocket, the rest to the relay's page",
      "ws.example.com 127.0.0.1:8080;" in texts[sync.SHARE_HTTP_CONF]
      and "listen 5294;" in texts[sync.SHARE_HTTP_CONF]
      and "proxy_set_header Upgrade $http_upgrade;" in texts[sync.SHARE_HTTP_CONF]
      and "default 127.0.0.1:5298;" in texts[sync.SHARE_HTTP_CONF])
none = sync.share_texts([])
check("nothing shared: no door listening on 80's behalf",
      "listen" not in none[sync.SHARE_HTTP_CONF] and "127.0.0.1" not in none[sync.SHARE_TLS_MAP])
rules = sync.share_rules(got)
check("addresses not let in sent to the doors - 443 to the gate's, 80 to sharing's",
      rules == ['iifname != "lo" ip saddr != @allowed tcp dport 443 redirect to :5297',
                'iifname != "lo" ip saddr != @allowed tcp dport 80 redirect to :5294'], rules)

for name in ("SHARE_TLS_MAP", "SHARE_GATE_MAP", "SHARE_HTTP_CONF"):
    setattr(sync, name, os.path.join(tmp, name))
sync.ENFORCE_FILE = os.path.join(tmp, "enforce")
open(sync.ENFORCE_FILE, "w").close()
calls, nft_calls = [], []


class R:
    def __init__(self, rc=0, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


chain = {"rules": None}


def fake_nft(*a):
    nft_calls.append(a)
    if a[:2] == ("list", "chain"):
        return R(0, "\n".join(chain["rules"])) if chain["rules"] is not None else R(1)
    if a[:2] == ("add", "chain"):
        chain["rules"] = []
    if a[:2] == ("flush", "chain"):
        chain["rules"] = []
    if a[:2] == ("add", "rule"):
        chain["rules"].append(" ".join(a[4:]))
    return R()


sync.nft = fake_nft
sync.sh = lambda *a: calls.append(a) or R()
raw = [{"kind": "tls", "name": "vpn.example.com", "port": 2083},
       {"kind": "http", "name": "ws.example.com", "port": 8080}]
check("applied: nginx checked and reloaded", sync.apply_shares(raw)
      and ("nginx", "-t") in calls and ("systemctl", "reload", "nginx") in calls)
check("  the chain before the gate's, with both rules", any(
    "priority -120" in " ".join(c) for c in nft_calls) and len(chain["rules"]) == 2, chain)
calls.clear()
nft_calls.clear()
sync.apply_shares(raw)
check("  the same again changes nothing", not calls
      and not any(c[0] in ("flush", "add") for c in nft_calls), nft_calls)
os.unlink(sync.ENFORCE_FILE)
sync.apply_shares(raw)
check("the lock off: no redirect - everybody reaches 443 anyway", chain["rules"] == [])
calls.clear()
sync.sh = lambda *a: calls.append(a) or R(1 if a == ("nginx", "-t") else 0)
before = open(sync.SHARE_TLS_MAP).read()
check("a list nginx refuses is put back",
      not sync.apply_shares([{"kind": "tls", "name": "other.example.com", "port": 9000}])
      and open(sync.SHARE_TLS_MAP).read() == before)

relay = read("templates/relay-nginx.conf")
check("the relay's 443 sends a shared name to its port, every other as before",
      "map $ssl_preread_server_name $share_out {\n        include /etc/nginx/smartdns-share-tls.map;"
      "\n        default $sni_out;" in relay and "default       $share_out;" in relay)
check("  the gate's door: DoH names to DoH, shared names to the door on 5293, the rest shut",
      '""      $gate_share;' in relay and "listen 127.0.0.1:5293 proxy_protocol;" in relay
      and relay.count("listen 5297;") == 2)
check("  shared traffic is no customer's usage", "if=$usage_logged" in relay
      and "127.0.0.1:9 1;" in relay)
check("  80's door in the http block, with DoH or without",
      relay.count("include /etc/nginx/smartdns-share-http.conf;") == 2)
admin_src = read("templates/smartdns-admin")
check("the tunnel's port list keeps the doors' ports", "5293: " in admin_src and "5294: " in admin_src)

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
