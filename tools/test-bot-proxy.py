#!/usr/bin/env python3
"""The bot on a server Telegram is closed to.

What has to hold: with a proxy given on the bot's page - SOCKS5 or HTTP, with
a password or without - the bot, the token's check and the backup all reach
Telegram by it, by name, looked up at its far end; the panel's own API does
not go that way. One that does not reach Telegram is refused and nothing is
changed. Its password is never shown, and an unchanged box keeps it. The
resellers' bots go the same way, and cannot choose another.
"""
import base64
import http.server
import importlib.machinery
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import urllib.parse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.dont_write_bytecode = True
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label
          + (" - %s" % str(detail)[:300] if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


BOT = "examples/telegram-bot/bot.py"
bot, panel, admin = load(BOT, "bot"), load("templates/smartdns-panel", "panel"), \
    load("templates/smartdns-admin", "admin")
TOKEN, SELLER = "123456789:AAH" + "x" * 32, "222222222:AAH" + "s" * 32
served = []


class Far(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        served.append(self.path)
        known = TOKEN in self.path or SELLER in self.path
        body = json.dumps({"ok": known, "result": {"username": "my_bot"}}).encode()
        self.send_response(200 if known else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST

    def log_message(self, *a):
        pass


far = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Far)
threading.Thread(target=far.serve_forever, daemon=True).start()


def pump(a, b):
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Proxy:
    """SOCKS5 or HTTP, to whatever name - always the far server above."""

    def __init__(self, kind, user=b"", password=b"", reaches=True):
        self.kind, self.user, self.password, self.reaches = kind, user, password, reaches
        self.asked = []
        self.at = socket.create_server(("127.0.0.1", 0))
        self.port = self.at.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.at.accept()
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        f = c.makefile("rb")
        try:
            if self.kind == "socks5":
                ways = f.read(f.read(2)[1])
                if self.user:
                    if 2 not in ways:
                        return c.sendall(b"\5\xff")
                    c.sendall(b"\5\2")
                    f.read(1)
                    said = f.read(f.read(1)[0]), f.read(f.read(1)[0])
                    if said != (self.user, self.password):
                        return c.sendall(b"\1\1")
                    c.sendall(b"\1\0")
                else:
                    c.sendall(b"\5\0")
                head = f.read(4)
                name = f.read(f.read(1)[0]) if head[3] == 3 else f.read(4)
                self.asked.append((name.decode("latin-1"), int.from_bytes(f.read(2), "big")))
                # The far end's address as IPv6, the longer answer there is.
                c.sendall(b"\5" + (b"\0" if self.reaches else b"\4") + b"\0\4" + b"\0" * 18)
            else:
                line, sign = f.readline().split()[1].decode(), b""
                while True:
                    h = f.readline().strip()
                    if not h:
                        break
                    if h.lower().startswith(b"proxy-authorization: basic "):
                        sign = base64.b64decode(h.split()[-1])
                if self.user and sign != self.user + b":" + self.password:
                    return c.sendall(b"HTTP/1.1 407 no\r\nContent-Length: 0\r\n\r\n")
                name, port = line.rsplit(":", 1)
                self.asked.append((name, int(port)))
                c.sendall(b"HTTP/1.1 200 Connection established\r\nX: y\r\n\r\n" if self.reaches
                          else b"HTTP/1.1 502 no\r\n\r\n")
            if not self.reaches:
                return None
            out = socket.create_connection(far.server_address)
            threading.Thread(target=pump, args=(out, c), daemon=True).start()
            pump(c, out)
        except OSError:
            pass                        # gone, as the refused ones go
        finally:
            f.close()
            c.close()


print("what a proxy looks like")
check("SOCKS5 unless it says otherwise", bot.proxy_of("127.0.0.1:2097")
      == bot.proxy_of("socks5://127.0.0.1:2097/") == ("socks5", "127.0.0.1", 2097, "", ""))
check("HTTP, with a name and a password that has odd letters",
      bot.proxy_of("http://me:p%40%3As@h.example:8080") == ("http", "h.example", 8080, "me", "p@:s"))
check("nothing is no proxy", bot.proxy_of("") is None and bot.proxy_of(None) is None)
wrong = []
for text in ("ftp://a:1", "socks5://a", "a:0", "a:99999", "socks5://a:1/x", "http://a b:1", "a:1?x=y",
             "socks5://%s:x@a:1" % ("u" * 300)):
    try:
        bot.proxy_of(text)
        wrong.append(text)
    except ValueError:
        pass
check("anything else is refused", not wrong, wrong)

print("the bot, through one")
SECRET = "p@s:s wörd"
WAYS = [(k, Proxy(k, *((b"me", SECRET.encode()) if signed else ()))) for k in ("socks5", "http")
        for signed in (False, True)]


def url(kind, px, password=SECRET):
    sign = "me:%s@" % urllib.parse.quote(password, safe="") if px.user else ""
    return "%s://%s127.0.0.1:%d" % (kind, sign, px.port)


for kind, px in WAYS:
    name = kind + (", with a password" if px.user else "")
    tg = bot.Telegram({"telegram": "http://telegram.invalid", "token": TOKEN, "proxy": url(kind, px)})
    got = tg.call("getMe")
    tg.call("getMe")
    check("%s: Telegram answers, asked by name at the far end" % name,
          got["username"] == "my_bot" and px.asked[0] == ("telegram.invalid", 80), px.asked)
    check("%s: one connection kept for both" % name, len(px.asked) == 1, px.asked)
    if px.user:
        for said in (url(kind, px, "no"), "%s://127.0.0.1:%d" % (kind, px.port)):
            try:
                bot.Wire("http://telegram.invalid/", bot.proxy_of(said)).request("GET", "x")
                why = ""
            except OSError as e:
                why = str(e)
            check("%s: a wrong one, or none, says so" % name, "name and password" in why, why)
for kind in ("socks5", "http"):
    for label, port in (("one that does not reach it", Proxy(kind, reaches=False).port),
                        ("something else on that port", far.server_address[1] if kind == "socks5"
                         else Proxy("socks5").port)):
        try:
            bot.Wire("http://telegram.invalid/", (kind, "127.0.0.1", port, "", "")).request(
                "GET", "x", timeout=5)
            why = ""
        except OSError as e:
            why = str(e) or "?"
        check("%s: %s fails with a reason" % (kind, label), why, why)
check("the panel's own API does not go that way", bot.Panel(
    {"api": "http://127.0.0.1:1", "key": "k"}).wire.proxy is None)
env = {"BOT_TOKEN": TOKEN, "API_URL": "http://x", "API_KEY": "k"}
check("the bot reads it from its settings", bot.settings(dict(env, TELEGRAM_PROXY="a:1"))["proxy"] == "a:1"
      and bot.settings(env)["proxy"] == "")

print("the panel's bot page")
tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
store.ensure_default_template([])
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_CERT": "/etc/letsencrypt/live/panel.example.com/f"}
admin.STORE = admin.Store(db)
admin.BOT_BIN = os.path.join(ROOT, BOT)
admin.BOT_ENV = os.path.join(tmp, "bot.env")
admin.BOT_SELLER_ENV = os.path.join(tmp, "bot-%d.env")
admin.TELEGRAM_API = "https://telegram.invalid"
units, logged = [], []
admin.systemctl = lambda *a: units.append(a) or True
admin.log = lambda level, msg: logged.append(msg)
# The far server here speaks no TLS; the way to it is what is tried.
admin.bot_mod().QuickHTTPS = type("Plain", (admin.bot_mod().QuickHTTP,), {"default_port": 443})


class Rec:
    path, headers = "/p/bot", {}

    def redirect(self, where, headers=None):
        self.to = urllib.parse.unquote(where)

    queue_bot_test = lambda self, *a, **k: None


Rec.one = admin.Admin.__dict__["one"]
Rec.action, Rec.bot_page = admin.Admin.action, admin.Admin.bot_page


def act(rest, **form):
    r = Rec()
    r.action(rest, {k: [v] for k, v in form.items()})
    return r.to


kept = lambda: admin.read_env(admin.BOT_ENV).get("TELEGRAM_PROXY")
said = act("bot-setup", token=TOKEN, admins="1000", proxy="")
check("without one, on a server that cannot reach Telegram: told of the box, nothing made",
      "m=!" in said and "پروکسی" in said and not os.path.exists(admin.BOT_ENV), said)
said = act("bot-setup", token=TOKEN, admins="1000", proxy="socks5://127.0.0.1:%d" % Proxy(
    "socks5", reaches=False).port)
check("a proxy that does not reach it is not saved", "m=!" in said and "پروکسی" in said
      and not os.path.exists(admin.BOT_ENV), said)
check("nor what is no proxy", "socks5://" in act("bot-setup", token=TOKEN, admins="1000", proxy="hello"))
for kind, px in WAYS:
    said = act("bot-setup", token=TOKEN, admins="1000", proxy=url(kind, px))
    check("%s%s: the token is checked by it, and it is kept" % (kind, ", with a password" if px.user else ""),
          "m=!" not in said and kept() == url(kind, px) and px.asked[-1] == ("telegram.invalid", 443), said)
full, px = url(*WAYS[3]), WAYS[3][1]
page = Rec().bot_page()
hidden = "http://me:***@127.0.0.1:%d" % px.port
check("the page shows it without its password", hidden in page and urllib.parse.quote(SECRET, safe="")
      not in page and SECRET not in page)
act("bot-setup", token="", admins="1000", proxy=hidden)
check("saved again unchanged, the password is still there", kept() == full, kept())
check("the hidden password goes to no other proxy", "رمز" in act(
    "bot-setup", token="", admins="1000", proxy="http://me:***@evil.example:1") and kept() == full)
check("it is in no log", not any("127.0.0.1:%d" % px.port in m for m in logged)
      and SECRET not in admin.describe({"proxy": [full]}) and urllib.parse.quote(SECRET, safe="")
      not in admin.describe({"proxy": [full]}))
before = len(px.asked)
served.clear()
check("the backup goes by it", admin.telegram_send_document(b"x", "b.enc", "c") == ""
      and len(px.asked) == before + 1 and "sendDocument" in served[-1], served)
check("a token Telegram does not know is still told so", "نمی‌شناسد" in act(
    "bot-setup", token="123456789:AAH" + "y" * 32, admins="1000", proxy=full))

print("a reseller's bot")
cols = {r["name"]: r for r in store.q("PRAGMA table_info(admins)")}
row = {"username": "sara", "own_only": 1}
row.update({k: panel.now() if k.endswith("_at") else 0 if "INT" in (c["type"] or "").upper() else "x"
            for k, c in cols.items() if c["notnull"] and c["dflt_value"] is None and k not in row and not c["pk"]})
store.run("INSERT INTO admins (%s) VALUES (%s)" % (",".join(row), ",".join("?" * len(row))), tuple(row.values()))
sara = store.one("SELECT * FROM admins")
own = admin.seller
admin.seller = lambda: sara
check("has no such box", "name='proxy'" not in Rec().bot_page())
act("bot-setup", token=SELLER, admins="2000", proxy="socks5://evil.example:1")
theirs = lambda: admin.read_env(admin.BOT_SELLER_ENV % sara["id"])
check("goes the owner's way, whatever it asks", theirs().get("TELEGRAM_PROXY") == full, theirs().keys())
admin.seller = own
units.clear()
new = url(*WAYS[0])
was = theirs()
act("bot-setup", token="", admins="1000", proxy=new)
check("the owner's changed: theirs too, nothing else of it, and started again",
      theirs() == dict(was, TELEGRAM_PROXY=new)
      and ("try-restart", "doctor-dns-bot@%d" % sara["id"]) in units, units)

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.stdout.flush()
os._exit(1 if fails else 0)
