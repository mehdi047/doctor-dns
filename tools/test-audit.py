#!/usr/bin/env python3
"""The admin actions log: who did what, from where, and how it went.

Every action in the admin panel, each sign-in and failed one, and each call
an admin API key makes, with its result - done, refused with the panel's
message, not allowed, or an error. Passwords never in it. The owner's page
alone: filter by who, by result, by a word.
"""
import http.client
import importlib.machinery
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.parse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(HERE, "..", path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
admin.log = panel.log = lambda *a: None
panel.print = lambda *a, **k: None

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
store.ensure_default_template([])
SECRET = "adminpath"
SALT = "b2" * 16
admin.CFG = {"ADMIN_PATH": SECRET, "ADMIN_SALT": SALT, "ADMIN_PORT": "0",
             "ADMIN_HASH": admin.hash_password("owner-pw-1", SALT)}
admin.CFG["ADMIN_USER"] = "mehdi"
admin.CONFIG = os.path.join(tmp, "admin.env")
admin.STORE = admin.Store(db)
admin.CATALOGUE = []
srv = admin.make_admin_server(None, 0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


class Browser:
    def __init__(self):
        self.cookie = ""

    def go(self, method, path, form=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        headers = dict(FORM) if form is not None else {}
        if self.cookie:
            headers["Cookie"] = self.cookie
        c.request(method, "/%s/%s" % (SECRET, path),
                  body=urllib.parse.urlencode(form, doseq=True) if form is not None else None,
                  headers=headers)
        r = c.getresponse()
        body = r.read().decode("utf-8", "replace")
        m = re.search(r"sdns=([^;]*)", r.getheader("Set-Cookie") or "")
        if m:
            self.cookie = "sdns=" + m.group(1)
        loc = urllib.parse.unquote(r.getheader("Location") or "")
        c.close()
        return r.status, loc, body

    def login(self, username, password):
        self.cookie = ""
        return self.go("POST", "", {"username": username, "password": password})

    def post(self, path, **form):
        return self.go("POST", path, form)

    def get(self, path=""):
        return self.go("GET", path)



print("what is written")
owner = Browser()
owner.login("mehdi", "owner-pw-1")
Browser().login("mehdi", "wrong-pass")
rows = admin.STORE.q("SELECT * FROM admin_audit ORDER BY id")
check("a sign-in, and a failed one", [(r["action"], r["result"], r["who"]) for r in rows]
      == [("login", "ok", "mehdi"), ("login", "fail", "mehdi")], str([dict(r) for r in rows]))
owner.post("admin-save", id="0", username="ali", password="ali-pw-123", perm=["users"],
           templates_mode="pick")
r = admin.STORE.one("SELECT * FROM admin_audit WHERE action = 'admin-save'")
check("an action: who, from where, what, done", r and r["who"] == "mehdi" and r["ip"] == "127.0.0.1"
      and r["result"] == "ok" and "username=ali" in r["detail"], str(dict(r) if r else None))
check("  the password never in it", "ali-pw-123" not in (r["detail"] or "")
      and "password=***" in r["detail"])
owner.post("admin-save", id="0", username="reza", password="short")
r = admin.STORE.one("SELECT * FROM admin_audit WHERE action = 'admin-save' ORDER BY id DESC")
check("a refusal, with the panel's own message", r["result"] == "fail" and r["message"], str(dict(r)))
ali = Browser()
ali.login("ali", "ali-pw-123")
ali.post("plan-save", name="x")
r = admin.STORE.one("SELECT * FROM admin_audit WHERE action = 'plan-save'")
check("an admin trying what is not theirs: not allowed, and by name",
      r and r["who"] == "ali" and r["result"] == "denied", str(dict(r) if r else None))

print("the page")
status, _, page = owner.get("audit")
check("the owner sees it, in the menu too", status == 200 and "admin-save" in page
      and "/audit'" in owner.get("")[2])
check("  an admin does not", ali.get("audit")[0] == 403 and "/audit'" not in ali.get("")[2])
status, _, page = owner.get("audit?who=ali")
check("  by who", "plan-save" in page and "admin-save" not in page)
status, _, page = owner.get("audit?result=bad")
check("  only what went wrong", "plan-save" in page
      and "class='ok'>انجام شد</span>" not in page)
status, _, page = owner.get("audit?q=reza")
check("  by a word", "username=reza" in page and "username=ali" not in page)

print("old lines go")
admin.STORE.run("INSERT INTO admin_audit (at, who, action, result) VALUES ('2020-01-01T00:00:00+00:00',"
                " 'old', 'x', 'ok')")
admin.audit("mehdi", "127.0.0.1", "y", "", "ok")
check("past %d days, taken out as new ones come" % admin.AUDIT_DAYS,
      not admin.STORE.one("SELECT 1 FROM admin_audit WHERE who = 'old'"))

print("the admin API")
panel.audit(store, "api:ربات", "203.0.113.5", "api", "user #3 +10 GB", "ok")
r = store.one("SELECT * FROM admin_audit WHERE who = 'api:ربات'")
check("an admin key's call written to the same log", r and r["detail"] == "user #3 +10 GB")
psrc = open(os.path.join(HERE, "..", "templates", "smartdns-panel"), encoding="utf-8").read()
check("  every admin API action goes there", '"api", what, "ok")' in psrc)
check("  the table in both processes' schemas", "CREATE TABLE IF NOT EXISTS admin_audit" in psrc)

print()
print("%d failed" % len(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
