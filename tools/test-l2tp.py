#!/usr/bin/env python3
"""L2TP/IPsec: a sign-in, not a tunnel for the services.

What has to hold: a phone's own L2TP client sends what is for the VPN server
- the relay, where the services are - outside the tunnel, so L2TP here only
says who the customer is. While their account is connected to a relay, the
internet address it came from is registered for them (ips.wg = 3), and taken
off when they hang up, when the relay goes quiet, or when the relay is taken
off; an address somebody else holds is never taken from them, and the
customer typing the same address keeps it as a typed one. One pre-shared key
for the service, a name and password per customer, the same on every relay;
the relay accepts L2TP only inside IPsec, forwards nothing from the tunnel,
lets one connection per account in at a time, and runs nothing when the
admin turns it off. The admin turns it on, picks relays and plans, makes a
new key or password; customers see it on their page and in the bot; the
installer puts strongSwan and xl2tpd on relays and uninstall takes them away.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import time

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


def read(path):
    return open(os.path.join(ROOT, path), encoding="utf-8").read()


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")
admin.panel_mod = lambda: panel
panel.log = sync.log = admin.log = lambda *a: None

RELAY, OTHER = "198.51.100.1", "198.51.100.2"
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
now = panel.now()
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
          " VALUES ('ali', ?, 'active', 1, '2099-01-01T00:00:00+00:00', 1)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips) VALUES ('sara', ?,"
          " 'suspended', 1)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
          " VALUES ('reza', ?, 'active', 1, '2099-01-01T00:00:00+00:00', 1)", (now,))
ALI, SARA, REZA = 1, 2, 3
relays = [RELAY, OTHER]
user = lambda uid: store.one("SELECT * FROM users WHERE id = ?", (uid,))

print("the customer's account")
check("off: not offered, and the relays are told off",
      not panel.l2tp_view(store, user(ALI), relays)["on"]
      and panel.l2tp_spec(store, RELAY) == {"on": False})
store.set_setting("l2tp_on", "1")
check("on with IPsec but no key typed: still offered to nobody, the relays told off",
      not panel.l2tp_view(store, user(ALI), relays)["on"]
      and panel.l2tp_spec(store, RELAY) == {"on": False})
store.set_setting("l2tp_psk", "short")
check("  nor with a key it cannot use", panel.l2tp_spec(store, RELAY) == {"on": False})
store.set_setting("l2tp_psk", "My-Key.2026!")
v = panel.l2tp_view(store, user(ALI), relays)
check("on: offered, the account made the first time, the same on every server",
      v["on"] and v["name"] == "dd1" and len(v["password"]) == 12
      and [s["relay"] for s in v["servers"]] == relays, v)
check("  the key the admin typed, given to every customer - none made up here",
      v["psk"] == "My-Key.2026!" and v["ipsec"]
      and panel.l2tp_view(store, user(REZA), relays)["psk"] == v["psk"])
check("  asked again: the same account", panel.l2tp_view(store, user(ALI), relays)["password"]
      == v["password"])
check("  its password kept sealed or not - never as typed, where a key is set",
      panel.unseal(store.one("SELECT password FROM l2tp_accounts WHERE user_id = 1")["password"])
      .decode("ascii") == v["password"])
check("a suspended account gets none", not panel.l2tp_view(store, user(SARA), relays)["on"])
store.set_setting("l2tp_relays", json.dumps([OTHER]))
check("only the relays the admin left on",
      [s["relay"] for s in panel.l2tp_view(store, user(ALI), relays)["servers"]] == [OTHER]
      and panel.l2tp_spec(store, RELAY) == {"on": False})
store.set_setting("l2tp_relays", "")
store.set_setting("l2tp_plans", json.dumps(["999"]))
check("only the plans the admin picked", not panel.l2tp_view(store, user(ALI), relays)["on"]
      and panel.l2tp_spec(store, RELAY)["accounts"] == [])
store.set_setting("l2tp_plans", "")

print("what a relay is told")
spec = panel.l2tp_spec(store, RELAY)
check("on, IPsec, the key, and every account by name and password",
      spec["on"] and spec["ipsec"] is True and spec["psk"] == v["psk"]
      and {"name": "dd1", "password": v["password"]} in spec["accounts"]
      and all(a["name"] != "dd2" for a in spec["accounts"]), spec)

print("connected: the address registered while it lasts")
panel.record_l2tp_state(store, RELAY, {"on": True, "error": "",
                                       "sessions": {"dd1": "5.209.9.9", "dd77": "1.1.1.1"}})
ips = lambda uid: sorted((r["ip"], r["wg"]) for r in store.q(
    "SELECT ip, wg FROM ips WHERE user_id = ?", (uid,)))
check("the session's address is the customer's, marked 3", ips(ALI) == [("5.209.9.9", 3)])
check("  an account nobody has changes nothing",
      not store.one("SELECT 1 FROM ips WHERE ip = '1.1.1.1'"))
acct = store.one("SELECT * FROM l2tp_accounts WHERE user_id = 1")
check("  when and from where kept, and shown on their page", acct["last_endpoint"] == "5.209.9.9"
      and panel.l2tp_view(store, user(ALI), relays)["online"]
      and panel.l2tp_view(store, user(ALI), relays)["servers"][0]["connected"] == "5.209.9.9")
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.209.1.1"}})
check("a new address: the old one off, the new one on", ips(ALI) == [("5.209.1.1", 3)])
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {}})
check("hung up: off again", ips(ALI) == [])
store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (3, '5.1.1.1', ?)", (now,))
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.1.1.1"}})
check("an address another customer holds is left theirs",
      ips(ALI) == [] and ips(REZA) == [("5.1.1.1", 0)])
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {}})
store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (1, '5.2.2.2', ?)", (now,))
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.2.2.2"}})
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {}})
check("  and one they typed themselves stays when they hang up", ips(ALI) == [("5.2.2.2", 0)])
store.run("DELETE FROM ips WHERE user_id = 1")
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.3.3.3"}})
panel.record_l2tp_state(store, OTHER, {"on": True, "sessions": {"dd1": "5.3.3.3"}})
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {}})
check("the same address on two relays: kept while either still has it",
      ips(ALI) == [("5.3.3.3", 3)])
panel.record_l2tp_state(store, OTHER, {"on": True, "sessions": {}})
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.5.5.5"}})
store.set_setting("l2tp_seen:" + RELAY, str(int(time.time()) - 3600))
panel.l2tp_prune(store)
check("a relay quiet for long: its sessions over, the addresses off",
      ("5.5.5.5", 3) not in ips(ALI)
      and not store.one("SELECT 1 FROM l2tp_sessions WHERE relay = ?", (RELAY,)))
psrc = read("templates/smartdns-panel")
check("  a relay saying L2TP is off ends its sessions too",
      'state = dict(state, sessions={})' in psrc and "record_l2tp_state(self.store, who, state)"
      in psrc)
check("the customer typing their session's address keeps it as typed",
      'if owner and owner["wg"] == 3:' in psrc
      and 'if owner and owner["wg"] == 3:' in read("templates/smartdns-admin"))
panel.record_l2tp_state(store, RELAY, {"on": True, "sessions": {"dd1": "5.6.6.6"}})
store.run("DELETE FROM l2tp_accounts WHERE user_id = 1")
check("an account deleted: its sessions and addresses go with it",
      ips(ALI) == [] and not store.one("SELECT 1 FROM l2tp_sessions WHERE user_id = 1"))
check("the relay is sent L2TP, and its report recorded",
      '"l2tp": l2tp_spec(self.store, who)' in psrc and 'body.get("l2tp_state")' in psrc
      and '"l2tp": l2tp_view(self.store, user, self.relays),' in psrc
      and '"l2tp_on": l2tp_offered(store, user, relays),' in psrc and "def api_l2tp" in psrc)

print("on the relay")
work = tempfile.mkdtemp()
for name in ("SWANCTL", "XL2TPD", "PPP_OPTIONS", "SECRETS", "UP", "DOWN", "NFT"):
    setattr(sync, "L2TP_" + name, os.path.join(work, name.lower()))
sync.L2TP_RUN = os.path.join(work, "run")
sync.CFG = {"SELF_IP": RELAY}
sync.is_single = lambda: False
sync.l2tp_installed = lambda: True


class R:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


calls, active = [], set()


def fake_sh(*args):
    calls.append(args)
    if args[:2] == ("systemctl", "is-active") or args[:2] == ("systemctl", "is-enabled"):
        return R(0 if args[2] in active else 3)
    if args[:2] == ("systemctl", "restart"):
        active.add(args[2])
    if args[:2] == ("systemctl", "stop"):
        active.discard(args[2])
    return R()


sync.sh = fake_sh
sync.nft = lambda *a: (calls.append(("nft",) + a), R())[1]
hung = []
sync.l2tp_hang_up = lambda pid: hung.append(pid)
sync.l2tp_alive = lambda pid: int(pid) != 99999999
open(sync.L2TP_SECRETS, "w").write('"bob" * "x" *\n')
store.set_setting("l2tp_on", "1")
panel.l2tp_view(store, user(ALI), relays)
spec = panel.l2tp_spec(store, RELAY)
with contextlib.redirect_stdout(io.StringIO()):
    sync.apply_l2tp(spec)
ran = [" ".join(map(str, c)) for c in calls]
check("on: IPsec and xl2tpd started, the accounts loaded",
      "systemctl restart strongswan" in ran and "swanctl --load-all" in ran
      and "systemctl restart xl2tpd" in ran and sync.L2TP_REPORT["state"]["on"], ran)
nft_text = open(sync.L2TP_NFT).read()
check("  L2TP only inside IPsec, nothing from the tunnel to anywhere",
      "udp dport 1701 meta ipsec missing drop" in nft_text
      and nft_text.count("10.68.0.0/16 drop") == 3 and "hook forward" in nft_text)
swan = open(sync.L2TP_SWANCTL).read()
check("  IPsec: transport mode for L2TP, the service's key",
      "mode = transport" in swan and "local_ts = dynamic[udp/1701]" in swan
      and 'secret = "%s"' % spec["psk"] in swan and "modp1024" in swan)
secrets = open(sync.L2TP_SECRETS).read()
pw = [a for a in spec["accounts"] if a["name"] == "dd1"][0]["password"]
check("  every account in chap-secrets, what was there before kept",
      secrets.startswith('"bob" * "x" *\n') and '"dd1" doctor-dns "%s" * # smartdns-l2tp' % pw
      in secrets)
check("  the address it came from passed on for each session, the DNS the relay",
      "ms-dns %s" % RELAY in open(sync.L2TP_PPP_OPTIONS).read()
      and '"$PEERNAME" "$6" "$PPID"' in open(sync.L2TP_UP).read()
      and "require chap = yes" in open(sync.L2TP_XL2TPD).read())
os.makedirs(sync.L2TP_RUN, exist_ok=True)
me = os.getpid()
open(os.path.join(sync.L2TP_RUN, "ppp0"), "w").write("dd1 5.209.9.9 %d\n" % me)
time.sleep(0.05)
open(os.path.join(sync.L2TP_RUN, "ppp1"), "w").write("dd1 5.209.7.7 %d\n" % me)
open(os.path.join(sync.L2TP_RUN, "ppp2"), "w").write("dd9 5.1.1.1 99999999\n")
open(os.path.join(sync.L2TP_RUN, "ppp3"), "w").write("dd5 5.8.8.8 %d\n" % me)
got = sync.l2tp_now()
check("who is connected: the newer of two for one account, the older hung up",
      got.get("dd1") == "5.209.7.7" and hung.count(me) >= 1, (got, hung))
check("  a session whose pppd is gone forgotten",
      "dd9" not in got and not os.path.exists(os.path.join(sync.L2TP_RUN, "ppp2")))
check("  an account no longer given hung up", "dd5" not in got)
calls.clear()
store.set_setting("l2tp_ipsec", "0")
plain = panel.l2tp_spec(store, RELAY)
check("IPsec off: the relays told so, with no key, and L2TP still offered",
      plain["on"] and plain["ipsec"] is False and plain["psk"] == ""
      and panel.l2tp_view(store, user(ALI), relays)["on"]
      and panel.l2tp_view(store, user(ALI), relays)["psk"] == "", plain)
with contextlib.redirect_stdout(io.StringIO()):
    sync.apply_l2tp(plain)
ran = [" ".join(map(str, c)) for c in calls]
check("  on the relay: IPsec stopped and its config gone, plain L2TP let in",
      "systemctl stop strongswan" in ran and not os.path.exists(sync.L2TP_SWANCTL)
      and "meta ipsec missing" not in open(sync.L2TP_NFT).read()
      and "10.68.0.0/16 drop" in open(sync.L2TP_NFT).read()
      and sync.L2TP_REPORT["state"]["on"], ran)
pbox = sync.l2tp_box({"l2tp": panel.l2tp_view(store, user(ALI), relays)})
check("  their page: no Secret, and which devices can use it",
      "کلید مشترک (PSK)" not in pbox and "بدون IPsec" in pbox and "MikroTik" in pbox)
store.set_setting("l2tp_ipsec", "1")
calls.clear()
with contextlib.redirect_stdout(io.StringIO()):
    sync.apply_l2tp({"on": False})
ran = [" ".join(map(str, c)) for c in calls]
check("off: both stopped, the lock and our accounts gone, the rest kept",
      "strongswan" not in active and "systemctl stop xl2tpd" in ran
      and "systemctl disable xl2tpd" in ran
      and not os.path.exists(sync.L2TP_NFT) and not os.path.exists(sync.L2TP_SWANCTL)
      and open(sync.L2TP_SECRETS).read() == '"bob" * "x" *\n', ran)
with contextlib.redirect_stdout(io.StringIO()):
    sync.apply_l2tp({"on": True, "psk": "short", "accounts": []})
check("a key it cannot read: nothing started, and it says why",
      not sync.L2TP_REPORT["state"]["on"] and sync.L2TP_REPORT["state"]["error"])
check("names and passwords that are not ours are dropped",
      sync.clean_l2tp_accounts([{"name": "dd1", "password": "Abcdefgh12"},
                                {"name": "root", "password": "Abcdefgh12"},
                                {"name": "dd2", "password": 'a" b'}]) == {"dd1": "Abcdefgh12"})
ssrc = read("templates/smartdns-sync")
check("the relay applies it and reports who is connected",
      'apply_l2tp(answer.get("l2tp"))' in ssrc and 'payload["l2tp_state"]' in ssrc)

print("the customer's page and the bot")
box = sync.l2tp_box({"l2tp": panel.l2tp_view(store, user(ALI), relays)})
check("their page: each server, their name, password and the key, and how",
      RELAY in box and "dd1" in box and pw in box and spec["psk"] in box
      and "Send All Traffic" in box and "اندروید" in box)
check("  nothing when it is off", sync.l2tp_box({"l2tp": {"on": False}}) == "")
check("  beside WireGuard and OpenVPN", "ovpn_box(info), l2tp_box(info)]" in ssrc)
bsrc = read("examples/telegram-bot/bot.py")
check("the bot: a button where L2TP is offered, and the sign-in on it",
      bsrc.count('if u.get("l2tp_on"):') == 2 and '"/users/%d/l2tp"' in bsrc
      and 'if kind == "l2tp":' in bsrc)

print("the admin panel")
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
open(admin.PANEL_ENV, "w").write("RELAY_IP=%s,%s\n" % (RELAY, OTHER))
admin.REQ.admin = None


class Rec:
    path = "/p/settings"
    headers = {}

    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]
rec = Rec()
store.set_setting("l2tp_on", "0")
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "ipsec": ["1"], "psk": [""],
                                      "relay": [RELAY], "plans_mode": ["all"]})
check("IPsec on without a key is refused", rec.to.startswith("l2tp?m=!")
      and store.setting("l2tp_on") == "0", rec.to)
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "ipsec": ["1"], "psk": ['bad"key'],
                                      "relay": [RELAY], "plans_mode": ["all"]})
check("  and a key with characters it cannot take", rec.to.startswith("l2tp?m=!"))
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "ipsec": ["1"], "psk": ["Admin#Key9"],
                                      "relay": [RELAY], "plans_mode": ["all"]})
check("turned on with the admin's key, only the relay ticked", store.setting("l2tp_on") == "1"
      and store.setting("l2tp_psk") == "Admin#Key9" and store.setting("l2tp_ipsec") == "1"
      and json.loads(store.setting("l2tp_relays")) == [RELAY] and store.setting("l2tp_plans") == "")
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "ipsec": ["1"], "psk": ["Admin#Key9"],
                                      "relay": [RELAY, OTHER], "plans_mode": ["all"]})
check("  every relay ticked is all of them", store.setting("l2tp_relays") == "")
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "psk": [""], "relay": [RELAY, OTHER],
                                      "plans_mode": ["all"]})
check("IPsec turned off: saved without a key, and the relays told plain L2TP",
      store.setting("l2tp_ipsec") == "0" and panel.l2tp_spec(store, RELAY)["ipsec"] is False)
admin.Admin.action(rec, "l2tp-save", {"on": ["1"], "ipsec": ["1"], "psk": ["Admin#Key9"],
                                      "relay": [RELAY, OTHER], "plans_mode": ["all"]})
panel.l2tp_view(store, user(ALI), relays)
before = panel.l2tp_account(store, ALI)[1]
admin.Admin.action(rec, "l2tp-reset", {"id": ["1"]})
check("a new password for one customer", panel.l2tp_account(store, ALI)[1] != before)
page = admin.l2tp_admin_page("p")
check("the tab: on, the relays, the plans, the key to type, IPsec, the accounts",
      "L2TP/IPsec" in page and RELAY in page and "name='psk' value='Admin#Key9'" in page
      and "name='ipsec'" in page and "l2tp-psk" not in page
      and "dd1" in page and "l2tp-reset" in page)
asrc = read("templates/smartdns-admin")
check("  on the menu beside OpenVPN, and its ports kept off the others",
      '("l2tp", "L2TP")' in asrc and admin.RELAY_UDP_RESERVED.get(500)
      and admin.RELAY_UDP_RESERVED.get(4500) and admin.RELAY_UDP_RESERVED.get(1701))

print("the installer")
inst = read("tools/installer-logic.sh")
check("relays get strongSwan, xl2tpd and pppd",
      'WANT="$WANT charon-systemd strongswan-swanctl xl2tpd ppp"' in inst)
check("  uninstall takes it all away, leaving other chap-secrets lines",
      "openvpn charon-systemd strongswan-swanctl xl2tpd" in inst
      and "nft delete table inet smartdns_l2tp" in inst and "sed -i '/# smartdns-l2tp/d'" in inst
      and "/etc/swanctl/conf.d/smartdns-l2tp.conf" in inst)

print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
