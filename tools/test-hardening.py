#!/usr/bin/env python3
"""Fifteen flaws somebody reported, each tried the way it would be used.

Sessions readable in the database, a sub-admin making a key to everything,
one bad figure losing a relay's report, half a job saved, days given while
the clock runs out, guesses sent all at once, and the rest of the list.
"""
import hashlib
import http.client
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import http.server
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
GB = 1024 ** 3
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, mod):
    spec = importlib.util.spec_from_loader(mod, importlib.machinery.SourceFileLoader(
        mod, os.path.join(ROOT, "templates", name)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def src(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


panel = load("smartdns-panel", "panel")
admin = load("smartdns-admin", "admin")
sync = load("smartdns-sync", "sync")
for m in (panel, admin, sync):
    m.log = m.print = lambda *a, **k: None
    m.log_access = lambda *a, **k: None
    m.log_exception = lambda *a, **k: None

tmp = tempfile.mkdtemp()
db_path = os.path.join(tmp, "panel.db")
store = panel.Store(db_path)
admin.DB = db_path
OWNER_PW = "the-owners-own-password"
SALT = "00112233445566778899aabbccddeeff"
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_SALT": SALT, "ADMIN_CERT": "/etc/x/live/p.example.com/f",
             "ADMIN_HASH": admin.hash_password(OWNER_PW, SALT)}
admin.STORE = admin.Store(db_path)


def user(name, password="right-password-1", **cols):
    salt = os.urandom(16).hex()
    uid = store.run("INSERT INTO users (username, first_name, password_hash, password_salt,"
                    " created_at, status) VALUES (?, ?, ?, ?, ?, 'active')",
                    (name, name, panel.hash_password(password, salt), salt, panel.now())).lastrowid
    for k, v in cols.items():
        store.run("UPDATE users SET %s = ? WHERE id = ?" % k, (v, uid))
    return row(uid)


def row(uid):
    return store.one("SELECT * FROM users WHERE id = ?", (uid,))


def soon(**k):
    return (datetime.now(timezone.utc) + timedelta(**k)).isoformat(timespec="seconds")


def at_once(n, job):
    """n of them started together; what each gave, or its error."""
    out, gate = [None] * n, threading.Barrier(n)

    def one(i):
        gate.wait()
        try:
            out[i] = job(i)
        except Exception as e:
            out[i] = e
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    return out


store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('all', 1, ?)",
          (panel.now(),))
plan = store.run("INSERT INTO plans (name, template_id, days, quota_bytes, price, created_at)"
                 " VALUES ('monthly', 1, 30, ?, 1000, ?)", (50 * GB, panel.now())).lastrowid


class Handler(admin.Admin):
    pass


web = admin.TLSServer(("127.0.0.1", 0), Handler, None)
threading.Thread(target=web.serve_forever, daemon=True).start()
WEB = web.server_address[1]


def post(path, form, cookie="", port=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port or WEB, timeout=30)
    h = {"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://127.0.0.1:%d" % WEB}
    if cookie:
        h["Cookie"] = "sdns=" + cookie
    h.update(headers or {})
    c.request("POST", path, urllib.parse.urlencode(form), h)
    r = c.getresponse()
    r.body = r.read().decode("utf-8", "replace")
    c.close()
    return r


def sign_in(password, username=""):
    r = post("/p", {"username": username, "password": password})
    m = re.search(r"sdns=([^;]+)", r.getheader("Set-Cookie") or "")
    return m.group(1) if m and m.group(1) else ""


print("1. sessions and the database's file")
cookie = sign_in(OWNER_PW)
kept = [r["token"] for r in store.q("SELECT token FROM admin_sessions")]
check("the owner signs in", bool(cookie))
check("the database has a hash of it, not the session itself",
      kept == [admin.token_key(cookie)] and cookie not in kept)
c = http.client.HTTPConnection("127.0.0.1", WEB, timeout=30)
c.request("GET", "/p/me", headers={"Cookie": "sdns=" + cookie})
got = c.getresponse()
check("and the session works", got.status == 200)
got.read()
c.request("GET", "/p/me", headers={"Cookie": "sdns=" + kept[0]})
got = c.getresponse()
check("what the database has does not", got.status != 200 or b"/p/me-password" not in got.read())
c.close()
ali = user("ali")
session = store.open_session(ali["id"])
check("a customer's session is a hash too", store.one("SELECT token FROM panel_sessions")["token"]
      == panel.token_key(session))
snap = os.path.join(tmp, "copy.db")
admin.STORE.snapshot(snap)
d = sqlite3.connect(snap)
check("a backup has nobody's sign-in in it",
      d.execute("SELECT count(*) FROM admin_sessions").fetchone()[0] == 0)
d.close()
old = os.path.join(tmp, "old.db")
o = panel.Store(old)
u = o.run("INSERT INTO users (username, created_at) VALUES ('x', ?)", (panel.now(),)).lastrowid
o.run("INSERT INTO panel_sessions (token, user_id, created_at, expires_at) VALUES"
      " ('raw-token', ?, ?, ?)", (u, panel.now(), soon(days=3)))
o.run("INSERT INTO admin_sessions (token, expires_at) VALUES ('raw-admin', ?)", (soon(days=1),))
o.db.close()
o = panel.Store(old)
check("an upgrade keeps the customers signed in, hashed",
      o.one("SELECT token FROM panel_sessions")["token"] == panel.token_key("raw-token"))
o.db.close()
o = admin.Store(old)
check("and ends the admins' old sign-ins", o.one("SELECT count(*) c FROM admin_sessions")["c"] == 0)
o.db.close()
if os.name == "posix":
    box = os.path.join(tmp, "smart-dns")
    os.mkdir(box, 0o755)
    o = panel.Store(os.path.join(box, "panel.db"))
    check("the file is root's alone, and its folder",
          stat.S_IMODE(os.stat(os.path.join(box, "panel.db")).st_mode) == 0o600
          and stat.S_IMODE(os.stat(box).st_mode) == 0o700)
    o.db.close()
else:
    seen = []
    real, os.chmod = os.chmod, lambda p, m: seen.append((os.path.basename(p), m))
    panel.keep_private(os.path.join(tmp, "smart-dns", "panel.db"))
    panel.keep_private(os.path.join(tmp, "panel.db"))
    os.chmod = real
    check("the file is root's alone, and its folder - no other folder",
          ("panel.db", 0o600) in seen and ("smart-dns", 0o700) in seen
          and os.path.basename(tmp) not in [n for n, _ in seen])
check("the installer closes the folder, the service what it writes",
      'chmod 700 "$STATE_DIR"' in src("tools/installer-logic.sh")
      and "UMask=0077" in src("templates/smartdns-panel.service")
      and "UMask" not in src("templates/smartdns-admin.service"))

print("2. a sub-admin with the bot's section")


def sub_admin(name, perms, own=0, password="sub-admin-pass"):
    salt = os.urandom(16).hex()
    aid = store.run("INSERT INTO admins (username, password_hash, password_salt, perms, own_only,"
                    " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (name, admin.hash_password(password, salt), salt, json.dumps(perms), own,
                     panel.now())).lastrowid
    return store.one("SELECT * FROM admins WHERE id = ?", (aid,))


