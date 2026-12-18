#!/usr/bin/env python3
"""Two admin API calls bots sell with: more days, more gigabytes.

#19  POST /admin/users/{id}/extend  {"days": 3}  - days on the current end;
     the allowance untouched; an ended account only with "revive"; a monthly
     plan's reset moves with it; the "ending soon" notice due again.
#25  POST /admin/users/{id}/quota   {"gb": 10}   - gigabytes on the current
     allowance; an account over it is active again at once; refused for an
     unlimited or ended account.
Both: a suspended account stays suspended, an Idempotency-Key never adds
twice, the customer's bot is told, and only an admin key may call them.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []
GB = 1024 ** 3


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(HERE, "..", path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
panel.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
panel.BotAPI.store = store
panel.BotAPI.relays = ("198.51.100.4",)
api = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=api.serve_forever, daemon=True).start()
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('ربات', ?, 'admin', ?)",
          (panel.token_hash("dd_admin"), panel.now()))
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('فروش', ?, 'bot', ?)",
          (panel.token_hash("dd_bot"), panel.now()))


def call(path, payload, key="dd_admin", idem=None):
    req = urllib.request.Request("http://127.0.0.1:%d/api/v1%s" % (api.server_address[1], path),
                                 data=json.dumps(payload).encode(), method="POST")
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Content-Type", "application/json")
    if idem:
        req.add_header("Idempotency-Key", idem)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def user(uid):
    return store.one("SELECT * FROM users WHERE id = ?", (uid,))


def account(name, **cols):
    uid = store.create_user(abs(hash(name)) % 10 ** 9, name, name)["id"]
    if cols:
        store.run("UPDATE users SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in cols),
                  tuple(cols.values()) + (uid,))
    return uid


now = datetime.now(timezone.utc)
iso = lambda d: d.isoformat(timespec="seconds")

print("#19 extend")
a = account("ali", status="active", expires_at=iso(now + timedelta(days=10)), quota_bytes=50 * GB,
            used_bytes=5 * GB, warned=panel.WARNED_EXPIRING | 1, quota_mode="monthly",
            quota_reset_at=iso(now + timedelta(days=4)))
code, body = call("/admin/users/%d/extend" % a, {"days": 3, "note": "جبران قطعی"})
u = user(a)
end = panel.parse_ts(u["expires_at"])
check("three days on the current end, not from now",
      code == 200 and abs((end - (now + timedelta(days=13))).total_seconds()) < 5, body)
check("  the allowance and usage untouched", u["quota_bytes"] == 50 * GB and u["used_bytes"] == 5 * GB)
check("  the monthly reset moved with it",
      abs((panel.parse_ts(u["quota_reset_at"]) - (now + timedelta(days=7))).total_seconds()) < 5)
check("  the ending-soon notice due again, the usage warnings left",
      not (u["warned"] & panel.WARNED_EXPIRING) and u["warned"] & 1)
check("  the answer the requesters' bots read",
      body.get("days") == 3 and body.get("revived") is False and body.get("expires_at") == u["expires_at"]
      and body.get("message") and body.get("user"))
code, body = call("/admin/users/%d/extend" % a, {"days": 0})
check("  1 to 90 days only", code == 400 and call("/admin/users/%d/extend" % a, {"days": 91})[0] == 400)
before = user(a)["expires_at"]
call("/admin/users/%d/extend" % a, {"days": 2}, idem="pay-123")
code, body = call("/admin/users/%d/extend" % a, {"days": 2}, idem="pay-123")
check("an Idempotency-Key never adds twice",
      code == 200 and abs((panel.parse_ts(user(a)["expires_at"]) - panel.parse_ts(before)).days) == 2)
b = account("bita", status="expired", expires_at=iso(now - timedelta(days=2)), quota_bytes=50 * GB)
code, body = call("/admin/users/%d/extend" % b, {"days": 3})
check("an ended account: 409 expired without revive", code == 409 and body.get("error") == "expired", body)
code, body = call("/admin/users/%d/extend" % b, {"days": 3, "revive": True})
u = user(b)
check("  with revive, N days from now and active again",
      code == 200 and body.get("revived") is True and u["status"] == "active"
      and abs((panel.parse_ts(u["expires_at"]) - (now + timedelta(days=3))).total_seconds()) < 5, body)
c = account("cyrus", status="suspended", expires_at=iso(now + timedelta(days=5)), quota_bytes=GB)
call("/admin/users/%d/extend" % c, {"days": 4})
check("a suspended account stays suspended", user(c)["status"] == "suspended")
d = account("dana", status="active", expires_at=None, quota_bytes=GB)
check("an account with no end: 409 no_end", call("/admin/users/%d/extend" % d, {"days": 1})[1].get("error") == "no_end")
check("only an admin key may call it", call("/admin/users/%d/extend" % a, {"days": 1}, key="dd_bot")[0] in (401, 403, 404))

print("#25 quota")
e = account("elham", status="over_quota", expires_at=iso(now + timedelta(days=20)), quota_bytes=10 * GB,
            used_bytes=10 * GB, warned=1 | 2)
code, body = call("/admin/users/%d/quota" % e, {"gb": 5, "note": "بستهٔ حجم اضافه"})
u = user(e)
check("five gigabytes on the current allowance", code == 200 and u["quota_bytes"] == 15 * GB, body)
check("  over it before, some left now: active again at once",
      body.get("reactivated") is True and u["status"] == "active")
check("  the usage warnings due again", not (u["warned"] & 3))
check("  days and usage untouched", u["used_bytes"] == 10 * GB and u["expires_at"] == user(e)["expires_at"])
check("  the answer the requesters' bots read",
      body.get("gb") == 5 and body.get("quota_bytes") == 15 * GB and body.get("used_bytes") == 10 * GB
      and body.get("message") and body.get("user"))
check("1 to 1000 GB only", call("/admin/users/%d/quota" % e, {"gb": 1001})[0] == 400)
f = account("farid", status="active", expires_at=iso(now + timedelta(days=5)), quota_bytes=0)
check("an unlimited account: 409 unlimited", call("/admin/users/%d/quota" % f, {"gb": 1})[1].get("error") == "unlimited")
g = account("gol", status="expired", expires_at=iso(now - timedelta(days=1)), quota_bytes=GB)
check("an ended account: 409 expired", call("/admin/users/%d/quota" % g, {"gb": 1})[1].get("error") == "expired")
h = account("hadi", status="suspended", expires_at=iso(now + timedelta(days=5)), quota_bytes=GB, used_bytes=2 * GB)
call("/admin/users/%d/quota" % h, {"gb": 3})
check("a suspended account stays suspended", user(h)["status"] == "suspended")
before = user(e)["quota_bytes"]
call("/admin/users/%d/quota" % e, {"gb": 2}, idem="pack-9")
call("/admin/users/%d/quota" % e, {"gb": 2}, idem="pack-9")
check("an Idempotency-Key never adds twice", user(e)["quota_bytes"] == before + 2 * GB)

print("the customer's bot is told")
store.run("UPDATE users SET telegram_id = 777 WHERE id = ?", (a,))
store.run("UPDATE api_tokens SET webhook_url = 'http://127.0.0.1:9/x', webhook_secret = 's'")
call("/admin/users/%d/extend" % a, {"days": 1})
call("/admin/users/%d/quota" % a, {"gb": 1})
events = [r["event"] for r in store.q("SELECT event FROM webhook_outbox")]
check("plan.extended and plan.quota_added go to its bot",
      "plan.extended" in events and "plan.quota_added" in events, events)
doc = open(os.path.join(HERE, "..", "docs", "bot-api.md"), encoding="utf-8").read()
check("both are in the API's documentation",
      "POST /admin/users/{id}/extend" in doc and "POST /admin/users/{id}/quota" in doc
      and "plan.extended" in doc and "plan.quota_added" in doc)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
