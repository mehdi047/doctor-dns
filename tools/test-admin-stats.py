#!/usr/bin/env python3
"""The admin panel's "stats and reports" page.

What has to hold: online now and the day's peak, customers online in each
hour, the games carried, refused and failed (named by the panel's own code,
as the bot's API names them), the ten who used the most, plans sold and the
money paid in - a purchase from the wallet not counted twice - and one
customer's activity on its own page. A reseller does not get the page.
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
          ((" - " + str(detail)[:600]) if detail and not cond else ""))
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
admin.PANEL_MOD[0] = panel
admin.CATALOGUE = [{"key": "cod", "label": "Call of Duty", "groups": [
    {"key": "main", "label": "همه", "domains": ["callofduty.com"]}]},
    {"key": "custom", "label": "دلخواه", "groups": [{"key": "main", "label": "همه", "domains": []}]}]
admin.GAMES = []

now = datetime.now(timezone.utc)
stamp = now.isoformat(timespec="seconds")
day = panel.usage_buckets(now)["1d"]
GB = 1024 ** 3

a = store.create_user(3001, "ali", "علی")["id"]
b = store.create_user(3002, "reza", "رضا")["id"]
store.run("UPDATE users SET last_seen = ?, last_server = 'tehran' WHERE id = ?", (stamp, a))
store.run("UPDATE users SET status = 'active', expires_at = ? WHERE id = ?",
          ((now + timedelta(days=2)).isoformat(timespec="seconds"), b))
# Ali online for two five-minute marks in this hour, Reza in one.
hour = panel.usage_buckets(now)["5m"][:13]
for uid, mins in ((a, ("00", "05")), (b, ("00",))):
    for mm in mins:
        store.run("INSERT INTO online_5m (user_id, bucket) VALUES (?, ?)", (uid, hour + ":" + mm))
for uid, svc, verdict, n in ((a, "cod/main", "ok", 7), (b, "cod/main", "ok", 2),
                             (b, "cod/main", "sni_denied", 3), (a, "cod/main", "exit_failed", 1)):
    store.run("INSERT INTO usage_verdict (user_id, day, service, verdict, conns, bytes, last_at)"
              " VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, day, svc, verdict, n, n * 1000, stamp))
store.run("INSERT INTO usage (user_id, grain, bucket, up, down) VALUES (?, '1d', ?, ?, ?)",
          (a, day, GB, 4 * GB))
store.run("INSERT INTO usage (user_id, grain, bucket, up, down) VALUES (?, '1d', ?, ?, ?)",
          (b, day, 0, GB))
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (stamp,))
store.run("INSERT INTO plans (name, template_id, days, quota_bytes, price, created_at)"
          " VALUES ('ماهانه', 1, 30, ?, 200000, ?)", (50 * GB, stamp))
plan = store.one("SELECT id FROM plans")["id"]
for uid, amount, kind, rtype, pid in ((a, 200000, "card", "image/jpeg", plan),
                                      (b, 300000, "topup", "image/jpeg", None),
                                      (b, 200000, "wallet", None, plan),
                                      (b, 50000, "device", None, None)):
    store.run("INSERT INTO transactions (user_id, amount, kind, receipt_type, status, created_at,"
              " decided_at, plan_id) VALUES (?, ?, ?, ?, 'approved', ?, ?, ?)",
              (uid, amount, kind, rtype, stamp, stamp, pid))

print("the page")
page = admin.stats_page("/p/stats")
check("online now and the day's peak", "آنلاین الان" in page and "اوج امروز" in page)
check("  the peak is the two customers at once",
      store.one("SELECT peak FROM online_peak WHERE day = ?", (day,))["peak"] == 2)
hours = dict(admin.stats_online_hours(day))
check("customers online in each hour", hours[hour[11:13]] == 2 and len(hours) == 24, hours)
check("games carried, refused and failed, named",
      "Call of Duty" in page and "رد شده از رله" in page and "به سرور خارج نرسید" in page)
check("the ten who used the most, the most first",
      [r["id"] for r in admin.stats_top_users()] == [a, b])
money = admin.stats_revenue()
check("plans sold, by card and from the wallet",
      len(money) == 1 and money[0]["n"] == 2 and money[0]["total"] == 400000, [dict(r) for r in money])
check("money paid in: the card and the top-up, not the wallet's spending",
      admin.stats_received() == 500000, admin.stats_received())
check("  shown as such", "500,000" in page and "ماهانه" in page)
check("expiring in three days counted, linked to the list",
      admin.stats_expiring() == 1 and "users?expiring=3" in page)
check("a chart of the hours", "class='sbars'" in page)

print("one customer")
card = admin.stats_page("/p/stats?u=%d" % a)
check("their activity: online, the week, the games",
      "آنلاین" in card and "هفت روز اخیر" in card and "Call of Duty" in card, card[:300])
check("an unknown customer", "پیدا نشد" in admin.stats_page("/p/stats?u=99999"))

home = admin.stats_home_card("p")
check("a card on the home page", "500,000" in home and "/p/stats" in home)

print("who sees it")
check("its own permission", ("stats", "آمار و گزارش") in admin.ADMIN_SECTIONS
      and admin.PAGE_SECTION["stats"] == "stats")
check("not for a reseller", "stats" not in admin.RESELLER_SECTIONS)

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
