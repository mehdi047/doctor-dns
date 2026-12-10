#!/usr/bin/env python3
"""Getting started: a new panel's steps to its first sale.

What has to hold: the owner's home page lists what a new panel needs - name
and logo, payment details, a plan, a trial, a relay, the bot, a customer -
each ticked from what the panel already holds, the first one not done lit
with a button to its page; the card goes when all is done or when it is
closed, and the settings bring it back; an empty plans page offers plans to
start from, which one click makes as real plans.
"""
import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
import types
import urllib.parse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []
for m in ("fcntl", "pwd", "grp", "resource", "termios"):
    sys.modules.setdefault(m, types.ModuleType(m))


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, rel):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, rel)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tmp = tempfile.mkdtemp()
panel = load("panel", "templates/smartdns-panel")
panel.print = lambda *a, **k: None
admin = load("admin", "templates/smartdns-admin")
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.STORE = admin.Store(db)
admin.CFG = {"ADMIN_PATH": "p"}
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
open(admin.PANEL_ENV, "w").write("RELAY_IP=198.51.100.1\n")
admin.one_server = lambda: False
admin.REQ = types.SimpleNamespace(admin=None, viewing=None)


class Rec:
    headers = {}

    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [v] for k, v in form.items()})
    return r.to


print("the steps")
card = admin.onboarding_card("p")
check("a new panel: every step, none done, the first lit with a button to its page",
      "۰ از ۷" in card.replace("0 از 7", "۰ از ۷") or "0 از 7" in card)
check("  the name and logo first, with its button",
      "onb-now" in card and "href='/p/site'>انجام بده" in card and card.count("onb-s ") == 7)
admin.put_setting("site_brand", "سرویس من")
admin.put_setting("pay_text", "کارت 6037...")
card = admin.onboarding_card("p")
check("each ticks itself from what the panel holds; the next is the plan",
      card.count("onb-done") == 2 and "href='/p/plans'>انجام بده" in card)

print("plans to start from")
tid = store.one("SELECT id FROM templates ORDER BY id LIMIT 1")
if not tid:
    cols = [c["name"] for c in store.q("PRAGMA table_info(templates)")]
    store.run("INSERT INTO templates (name, is_default%s) VALUES ('کامل', 1%s)"
              % (", created_at" if "created_at" in cols else "",
                 ", '2026-01-01'" if "created_at" in cols else ""))
    tid = store.one("SELECT id FROM templates ORDER BY id LIMIT 1")
tid = tid["id"]
presets = admin.plan_presets("p", tid)
check("an empty plans page offers a few, each a form for the usual save",
      presets.count("action='/p/plan-save'") == len(admin.PLAN_PRESETS)
      and "name='trial' value='1'" in presets)
form = dict(urllib.parse.parse_qsl(
    "id=0&name=%D9%85%D8%A7%D9%87%D8%A7%D9%86%D9%87&template_id=" + str(tid)
    + "&days=30&quota_gb=30&price=120000&devices=1&speed_mb=0"))
got = act("plan-save", **form)
plan = store.one("SELECT * FROM plans WHERE name = 'ماهانه'")
check("  one click makes a real plan", got.startswith("plans?m=") and not got.startswith("plans?m=!")
      and plan and plan["days"] == 30 and plan["price"] == 120000, got)
card = admin.onboarding_card("p")
check("  and the plan step is ticked", card.count("onb-done") == 3)

print("closing it")
check("closed, it is gone; the settings bring it back",
      act("onboarding-hide").startswith("?m=") and admin.onboarding_card("p") == ""
      and act("onboarding-hide", show="1").startswith("?m=") and admin.onboarding_card("p"))
src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("on the owner's home page only, and a way back in the settings",
      "out.insert(0, onboarding_card(CFG[\"ADMIN_PATH\"]))" in src
      and "if seller() is None and is_owner():" in src and "name='show' value='1'" in src)
store.run("INSERT INTO plans (name, days, quota_bytes, price, template_id, active, is_trial,"
          " created_at) VALUES ('تست', 1, 1000000000, 0, ?, 1, 1, '2026-01-01')", (tid,))
admin.put_setting("bot_username", "mybot")
store.create_user(9, "ali", "علی")
admin.ever_reported = lambda h: True
check("all done: the card goes by itself", admin.onboarding_card("p") == "")

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