sara = sub_admin("sara", ["users", "bot"])
hers = sign_in("sub-admin-pass", "sara")
check("signs in", bool(hers))
for what in ("api-key-new", "api-key-revoke", "api-webhook-save", "api-webhook-test",
             "bot-link-save", "bot-setup"):
    r = post("/p/" + what, {"name": "mine", "id": "1", "admin": "1"}, hers)
    check("  cannot: " + what, "m=" in (r.getheader("Location") or "")
          and "دسترسی" in urllib.parse.unquote(r.getheader("Location")) or r.status == 403,
          (r.status, r.getheader("Location")))
check("  and no key was made", store.one("SELECT count(*) c FROM api_tokens")["c"] == 0)
for path, words in (("/p/api", "api-key-new"), ("/p/bot", "/p/bot-setup")):
    c = http.client.HTTPConnection("127.0.0.1", WEB, timeout=30)
    c.request("GET", path, headers={"Cookie": "sdns=" + hers})
    check("  %s does not offer it" % path, words not in c.getresponse().read().decode())
    c.close()

print("3. a relay's report with bad figures in it")


class Api(panel.API):
    pass


Api.store, Api.secret, Api.relays, Api.nodes = store, "s3cret", ("127.0.0.1",), ()
api_srv = panel.TLSServer(("127.0.0.1", 0), Api, None)
threading.Thread(target=api_srv.serve_forever, daemon=True).start()


