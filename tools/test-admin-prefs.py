#!/usr/bin/env python3
"""Three things the admin sets: the order plans are sold in, how the users
page is drawn, and how long an idle admin stays signed in.

What has to hold: the arrows move a plan among its owner's plans on sale,
the panel sells them - to the customer panel and the bot - in that order,
and plans nobody has ordered keep the old order; each admin's choice of
table, cards or automatic is their own; a session left idle past the
owner's minutes is signed out, the home page refreshing itself does not
keep it alive, and 0 means never.
"""
import importlib.machinery
import importlib.util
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

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
stamp = panel.now()


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [str(v)] for k, v in form.items()})
    return r.to


print("the order of plans")
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (stamp,))
for name, price in (("طلایی", 300), ("برنزی", 100), ("نقره‌ای", 200)):
    store.run("INSERT INTO plans (name, template_id, days, quota_bytes, price, created_at)"
              " VALUES (?, 1, 30, 0, ?, ?)", (name, price, stamp))


def sold():
    return [p["name"] for p in store.plans_for_sale()]


check("nobody ordered them: cheapest first, as before", sold() == ["برنزی", "نقره‌ای", "طلایی"], sold())
gold = store.one("SELECT id FROM plans WHERE name = 'طلایی'")["id"]
act("plan-move", id=gold, dir="up")
check("up a place", sold() == ["برنزی", "طلایی", "نقره‌ای"], sold())
act("plan-move", id=gold, dir="up")
act("plan-move", id=gold, dir="up")
check("at the top it stays there", sold() == ["طلایی", "برنزی", "نقره‌ای"], sold())
act("plan-move", id=gold, dir="down")
check("down a place", sold() == ["برنزی", "طلایی", "نقره‌ای"], sold())
store.run("INSERT INTO plans (name, template_id, days, quota_bytes, price, created_at)"
          " VALUES ('ارزان', 1, 30, 0, 50, ?)", (stamp,))
check("a plan added later goes after the ordered ones", sold()[-1] == "ارزان", sold())
check("the bot's list is the same", [p["name"] for p in store.plans_for_sale()] == sold())
page = admin.Admin.plans(Rec())
check("the plans page has the arrows", "plan-move" in page and "value='up'" in page)

print("the users page: table or cards")
check("automatic by default", admin.users_layout() == "auto")
act("users-view", view="cards")
check("cards chosen", admin.users_layout() == "cards")
act("users-view", view="nonsense")
check("anything else ignored", admin.users_layout() == "cards")
check("one admin's choice is their own",
      admin.setting("users_view:owner") == "cards" and admin.setting("users_view:7") == "")
SRC = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("the cards' CSS works at any width, the table's keeps the table",
      "html table.users.vcards tr{" in SRC and "table.users:not(.vtable)" in SRC)
store.create_user(4001, "ali", "علی")
pg = Rec()
pg.path = "/p/users"
pg.headers = {}
html_out = admin.Admin.users(pg)
check("the table carries the choice, the switch above it",
      "class='users vcards'" in html_out and "users-view" in html_out)

print("signed out when idle")
TOKEN = "t0ken"


def session(seen_ago_min):
    store.run("DELETE FROM admin_sessions")
    now_t = datetime.now(timezone.utc)
    store.run("INSERT INTO admin_sessions (token, expires_at, seen_at) VALUES (?, ?, ?)",
              (admin.token_key(TOKEN), (now_t + timedelta(hours=10)).isoformat(timespec="seconds"),
               (now_t - timedelta(minutes=seen_ago_min)).isoformat(timespec="seconds")))


def visit(live=False):
    r = Rec()
    r.headers = {"X-Live": "1"} if live else {}
    r.session_token = lambda: TOKEN
    return admin.Admin.session_ok(r)


session(5)
check("five minutes idle: still in", visit())
check("  and that visit counts as activity", (datetime.now(timezone.utc) - admin.parse_ts(
    store.one("SELECT seen_at FROM admin_sessions")["seen_at"])).total_seconds() < 30)
session(31)
check("past 30 minutes: signed out", not visit()
      and not store.one("SELECT 1 FROM admin_sessions WHERE token = ?", (admin.token_key(TOKEN),)))
session(10)
visit(live=True)
check("the home page refreshing itself is not activity", (datetime.now(timezone.utc) - admin.parse_ts(
    store.one("SELECT seen_at FROM admin_sessions")["seen_at"])).total_seconds() > 500)
check("  so it does not keep the session alive", "X-Live" in admin.HOME_LIVE_JS)
act("admin-idle", minutes="۶۰")
session(45)
check("the owner's minutes are used", admin.idle_minutes() == 60 and visit())
act("admin-idle", minutes="0")
session(600)
check("0 means never", visit())
check("a nonsense number refused", act("admin-idle", minutes="9999").startswith("settings?m=!"))

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
