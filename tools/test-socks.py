#!/usr/bin/env python3
"""The way out through a SOCKS5 proxy (smartdns-out and the admin panel's card).

What has to hold, against a real SOCKS5 server on this machine: every kind of
connection arrives at the far end by name and port, byte for byte; nothing
goes anywhere while the proxy is down.
The card saves nothing that does not answer, never hands a kept password to
another proxy, and shows none; nginx goes through it only while it is on.
"""
import asyncio
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import types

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
    sys.modules[mod] = m
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


O = load("templates/smartdns-out", "out")
O.say = lambda *a: None
tmp = tempfile.mkdtemp()


def hello(name):
    """A real ClientHello, as Python's own TLS sends it."""
    ctx = ssl.create_default_context()
    a, b = ssl.MemoryBIO(), ssl.MemoryBIO()
    tls = ctx.wrap_bio(a, b, server_hostname=name)
    try:
        tls.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return b.read()


print("who a connection is for")
ch = hello("store.playstation.com")
check("the name in a TLS hello", O.hello_name(ch) == "store.playstation.com", O.hello_name(ch))
check("  and None while part of it is still to come",
      all(O.hello_name(ch[:n]) is None for n in range(0, len(ch) - 1, 7)))
body = ch[5:]
split = b"".join(ch[:3] + struct.pack(">H", len(p)) + p for p in (body[:90], body[90:]))
check("  in two records as well", O.hello_name(split) == "store.playstation.com")
check("rubbish has no name", O.hello_name(b"\x16\x03\x01\x00\x04\x01\x00\x00\x00") == ""
      and O.hello_name(b"\x15\x03\x01\x00\x02\x00\x00") == "")
check("the name in a plain request, its port left off",
      O.host_name(b"GET / HTTP/1.1\r\nA: b\r\nHost: EU.patch.battle.net:1119\r\n\r\n") == "eu.patch.battle.net")
check("no address, nor this machine's own names", not any(O.allowed(n) for n in (
    "10.0.0.1", "127.0.0.1", "localhost", "a.localhost", "x.internal", "printer.local", "::1", "a", "",
    "resolver.doctor-dns.invalid", "a b.com", "a.com/x")) and O.allowed("a-b.xboxlive.com"))


class Socks:
    """A SOCKS5 server that echoes back what it is sent, after saying where to."""
    def __init__(self, user="", password="", refuse=False):
        self.user, self.password, self.refuse, self.asked = user, password, refuse, []

    async def one(self, r, w):
        with contextlib.suppress(Exception):
            n = (await r.readexactly(2))[1]
            offered = await r.readexactly(n)
            if self.user:
                if 2 not in offered:
                    w.write(b"\x05\xff")
                    return w.close()
                w.write(b"\x05\x02")
                n = (await r.readexactly(2))[1]
                user = (await r.readexactly(n)).decode()
                password = (await r.readexactly((await r.readexactly(1))[0])).decode()
                good = (user, password) == (self.user, self.password)
                w.write(b"\x01" + (b"\x00" if good else b"\x01"))
                if not good:
                    return w.close()
            else:
                w.write(b"\x05\x00")
            _, _, _, kind = await r.readexactly(4)
            size = (await r.readexactly(1))[0]
            name = (await r.readexactly(size)).decode()
            port = struct.unpack(">H", await r.readexactly(2))[0]
            self.asked.append((kind, name, port))
            if self.refuse:
                w.write(b"\x05\x05\x00\x01" + b"\x00" * 6)
                return w.close()
            w.write(b"\x05\x00\x00\x01" + b"\x00" * 6)
            while True:
                data = await r.read(65536)
                if not data:
                    break
                w.write(b"HTTP/1.1 200 OK\r\n\r\n" if data.startswith(b"HEAD ") else data)
                await w.drain()
        w.close()

    async def start(self):
        self.server = await asyncio.start_server(self.one, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]


async def ask(port, data, want):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(data)
    got = b""
    with contextlib.suppress(Exception):
        while len(got) < want:
            more = await asyncio.wait_for(r.read(65536), 10)
            if not more:
                break
            got += more
    w.close()
    return got