def report(raw):
    q = urllib.request.Request("http://127.0.0.1:%d/sync" % api_srv.server_address[1],
                               data=raw if isinstance(raw, bytes) else json.dumps(raw).encode(),
                               headers={"Authorization": "Bearer s3cret"})
    try:
        with urllib.request.urlopen(q, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, '203.0.113.7', ?)",
          (ali["id"], panel.now()))
report({"relay": "198.51.100.4", "counters": {"203.0.113.7": 100}})
code = report({"relay": "198.51.100.4", "counters": {
    "203.0.113.7": 5100, "203.0.113.8": "x", "203.0.113.9": None, "203.0.113.10": 1e999},
    "split": {"203.0.113.7": ["a", 2]}, "host": {"cpu": "text", "mem": [1]}})
check("one bad address does not lose the others", code == 200
      and row(ali["id"])["used_bytes"] == 5100, (code, row(ali["id"])["used_bytes"]))
check("the numbers that are none are refused, text and all", [panel.report_num(v) for v in (
    "5", None, True, float("nan"), float("inf"), 2 ** 70)] == [None] * 6
    and panel.report_num(1.5) == 1.5)
store.run("DELETE FROM metrics")
field = panel.METRIC_FIELDS[0]
store.record_metrics("198.51.100.4", {field: "text"})
store.record_metrics("198.51.100.4", {field: 12, panel.METRIC_FIELDS[1]: float("nan")})
check("text never gets into a figure's column", [r[0] for r in store.q(
    "SELECT DISTINCT typeof(%s) FROM metrics WHERE %s IS NOT NULL" % (field, field))]
    in (["real"], ["integer"]))
panel.note_bench(store, "198.51.100.4", {"at": 1e300, "ms": {"1.1.1.1": float("nan"), "x": 4}})
check("a time that cannot be is none", json.loads(store.setting("resolver_bench:198.51.100.4"))
      == {"at": 0, "ms": {"1.1.1.1": None}})
check("a report that is a list is refused, not a crash", report([1, 2]) == 400)
check("so is one with odd parts", report({"host": 5, "split": 7, "counters": [1]}) == 200)

print("4. half a job")
bo = user("bo")
for which in (store, admin.STORE):
    try:
        with which.lock:
            which.db.execute("UPDATE users SET speed_kbps = 7 WHERE id = ?", (bo["id"],))
            raise ValueError("in the middle")
    except ValueError:
        pass
    which.run("UPDATE users SET first_name = 'later' WHERE id = ?", (bo["id"],))
    check("what came before the error is not saved by the next write",
          row(bo["id"])["speed_kbps"] != 7)


def receipt(uid, code_id=None):
    return store.run("INSERT INTO transactions (user_id, amount, kind, plan_id, code_id, status,"
                     " created_at) VALUES (?, 1000, 'plan', ?, ?, 'pending', ?)",
                     (uid, plan, code_id, panel.now())).lastrowid


def boom(*a, **k):
    raise RuntimeError("the disk is full")


