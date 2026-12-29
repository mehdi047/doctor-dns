#!/usr/bin/env python3
"""The MTU and DNS of WireGuard, OpenVPN and L2TP.

What has to hold: with nothing set, what each relay writes and each customer
gets is what it always was, to the byte - no listener restarts because of an
upgrade. Set, they reach the config, the profile and the relay; a value no
phone could use is refused with nothing changed; and the command line keeps
every other choice of the page it saves.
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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")
panel.log = sync.log = admin.log = lambda *a: None
RELAY = "198.51.100.1"
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.DB, admin.CFG = db, {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
with open(admin.PANEL_ENV, "w") as fh:
    fh.write("RELAY_IP=%s\n" % RELAY)
admin.REQ.admin = None
admin.panel_mod = lambda: panel

now = panel.now()
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
          " VALUES ('ali', ?, 'active', 2, '2099-01-01T00:00:00+00:00', 1)", (now,))
n = [0]


def fake_cert(cn, kind, ca=None):
    n[0] += 1
    return "CERT %s %s %d\n" % (kind, cn, n[0]), "KEY %d\n" % n[0]


panel.ovpn_make_cert = admin.ovpn_make_cert = fake_cert
panel.wg_keypair = lambda: ("p" * 43 + "=", "q" * 43 + "=")
for k, v in (("wg_on", "1"), ("ovpn_on", "1"), ("l2tp_on", "1"), ("l2tp_psk", "Admin#Key9"),
             ("l2tp_through", "1"), ("wg_pub:" + RELAY, "s" * 43 + "=")):
    store.set_setting(k, v)
ali = store.one("SELECT * FROM users WHERE id = 1")
wg = panel.create_wg_device(store, 1, [RELAY])
dev = store.one("SELECT * FROM wg_devices")
ov = panel.ovpn_handout_all(store, ali, [RELAY])
prof = store.one("SELECT * FROM ovpn_devices")
check("a config and a profile to look at", dev is not None and prof is not None, (wg, ov))


def told(kind):
    """What the relay is told, as it arrives there."""
    return json.loads(json.dumps(getattr(panel, kind + "_spec")(store, RELAY)))


def ovpn_text():
    return sync.ovpn_conf_text("udp", 1194, RELAY, *sync.vpn_choice(told("ovpn"), 1280, 1500))


def l2tp_text():
    return sync.l2tp_ppp_text(RELAY, *sync.vpn_choice(told("l2tp"), 1200, 1460))


print("nothing set: as it always was")
conf = panel.wg_config(store, dev["id"])
check("WireGuard: the relay's DNS, no MTU", "DNS = %s\n" % RELAY in conf and "MTU" not in conf, conf)
text = ovpn_text()
check("OpenVPN: the relay's DNS, no MTU",
      'push "dhcp-option DNS %s"\nkeepalive 10 60\n' % RELAY in text and "mtu" not in text
      and "mtu" not in panel.ovpn_config(store, prof, "udp"), text)
check("  the text the same as from a panel too old to say", text == sync.ovpn_conf_text(
    "udp", 1194, RELAY) == sync.ovpn_conf_text("udp", 1194, RELAY, *sync.vpn_choice({}, 1280, 1500)))
check("L2TP: the relay's DNS and 1280",
      "ms-dns %s\nmtu 1280\nmru 1280\nlcp-echo" % RELAY in l2tp_text()
      and l2tp_text() == sync.l2tp_ppp_text(RELAY))


class Rec:
    path = "/p/settings"
    headers = {}

    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]
FORMS = {"wg": {"on": "1", "port": "51820", "keepalive": "25", "name": "doctor-dns"},
         "ovpn": {"on": "1", "udp": "1194", "tcp": "1194"},
         "l2tp": {"on": "1", "ipsec": "1", "through": "1", "psk": "Admin#Key9"}}


def save(kind, **new):
    rec = Rec()
    form = dict(FORMS[kind], plans_mode="all", relay=RELAY, **new)
    admin.Admin.action(rec, kind + "-save", {k: [v] for k, v in form.items()})
    return rec.to


print("what the pages take")
for kind in ("wg", "ovpn", "l2tp"):
    low, high = panel.VPN_MTU[kind]
    check("%s: saved, spaces and a Persian comma tidied" % kind,
          "m=!" not in save(kind, mtu="1300", dns=" 1.1.1.1، 8.8.8.8 ")
          and store.setting(kind + "_mtu") == "1300"
          and store.setting(kind + "_dns") == "1.1.1.1, 8.8.8.8")
    for bad in ({"mtu": str(low - 1)}, {"mtu": str(high + 1)}, {"mtu": "abc"}, {"dns": "1.1.1"},
                {"dns": "dns.google"}, {"dns": "127.0.0.1"}, {"dns": "0.0.0.0"},
                {"dns": "1.1.1.1\nPostUp"}, {"dns": '1.1.1.1"'}, {"dns": "1.1.1.1,8.8.8.8,9.9.9.9"}):
        to = save(kind, **bad)
        check("  %s refused, nothing changed" % bad, "m=!" in to
              and store.setting(kind + "_mtu") == "1300"
              and store.setting(kind + "_dns") == "1.1.1.1, 8.8.8.8", to)

print("where they go")
conf = panel.wg_config(store, dev["id"])
check("WireGuard's config has both, and still only the relay in the tunnel",
      "DNS = 1.1.1.1, 8.8.8.8\nMTU = 1300\n" in conf and "AllowedIPs = %s/32\n" % RELAY in conf, conf)
check("  the admin's the same", admin.wg_config(dev) == conf)
text = ovpn_text()
check("OpenVPN's relay pushes them, in place of its own DNS",
      'push "dhcp-option DNS 1.1.1.1"\npush "dhcp-option DNS 8.8.8.8"\n'
      'tun-mtu 1300\npush "tun-mtu 1300"\nkeepalive' in text
      and "DNS %s" % RELAY not in text and 'push "route %s 255.255.255.255"' % RELAY in text, text)
prof_text = panel.ovpn_config(store, prof, "udp")
check("  the profile has the MTU, the admin's the same", "verb 3\ntun-mtu 1300\n<ca>" in prof_text
      and admin.ovpn_config(admin.STORE, prof, "udp") == prof_text)
text = l2tp_text()
check("L2TP's relay gives them", "ms-dns 1.1.1.1\nms-dns 8.8.8.8\nmtu 1300\nmru 1300\n" in text
      and RELAY not in text, text)
check("a relay takes only what it can write", sync.vpn_choice(
    {"mtu": True, "dns": ['1.1.1.1"\nup x', 5, "9.9.9.9"]}, 1280, 1500) == (None, ["9.9.9.9"])
    and sync.vpn_choice({"mtu": "1300", "dns": "1.1.1.1"}, 1280, 1500) == (None, []))

print("the pages")
rec = Rec()
for kind, page in (("ovpn", admin.ovpn_admin_page("p")), ("l2tp", admin.l2tp_admin_page("p")),
                   ("wg", admin.wg_admin_page("p"))):
    check("%s: both on it, with what is set" % kind,
          re.search(r"name='mtu' value='1300'", page)
          and re.search(r"name='dns' value='1.1.1.1, 8.8.8.8'", page))

print("emptied again")
for kind in ("wg", "ovpn", "l2tp"):
    save(kind, mtu="", dns="")
check("all of it back to what it was", ovpn_text() == sync.ovpn_conf_text("udp", 1194, RELAY)
      and l2tp_text() == sync.l2tp_ppp_text(RELAY)
      and "DNS = %s\n" % RELAY in panel.wg_config(store, dev["id"])
      and "MTU" not in panel.wg_config(store, dev["id"]))

print("the command line")
manage = load("templates/smartdns-manage", "manage")
manage.A = admin
sent = {}
manage.tell = lambda what, **form: sent.update({what: form})
for name, kind in manage.VPN.items():
    if name == "console-proxy":           # it has neither
        continue
    manage.vpn_set(name, "dns", "1.1.1.1,8.8.8.8")
    manage.vpn_set(name, "mtu", "1300")
    check("%s: mtu and dns set there too" % name, sent[kind + "-save"]["mtu"] in ("1300", 1300)
          and "dns" in sent[kind + "-save"], sent)
    check("  shown", {"mtu", "dns"} <= set(manage.VPN_FIELDS[name])
          and manage.vpn_value(name, "dns", manage.vpn_form(name)) == "the relay's own")
check("saving L2TP there keeps \"all of the internet through the relay\"",
      sent["l2tp-save"]["through"] == "1")

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
