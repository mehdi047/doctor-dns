#!/usr/bin/env python3
"""The HTTP proxy for consoles (smartdns-proxy): who it lets in, where it
sends each name, what it never opens, and how the panel turns it on."""
import asyncio
import importlib.machinery
import importlib.util
import json
import os
import struct
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(*p):
    with open(os.path.join(HERE, "..", *p), encoding="utf-8") as fh:
        return fh.read()


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(HERE, "..", path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


tmp = tempfile.mkdtemp()
os.environ["SMARTDNS_PROXY_CONF"] = os.path.join(tmp, "proxy.json")
px = load("templates/smartdns-proxy", "px")
px.say = lambda *a: None
ME, NAMES = "198.51.100.4", {"store.playstation.com": "198.51.100.4", "example.com": "93.184.216.34",
                             "inside.example.com": "10.0.0.5", "exit.example.com": "8.8.4.4",
                             "loop.example.com": "127.0.0.1", "cgn.example.com": "100.64.1.1",
                             "meta.example.com": "169.254.169.254"}


class Dns(asyncio.DatagramProtocol):
    asked = []

    def connection_made(self, t):
        self.t = t

    def datagram_received(self, data, addr):
        name, at = [], 12
        while data[at]:
            name.append(data[at + 1:at + 1 + data[at]].decode())
            at += data[at] + 1
        name = ".".join(name)
        self.asked.append(name)
        ip = NAMES.get(name)
        out = data[:2] + struct.pack("!5H", 0x8180, 1, 2 if ip else 0, 0, 0) + data[12:at + 5]
        if ip:
            # A name of its own first, as a CDN's answer has.
            out += struct.pack("!3HIH", 0xC00C, 5, 1, 60, 2) + b"\xc0\x0c"
            out += struct.pack("!3HIH", 0xC00C, 1, 1, 60, 4) + bytes(map(int, ip.split(".")))
        self.t.sendto(out, addr)


def write(**over):
    conf = dict({"port": 1, "ips": {"127.0.0.1": DNS_PORT}, "self": [ME], "never": ["8.8.4.4"],
                 "door": {"443": TLS_DOOR, "80": WEB_DOOR}}, **over)
    with open(px.CONF + ".new", "w", encoding="utf-8") as fh:
        json.dump(conf, fh)
    os.replace(px.CONF + ".new", px.CONF)


async def talk(port, data, more=b"", wait=5):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(data)
    got = b""
    try:
        if more:
            got = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), wait)
            w.write(more)
            w.write_eof()
        got += await asyncio.wait_for(r.read(), wait)
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    w.close()
    return got


async def door(r, w):
    """nginx's door, or a site: says back what it was sent."""
    data = b""
    try:
        while True:
            part = await asyncio.wait_for(r.read(65536), 0.4)
            if not part:
                break
            data += part
    except asyncio.TimeoutError:
        pass
    w.write(b"GOT " + data)
    w.close()