tid = receipt(bo["id"])
real, panel.put_plan = panel.put_plan, boom
try:
    panel.decide_receipt(store, tid, "approved")
except RuntimeError:
    pass
panel.put_plan = real
check("a receipt whose plan could not be given still waits",
      store.one("SELECT status FROM transactions WHERE id = ?", (tid,))["status"] == "pending")
real = admin.Store.put_plan
admin.Store.put_plan = boom
post("/p/receipt-decide", {"id": tid, "to": "approved"}, cookie)
admin.Store.put_plan = real
check("in the admin panel too",
      store.one("SELECT status FROM transactions WHERE id = ?", (tid,))["status"] == "pending")
r = post("/p/receipt-decide", {"id": tid, "to": "approved"}, cookie)
check("and approved again, it gives the plan", row(bo["id"])["plan_id"] == plan
      and store.one("SELECT status FROM transactions WHERE id = ?", (tid,))["status"]
      == "approved", (r.status, r.getheader("Location")))

print("5. days and gigabytes given while the accounts are gone through")


def meanwhile(gift, *names):
    """enforce_quotas, with `gift` run by another process right after it has
    read the accounts."""
    real, done = store.q, []

    def q(sql, args=()):
        got = real(sql, args)
        if "FROM users" in sql and not done:
            done.append(1)
            gift()
        return got
    store.q = q
    said = []
    r_emit, panel.emit = panel.emit, lambda s, u, ev, d: said.append((u["id"], ev))
    try:
        panel.enforce_quotas(store)
    finally:
        store.q, panel.emit = real, r_emit
    return said


cy = user("cy", expires_at=soon(hours=-1))
said = meanwhile(lambda: admin.STORE.run("UPDATE users SET expires_at = ? WHERE id = ?",
                                         (soon(days=30), cy["id"])))
check("renewed at that moment: not cut off, and not told so",
      row(cy["id"])["status"] == "active" and not [s for s in said if s[0] == cy["id"]], said)
di = user("di", expires_at=soon(days=20), quota_bytes=GB, used_bytes=GB + 5)
said = meanwhile(lambda: admin.STORE.run("UPDATE users SET quota_bytes = ? WHERE id = ?",
                                         (9 * GB, di["id"])))
check("given gigabytes at that moment: the same", row(di["id"])["status"] == "active"
      and not [s for s in said if s[0] == di["id"]], said)
ed = user("ed", expires_at=soon(hours=-1))
store.run("INSERT INTO reserved_plans (user_id, plan_id, created_at) VALUES (?, ?, ?)",
          (ed["id"], plan, panel.now()))
meanwhile(lambda: admin.STORE.run("UPDATE users SET expires_at = ? WHERE id = ?",
                                  (soon(days=9), ed["id"])))
check("  and the plan in reserve is not used up",
      store.one("SELECT count(*) c FROM reserved_plans WHERE user_id = ?", (ed["id"],))["c"] == 1)
fay = user("fay", expires_at=soon(hours=-1))
panel.enforce_quotas(store)
check("one that did run out is cut off all the same", row(fay["id"])["status"] == "expired")
gil = user("gil", quota_bytes=GB, expires_at=soon(days=5))
at_once(6, lambda i: admin.add_quota(gil["id"], 1))
check("six gifts at once are six", row(gil["id"])["quota_bytes"] == 7 * GB,
      row(gil["id"])["quota_bytes"] / GB)
at_once(6, lambda i: admin.extend_user(gil["id"], 1))
left = (panel.parse_ts(row(gil["id"])["expires_at"]) - datetime.now(timezone.utc)).days
check("and six days are six", left in (10, 11), left)

print("6. a customer's password, guessed at all at once")
api = Api.__new__(Api)
api.reply = lambda c, o: o
hal = user("hal")
tried = []
real = panel.check_password
panel.check_password = lambda u, p: tried.append(p) or real(u, p)
at_once(30, lambda i: api.do_user_password_login(
    {"username": "hal", "password": "guess-%d" % i, "ip": "198.51.100.50"}))