async def carried():
    loop = asyncio.get_running_loop()
    s = Socks("me", "pä55")
    port = await s.start()
    conf = O.clean({"host": "127.0.0.1", "port": port, "user": "me", "password": "pä55"})
    # Ports of the test's own, so it runs beside anything.
    doors, tasks = {}, set()
    import socket
    for name in ("TLS", "HTTP", "PATCH", "SPOTIFY"):
        t = socket.socket(); t.bind(("127.0.0.1", 0)); doors[name] = t.getsockname()[1]; t.close()
        setattr(O, name, doors[name])
    work = [asyncio.ensure_future(O.door(loop, conf, p, tasks)) for p in doors.values()]
    await asyncio.sleep(0.2)
    print("what nginx hands over arrives, by name")
    big = ch + os.urandom(3_000_000)
    got = await ask(doors["TLS"], big, len(big))
    check("443: by name, the first bytes and three megabytes after them untouched",
          got == big and s.asked[-1] == (3, "store.playstation.com", 443), (len(got), s.asked))
    req = b"GET /a HTTP/1.1\r\nHost: assets1.xboxlive.com\r\n\r\n"
    got = await ask(doors["HTTP"], req, len(req))
    check("80", got == req and s.asked[-1] == (3, "assets1.xboxlive.com", 80), s.asked[-1])
    req = b"GET /v HTTP/1.1\r\nHost: eu.patch.battle.net:1119\r\n\r\n"
    got = await ask(doors["PATCH"], req, len(req))
    check("Battle.net's 1119 in plain", got == req and s.asked[-1] == (3, "eu.patch.battle.net", 1119))
    h = hello("eu.actual.battle.net")
    got = await ask(doors["PATCH"], h, len(h))
    check("  and in TLS", got == h and s.asked[-1] == (3, "eu.actual.battle.net", 1119))
    got = await ask(doors["SPOTIFY"], b"\x00\x04abc", 5)
    check("Spotify's 4070, which names nobody", got == b"\x00\x04abc"
          and s.asked[-1] == (3, "ap.spotify.com", 4070), s.asked[-1])
    n = len(s.asked)
    await ask(doors["HTTP"], b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", 1)
    await ask(doors["TLS"], b"\x16\x03\x01\x00\x04\x01\x00\x00\x00", 1)
    check("an address or no name goes nowhere", len(s.asked) == n)

    print("trying the settings")
    ok = await O.try_once(conf)
    check("answers", ok["ok"] and ok["why"] == "", ok)
    why = {}
    why["auth"] = await O.try_once(dict(conf, password="no"))
    why["auth2"] = await O.try_once(dict(conf, user="", password=""))
    no = Socks(refuse=True)
    why["refused"] = await O.try_once(dict(conf, port=await no.start()))

    async def web(r, w):
        await r.read(10); w.write(b"HTTP/1.1 400 Bad\r\n\r\n"); w.close()
    other = await asyncio.start_server(web, "127.0.0.1", 0)
    why["not-socks"] = await O.try_once(dict(conf, port=other.sockets[0].getsockname()[1]))
    s.server.close()
    dead = socket.socket(); dead.bind(("127.0.0.1", 0)); gone = dead.getsockname()[1]; dead.close()
    why["unreachable"] = await O.try_once(dict(conf, port=gone))
    check("and says what is wrong when it does not",
          all(not v["ok"] and v["why"] == k.rstrip("2") for k, v in why.items()), why)

    print("the proxy down")
    for w in work:
        w.cancel()
    await asyncio.gather(*work, return_exceptions=True)
    seen, real = [], loop.sock_connect

    async def connect(sock, where):
        seen.append(where)
        return await real(sock, where)
    with contextlib.suppress(AttributeError):
        loop.sock_connect = connect
    work = [asyncio.ensure_future(O.door(loop, dict(conf, port=gone), p, tasks)) for p in doors.values()]
    await asyncio.sleep(0.2)
    got = await ask(doors["TLS"], ch, 1)
    plain = await ask(doors["HTTP"], b"GET / HTTP/1.1\r\nHost: a.xboxlive.com\r\n\r\n", 12)
    check("nothing comes back, and a plain request is told so", got == b""
          and plain.startswith(b"HTTP/1.1 502"), (got, plain))
    # The test's own calls to the doors go by the same loop.
    seen = [w for w in seen if w[1] not in doors.values()]
    check("  and nobody but the proxy was called: never straight",
          len(seen) == 2 and all(w == ("127.0.0.1", gone) for w in seen), seen)
    for w in work:
        w.cancel()
    await asyncio.gather(*work, return_exceptions=True)


asyncio.run(carried())

print("nginx")
conf = read("templates/exit-nginx.conf")
admin = load("templates/smartdns-admin", "admin")
admin.log = lambda *a: None
check("every map the panel writes is read by nginx, and made by the installer", all(
    "include  %s;" % p in conf for p in admin.OUT_MAPS) and all(
    re.search(r"for f in [a-z ]*\b%s\b" % re.search(r"out-(\w+)\.map", p).group(1),
              read("tools/installer-logic.sh")) for p in admin.OUT_MAPS))
names = {"tls": 18121, "http": 18122, "patch": 18123, "blizzard": 18123, "spotify": 18124}
check("  each to the door of its own", all(
    "127.0.0.1:%d;" % names[re.search(r"out-(\w+)\.map", p).group(1)] in line
    for p, line in admin.OUT_MAPS.items()))
at = conf.index("smartdns-out-tls.map")
check("  before Google's own way, after the servers' resolver",
      conf.index("resolver.doctor-dns.invalid") < at < conf.index("google\\.com|googleapis"))
check("nothing in it opens a name by itself outside those maps",
      not re.search(r"proxy_pass\s+(http://)?(\$host|ap\.spotify)", conf))

print("the admin panel")
admin.CONFIG = os.path.join(tmp, "admin.env")
admin.OUT_MAPS = {os.path.join(tmp, os.path.basename(p)): l for p, l in admin.OUT_MAPS.items()}
ran, nginx_ok, answer = [], [True], {"ok": True, "ms": 40, "why": ""}
admin.systemctl = lambda *a: ran.append(a) or True
admin.subprocess = types.SimpleNamespace(
    run=lambda cmd, **k: ran.append(tuple(cmd)) or types.SimpleNamespace(
        returncode=0 if nginx_ok[0] else 1, stdout="", stderr="bad"),
    SubprocessError=subprocess.SubprocessError)
tried = []
admin.out_test = lambda c: tried.append(dict(c)) or answer


def save(**form):
    return admin.out_save(lambda k: str(form.get(k, "")))


maps = lambda: "".join(open(p, encoding="utf-8").read() for p in admin.OUT_MAPS)
check("off to begin with", admin.out_proxy() == {} and "خاموش" in admin.out_card("p"))
answer.update(ok=False, why="unreachable")
ok, said = save(host="127.0.0.1", port="2097")
check("one that does not answer is not saved, with the reason", not ok and "تونل" in said
      and admin.out_proxy() == {}, said)
answer.update(ok=True, why="")
check("nor a bad address", not save(host="a b", port="1")[0]
      and not save(host="1.2.3.4", port="99999")[0])
ran.clear()
ok, said = save(host="127.0.0.1", port="۲۰۹۷", user="me", **{"pass": "s3cret-x"})
check("one that answers is, and nginx goes through it", ok and maps().count("127.0.0.1:1812") == 5, said)
check("  the helper is up before nginx is sent to it",
      ran.index(("restart", "smartdns-out")) < ran.index(("nginx", "-t")))
if os.name == "posix":
    check("  the settings are root's alone", os.stat(admin.out_file()).st_mode & 0o77 == 0)
check("  and the password is not on the card", "s3cret-x" not in admin.out_card("p"))
ok, said = save(host="127.0.0.1", port="2097", user="me")
check("saved again with the password left empty, it is kept",
      ok and tried[-1]["password"] == "s3cret-x", said)
save(host="198.51.100.9", port="2097", user="me")
check("another proxy is never handed the kept password", tried[-1]["password"] == "")
save(host="127.0.0.1", port="2097")
nginx_ok[0] = False
why = admin.out_apply({})
check("nginx refusing: put back, and said", why and maps().count("127.0.0.1:1812") == 5, why)
nginx_ok[0] = True
ran.clear()
check("off: nginx is back before the helper stops, and nothing is left",
      admin.out_apply({}) == "" and "127.0.0.1" not in maps() and admin.out_proxy() == {}
      and ran.index(("systemctl", "reload", "nginx")) < ran.index(("disable", "--now", "smartdns-out")))
check("only the owner changes it", admin.ACTION_SECTION["out-save"] is admin.OWNER
      and admin.ACTION_SECTION["out-off"] is admin.OWNER)
check("it is in no backup", not any("out-proxy" in p for _, p in admin.BUNDLE_FILES))

print("the health check")
D = load("templates/smartdns-doctor", "doctor")
D.ETC, D.OUT_STATE = tmp, os.path.join(tmp, "state.json")
check("says nothing where there is no proxy", D.check_out("single") == [])
open(os.path.join(tmp, "out-proxy.json"), "w").write("{}")
check("down or silent is a fault", D.check_out("single")[0]["state"] == "bad")
json.dump({"ok": True, "ms": 5, "why": "", "at": int(D.time.time())}, open(D.OUT_STATE, "w"))
check("answering is fine", D.check_out("single")[0]["state"] == "ok")
json.dump({"ok": True, "ms": 5, "why": "", "at": 1}, open(D.OUT_STATE, "w"))
check("  not on old news", D.check_out("single")[0]["state"] == "bad")

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
