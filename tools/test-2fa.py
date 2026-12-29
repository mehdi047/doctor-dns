#!/usr/bin/env python3
"""Two-step sign-in of the admin panel.

What has to hold: off until an admin turns it on themselves, and the
installer never asks. On, the password alone signs nobody in, and the answer
does not say which part was wrong. A code works once; a backup code works
once; each admin's is their own. What cannot be read locks, never opens. The
owner's is in no backup. And whoever has the server can turn it off there.
"""
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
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
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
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
panel.log = admin.log = lambda *a: None
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
SALT = "ab" * 16
admin.CONFIG = os.path.join(tmp, "admin.env")
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_USER": "boss", "ADMIN_SALT": SALT,
             "ADMIN_HASH": admin.hash_password("owner-pass", SALT)}
admin.DB = db
admin.STORE = S = admin.Store(db)
admin.KEY_FILE = os.path.join(tmp, "db.key")
admin.panel_mod = lambda: panel
for name in ("sara", "reza"):
    S.run("INSERT INTO admins (username, password_hash, password_salt, perms, created_at)"
          " VALUES (?, ?, ?, '[\"users\"]', ?)",
          (name, admin.hash_password(name + "-pass", SALT), SALT, admin.now()))
SARA, REZA = 1, 2


class Req(admin.Admin):
    """A request, without a socket."""
    def __init__(self, path, cookie="", form=None, ip="203.0.113.5"):
        self.path, self.client_address = "/p/" + path, (ip, 1)
        self.headers = {"Cookie": "sdns=" + cookie if cookie else "", "Host": "panel.example.com:9443"}
        self.form = {k: [str(v)] for k, v in (form or {}).items()}
        self.body, self.to, self.set, self._audit = "", None, "", None

    def body_params(self, signed):
        return self.form

    def send(self, body, code=200, headers=None):
        self.body, self.code = body if isinstance(body, str) else "", code

    def redirect(self, where, headers=None):
        self.to = where
        self.set = (headers or {}).get("Set-Cookie", "")
        if self._audit:
            admin.audit_result(self._audit, "fail" if "m=!" in where else "ok")


def sign_in(name, password, code=None, ip="203.0.113.5"):
    r = Req("", form=dict({"username": name, "password": password},
                          **({} if code is None else {"code": code})), ip=ip)
    r.do_POST()
    m = re.match(r"sdns=([^;]+)", r.set)
    return (m.group(1) if m else ""), r.body


def post(what, cookie, **form):
    r = Req(what, cookie, form)
    r.do_POST()
    return r


def get(what, cookie):
    r = Req(what, cookie)
    r.do_GET()
    return r.body


clock = [1_800_000_000.0]
admin.time.time = lambda: clock[0]