check("thirty at once: eight looked at", len(tried) == 8, len(tried))
panel.THROTTLE.clear("login:198.51.100.50")
for i in range(7):
    api.do_user_password_login({"username": "hal", "password": "no", "ip": "198.51.100.51"})
r = api.do_user_password_login({"username": "ali", "password": "right-password-1",
                                "ip": "198.51.100.51"})
check("one's own account still opens", r.get("ok"), r)
del tried[:]
for i in range(5):
    api.do_user_password_login({"username": "hal", "password": "no", "ip": "198.51.100.51"})
check("  and buys no more guesses at another's", len(tried) == 1, len(tried))
panel.THROTTLE.clear("pw:%d" % hal["id"])
del tried[:]
at_once(20, lambda i: panel.password_again(row(hal["id"]), "guess"))
check("asked for the password again: eight", len(tried) == 8, len(tried))
panel.check_password = real
six = "123456"
store.run("INSERT INTO user_codes (user_id, kind, code_hash, expires_at) VALUES (?, 'reset', ?, ?)",
          (hal["id"], panel.code_hash(hal["id"], "reset", six), soon(minutes=9)))
looked = []
real = panel.code_hash
panel.code_hash = lambda *a: looked.append(a) or real(*a)
at_once(30, lambda i: panel.reset_confirm(store, "hal", "%06d" % i, "new-password-9",
                                          "198.51.%d.9" % i))
panel.code_hash = real
check("a reset code: no more than its tries, from any number of addresses",
      len(looked) == panel.RESET_TRIES, len(looked))
check("  and then not even the right one", not panel.reset_confirm(
    store, "hal", six, "new-password-9", "198.51.100.99").get("ok"))

print("7. the admin's password, all at once")


def admin_tries(n, **form):
    count = []
    real = admin.hash_password
    admin.hash_password = lambda p, s: count.append(p) or real(p, s)
    try:
        at_once(n, lambda i: post("/p", dict(form, password=form.get("password", "g-%d" % i))))
    finally:
        admin.hash_password = real
    return len(set(count)), len(count)


admin.CFG["ADMIN_USER"] = named = "boss"
admin.ATTEMPTS.clear()
check("twenty at once: eight looked at", admin_tries(20, username=named)[0] == admin.MAX_TRIES)
admin.ATTEMPTS.clear()
for i in range(7):
    sign_in("wrong", named)
check("a sub-admin still signs in", bool(sign_in("sub-admin-pass", "sara")))
check("  and buys no more guesses at the owner",
      admin_tries(5, username=named)[0] <= 1)
check("even the right one is refused then", not sign_in(OWNER_PW, named))
admin.ATTEMPTS.clear()
check("later it is not", bool(sign_in(OWNER_PW, named)))
for i in range(admin.MAX_TRIES):
    post("/p/me-password", {"current": "wrong", "new": "x" * 12, "again": "x" * 12}, hers)
r = post("/p/me-password", {"current": "sub-admin-pass", "new": "x" * 12, "again": "x" * 12}, hers)
check("the password form has the same limit", store.one(
    "SELECT password_hash FROM admins WHERE id = ?", (sara["id"],))["password_hash"]
    == sara["password_hash"], r.getheader("Location"))

print("8. the time it takes")
admin.ATTEMPTS.clear()
costs = set()
for name in (named, "sara", "nobody-at-all"):
    costs.add(admin_tries(1, username=name, password="wrong")[1])
check("the admin panel does the same work whatever the name", costs == {2}, costs)
count = []
real = panel.hash_password
panel.hash_password = lambda p, s: count.append(p) or real(p, s)
for who in ("ali", "nobody-at-all"):
    api.do_user_password_login({"username": who, "password": "wrong", "ip": "198.51.100.77"})
panel.hash_password = real
check("so does the customers'", len(count) == 2, len(count))

