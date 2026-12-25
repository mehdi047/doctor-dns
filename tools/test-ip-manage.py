#!/usr/bin/env python3
"""A customer's registered addresses: managed by them and by the admin, with
a history of what happened.

What has to hold: the customer can take an address off or swap it, a new
one held to the admin's daily limit; the admin can add, swap and delete for
any account with no limit; another account's address is refused either way;
every change - and an older address making way - is written to the history,
with who did it, and the history is shown to both.
"""
import importlib.machinery
import importlib.util
import os
import shutil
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
sync = load("templates/smartdns-sync", "sync")
for m in (panel, admin, sync):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_USER": "boss"}
admin.STORE = admin.Store(db)

a = store.create_user(2001, "ali", "علی")["id"]
b = store.create_user(2002, "reza", "رضا")["id"]
store.run("UPDATE users SET max_ips = 2 WHERE id IN (?, ?)", (a, b))


def ips(uid):
    return [r["ip"] for r in store.q("SELECT ip FROM ips WHERE user_id = ? AND wg = 0"
                                     " ORDER BY added_at, id", (uid,))]


def history(uid):
    return [(h["action"], h["ip"], h["by"]) for h in panel.ip_history(store, uid, 50)]


print("the customer")
panel.register_ip(store, a, "5.1.1.1", limited=True)
check("an address registered is in the history, by the customer",
      ("add", "5.1.1.1", "customer") in history(a))
res = panel.change_ip(store, a, "5.1.1.1", "5.1.1.2", "customer", limited=True)
check("swapped for another", res["ok"] and ips(a) == ["5.1.1.2"], res)
check("  the history has both", ("add", "5.1.1.2", "customer") in history(a)
      and ("remove", "5.1.1.1", "customer") in history(a))
panel.register_ip(store, b, "5.9.9.9")
check("another account's address is refused",
      not panel.change_ip(store, a, "5.1.1.2", "5.9.9.9", "customer")["ok"] and ips(a) == ["5.1.1.2"])
check("an address not on the account cannot be swapped or removed",
      not panel.change_ip(store, a, "5.7.7.7", "5.1.1.3", "customer")["ok"]
      and not panel.remove_ip(store, a, "5.7.7.7", "customer")["ok"])
store.set_setting("ip_changes_per_day", "2")
check("a new one is held to the daily limit",
      not panel.change_ip(store, a, "5.1.1.2", "5.1.1.4", "customer", limited=True)["ok"])
check("removing one", panel.remove_ip(store, a, "5.1.1.2", "customer")["ok"] and ips(a) == [])
panel.register_ip(store, b, "5.9.9.8")
panel.register_ip(store, b, "5.9.9.7")
check("past the devices the oldest makes way, and that is written too",
      ips(b) == ["5.9.9.8", "5.9.9.7"] and ("replaced", "5.9.9.9", "customer") in history(b))

print("the admin")


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(**form):
    r = Rec()
    admin.Admin.action(r, "user-ip", {k: [str(v)] for k, v in form.items()})
    return r.to


said = act(id=a, what="add", new="5.2.2.1")
check("adds, past the customer's daily limit", ips(a) == ["5.2.2.1"], said)
check("  written as by this admin", ("add", "5.2.2.1", "admin:boss") in history(a))
act(id=a, what="change", ip="5.2.2.1", new="5.2.2.2")
check("swaps", ips(a) == ["5.2.2.2"] and ("remove", "5.2.2.1", "admin:boss") in history(a))
check("refuses another account's address",
      act(id=a, what="add", new="5.9.9.8").startswith("users?m=!") and ips(a) == ["5.2.2.2"])
check("refuses what is not an address", act(id=a, what="add", new="5.2.2").startswith("users?m=!"))
act(id=a, what="del", ip="5.2.2.2")
check("deletes", ips(a) == [] and ("remove", "5.2.2.2", "admin:boss") in history(a))
store.run("UPDATE users SET max_ips = 1 WHERE id = ?", (b,))
with admin.STORE.lock:
    admin.set_devices(admin.STORE.db, b, 1)
    admin.STORE.db.commit()
check("fewer devices: the address let go is written as the service's",
      len(ips(b)) == 1 and any(x[0] == "replaced" and x[2] == "system" for x in history(b)))

print("what each sees")
cell = admin.ips_manage("p", a, ips(a))
check("the admin's drawer has the add form and the history",
      "value='add'" in cell and "تاریخچهٔ آی‌پی‌ها" in cell and "ادمین boss" in cell)
cell_b = admin.ips_manage("p", b, ips(b))
check("  and a swap and delete for each address", "value='change'" in cell_b and "value='del'" in cell_b)
info = {"ip_list": [{"ip": "5.9.9.7"}], "ip_history": panel.ip_history(store, b, 20)}
box = sync.ip_manage_box(info)
check("the customer's page has delete and swap for each address, and the history",
      "/remove-ip" in box and "/change-ip" in box and "تاریخچهٔ آی‌پی‌ها" in box)
psrc = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
check("the panel answers both, and sends the history with the account",
      '"/user-ip-remove"' in psrc and '"/user-ip-change"' in psrc and '"ip_history": ip_history(' in psrc)
check("the bot API's add and remove are written as the bot's",
      'limited=True, by="bot")' in psrc and 'remove_ip(self.store, user["id"], ip, "bot")' in psrc)

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