def code_of(secret, shift=0):
    return admin.totp(secret, int(clock[0]) // 30 + shift)


print("the codes themselves")
rfc = admin.base64.b32encode(b"12345678901234567890").decode()
check("the ones of RFC 6238", [admin.totp(rfc, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)]
      == ["287082", "081804", "005924", "353130"])

print("off, until somebody turns it on")
own, body = sign_in("boss", "owner-pass")
check("the password alone signs in", own and not admin.twofa_on(0))
check("  a code typed for nothing does no harm", sign_in("boss", "owner-pass", "123456")[0])
def field():
    return "name=\"code\"" in admin.login_page(admin.CFG)


check("the sign-in page has no field for a code", not field())
check("  nor does a wrong password speak of one", "دو مرحله" not in sign_in("boss", "nope")[1])
installer = open(os.path.join(ROOT, "tools/installer-logic.sh"), encoding="utf-8").read()
check("the installer asks nothing about it", not re.search(r"2fa|two-step|دو مرحله", installer, re.I))
check("the settings page has its card", "/p/twofa" in admin.twofa_card("p"))

print("turning it on")
r = post("twofa-start", own, current="wrong")
check("not without the current password", "m=!" in r.to and not admin.twofa_waiting(0), r.to)
post("twofa-start", own, current="owner-pass")
secret = admin.twofa_waiting(0)
page = get("twofa", own)
check("the sign-in page still asks for no code: it is not on yet", not field())
check("a secret waits, on its page to scan or type", secret and secret in page and "twofa-on" in page)
check("  not on yet: the password alone still works",
      not admin.twofa_on(0) and sign_in("boss", "owner-pass")[0])
uri = admin.twofa_uri(0, secret, "panel.example.com:9443")
check("  what the picture says", uri == "otpauth://totp/doctor%%20dns:boss%%40panel.example.com?secret=%s"
      "&issuer=doctor%%20dns" % secret, uri)
r = post("twofa-on", own, code="000000" if code_of(secret) != "000000" else "111111")
check("a wrong first code: still off", "m=!" in r.to and not admin.twofa_on(0), r.to)
clock[0] += 601
check("the picture is good for ten minutes", admin.twofa_waiting(0) is None
      and post("twofa-on", own, code=code_of(secret)).to.startswith("twofa?m=!"))
post("twofa-start", own, current="owner-pass")
secret = admin.twofa_waiting(0)
other = sign_in("boss", "owner-pass")[0]
r = post("twofa-on", own, code=" ".join(code_of(secret)).translate(
    str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))
codes = re.findall(r"^\d{4}-\d{4}-\d{4}$", r.body.split("<pre dir='ltr'>")[-1].split("</pre>")[0], re.M)
check("the right one, Persian digits and spaces and all: on, with 8 backup codes shown",
      admin.twofa_on(0) and len(set(codes)) == 8, r.to or r.body[-300:])
check("  other devices are signed out, this one is not",
      not Req("", other).session_ok() and Req("", own).session_ok())
kept = open(admin.twofa_file(), encoding="utf-8").read()
check("  the codes are kept as hashes only", not any(c in kept or c.replace("-", "") in kept for c in codes))
check("  and the secret is on no page any more", secret not in get("twofa", own))

print("signing in")
check("the sign-in page has the field now, saying whom it is for",
      field() and "اگر روشن کرده‌اید" in admin.login_page(admin.CFG))
got, wrong_code = sign_in("boss", "owner-pass", ip="203.0.113.6")
_, wrong_pass = sign_in("boss", "nope", code_of(secret, 1), ip="203.0.113.6")
check("the password alone does not", not got)
check("  and the answer is the same as for a wrong password", wrong_code == wrong_pass)
check("the code used to turn it on does not work again",
      not sign_in("boss", "owner-pass", code_of(secret))[0])
clock[0] += 30
check("the next one does", sign_in("boss", "owner-pass", code_of(secret))[0])
check("  once", not sign_in("boss", "owner-pass", code_of(secret))[0])
clock[0] += 90
check("a phone half a minute behind is let in", sign_in("boss", "owner-pass", code_of(secret, -1))[0])
clock[0] += 90
check("  one a minute behind is not", not sign_in("boss", "owner-pass", code_of(secret, -2))[0])
check("a backup code works", sign_in("boss", "owner-pass", codes[0])[0])
check("  once", not sign_in("boss", "owner-pass", codes[0].replace("-", ""))[0])
check("  the others still do", sign_in("boss", "owner-pass", codes[1])[0])
row = S.one("SELECT * FROM admin_audit WHERE result = 'fail' AND message LIKE '%کد دو مرحله%'")
check("a right password without its code is on the record, for the owner to see", row is not None)
check("  no code ever is", not S.one("SELECT 1 FROM admin_audit WHERE detail LIKE ?", ("%" + codes[0] + "%",)))
clock[0] += 1000
for i in range(8):
    sign_in("boss", "owner-pass", "12345%d" % i, ip="198.51.100.%d" % i)
clock[0] += 30
check("eight wrong codes from eight addresses: no more guesses for a while",
      not sign_in("boss", "owner-pass", code_of(secret), ip="198.51.100.99")[0])
clock[0] += 1000
check("  and then again", sign_in("boss", "owner-pass", code_of(secret), ip="198.51.100.99")[0])

print("each admin's own")
kept = admin.twofa_load(0)
admin.twofa_save(0, {})
check("nobody's on: no field", not field())
admin.twofa_save(SARA, {"on": True})
check("another admin's on: the field is there", field())
S.run("UPDATE admins SET disabled = 1 WHERE id = ?", (SARA,))
check("  not for one who is shut out", not field())
S.run("UPDATE admins SET disabled = 0 WHERE id = ?", (SARA,))
admin.twofa_save(SARA, {})
admin.twofa_save(0, kept)
sara = sign_in("sara", "sara-pass")[0]
check("the owner's does not ask another admin", sara)
check("the menu's own page has it for them", "/p/twofa" in get("me", sara))
post("twofa-start", sara, current="sara-pass")
hers = admin.twofa_waiting(SARA)
post("twofa-on", sara, code=code_of(hers))
check("on for her alone", admin.twofa_on(SARA) and not admin.twofa_on(REZA)
      and sign_in("reza", "reza-pass")[0] and not sign_in("sara", "sara-pass")[0])
blob = bytes(S.one("SELECT data FROM admin_twofa")["data"])
check("  sealed in the database", hers.encode() not in blob and blob.startswith(admin.SEALED), blob[:20])
check("  counted with what is sealed, in both programs",
      ("admin_twofa", "data") in admin.SEALED_KEYS and ("admin_twofa", "data") in panel.SEALED_KEYS)
r = post("admin-twofa-off", sara, id=SARA)
check("she cannot use the owner's button", admin.twofa_on(SARA) and "m=" not in (r.to or ""))
clock[0] += 60
own = sign_in("boss", "owner-pass", codes[2])[0]
S.run("UPDATE admin_sessions SET view_as = ? WHERE token = ?", (SARA, admin.token_key(own)))
seen = get("twofa", own)
r = post("twofa-off", own, code=code_of(hers))
check("the owner looking at the panel as her can neither see nor change it",
      "twofa-off" not in seen and admin.twofa_on(SARA))
S.run("UPDATE admin_sessions SET view_as = NULL")
check("her edit page has the owner's button", "admin-twofa-off" in admin.admin_danger_buttons(
    "p", dict(S.one("SELECT * FROM admins WHERE id = ?", (SARA,)))))
S.run("UPDATE admin_twofa SET data = ?", (blob[:-3] + b"xyz",))
check("hers unreadable: it locks, it does not open",
      admin.twofa_on(SARA) and not sign_in("sara", "sara-pass", code_of(hers))[0]
      and not sign_in("sara", "sara-pass")[0])
r = post("admin-twofa-off", own, id=SARA)
check("the owner takes it off, and her password is enough again",
      not admin.twofa_on(SARA) and sign_in("sara", "sara-pass")[0], r.to)

print("off, and new codes")
r = post("twofa-off", own, code="000000")
check("not without a code", admin.twofa_on(0) and "m=!" in r.to)
clock[0] += 60
r = post("twofa-codes", own, code=code_of(secret))
fresh = re.findall(r"^\d{4}-\d{4}-\d{4}$", r.body.split("<pre dir='ltr'>")[-1].split("</pre>")[0], re.M)
check("new backup codes, the old ones dead", len(fresh) == 8
      and not sign_in("boss", "owner-pass", codes[4])[0] and sign_in("boss", "owner-pass", fresh[0])[0])

print("a backup of the database")
copy = os.path.join(tmp, "copy.db")
S.snapshot(copy)
check("the owner's secret is not in it", secret.encode() not in open(copy, "rb").read())
with open(admin.twofa_file(), "w") as fh:
    fh.write("{broken")
check("the owner's file unreadable: locked, not open",
      admin.twofa_on(0) and not sign_in("boss", "owner-pass", fresh[1])[0])

print("from the server")
M = load("templates/smartdns-manage", "manage")
M.A = admin
os.environ["D_DNS_ASK"] = "1"


def do(line, typed=""):
    out, sys.stdin = io.StringIO(), io.StringIO(typed)
    try:
        with contextlib.redirect_stdout(out):
            M.run("2fa", line.split())
    except M.Stop as e:
        out.write("STOP " + str(e))
    finally:
        sys.stdin = sys.__stdin__
    return out.getvalue()


out = do("off", "n\n")
check("asked first", admin.twofa_on(0), out)
do("off", "y\n")
check("off with no code, for a lost phone", not admin.twofa_on(0) and sign_in("boss", "owner-pass")[0])


class Typed(io.StringIO):
    """Somebody with the app: reads the key off the screen, types its code."""
    def readline(self):
        return code_of(admin.twofa_waiting(self.who) or rfc) + "\n"


def turn_on(who, line):
    out, sys.stdin = io.StringIO(), Typed()
    sys.stdin.who = who
    try:
        with contextlib.redirect_stdout(out):
            M.run("2fa", line.split())
    finally:
        sys.stdin = sys.__stdin__
    return out.getvalue()


out = turn_on(0, "on")
check("on from there, with its key and backup codes", admin.twofa_on(0)
      and len(re.findall(r"\d{4}-\d{4}-\d{4}", out)) == 8 and not sign_in("boss", "owner-pass")[0], out)
out = turn_on(REZA, "on reza")
check("for another admin by name", admin.twofa_on(REZA) and not admin.twofa_on(SARA), out)
out = do("show")
check("who has it", re.search(r"boss\s+on\s+8", out) and re.search(r"sara\s+off", out), out)
check("a stopped start leaves it off", "nothing was changed" in do("on sara", "\n")
      and not admin.twofa_on(SARA) and not admin.twofa_load(SARA))
admin.delete_admin_and_all(S.one("SELECT * FROM admins WHERE id = ?", (REZA,)))
check("an admin deleted takes theirs along: the next with that number starts without",
      not admin.twofa_load(REZA))

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