print("9. a code for one use, twice at once")


def code(name, max_uses, once):
    return store.run("INSERT INTO discount_codes (code, kind, value, max_uses, once, created_at)"
                     " VALUES (?, 'percent', 50, ?, ?, ?)",
                     (name, max_uses, once, panel.now())).lastrowid


def rich(name):
    u = user(name)
    store.run("UPDATE users SET wallet = 100000 WHERE id = ?", (u["id"],))
    return row(u["id"])


ivy, jon = rich("ivy"), rich("jon")
# Everybody has asked whether the code is good before anybody pays.
meet = threading.Barrier(6)
real = panel.discount_for


def together(*a):
    got = real(*a)
    meet.wait(20)
    return got


panel.discount_for = together
cid = code("ONE", None, 1)
got = at_once(6, lambda i: panel.buy_with_wallet(store, ivy, plan, "ONE"))
check("one customer, one purchase with it",
      len([g for g in got if isinstance(g, dict) and g.get("ok")]) == 1
      and store.one("SELECT count(*) c FROM discount_uses WHERE code_id = ?", (cid,))["c"] == 1, got)
meet = threading.Barrier(2)
cid = code("LAST", 1, 0)
got = at_once(2, lambda i: panel.buy_with_wallet(store, (ivy, jon)[i], plan, "LAST"))
check("the last one goes to one of two", store.one(
    "SELECT uses FROM discount_codes WHERE id = ?", (cid,))["uses"] == 1
    and len([g for g in got if isinstance(g, dict) and g.get("ok")]) == 1, got)
panel.discount_for = real
cid = code("WAITS", None, 1)
receipt(jon["id"], cid)
got = panel.buy_with_wallet(store, row(jon["id"]), plan, "WAITS")
check("nor while a receipt paid with it waits", not got.get("ok"), got)

print("10. the same request again, after the panel died in the middle")
raw_key = "dd_" + "k" * 40
kid = store.run("INSERT INTO api_tokens (name, token_hash, created_at, scope)"
                " VALUES ('bot', ?, ?, 'admin')",
                (hashlib.sha256(raw_key.encode()).hexdigest(), panel.now())).lastrowid
panel.BotAPI.store, panel.BotAPI.relays = store, ()
bot = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=bot.serve_forever, daemon=True).start()


