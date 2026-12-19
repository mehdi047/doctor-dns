#!/usr/bin/env python3
"""Days and gigabytes from the admin panel - one account, or everybody.

What has to hold: the users page adds days, or gigabytes, to one account the
way the bot API's extend and quota calls do (#19, #25) - ranges, an ended
account only with "revive", an unlimited one refused, a message for the
customer's bot - and two buttons do it for every account working now, after
an outage, leaving out the suspended, the ended and, for gigabytes, the
unlimited.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
for m in (panel, admin):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
GB = 1024 ** 3
stamp = datetime.now(timezone.utc)


def iso(t):
    return t.isoformat(timespec="seconds")


def account(tg, status="active", days=10, quota=50, used=0):
    uid = store.create_user(tg, "u%d" % tg, "کاربر")["id"]
    store.run("UPDATE users SET status = ?, expires_at = ?, quota_bytes = ?, used_bytes = ?,"
              " warned = 7 WHERE id = ?",
              (status, iso(stamp + timedelta(days=days)) if days is not None else None,
               quota * GB, used * GB, uid))
    return uid


def row(uid):
    return admin.STORE.one("SELECT * FROM users WHERE id = ?", (uid,))


# A bot with a webhook, so the customer's message is queued.
store.run("INSERT INTO api_tokens (name, token_hash, created_at, webhook_url, webhook_secret)"
          " VALUES ('bot', 'h', ?, 'https://bot.example/hook', 's')", (iso(stamp),))


def events(uid, name):
    return [json.loads(r["payload"]) for r in admin.STORE.q(
        "SELECT payload FROM webhook_outbox WHERE event = ?", (name,))
        if json.loads(r["payload"])["user_id"] == uid]


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [str(v)] for k, v in form.items()})
    return r.to


print("one account: days")
a = account(1001)
said = act("user-extend", id=a, days=3, note="جبران قطعی")
check("three days on its end", abs((admin.parse_ts(row(a)["expires_at"])
                                             - (stamp + timedelta(days=13))).total_seconds()) < 5,
      said)
check("  said to the admin, and the expiry warning is due again",
      not said.startswith("users?m=!") and row(a)["warned"] & 4 == 0)
ev = events(a, "plan.extended")
check("  and the customer's bot is told, with the reason",
      len(ev) == 1 and ev[0]["data"]["days"] == 3 and "جبران قطعی" in ev[0]["data"]["text"])
check("out of range is refused", act("user-extend", id=a, days=91).startswith("users?m=!")
      and act("user-extend", id=a, days=0).startswith("users?m=!"))
check("Persian digits are read", not act("user-extend", id=a, days="۲").startswith("users?m=!"))
gone = account(1002, status="expired", days=-2)
check("an ended account is refused without revive",
      act("user-extend", id=gone, days=5).startswith("users?m=!") and row(gone)["status"] == "expired")
act("user-extend", id=gone, days=5, revive=1)
check("  and with it is active again, five days from now",
      row(gone)["status"] == "active"
      and abs((admin.parse_ts(row(gone)["expires_at"]) - (stamp + timedelta(days=5))).total_seconds()) < 5)

print("one account: gigabytes")
over = account(1003, status="over_quota", quota=20, used=20)
act("user-quota", id=over, gb=10, note="بستهٔ اضافه")
check("ten gigabytes on the allowance, and over it no more",
      row(over)["quota_bytes"] == 30 * GB and row(over)["status"] == "active")
check("  the customer's bot is told", len(events(over, "plan.quota_added")) == 1)
free = account(1004, quota=0)
check("an unlimited account is refused", act("user-quota", id=free, gb=5).startswith("users?m=!"))
check("out of range is refused", act("user-quota", id=over, gb=1001).startswith("users?m=!"))

print("everybody at once")
held = account(1005, status="suspended")
before = {u: row(u)["expires_at"] for u in (a, gone, over, free, held)}
said = act("users-extend-all", days=2, note="قطعی دیروز")
check("every account working now gets the days",
      all(admin.parse_ts(row(u)["expires_at"]) - admin.parse_ts(before[u]) == timedelta(days=2)
          for u in (a, gone, over, free)), said)
check("  not a suspended one", row(held)["expires_at"] == before[held])
q_before = {u: row(u)["quota_bytes"] for u in (a, over, free, held)}
act("users-quota-all", gb=5)
check("gigabytes to every working account with an allowance",
      row(a)["quota_bytes"] == q_before[a] + 5 * GB and row(over)["quota_bytes"] == q_before[over] + 5 * GB)
check("  not the unlimited, not the suspended",
      row(free)["quota_bytes"] == 0 and row(held)["quota_bytes"] == q_before[held])
check("out of range is refused for everybody too",
      act("users-extend-all", days=100).startswith("users?m=!")
      and act("users-quota-all", gb=0).startswith("users?m=!"))

print("the page")
check("the plan drawer has both forms for an account with an allowance",
      "user-extend" in admin.more_cell(row(a)) and "user-quota" in admin.more_cell(row(a)))
check("  and no gigabytes for an unlimited one", "user-quota" not in admin.more_cell(row(free)))
card = admin.compensation_card("p")
check("the users page has the two buttons, with how many each reaches",
      "users-extend-all" in card and "users-quota-all" in card and "(4)" in card)
src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("a reseller does not get the buttons for everybody",
      "if seller() is None:\n                out.append(compensation_card(" in src
      and '"users-extend-all": "users"' in src)

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
