#!/usr/bin/env python3
"""smartdns-manage: the panel's jobs from a terminal, over a real database.

Each command is run the way d-dns runs it, through the admin panel's own code,
and what it did is read back from the database - not from what it said.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
T = os.path.join(HERE, "..", "templates")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)[:900]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, mod):
    loader = importlib.machinery.SourceFileLoader(mod, os.path.join(T, name))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(mod, loader))
    loader.exec_module(m)
    return m


tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
path = lambda n: os.path.join(tmp, n)
panel, admin, M = load("smartdns-panel", "panel"), load("smartdns-admin", "admin"), load("smartdns-manage", "manage")
admin.log = panel.log = lambda *a: None
panel.print = lambda *a, **k: None
panel.Store(db).ensure_default_template([])
RELAY, EXIT = "203.0.113.2", "198.51.100.77"
with open(path("panel.env"), "w") as fh:
    fh.write("RELAY_IP=%s\nSYNC_SECRET=shh-secret-1\n" % RELAY)
with open(path("admin.env"), "w") as fh:
    fh.write("ADMIN_PATH=adminpath99\nADMIN_HASH=x\nADMIN_SALT=%s\nADMIN_PORT=9443\nADMIN_USER=mehdi\n" % ("b2" * 16))
with open(path("state"), "w") as fh:
    fh.write("exit-ip %s\n" % EXIT)
WHERE = {"CONFIG": path("admin.env"), "PANEL_ENV": path("panel.env"), "INSTALL_STATE": path("state"),
         "PANEL_BIN": os.path.join(T, "smartdns-panel"), "BACKUP_PASS_FILE": path("backup.pass"),
         "RELAYS_CONF": path("relays.conf"), "BOT_ENV": path("bot.env"), "BOT_BIN": path("bot.py"),
         "ASSISTANT": os.path.join(T, "smartdns-assistant"),
         "I18N_FILE": os.path.join(HERE, "..", "domains", "i18n-en.json")}
for k, v in WHERE.items():
    assert hasattr(admin, k), k
    setattr(admin, k, v)
units = []
admin.systemctl = lambda *a: units.append(a) or True
admin.set_exit_resolvers = lambda picks: ""        # nginx's own file
admin.dns_probe = lambda *a, **k: 0.01
admin.CFG = admin.load_config()
admin.SERVICES_FILE = os.path.join(HERE, "..", "domains", "services.json")
admin.CATALOGUE = admin.load_catalogue()
typed = []                 # what is typed where nothing is shown
M.getpass.getpass = lambda prompt="": print(prompt) or typed.pop(0)
admin.STORE = S = admin.Store(db)
M.A, M.DB, M.load = admin, db, lambda: None
now = lambda **k: (datetime.now(timezone.utc) + timedelta(**k)).isoformat(timespec="seconds")
one = lambda sql, *a: S.one(sql, a)


def do(line, answers=None, yes=False):
    """(exit code, all it printed) of one command; answers are typed to it."""
    argv = line if isinstance(line, list) else line.split()
    out, M.YES[:] = io.StringIO(), []
    old, sys.stdin = sys.stdin, io.StringIO("".join(a + "\n" for a in answers or []))
    os.environ.pop("D_DNS_ASK", None)
    if answers is not None:
        os.environ["D_DNS_ASK"] = "1"
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = M.main(["smartdns-manage"] + argv + (["--yes"] if yes else []))
    finally:
        sys.stdin = old
        os.environ.pop("D_DNS_ASK", None)
    return rc, out.getvalue()


PERSIAN = re.compile("[\u0600-\u06ff]")
said_persian = []


def good(label, line, cond=lambda out: True, **k):
    rc, out = do(line, **k)
    # The first template's name is the operator's own word.
    if PERSIAN.search(out.replace("کامل", "")):
        said_persian.append((line, out))
    check(label, rc == 0 and cond(out), "%s %s" % (rc, out))
    return out


def refused(label, line, word="", **k):
    rc, out = do(line, **k)
    check(label, rc != 0 and word in out, "%s %s" % (rc, out))


print("plans and templates")
good("no plan yet says how to make one", "plans", lambda o: "d-dns plans new" in o)
good("a plan is made", ["plans", "new", "Gold", "30", "50", "120000", "20", "2"])
p = one("SELECT * FROM plans WHERE name = 'Gold'")
check("  as asked for", p and (p["days"], p["quota_bytes"], p["price"], p["speed_kbps"], p["devices"]) ==
      (30, 50 * 1024 ** 3, 120000, 20000, 2), dict(p) if p else None)
S.run("UPDATE plans SET relays = ?, note = 'n1' WHERE id = ?", (RELAY, p["id"]))
good("one thing of it is changed", "plans set Gold price 150,000")
q = one("SELECT * FROM plans WHERE id = ?", p["id"])
check("  and nothing else of it", q["price"] == 150000 and {k: q[k] for k in q.keys() if k != "price"} == {
    k: p[k] for k in p.keys() if k not in ("price",)} | {"relays": RELAY, "note": "n1"}, dict(q))
refused("a field that is not one is refused", "plans set Gold colour red", "price")
refused("so is a price that is a word", "plans set Gold price abc", "number")
good("no limit is 0", "plans set Gold gb 0")
check("  and that is what is kept", one("SELECT quota_bytes q FROM plans")["q"] == 0)
do("plans set Gold gb 50")
good("off sale, and on", "plans off Gold")
check("  is off", one("SELECT active a FROM plans")["a"] == 0)
do("plans on Gold")
good("a template is made", ["templates", "new", "Games", "only"])
check("  with its whole name", one("SELECT 1 FROM templates WHERE name = 'Games only'") is not None)
good("and listed", "templates", lambda o: "Games only" in o)

print("customers")
out = good("one is made, with a temporary password", "users new sara")
u = one("SELECT * FROM users WHERE username = 'sara'")
pw = re.search(r"password +(\S+)", out).group(1)
check("  which works, and must be changed", admin.hash_password(pw, u["password_salt"]) == u["password_hash"]
      and u["must_change_password"] == 1)
check("  and who waits for a plan", u["status"] == "pending")
refused("the same name twice is refused", "users new Sara", "taken")
refused("a waiting one is not let in by a speed limit", "users speed sara 10", "no plan")
check("  and still waits", one("SELECT status s FROM users")["s"] == "pending")
good("they are among the waiting", "users waiting", lambda o: "sara" in o)
good("a plan by name", "users plan sara Gold")
u = one("SELECT * FROM users WHERE username = 'sara'")
check("  is theirs", u["status"] == "active" and u["plan_id"] == p["id"] and u["quota_bytes"] == 50 * 1024 ** 3)
end = u["expires_at"]
good("days are added", "users extend u%d 5" % u["id"])
new = one("SELECT expires_at e FROM users")["e"]
check("  five", (admin.parse_ts(new) - admin.parse_ts(end)).days == 5, new)
good("traffic is added", "users add-gb sara 10")
check("  ten", one("SELECT quota_bytes q FROM users")["q"] == 60 * 1024 ** 3)
good("a speed limit", "users speed sara 8")
u = one("SELECT * FROM users WHERE username = 'sara'")
check("  leaves the traffic and time alone", (u["speed_kbps"], u["quota_bytes"], u["expires_at"]) ==
      (8000, 60 * 1024 ** 3, new), dict(u))
good("the whole allowance", "users quota sara 70")
good("the days left", "users days sara 12")
u = one("SELECT * FROM users WHERE username = 'sara'")
check("  each only its own", u["quota_bytes"] == 70 * 1024 ** 3 and u["speed_kbps"] == 8000
      and 11 <= (admin.parse_ts(u["expires_at"]) - datetime.now(timezone.utc)).days <= 12)
refused("91 days at once are too many", "users extend sara 91", "90")
good("devices", "users devices sara 3")
good("an address", "users add-ip sara 5.190.7.8")
check("  is registered", one("SELECT user_id i FROM ips WHERE ip = '5.190.7.8'")["i"] == u["id"])
refused("one that is not an address", "users add-ip sara 5.190.7")
good("someone is found by their address", "users show 5.190.7.8", lambda o: "sara" in o and "Gold" in o)
good("and taken off", "users del-ip sara 5.190.7.8")
check("  is gone", one("SELECT 1 FROM ips WHERE ip = '5.190.7.8'") is None)
good("the template", ["users", "template", "sara", "Games only"])
good("money into the wallet", "users wallet sara 50000 a gift for you", lambda o: "50,000" in o)
good("and out", "users wallet sara -20000", lambda o: "30,000" in o)
check("  the balance is right", one("SELECT wallet w FROM users")["w"] == 30000)
check("  with the whole note", one("SELECT note n FROM wallet_moves ORDER BY id LIMIT 1")["n"] == "a gift for you")
refused("more than there is, is refused and said so", "users wallet sara -99999")
check("  and nothing moved", one("SELECT wallet w FROM users")["w"] == 30000)
S.run("INSERT INTO usage (user_id, grain, bucket, up, down) VALUES (?, '1d', ?, ?, ?)",
      (u["id"], admin.tehran_day(), 1024 ** 3, 3 * 1024 ** 3))
S.run("INSERT INTO usage_service (user_id, day, service, bytes) VALUES (?, ?, 'steam', ?)",
      (u["id"], admin.tehran_day(), 2 * 1024 ** 3))
good("their traffic, by day and service", "users usage sara", lambda o: "3.0 GB" in o and "steam" in o)
check("sizes read well", (M.size(0), M.size(5 * 1024 ** 2), M.size(3 * 1024 ** 3 // 2)) == ("0.0 GB", "5 MB", "1.5 GB"))
good("a search by part of a name", "users sar", lambda o: "sara" in o and "1 of 1" in o)
good("and one that finds nobody", "users list zzz", lambda o: "no customer" in o)
refused("someone who is not there", "users show nobody", "no customer")
refused("blocking without a yes is refused in a script", "users block sara", "--yes")
good("answering no changes nothing", "users block sara", lambda o: "nothing was changed" in o, answers=["n"])
check("  really", one("SELECT status s FROM users")["s"] == "active")
good("yes blocks", "users block sara", answers=["y"])
check("  really", one("SELECT status s FROM users")["s"] == "suspended")
good("and back", "users unblock sara")
S.run("UPDATE users SET used_bytes = 5")
good("the usage is zeroed", "users reset sara", yes=True)
check("  really", one("SELECT used_bytes b FROM users")["b"] == 0)
out = good("a new password", "users password sara", yes=True)
u = one("SELECT * FROM users WHERE username = 'sara'")
check("  works", admin.hash_password(re.search(r"password +(\S+)", out).group(1), u["password_salt"]) == u["password_hash"])
do("users new idle")
good("the leftovers: who never bought", "users purge unbought", lambda o: "1 to delete" in o, yes=True)
check("  only they", [r["username"] for r in S.q("SELECT username FROM users")] == ["sara"])
good("days for everyone", "users extend-all 2", lambda o: "1" in o, yes=True)
good("who ends soon", "users ending 60", lambda o: "sara" in o)

print("what is missing is asked for")
good("everything, one after another", "users extend", answers=["sara", "3"])
good("an empty answer goes back", "users extend", lambda o: "nothing was changed" in o, answers=[""])
good("an optional one may stay empty", "codes new", answers=["SPRING", "20%", "", ""])
refused("in a script it is named", "users extend sara", "missing: days")
refused("too much is refused", "users show sara extra", "too much")
refused("an unknown command shows the list", "vpn dance", "usage")
good("-h lists them", "users -h", lambda o: "extend <customer> <days>" in o)

print("receipts, codes, tickets")
def receipt(kind, amount):
    return S.run("INSERT INTO transactions (user_id, amount, kind, status, plan_id, created_at, receipt_type)"
                 " VALUES (?, ?, ?, 'pending', NULL, ?, 'image/png')", (u["id"], amount, kind, now())).lastrowid


a, b = receipt("topup", 70000), receipt("topup", 1000)
good("those waiting are listed", "receipts", lambda o: "70,000" in o and "sara" in o)
good("one is approved", "receipts approve %d" % a)
check("  and pays into the wallet", one("SELECT wallet w FROM users")["w"] == 100000)
refused("twice is refused", "receipts approve %d" % a)
good("one is rejected", "receipts reject %d" % b, yes=True)
check("  and pays nothing", one("SELECT wallet w FROM users")["w"] == 100000 and
      one("SELECT status s FROM transactions WHERE id = ?", b)["s"] == "rejected")
c = one("SELECT * FROM discount_codes")
check("20% is a percentage, once each", (c["code"], c["kind"], c["value"], c["once"]) == ("SPRING", "percent", 20, 1), dict(c))
good("an amount in toman, for 5 days", "codes new CASH 15000 5 10")
c = one("SELECT * FROM discount_codes WHERE code = 'CASH'")
check("  is one", (c["kind"], c["value"], c["max_uses"]) == ("amount", 15000, 10) and c["expires_at"])
good("off", "codes off cash")
check("  is off", one("SELECT active a FROM discount_codes WHERE code = 'CASH'")["a"] == 0)
good("deleted", "codes delete CASH", yes=True)
good("the list", "codes", lambda o: "SPRING" in o and "CASH" not in o)
tid = S.run("INSERT INTO tickets (user_id, subject, status, created_at, updated_at) VALUES (?, ?, 'open', ?, ?)",
            (u["id"], "it is slow \x1b[31mred", now(), now())).lastrowid
S.run("INSERT INTO ticket_messages (ticket_id, from_admin, body, created_at) VALUES (?, 0, ?, ?)",
      (tid, "hello\x1b]0;evil\x07\nsecond line", now()))
out = good("a ticket is read", "tickets show %d" % tid, lambda o: "second line" in o)
check("  with nothing in it a terminal would obey", "\x1b" not in out and "\x07" not in out, repr(out))
good("and answered", ["tickets", "reply", str(tid), "try", "again", "now"])
check("  with every word", one("SELECT body b FROM ticket_messages WHERE from_admin = 1")["b"] == "try again now")
refused("an empty answer is refused", ["tickets", "reply", str(tid), " "])
good("and closed", "tickets close %d" % tid)
good("then no open one is left", "tickets", lambda o: "no open ticket" in o)

print("domains")
good("one through the exit", "routes add example.org")
check("  is a rule", one("SELECT 1 FROM custom_domains WHERE domain = 'example.org'") is not None)
good("one with its own DNS", "routes dns example.net 9.9.9.9 1.1.1.1")
check("  both of them", one("SELECT servers s FROM dns_forwards")["s"].split() == ["9.9.9.9", "1.1.1.1"]
      or "1.1.1.1" in one("SELECT servers s FROM dns_forwards")["s"])
good("one blocked", "routes block bad.example.com")
good("all are listed", "routes", lambda o: all(d in o for d in ("example.org", "example.net", "bad.example.com")))
good("and explained", "routes info www.example.net", lambda o: "9.9.9.9" in o and "example.net" in o)
refused("a name that is not one", ["routes", "add", "not a name!"])
for verb, name in (("del", "example.org"), ("undns", "example.net"), ("unblock", "bad.example.com")):
    good("  and off again: %s" % verb, "routes %s %s" % (verb, name))
check("nothing is left", not any(S.q("SELECT 1 FROM " + t) for t in ("custom_domains", "dns_forwards", "blocked_domains")))

print("what a template opens")
tid = one("SELECT id FROM templates WHERE name = 'Games only'")["id"]
G = lambda: S.template_groups(tid)
OFF = lambda: S.template_domains_off(tid)
cat = {s["key"]: s for s in admin.CATALOGUE}
good("the list, by a word", "templates services %d steam" % tid, lambda o: "steam.download" in o and "netflix" not in o)
good("everything off", "templates off %d all" % tid)
check("  is everything", not G(), G())
good("two services on", "templates on %d steam netflix" % tid)
check("  all their parts, and no other", G() == {(k, g["key"]) for k in ("steam", "netflix") for g in cat[k]["groups"]}
      and not OFF(), G())
good("a part of one off", "templates off %d steam.download" % tid)
check("  and only that", ("steam", "download") not in G() and ("steam", "main") in G() and any(k == "netflix" for k, _ in G()))
dom = cat["steam"]["groups"][0]["domains"][0]
good("one domain off", "templates off %d %s" % (tid, dom))
check("  the service stays without it", OFF() == {dom} and ("steam", "main") in G(), OFF())
good("another service on", "templates on %d spotify" % tid)
check("  leaves that domain off", OFF() == {dom}, OFF())
good("the domain on again", "templates on %d %s" % (tid, dom))
check("  leaves nothing off", not OFF(), OFF())
only = [g for g in cat["netflix"]["groups"]]
for g in only:
    for d in g["domains"]:
        do("templates off %d %s" % (tid, d))
check("a service with its last domain off is off, not all on", not any(k == "netflix" for k, _ in G()), G())
one_dom = cat["discord"]["groups"][0]["domains"][0]
good("a single domain of a service that is off", "templates on %d %s" % (tid, one_dom))
check("  brings only itself", ("discord", cat["discord"]["groups"][0]["key"]) in G()
      and OFF() == set(cat["discord"]["groups"][0]["domains"]) - {one_dom}, OFF())
good("a whole kind", "templates on %d games" % tid)
opt = {(s["key"], g["key"]) for s in admin.CATALOGUE for g in s["groups"] if g.get("opt_in")}
lock = {(s["key"], g["key"]) for s in admin.CATALOGUE for g in s["groups"] if g.get("locked")}
check("  has the games, and none of the risky ones", {("xbox", "online"), ("ea", "main")} <= G() and not G() & opt, G() & opt)
soft = sorted(opt - lock)[0]
refused("a risky one by name wants a yes", "templates on %d %s.%s" % ((tid,) + soft), "--yes")
good("no leaves it", "templates on %d %s.%s" % ((tid,) + soft), lambda o: "nothing was changed" in o, answers=["n"])
check("  off", soft not in G())
good("yes turns it on", "templates on %d %s.%s" % ((tid,) + soft), yes=True)
check("  on", soft in G())
hard = sorted(lock)[0]
refused("a locked one is refused, with why", "templates on %d %s.%s" % ((tid,) + hard), "never")
check("  and stays off", hard not in G())
was = G()
refused("a word that is nothing", "templates on %d steam nonsense" % tid, "nonsense")
check("  changes nothing at all", G() == was)
refused("the default template is not changed", "templates off 1 steam", "default")
S.run("INSERT INTO custom_domains (domain, added_at) VALUES ('own.example', ?)", (now(),))
S.run("INSERT INTO blocked_domains (domain, added_at, all_templates) VALUES ('stop.example', ?, 1)", (now(),))
good("a domain of your own, off here", "templates off %d own.example" % tid)
check("  is off, the rest and its blocks as they were", ("custom", "main") not in G() and G() == was - {("custom", "main")}
      and admin.rule_templates("blocked_domains", "stop.example")[0], G() ^ was)
good("and on", "templates on %d own.example" % tid)
check("  is on", ("custom", "main") in G())
S.run("DELETE FROM custom_domains")
S.run("DELETE FROM blocked_domains")
rc, out = do(["pick", "services", str(tid)])
check("the menu's list marks what is on", "[x] Steam" in out and "[ ] Netflix" in out and not PERSIAN.search(out), out[:600])

print("servers, vpn, bot, settings")
good("every server", "servers", lambda o: RELAY in o and EXIT in o)
good("a name with spaces", ["servers", "name", RELAY, "Tehran", "one"])
check("  is kept", admin.setting("server_name:" + RELAY) == "Tehran one")
good("a cap for this exit", "servers cap exit 1000")
check("  is kept", json.loads(admin.setting("cap:exit"))["gb"] == "1000")
good("and none", "servers cap exit 0")
check("  is none", not admin.setting("cap:exit"))
out = good("a fresh install line", "servers install " + RELAY, lambda o: "/join/" in o and "sudo bash" in o)
check("  which is this server's", json.loads(admin.setting("join:" + re.search(r"/join/(\S+)", out).group(1)))["ip"] == RELAY)
refused("a server that is not there", "servers logs 9.9.9.9", "no such server")
refused("the last relay is not taken off", "servers remove " + RELAY, yes=True)
good("the vpns, with their ports before anyone set them", "vpn", lambda o: "l2tp" in o and all(
    "%s %s" % (admin.ovpn_port(S, x), x) in o for x in ("udp", "tcp")) and "%s udp" % admin.wg_port() in o)
good("the wait for a silent server, before anyone set it", "settings", lambda o: "6 minutes" in o)
S.run("INSERT OR REPLACE INTO settings (key, value) VALUES ('wg_plans', '[\"1\"]')")
good("one on", "vpn on wireguard")
check("  its plans kept", admin.setting("wg_on") == "1" and admin.setting("wg_plans") == '["1"]')
good("and off", "vpn off wireguard", yes=True)
check("  is off", admin.setting("wg_on") == "0")
refused("IPsec without its key does not start", "vpn on l2tp", "key")
psk = "Shared-key_99"
typed[:] = [psk, psk]
good("with a key", "vpn set l2tp key", answers=[""])
check("  it is kept, not shown and not logged", admin.setting("l2tp_psk") == psk and psk not in out and psk not in "".join(
    str(tuple(r)) for r in S.q("SELECT * FROM admin_audit")))
refused("nor taken from the command line", "vpn set l2tp key abcdefgh", "history")
good("now it starts", "vpn on l2tp")
check("  is on, with IPsec", admin.setting("l2tp_on") == "1" and admin.setting("l2tp_ipsec") == "1")
typed[:] = [""]
good("an empty key makes one", "vpn set l2tp key", lambda o: admin.setting("l2tp_psk") in o, answers=[""])
check("  a good one", admin.L2TP_PSK_RE.fullmatch(admin.setting("l2tp_psk")) and admin.setting("l2tp_psk") != psk)
before = {r["key"]: r["value"] for r in S.q("SELECT * FROM settings WHERE key LIKE 'wg_%'")}
good("another port, while it is off", "vpn set wireguard port 51999", lambda o: "itself is off" in o)
after = {r["key"]: r["value"] for r in S.q("SELECT * FROM settings WHERE key LIKE 'wg_%'")}
check("  and nothing else is another", after["wg_port"] == "51999" and after["wg_on"] == "0"
      and after["wg_plans"] == before["wg_plans"] and admin.wg_list("wg_relays") is None and after["wg_self"] == "1"
      and after["wg_bind_ip"] == "1" and after["wg_name"] == "doctor-dns", after)
for f, v, k, want in (("mtu", "1380", "wg_mtu", "1380"), ("mtu", "off", "wg_mtu", ""), ("ips-per-day", "3", "wg_ips_per_day", "3"),
                      ("unused-days", "30", "wg_unused_days", "30"), ("self", "off", "wg_self", "0"),
                      ("endpoint", "domain", "wg_endpoint", "domain"), ("keepalive", "0", "wg_keepalive", "0")):
    good("%s %s" % (f, v), ["vpn", "set", "wireguard", f, v])
    check("  is kept", admin.setting(k) == want, admin.setting(k))
check("  and the port still is", admin.wg_port() == 51999)
refused("a port that is taken", "vpn set openvpn udp 51999")
refused("a port that is a word", "vpn set openvpn udp high", "number")
refused("both of OpenVPN's off", "vpn set openvpn udp off", "") if do("vpn set openvpn tcp off")[0] == 0 else check("tcp off", False)
check("  one is left", admin.ovpn_port(S, "tcp") == 0 and admin.ovpn_port(S, "udp") == 1194)
refused("a setting that is not one", "vpn set openvpn colour 3", "udp")
S.run("INSERT INTO plans (name, template_id, days, created_at) VALUES ('Silver', 1, 30, ?)", (now(),))
ids = {r["name"]: str(r["id"]) for r in S.q("SELECT * FROM plans")}
good("every plan", "vpn allow openvpn all")
check("  is no list", admin.wg_list("ovpn_plans") is None)
good("without one", "vpn deny openvpn Silver")
check("  is the others", admin.wg_list("ovpn_plans") == [ids["Gold"]], admin.wg_list("ovpn_plans"))
good("and with it", "vpn allow openvpn Silver")
check("  is both", set(admin.wg_list("ovpn_plans")) == set(ids.values()))
good("none", "vpn deny openvpn all")
check("  is none, not all", admin.wg_list("ovpn_plans") == [])
# The free trial is a plan like the others here. It used to be missing from the
# list, so choosing "only these" took the VPNs from everyone on it.
S.run("INSERT INTO plans (name, template_id, days, created_at, is_trial) VALUES ('Taste', 1, 1, ?, 1)", (now(),))
trial = str(one("SELECT id FROM plans WHERE name = 'Taste'")["id"])
for vpn, key, tab in (("wireguard", "wg", admin.wg_admin_page), ("openvpn", "ovpn", admin.ovpn_admin_page),
                      ("l2tp", "l2tp", admin.l2tp_admin_page)):
    was = admin.setting(key + "_plans")
    good("%s: every plan but one" % vpn, "vpn allow %s all" % vpn)
    do("vpn deny %s Silver" % vpn)
    check("  the free trial still has it", trial in admin.wg_list(key + "_plans"), admin.wg_list(key + "_plans"))
    good("  taken from the free trial", "vpn deny %s Taste" % vpn)
    check("  and it has not", trial not in admin.wg_list(key + "_plans"))
    good("  and given back", "vpn allow %s Taste" % vpn)
    check("  and it has", trial in admin.wg_list(key + "_plans"))
    html_ = tab("p")
    check("  its tab lists it, ticked and named as the trial",
          "name='plan' value='%s' checked" % trial in html_ and "تست رایگان</small>" in html_)
    S.run("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key + "_plans", was))
S.run("DELETE FROM plans WHERE id = ?", (int(trial),))
good("off a relay", "vpn relay-off openvpn " + RELAY)
check("  is on none", admin.wg_list("ovpn_relays") == [])
good("one in full", "vpn show openvpn", lambda o: "1194" in o and "none" in o)
good("and on it again", "vpn relay-on openvpn all")
check("  is everywhere", admin.wg_list("ovpn_relays") is None)
check("OpenVPN was never turned on by any of it", admin.setting("ovpn_on") == "0")
cols = {c[1]: ("10.9.9.9" if c[1] != "user_id" else u["id"]) for c in S.db.execute("PRAGMA table_info(l2tp_accounts)") if c[1] != "id"}
S.run("INSERT INTO l2tp_accounts (%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))), tuple(cols.values()))
refused("what customers already use wants a yes", "vpn set l2tp ipsec off", "--yes")
check("  and is as it was", admin.setting("l2tp_ipsec") == "1")
S.run("DELETE FROM plans WHERE name = 'Silver'")

refused("a bot that is not set up does not start", "bot on")
refused("nor has settings", "bot set language en", "setup")
refused("nor is set up in a script", "bot setup", "terminal")
TOKEN = "123456789:" + "A" * 35
shutil.copyfile(os.path.join(HERE, "..", "examples", "telegram-bot", "bot.py"), path("bot.py"))
asked_for = []
admin.bot_getme = lambda t, proxy="": asked_for.append(t) or ("ddtest_bot", None)
admin.bot_channel_check = lambda t, c, proxy="": ("My channel", None)
typed[:] = ["not a token"]
rc, out = do("bot setup", answers=["9876543", "", "", "", "", ""])
check("a wrong token is refused", rc != 0 and not os.path.exists(path("bot.env")), out)
typed[:] = [TOKEN]
out = good("it is set up, step by step", "bot setup", lambda o: "@ddtest_bot" in o, answers=["9876543", "Call us", "en", "off", "@mychan", ""])
env_ = admin.read_env(path("bot.env"))
check("  with all of it", (env_["BOT_TOKEN"], env_["ADMIN_IDS"], env_["SUPPORT_TEXT"], env_["BOT_LANG"], env_["PREMIUM_EMOJI"],
                           env_["JOIN_CHANNEL"]) == (TOKEN, "9876543", "Call us", "en", "0", "@mychan"), sorted(env_))
check("  and started", ("restart", "doctor-dns-bot") in units or any("restart" in x for x in units), units)
check("  its token neither shown nor logged", TOKEN not in out and TOKEN not in "".join(
    str(tuple(r)) for r in S.q("SELECT * FROM admin_audit")))
good("one setting changed", "bot set language fa")
now_ = admin.read_env(path("bot.env"))
check("  and nothing else", {k for k in env_ if env_[k] != now_[k]} == {"BOT_LANG"}, {k for k in env_ if env_[k] != now_[k]})
out = good("a proxy to Telegram", "bot set proxy socks5://me:hush-hush@127.0.0.1:2097")
check("  is kept, its password not shown", admin.read_env(path("bot.env"))["TELEGRAM_PROXY"] == "socks5://me:hush-hush@127.0.0.1:2097"
      and "hush" not in out and "hush" not in good("  nor by the bot's page", "bot", lambda o: "me:***@127.0.0.1:2097" in o)
      and "hush" not in "".join(str(tuple(r)) for r in S.q("SELECT * FROM admin_audit")))
good("another setting leaves it", "bot set language fa")
check("  as it was", "hush-hush" in admin.read_env(path("bot.env"))["TELEGRAM_PROXY"])
good("the proxy off", "bot set proxy none")
check("  is off", admin.read_env(path("bot.env"))["TELEGRAM_PROXY"] == "")
good("the channel off", "bot set channel none")
check("  is off", admin.read_env(path("bot.env"))["JOIN_CHANNEL"] == "")
good("a private channel, with its link", "bot set channel -1001234567 https://t.me/+AbCdEfGh12")
good("its settings are shown", "bot", lambda o: "-1001234567 https://t.me/+AbCdEfGh12" in o and TOKEN not in o)
typed[:] = [""]
good("set up again with nothing typed", "bot setup", answers=[""] * 6)
last = admin.read_env(path("bot.env"))
check("  changes nothing", last["BOT_TOKEN"] == TOKEN and last["JOIN_CHANNEL"] == "-1001234567" and last["BOT_LANG"] == "fa")
refused("nor sends a message to nobody known", "bot send everyone hi", "all")
good("a message to nobody is not sent", "bot send all hi there", lambda o: "0 customers" in o, yes=True)
good("the settings", "settings", lambda o: "telegram-required" in o)
good("one is switched", "settings set telegram-required on")
check("  is on", admin.setting("require_telegram") == "1")
refused("neither on nor off is refused", "settings set portal maybe", "on or off")
good("the DNS, two of them", ["settings", "set", "dns", "9.9.9.9", "1.1.1.1"])
check("  are kept", "9.9.9.9" in admin.setting("dns_upstream") and "1.1.1.1" in admin.setting("dns_upstream"))
good("the calendar", "settings set calendar jalali")
good("the customers' dates still read", "users", lambda o: "sara" in o)
good("an alert after", "settings set alert-after 9")
refused("a setting that is not one", "settings set colour red", "one of")
good("the statistics", "stats", lambda o: "4.0 GB" in o and "steam" in o and "70,000" in o)

print("admins, and the log")
S.run("INSERT INTO admins (username, password_hash, password_salt, perms, own_only, created_at)"
      " VALUES ('reza', 'x', 'y', '[\"users\"]', 0, ?)", (now(),))
good("they are listed", "admins", lambda o: "reza" in o and "users" in o)
good("one off", "admins off reza", yes=True)
check("  is off", one("SELECT disabled d FROM admins")["d"] == 1)
good("and on", "admins on reza")
good("deleted", "admins delete reza", yes=True)
good("the log says what was done here", "admins log terminal", lambda o: "admin-delete" in o and "admin-disable" in o)
rows = S.q("SELECT * FROM admin_audit WHERE who = 'terminal'")
check("a refusal is in it as one", any(r["action"] == "wallet-adjust" and r["result"] == "fail" for r in rows))
check("no password is in it", pw not in "".join(str(tuple(r)) for r in rows))
good("a customer deleted for good", "users delete sara", yes=True)
check("  is gone", one("SELECT 1 FROM users") is None)
good("then the plan too", "plans delete Gold", yes=True)

print("the menu's lists")
S.run("INSERT INTO users (username, first_name, created_at, status) VALUES ('a|b\tc', 'x', ?, 'active')", (now(),))
for kind in ("users", "plans", "receipts", "tickets", "codes", "templates", "admins", "custom_domains", "dns_forwards",
             "blocked_domains", "servers", "relays", "exits", "vpn"):
    rc, out = do(["pick", kind])
    check("%s: three columns, no bar in them" % kind, rc == 0 and "|" not in out and all(
        l.count("\t") == 2 and l.split("\t")[1] for l in out.splitlines()), out)
S.run("INSERT INTO plans (name, template_id, days, created_at) VALUES ('Last', 1, 30, ?)", (now(),))
for kind in ("own_templates", "bot_fields", "vpn_plans wireguard", "vpn_relays l2tp", "vpn_fields l2tp", "vpn_fields openvpn"):
    rc, out = do(["pick"] + kind.split())
    check("%s: three columns" % kind, rc == 0 and out and "|" not in out and admin.setting("l2tp_psk") not in out and all(
        l.count("\t") == 2 for l in out.splitlines()), out)
refused("no other table", "pick settings")
check("nothing was said in Persian", not said_persian, said_persian[:4])

print("on its own")
with open(path("shim"), "w", encoding="utf-8") as fh:
    fh.write(open(os.path.join(T, "smartdns-admin"), encoding="utf-8").read().replace(
        '\nif __name__ == "__main__"', "\n%s\nif __name__ == \"__main__\"" % "\n".join(
            "%s = %r" % kv for kv in WHERE.items())))
env = dict(os.environ, SMARTDNS_ADMIN_BIN=path("shim"), SMARTDNS_DB=db, PYTHONUTF8="1")
r = subprocess.run([sys.executable, os.path.join(T, "smartdns-manage"), "servers"], capture_output=True,
                   text=True, encoding="utf-8", env=env)
check("it loads the panel's code by itself", r.returncode == 0 and RELAY in r.stdout, r.stdout + r.stderr)
r = subprocess.run([sys.executable, os.path.join(T, "smartdns-manage"), "users"], capture_output=True,
                   text=True, encoding="utf-8", env=dict(env, SMARTDNS_DB=path("none.db")))
check("where there is no panel it says so", r.returncode == 1 and "no panel here" in r.stderr
      and not os.path.exists(path("none.db")), r.stderr)

print("d-dns knows all of it")
menu = open(os.path.join(T, "d-dns"), encoding="utf-8").read()
for group, verbs in M.COMMANDS.items():
    check("%s: the command, its completion" % group, 'do_%s() { need exit; smartdns-manage %s "$@"; }' % (group, group) in menu
          and '%s) words="%s" ;;' % (group, " ".join(verbs)) in menu)
used = set(re.findall(r'(?:run|switch "[^"]*"|asked "[^"]*"|confirmed "[^"]*"|on_one \w+ "[^"]*"|'
                      r'on_two \w+ "[^"]*" \w+ "[^"]*") (%s) ([a-z][a-z-]*)' % "|".join(M.COMMANDS), menu))
used |= {("users", v) for v in re.search(r"local who do=\(([^)]*)\)", menu).group(1).split()}
used |= {("tickets", v) for v in re.search(r"local which do=\(([^)]*)\)", menu).group(1).split()}
check("what the menu runs exists", all(v in M.COMMANDS[g] or (g, v) in (("receipts", "all"), ("tickets", "all"))
                                       for g, v in used), [x for x in used if x[1] not in M.COMMANDS[x[0]]])
left = {(g, v) for g, vs in M.COMMANDS.items() for v in vs} - used - {("servers", "add"), ("stats", "show"), ("ai", "models")}
used |= {("templates", "on"), ("templates", "off")} if "templates on off" in menu else set()
used |= {("vpn", v) for v in ("allow", "deny", "relay-on", "relay-off") if re.search(r'" vpn .*\b%s\b' % v, menu)}
used |= {(g, "set") for g in ("vpn", "bot") if '" %s set "$' % g in menu}
left -= used
check("and nothing it can do is missing from the menu", not left, left)
kinds = set(re.findall(r'(?:from_list|on_one|on_two) ([a-z_]+) "', menu)) | set(re.findall(r'on_two \w+ "[^"]*" (\w+) "', menu))
check("every list the menu opens is one", len(kinds) > 10 and all(do(["pick", k])[0] == 0 for k in kinds - {"services", "vpn_plans", "vpn_relays", "vpn_fields"}), kinds)

S.db.close()
shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