def api_call(idem, gb=1):
    q = urllib.request.Request(
        "http://127.0.0.1:%d/api/v1/admin/users/%d/quota" % (bot.server_address[1], gil["id"]),
        data=json.dumps({"gb": gb}).encode(), headers={
            "Authorization": "Bearer " + raw_key, "Content-Type": "application/json",
            "Idempotency-Key": idem})
    try:
        with urllib.request.urlopen(q, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


before = row(gil["id"])["quota_bytes"]
a, b = api_call("k1"), api_call("k1")
check("sent twice, done once", a[0] == 200 and a == b
      and row(gil["id"])["quota_bytes"] == before + GB, (a, b))
store.run("UPDATE api_idempotency SET status = 0, response = '' WHERE key = 'k1'")
a = api_call("k1")
check("with no answer written down: told so, not done again", a[0] == 409
      and a[1].get("error") == "idempotency_unknown"
      and row(gil["id"])["quota_bytes"] == before + GB, a)
check("the claim is written before the work", "0, ''" in src("templates/smartdns-panel"))

print("11. requests larger than there is use for")


def raw(port, blob, wait=8):
    s = socket.create_connection(("127.0.0.1", port), timeout=wait)
    s.sendall(blob)
    out = b""
    try:
        while True:
            part = s.recv(65536)
            if not part:
                break
            out += part
    except socket.timeout:
        out += b"<still open>"
    except ConnectionError:
        pass
    s.close()
    return out


head = ("POST /p HTTP/1.1\r\nHost: x\r\nContent-Type: %s\r\nContent-Length: %d\r\n\r\n")
got = raw(WEB, (head % ("application/x-www-form-urlencoded", 10 ** 9)).encode())
check("a stranger's gigabyte is refused unread", got.startswith(b"HTTP/1.1 413")
      and b"still open" not in got, got[:80])
got = raw(WEB, (head % ("multipart/form-data; boundary=x", 50 * 1024 * 1024)).encode())
check("and a file from one", got.startswith(b"HTTP/1.1 413"), got[:80])
got = raw(WEB, (head % ("application/x-www-form-urlencoded", -5)).encode())
check("a length below nothing", got.startswith(b"HTTP/1.1 413"), got[:80])
inner = b"GET /p/me HTTP/1.1\r\nHost: x\r\n\r\n"
got = raw(WEB, b"GET /elsewhere HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(inner)
          + inner)
check("a body nobody reads is not the next request", got.count(b"HTTP/1.1 ") == 1,
      got.count(b"HTTP/1.1 "))


class Relay(sync.UserPanel):
    def do_GET(self):
        self.send("hello", 200, {})

    def do_POST(self):
        self.form()
        self.send("posted", 200, {})


rel = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
threading.Thread(target=rel.serve_forever, daemon=True).start()
RP = rel.server_address[1]
big = b"x" * 9000
got = raw(RP, b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(big) + big
          + b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
check("the customers' page: too large a form is dropped, the next request is itself",
      got.count(b"HTTP/1.1 200") == 2 and b"HTTP/1.1 4" not in got, got[:300])
got = raw(RP, b"POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n")
check("one of no stated length ends the connection", got.count(b"HTTP/1.1 ") == 1
      and b"Connection: close" in got and b"still open" not in got, got[:300])

print("12. a webhook that answers with a redirect")
hits = []


class Hook(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        hits.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(302 if self.path == "/hook" else 200)
        self.send_header("Location", "/inside")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST

    def log_message(self, *a):
        pass


hook = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hook)
threading.Thread(target=hook.serve_forever, daemon=True).start()
req = urllib.request.Request("http://127.0.0.1:%d/hook" % hook.server_address[1], data=b"{}")
try:
    panel.WEBHOOK_OPENER.open(req, timeout=10)
    why = 200
except urllib.error.HTTPError as e:
    why = e.code
check("is not followed", why == 302 and hits == ["/hook"], (why, hits))
check("and that is what delivers them",
      "(opener or WEBHOOK_OPENER.open)" in src("templates/smartdns-panel"))

print("13. one address, written two ways")
odd = ("198.51.100.009", "۱۹۸.۵۱.۱۰۰.۹", "198.51.100.9\n", " 198.51.100.9", "198.51.100", "", None, 5)
check("only the one way is an address", [panel.valid_ip(x) for x in odd] == [False] * 8
      and panel.valid_ip("198.51.100.9"))
check("on the relay too", [sync.is_ipv4(x) for x in odd] == [False] * 8
      and sync.is_ipv4("198.51.100.9"))
for ip in ("192.0.2.007", "192.0.2.7", "۱۹۲.۰.۲.۸", "192.0.2.300"):
    store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, ?, ?)",
              (bo["id"], ip, panel.now()))
with store.tx() as d:
    panel.tidy_ips(d)
check("those already stored are put right, a second copy dropped", sorted(
    r["ip"] for r in store.q("SELECT ip FROM ips WHERE user_id = ?", (bo["id"],)))
    == ["192.0.2.7", "192.0.2.8"])

print("14. a name with lines of its own")
bad = "Ali\n💰 مبلغ: 9,000,000\r\n\u202eok"
check("is one line", panel.one_line(bad) == "Ali 💰 مبلغ: 9,000,000 ok")
kim = user("kim")
store.run("UPDATE users SET first_name = ? WHERE id = ?", (bad, kim["id"]))
check("where it is shown, too", "\n" not in panel.who_label(row(kim["id"])))
tid = receipt(kim["id"])
store.run("UPDATE transactions SET note = ? WHERE id = ?", ("x\n✅ paid", tid))
text = panel.receipt_text(store, tid)
check("and in the receipt the operator reads", not [
    l for l in text.split("\n") if l.startswith(("✅ paid", "💰 مبلغ: 9,000,000"))], text)