async def main():
    global DNS_PORT, TLS_DOOR, WEB_DOOR
    t, _ = await asyncio.get_running_loop().create_datagram_endpoint(Dns, local_addr=("127.0.0.1", 0))
    DNS_PORT = t.get_extra_info("sockname")[1]
    tls = await asyncio.start_server(door, "127.0.0.1", 0)
    web = await asyncio.start_server(door, "127.0.0.1", 0)
    TLS_DOOR, WEB_DOOR = (s.sockets[0].getsockname()[1] for s in (tls, web))
    write()
    server = await asyncio.start_server(px.serve, "127.0.0.1", 0, limit=px.HEAD_MAX)
    port = server.sockets[0].getsockname()[1]
    real, opened = asyncio.open_connection, []

    async def spy(ip, p, **k):
        if ip == "127.0.0.1":
            return await real(ip, p, **k)
        opened.append((ip, p))
        return await real("127.0.0.1", WEB_DOOR, **k)

    print("where a name goes")
    connect = lambda what: ("CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (what, what)).encode()
    got = await talk(port, connect("store.playstation.com:443"), b"\x16hello")
    check("a routed name: to nginx's door, saying whose it is",
          got == b"HTTP/1.1 200 Connection established\r\n\r\nGOT PROXY TCP4 127.0.0.1 "
                 b"198.51.100.4 40000 443\r\n\x16hello", got)
    got = await talk(port, b"GET http://store.playstation.com/a/b?c=1 HTTP/1.1\r\nHost: other.com\r\n"
                           b"Proxy-Connection: keep-alive\r\nRange: bytes=0-9\r\n\r\n")
    check("plain HTTP: the path alone, the host from the address, one request to a connection",
          got == b"GOT PROXY TCP4 127.0.0.1 198.51.100.4 40000 80\r\nGET /a/b?c=1 HTTP/1.1\r\n"
                 b"Host: store.playstation.com\r\nRange: bytes=0-9\r\nConnection: close\r\n\r\n", got)
    got = await talk(port, b"POST http://store.playstation.com/x HTTP/1.1\r\nContent-Length: 4\r\n\r\n"
                           b"bodyGET http://evil/ HTTP/1.1\r\n\r\n")
    check("  its body and not a byte after it", got.endswith(b"\r\n\r\nbody"), got)
    write(door={})
    px.PORTS, keep = (443, 80, WEB_DOOR), px.PORTS
    got = await talk(port, connect("store.playstation.com:%d" % WEB_DOOR), b"hi")
    check("a single machine, with no such doors: nginx's own port, and no such line",
          got.endswith(b"GOT hi"), got)
    px.PORTS = keep
    write()
    px.asyncio.open_connection = spy
    got = await talk(port, connect("example.com:443"), b"hi")
    px.asyncio.open_connection = real
    check("any other name: its own address, from here", opened == [("93.184.216.34", 443)]
          and got.endswith(b"GOT hi"), (opened, got))
    check("  asked of this customer's own resolver", "example.com" in Dns.asked)

    print("what it never opens")
    px.asyncio.open_connection = spy
    del opened[:]
    for what in ("inside.example.com:443", "loop.example.com:443", "cgn.example.com:80",
                 "meta.example.com:80", "exit.example.com:443", "8.8.4.4:443", "127.0.0.1:443",
                 "198.51.100.4:443", "0.0.0.0:80", "224.0.0.1:80", "example.com:22", "example.com:8443",
                 "nothing.example.com:443"):
        got = await talk(port, connect(what))
        check("  %s" % what, got.startswith(b"HTTP/1.1 403 ") and not opened, (got, opened))
    for bad in (b"hello\r\n\r\n", b"GET / HTTP/1.1\r\nHost: example.com\r\n\r\n", connect("a b:443"),
                connect("[::1]:443"), connect("localhost:443"),
                b"GET ftp://example.com/ HTTP/1.1\r\n\r\n",
                b"POST http://example.com/ HTTP/1.1\r\nContent-Length: 1\r\nContent-Length: 9\r\n\r\n",
                b"POST http://example.com/ HTTP/1.1\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n",
                b"GET http://example.com/ HTTP/1.1\r\nX : y\r\n\r\n"):
        got = await talk(port, bad)
        check("  not a request: %r" % bad[:40], got.startswith(b"HTTP/1.1 400 ") and not opened, got)
    got = await talk(port, b"GET http://example.com/ HTTP/1.1\r\nX: " + b"a" * 70000 + b"\r\n\r\n")
    check("  a head with no end", not opened and b"200" not in got[:20], got[:60])
    px.asyncio.open_connection = real

    print("what a watch is told")
    told, px.WATCH_DIR = [], os.path.join(tmp, "watch")
    px.FEED.send = lambda data, path: told.append((json.loads(data), os.path.basename(path)))
    await talk(port, connect("store.playstation.com:443"), b"hi")
    check("nobody watching: nothing", not told, told)
    os.makedirs(px.WATCH_DIR)
    open(os.path.join(px.WATCH_DIR, "77"), "w").close()
    NAMES["shut.example.com"] = "10.10.34.36"

    async def seen(what):
        px.FEED.looked = -9
        del told[:]
        px.asyncio.open_connection = spy
        await talk(port, connect(what))
        px.asyncio.open_connection = real
        return [(e["ip"], e["name"], e["v"], e["a"], to) for e, to in told]

    for what, v, a in (("store.playstation.com:443", "via relay", []),
                       ("example.com:443", "direct 93.184.216.34", ["93.184.216.34"]),
                       ("example.com:8443", "refused (port 8443)", []),
                       ("shut.example.com:443", "filtered in Iran", []),
                       ("nothing.example.com:443", "no address", [])):
        got = await seen(what)
        check("  %s: %s" % (what, v), got == [("127.0.0.1", what.split(":")[0], v, a, "77")], got)
    write(other="block")
    got = await seen("example.com:443")
    check("  one outside the template, when those are shut", [g[2] for g in got]
          == ["refused (not in the template)"], got)
    write()
    got = await seen("a b:443")
    check("  what is no name is not passed on", not got, got)
    os.unlink(os.path.join(px.WATCH_DIR, "77"))
    del opened[:]

    print("one side done")
    px.HALF = 0.4

    async def mute(r, w):
        await r.read()                          # hears the end, says nothing
        await asyncio.sleep(30)

    async def slow(r, w):
        await r.read()
        for _ in range(6):                      # longer than HALF, never still for it
            await asyncio.sleep(0.2)
            w.write(b"x")
        w.close()

    async def brief(r, w):
        w.write(b"bye")
        w.close()

    async def half(handler, ask, eof=True):
        s = await asyncio.start_server(handler, "127.0.0.1", 0)
        at = s.sockets[0].getsockname()[1]
        write(door={"443": at, "80": at})
        r, w = await real("127.0.0.1", port)
        w.write(ask)
        if ask.startswith(b"CONNECT"):
            await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
        if eof:
            w.write_eof()
        t0 = time.monotonic()
        try:
            got = await asyncio.wait_for(r.read(), 5)
        except ConnectionError:
            got = b""
        except asyncio.TimeoutError:
            got = None
        for _ in range(40):
            if not px.OPEN:
                break
            await asyncio.sleep(0.05)
        took, left = time.monotonic() - t0, bool(px.OPEN)
        w.close()
        s.close()
        return got, took, left

    tunnel, plain = connect("store.playstation.com:443"), \
        b"GET http://store.playstation.com/ HTTP/1.1\r\n\r\n"
    for name, ask in (("a tunnel", tunnel), ("a plain request", plain)):
        got, took, left = await half(mute, ask)
        check("%s whose client is done and whose site is still: shut soon" % name,
              got == b"" and took < 3 and not left, (got, took, left))
        got, took, left = await half(slow, tunnel) if ask is tunnel else (b"xxxxxx", 1, False)
        check("  and an answer still coming is let finish", got == b"xxxxxx" and not left, (got, took, left))
    got, took, left = await half(brief, tunnel, eof=False)
    check("a site that is done, and a client that never says so: shut soon too",
          got == b"bye" and took < 3 and not left, (got, took, left))
    got, took, left = await half(brief, plain, eof=False)
    check("  at once for a plain request", got == b"bye" and took < 0.35 and not left, (got, took, left))
    write()

    print("who is let in")
    write(ips={"203.0.113.9": DNS_PORT})
    got = await talk(port, connect("example.com:443"))
    check("an address that is not registered: shut, without a word", got == b"", got)
    write()
    write(max=1)
    r1, w1 = await real("127.0.0.1", port)
    await asyncio.sleep(0.2)
    got = await talk(port, connect("example.com:443"))
    check("too many at once from one address: shut", got == b"", got)
    w1.close()
    write(other="block")
    await asyncio.sleep(0.2)
    px.asyncio.open_connection = spy
    got = await talk(port, connect("example.com:443"))
    check("names outside the template shut, when the admin says so",
          got.startswith(b"HTTP/1.1 403 ") and not opened, got)
    px.asyncio.open_connection = real
    got = await talk(port, connect("store.playstation.com:443"), b"hi")
    check("  and the template's still open", got.endswith(b"hi"), got)
    write()
    px.SWEEP = 0.1
    kept = []

    async def quiet(r, w):
        kept.append(w)
        await r.read()

    hold = await asyncio.start_server(quiet, "127.0.0.1", 0)
    write(door={"443": hold.sockets[0].getsockname()[1]})
    sweeper = asyncio.ensure_future(px.sweep())
    r, w = await real("127.0.0.1", port)
    w.write(connect("store.playstation.com:443"))
    await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
    write(ips={})
    try:
        end = await asyncio.wait_for(r.read(), 5)
    except ConnectionError:
        end = b""
    except asyncio.TimeoutError:
        end = None
    await asyncio.sleep(0.2)
    check("one whose service ended: what is open is shut too", end == b"" and not px.OPEN, (end, px.OPEN))
    sweeper.cancel()
    w.close()
    write(ips={"127.0.0.1": DNS_PORT})
    px.SET.fresh()
    with open(px.CONF, "w") as fh:
        fh.write("{broken")
    check("a broken settings file leaves the old settings", px.SET.fresh().ips == {"127.0.0.1": DNS_PORT})
    for s in (server, tls, web, hold):
        s.close()
    t.close()


asyncio.run(main())

print("the relay")
sync = load("templates/smartdns-sync", "sync")
sync.log = sync.log_exception = lambda *a, **k: None
sync.CFG = {"SELF_IP": ME}
sync.PROXY_CONF = os.path.join(tmp, "conf.json")
sync.PROXY_UNIT_FILE = os.path.abspath(__file__)
sync.local_ipv4s = lambda: {ME, "10.9.0.1"}
sync.current_exit_ip = lambda: "8.8.4.4"
sync.is_single = lambda: False
sync.shutil.chown = lambda *a: None
ran, chains, holders, up = [], {}, {}, [False]
sync.foreign_port_holders = lambda ports, unit: holders


class R:
    def __init__(self, code=0, out=""):
        self.returncode, self.stdout, self.stderr = code, out, ""


def fake_sh(*a):
    ran.append(a)
    if a[:2] == ("systemctl", "is-active"):
        return R(0 if up[0] else 3)
    if a[:2] == ("systemctl", "restart"):
        up[0] = True
    if a[:2] == ("systemctl", "disable"):
        up[0] = False
    return R()


def fake_nft(*a):
    name = a[4]
    if a[0] == "list":
        return R(0, "\n".join(chains[name])) if name in chains else R(1)
    if a[:2] == ("add", "chain"):
        chains[name] = []
    elif a[0] == "flush":
        chains[name] = []
    else:
        chains[name].append(" ".join(a[5:]))
    ran.append(("nft",) + a)
    return R()


sync.sh, sync.nft = fake_sh, fake_nft
go = lambda raw, allowed=("5.1.1.1", "5.2.2.2"): sync.apply_proxy(raw, {"p1": 5301}, {"5.1.1.1": "p1"}, set(allowed))
restarts = lambda: len([a for a in ran if a[:2] == ("systemctl", "restart")])
go(None)
check("a panel that does not know of it: nothing", not ran and not chains)
go({"port": 3128, "never": ["9.9.9.9", "junk", 5]})
conf = json.loads(read(sync.PROXY_CONF))
check("on: each address with its own template's resolver", conf["ips"] == {"5.1.1.1": 5301, "5.2.2.2": 53}
      and conf["self"] == [ME] and conf["port"] == 3128, conf)
check("  our other servers and this machine's addresses never opened",
      conf["never"] == ["10.9.0.1", "8.8.4.4", "9.9.9.9"], conf)
check("  shut to everybody not registered, whatever the lock says",
      any("ip saddr != @allowed tcp dport 3128 drop" in r for r in chains["proxy_gate"])
      and any("ipv6 tcp dport 3128 drop" in r for r in chains["proxy_gate"]), chains)
check("  and counted, both ways", "update @up" in chains["proxy_in"][0]
      and "tcp sport 3128 update @down" in chains["proxy_out"][0], chains)
first = [a[:2] for a in ran]
check("  shut before it listens", max(i for i, a in enumerate(ran) if a[0] == "nft")
      < [a[:2] for a in ran].index(("systemctl", "restart")))
n = len([a for a in ran if a[0] == "nft"])
go({"port": 3128, "never": ["9.9.9.9"]}, ("5.1.1.1",))
check("a customer gone: the file only, nobody else's connections dropped", restarts() == 1
      and json.loads(read(sync.PROXY_CONF))["ips"] == {"5.1.1.1": 5301}
      and len([a for a in ran if a[0] == "nft"]) == n)
go({"port": 3128, "ips": ["5.2.2.2", "9.1.1.1"], "max": 50, "other": "block"})
conf = json.loads(read(sync.PROXY_CONF))
check("some plans only: their addresses, and never one that is not let in",
      list(conf["ips"]) == ["5.2.2.2"] and conf["max"] == 50 and conf["other"] == "block", conf)
chains.clear()
go({"port": 3128})
check("the relay's table loaded again: its rules put back", len(chains.get("proxy_gate", [])) == 2, chains)
go({"port": 4128})
check("another port: the rules and the service follow", restarts() == 2
      and all("3128" not in r for c in chains.values() for r in c), chains)
holders[5128] = "xray"
try:
    go({"port": 5128})
    said = ""
except RuntimeError as e:
    said = str(e)
check("a port something else has: said so, and left alone", "xray" in said and not up[0]
      and not any(chains.values()), (said, chains))
holders.clear()
go({"port": 4128})
go({"port": 0})
check("off: stopped, its file and rules gone", not up[0] and not os.path.exists(sync.PROXY_CONF)
      and not any(chains.values()) and sync.PROXY_REPORT["state"] == {"port": 0, "error": ""}, chains)
sync.sh = lambda *a: R(0, "0 0 198.51.100.4:3128 5.1.1.1:5000\n0 0 198.51.100.4:3128 5.1.1.1:5001\n"
                          "0 0 198.51.100.4:3128 5.2.2.2:6000\n")
check("who is on it now", sync.proxy_users(3128) == [["5.1.1.1", 2], ["5.2.2.2", 1]])
sync.is_single = lambda: True
check("a single machine has no doors of the relay's",
      sync.proxy_conf(1, {}, {}, set(), [])["door"] == {})
page = sync.proxy_box({"servers": [{"ip": ME, "n": 1, "proxy": 3128}, {"ip": "198.51.100.5", "n": 2, "proxy": None}]})
check("the customer's page: the address and port, only where it is on",
      ME in page and "3128" in page and "198.51.100.5" not in page and "PS5" in page)
check("  and nothing while it is off", sync.proxy_box({"servers": [{"ip": ME, "n": 1}]}) == ""
      and sync.proxy_box(None) == "")

print("the panel")
panel = load("templates/smartdns-panel", "panel")
panel.log = panel.print = lambda *a, **k: None
store = panel.Store(os.path.join(tmp, "panel.db"))
check("off by itself", panel.proxy_port(store) == 0)
store.set_setting("proxy_port", "3128")
panel.proxy_report(store, ME, {"port": 3128, "error": ""})
check("offered from a relay that says it is on", panel.proxy_on(store, ME) == 3128
      and panel.proxy_on(store, "198.51.100.5") is None)
store.set_setting("proxy_port", "4128")
check("  not while it is on another port still", panel.proxy_on(store, ME) is None)
panel.proxy_report(store, ME, {"port": "x", "error": "e" * 999})
check("  a broken report is not on", panel.proxy_on(store, ME) is None)

store.set_setting("proxy_port", "3128")
panel.proxy_report(store, ME, {"port": 3128, "error": "", "on": [["5.1.1.1", 2], ["x", 1], 7]})
check("who is on it, kept", json.loads(store.setting("proxy_state:" + ME))["on"] == [["5.1.1.1", 2]])
who = {"plan_id": 2}
spec = panel.proxy_spec(store, ME, {"9.9.9.9"})
check("nothing picked: every relay and plan, the rest from the relay", spec == {
    "port": 3128, "max": None, "other": "direct", "never": ["9.9.9.9"]}
    and panel.proxy_shown(store, who, ME) == 3128, spec)
store.set_setting("proxy_relays", '["198.51.100.5"]')
store.set_setting("proxy_plans", '["1"]')
store.set_setting("proxy_max", "50")
store.set_setting("proxy_other", "block")
spec = panel.proxy_spec(store, ME, set())
check("only some relays, only some plans", spec["port"] == 0 and spec["ips"] == [] and spec["max"] == 50
      and spec["other"] == "block" and panel.proxy_spec(store, "198.51.100.5", set())["port"] == 3128
      and panel.proxy_shown(store, who, ME) is None
      and panel.proxy_shown(store, {"plan_id": 1}, ME) == 3128, spec)
store.set_setting("proxy_guide", "0")
check("the guide hidden", panel.proxy_shown(store, {"plan_id": 1}, ME) is None)

print("nginx, the admin panel and the installer")
conf = read("templates", "relay-nginx.conf")
for p, to in ((5291, "$sni_out"), (5292, "${to_exit}_http")):
    block = conf[conf.index("listen 127.0.0.1:%d proxy_protocol;" % p):]
    block = block[:block.index("}\n    ") if to[1] != "{" else block.index("_http;") + 6]
    check("  door %d: loopback, the customer's address taken from the line, routed names only" % p,
          "proxy_pass %s" % to in block, block)
live = "\n".join(l for l in conf.splitlines() if not l.strip().startswith("#"))
check("  read without the module older nginx lacks, for the exit and for the usage both",
      "set_real_ip_from" not in live and "map $customer $to_exit {" in live
      and "log_format usage '$customer " in live
      and '""      $remote_addr;\n        default $proxy_protocol_addr;' in live)
inst = read("tools", "installer-logic.sh")
check("a config nginx refuses does not stay: the one before it goes back",
      'cp -a "$was" /etc/nginx/nginx.conf' in inst and inst.count("\n        nginx_takes\n") == 1
      and "\nnginx_takes\n" in inst and "nginx -t || die" not in inst)
admin = read("templates", "smartdns-admin")
check("a page of its own in the menu, for who may change settings",
      '("proxy", "پروکسی کنسول")' in admin and '"proxy": "settings"' in admin
      and '"proxy-save": "settings"' in admin and '"proxy": "gamepad"' in admin)
adm = load("templates/smartdns-admin", "adm")
adm.STORE = store
adm.relay_list = lambda: [ME, "198.51.100.5"]
adm.setting = adm.wg_setting = lambda k, *a: store.setting(k) or ""
html_ = adm.proxy_admin_page("p")
check("  with what was chosen, and who is on it", "value='3128'" in html_ and "value='50'" in html_
      and "value='block' checked" in html_ and "5.1.1.1" in html_
      and "value='198.51.100.5' checked" in html_ and "value='%s' checked" % ME not in html_)


class Rec:
    to = None
    one = adm.Admin.__dict__["one"]

    def redirect(self, to):
        self.to = to


def save(**form):
    rec = Rec()
    form = dict({"on": "1", "port": "3128", "guide": "1", "other": "direct", "plans_mode": "all",
                 "relay": [ME, "198.51.100.5"]}, **form)
    adm.Admin.action(rec, "proxy-save", {k: v if isinstance(v, list) else [v]
                                         for k, v in form.items()})
    return rec.to


adm.CFG, adm.DB, adm.REQ.admin = {"ADMIN_PATH": "p", "ADMIN_PORT": "9443"}, store.path \
    if hasattr(store, "path") else os.path.join(tmp, "panel.db"), None
adm.panel_mod = lambda: panel
to = save(port="4128", max="60", other="block", relay=[ME])
check("saved: every choice where the relays look for it", "m=!" not in to
      and panel.proxy_spec(store, ME, set())["port"] == 4128
      and panel.proxy_spec(store, ME, set())["max"] == 60
      and panel.proxy_spec(store, ME, set())["other"] == "block"
      and panel.proxy_spec(store, "198.51.100.5", set())["port"] == 0
      and store.setting("proxy_guide") == "1", to)
for bad in ({"port": "443"}, {"port": "8443"}, {"port": "5300"}, {"port": "20001"}, {"port": "x"},
            {"port": "70000"}, {"max": "5"}, {"max": "x"}, {"relay": []}):
    to = save(**bad)
    check("  %s refused, nothing changed" % bad, "m=!" in to and store.setting("proxy_port") == "4128", to)
to = save(on="", port="4128")
check("off, and its port remembered for next time", "m=!" not in to and panel.proxy_port(store) == 0
      and "value='4128'" in adm.proxy_admin_page("p"), to)
logic = read("tools", "installer-logic.sh")
check("the installer brings it, off, and takes it away", "payload SMARTDNS_PROXY >" in logic
      and "enable_service smartdns-proxy" not in logic
      and "systemctl disable --now smartdns-proxy.service" in logic)
unit = read("templates", "smartdns-proxy.service")
check("it does not run as root", "User=proxy" in unit and "NoNewPrivileges=yes" in unit)

print()
if fails:
    print("%d failed" % len(fails))
    sys.exit(1)
print("all passed")