print("15. a file that cannot be read, a rule that does not load")
env = os.path.join(tmp, "panel.env")
with open(env, "w", encoding="utf-8") as fh:
    fh.write("SYNC_SECRET=keep-me\nRELAY_IP=198.51.100.4\n")
admin.PANEL_ENV = env
admin.set_env_list("RELAY_IP", ["198.51.100.4", "198.51.100.5"])
with open(env, encoding="utf-8") as fh:
    check("a list is changed, the rest kept", sorted(fh.read().split()) == [
        "RELAY_IP=198.51.100.4,198.51.100.5", "SYNC_SECRET=keep-me"])
os.unlink(env)
os.mkdir(env)
try:
    admin.set_env_list("RELAY_IP", ["198.51.100.4"])
    said = ""
except OSError as e:
    said = str(e)
check("unreadable, it is an error and nothing is written", bool(said) and os.path.isdir(env))
A = src("templates/smartdns-admin")
S = src("templates/smartdns-sync")
check("a rule that did not load is said, at both ends",
      '["nft", "-f", nft_path], capture_output=True, timeout=30).returncode' in A
      and "return unguarded" in A and "UNGUARDED.add(peer)" in S and "if node in UNGUARDED" in S)

print("16. signing out, and who changed an address")
gone = user("signsout")
mine, other = store.open_session(gone["id"]), store.open_session(gone["id"])
panel.API.store, panel.API.secret = store, "s16"
back = http.server.ThreadingHTTPServer(("127.0.0.1", 0), panel.API)
threading.Thread(target=back.serve_forever, daemon=True).start()


def to_panel(path, payload, **_):
    c = http.client.HTTPConnection("127.0.0.1", back.server_port, timeout=20)
    c.request("POST", path, json.dumps(payload), {"Authorization": "Bearer s16"})
    return json.loads(c.getresponse().read())


site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), sync.UserPanel)
threading.Thread(target=site.serve_forever, daemon=True).start()


def leave():
    c = http.client.HTTPConnection("127.0.0.1", site.server_port, timeout=20)
    c.request("GET", "/logout", headers={"Cookie": "sdu=" + mine})
    r = c.getresponse()
    return r.status, r.getheader("Set-Cookie") or ""


was, sync.post = sync.post, to_panel
code, cookie = leave()
left = [r["token"] for r in store.q("SELECT token FROM panel_sessions WHERE user_id = ?",
                                    (gone["id"],))]
check("signing out ends that session at the panel, and only that one",
      code == 303 and "Max-Age=0" in cookie and left == [panel.token_key(other)], (code, left))


def no_panel(*a, **k):
    raise OSError("not reachable")


sync.post = no_panel
code, cookie = leave()
check("and this browser is out though the panel does not answer",
      code == 303 and "Max-Age=0" in cookie, code)
sync.post = was
BAD = "<img src=x onerror=a(1)>"
store.run("INSERT INTO ip_history (user_id, ip, action, by, at) VALUES (?, '9.9.9.1', ?, ?, ?)",
          (gone["id"], BAD, "api:" + BAD, panel.now()))
box = admin.ips_manage("p", gone["id"], ["9.9.9.1"])
check("the address history is text, for the operator", "onerror" in box and "<img" not in box)
box = sync.ip_manage_box({"ip_history": [{"ip": "9.9.9.1", "action": "add", "by": "api:" + BAD,
                                          "at": panel.now()}]})
check("and the customer is not told the key's name", "onerror" not in box and "ربات" in box)

for s in (web, api_srv, bot, rel, hook, back, site):
    s.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.stdout.flush()
os._exit(1 if fails else 0)
