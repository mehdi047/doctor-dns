#!/usr/bin/env python3
"""A watch that shows IP addresses too: the panel, the admin page, the relay.

What has to hold: only one named, active customer with a VPN; a relay is told
that customer's tunnel addresses there and no other's; "close it now" reaches
the relay; a restart never opens the same request twice; the profile's way is
taken back at the end; what comes back is checked before it is shown, the
ones without a name first. test-trace-net.py has the opening itself, with
real packets.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")
way = load("templates/smartdns-ipway", "ipway")
panel.log = sync.log = admin.log = lambda *a: None
R1, R2 = "203.0.113.5", "203.0.113.6"
tmp = tempfile.mkdtemp()

store = panel.Store(os.path.join(tmp, "panel.db"))
now = panel.now()
for name, status in (("ali", "active"), ("reza", "active"), ("sara", "suspended"), ("omid", "active")):
    store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at)"
              " VALUES (?, ?, ?, 1, '2099-01-01T00:00:00+00:00')", (name, now, status))
for uid, relay, ip in ((1, R1, "10.66.0.2"), (1, R2, "10.66.0.9"), (2, R1, "10.66.0.3"),
                       (3, R1, "10.66.0.4")):
    priv, pub = panel.wg_keypair()
    store.run("INSERT INTO wg_devices (user_id, relay, address, public_key, private_key,"
              " created_at) VALUES (?, ?, ?, ?, ?, ?)",
              (uid, relay, ip, pub, panel.seal(priv.encode()), now))
    store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (?, ?, ?, 1)", (uid, ip, now))
CN = "dd-1-0123456789ab"
store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (1, '5.120.1.2', ?, 0)", (now,))
store.run("INSERT INTO ovpn_devices (user_id, relay, address, address_tcp, cn, cert, private_key,"
          " created_at) VALUES (1, ?, '10.67.0.5', '10.67.128.5', ?, 'c', 'k', ?)", (R1, CN, now))
store.run("INSERT INTO l2tp_accounts (user_id, name, password, created_at)"
          " VALUES (1, 'dd1', 'x', ?)", (now,))

print("whose way is opened")
check("no VPN on, nobody's", panel.trace_who(store, 1, R1) is None)
store.set_setting("wg_on", "1")
who = panel.trace_who(store, 1, R1)
check("WireGuard: this customer's address on this relay", who["addrs"] == ["10.66.0.2"]
      and not who["cns"] and not who["l2tp"], who)
store.set_setting("ovpn_on", "1")
store.set_setting("l2tp_on", "1")
store.set_setting("l2tp_ipsec", "0")
who = panel.trace_who(store, 1, R1)
check("and OpenVPN's two, and the L2TP account", who["addrs"]
      == ["10.66.0.2", "10.67.0.5", "10.67.128.5"] and who["cns"] == [CN] and who["l2tp"] == "dd1", who)
check("with every address their DNS may come from", "5.120.1.2" in who["ips"])
check("nobody else's in it", not set(who["addrs"]) & {"10.66.0.3", "10.66.0.4", "10.66.0.9"})
check("not a customer whose service is off, nor one with no VPN",
      panel.trace_who(store, 3, R1) is None and panel.trace_who(store, 4, R1) is None)


def job(**more):
    store.set_setting("watch_job", json.dumps(dict(
        {"id": "abc", "target": "ali", "seconds": 600, "asked_at": panel.now()}, **more)))


def ago(seconds):
    return panel.datetime.fromtimestamp(time.time() - seconds, panel.timezone.utc).isoformat()


job()
check("a watch without the tick opens nothing", "trace" not in panel.watch_job(store, R1))
job(uid=1)
check("with it, each relay hears of its own", panel.watch_job(store, R1)["trace"]["cns"] == [CN]
      and panel.watch_job(store, R2)["trace"]["addrs"] == ["10.66.0.9"])
job(uid=1, asked_at=ago(400))
check("a relay that comes back late does not open it", "trace" not in panel.watch_job(store, R1))
job(uid=1, stop=True, asked_at=ago(400))
check("closing is said for as long as it could be open",
      panel.watch_job(store, R1) == {"id": "abc", "stop": True})

print("the admin's page")
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(os.path.join(tmp, "panel.db"))
admin.panel_mod = lambda: panel
admin.relay_list = lambda: [R1, R2]
store.set_setting("wg_pub:" + R1, panel.wg_keypair()[1])
store.set_setting("wg_pub:" + R2, panel.wg_keypair()[1])


class Rec:
    went = None

    def redirect(self, to, *_):
        self.went = to


Rec.one = staticmethod(admin.Admin.one)
Rec.action = admin.Admin.action


def act(verb, **form):
    r = Rec()
    r.action(verb, {k: [v] for k, v in form.items()})
    return r.went, json.loads(store.setting("watch_job"))


store.set_setting("watch_job", "null")
for target, why in (("", "nobody named"), ("nobody", "no such customer"), ("sara", "service off"),
                    ("omid", "no VPN")):
    went, j = act("watch-start", target=target, seconds="600", ips="1")
    check("refused: " + why, "m=!" in went and j is None, went)
went, j = act("watch-start", target="5.120.1.2", seconds="600", ips="1")
check("by an address of theirs too, for ten minutes", j["uid"] == 1 and j["seconds"] == 600
      and j["target"] == "ali", j)
page = admin.watch_card(lambda t: t)
check("while open: how to connect, a temporary config, and the button",
      "watch-stop" in page and page.count("کانفیگ موقت وایرگارد — رله") == 2 and "Send All Traffic" in page)
dev = store.one("SELECT * FROM wg_devices WHERE address = '10.66.0.2'")
full, usual = admin.wg_full_config(dev), admin.wg_config(dev)
check("the temporary config is theirs, with everything in it",
      "AllowedIPs = 0.0.0.0/0, ::/0\n" in full and "AllowedIPs = %s/32" % R1 in usual
      and [l for l in full.splitlines() if "Allowed" not in l]
      == [l for l in usual.splitlines() if "Allowed" not in l])
panel.record_trace(store, R1, {"id": j["id"], "on": True, "error": "", "rows": [
    ["1.2.3.4", 443, "tcp", 9000000, False, "www.ea.com"],
    ["34.107.5.23", 15021, "udp", 5000, False, ""],
    ["34.107.5.24", 15022, "udp", 50, True, "<script>x"],
    ["bad", 1, "udp", 5, False, ""], ["1.1.1.1", 1, "icmp", 5, False, ""], ["1.1.1.1"], None]})
page = admin.watch_card(lambda t: t)
check("what it opened: the one with no name first", 0 < page.find("34.107.5.23") < page.find("1.2.3.4")
      and "UDP 15021" in page)
check("only what is well formed, and nothing as HTML", "bad" not in page.split("<table>")[1].split(
      "</table>")[0].replace("class='bad'", "") and "<script>x" not in page and "1.1.1.1" not in page)
went, j = act("watch-stop")
check("close it now", j["stop"] is True and panel.watch_job(store, R1) == {"id": j["id"], "stop": True})
page = admin.watch_card(lambda t: t)
check("then no button and no config, the addresses still there",
      "watch-stop" not in page and "کانفیگ موقت وایرگارد — رله" not in page and "34.107.5.23" in page)
went, _ = act("watch-stop")
check("closed twice is not an error", "m=!" not in went)
went, j = act("watch-start", target="ali", seconds="600")
check("names only: five minutes at most, and nobody's way opened",
      "uid" not in j and j["seconds"] == 300 and "34.107.5.23" not in admin.watch_card(lambda t: t))
for k in ("trace:" + R1,):
    old = json.loads(store.setting(k))
    old["at"] -= 90000
    store.set_setting(k, json.dumps(old))
panel.record_trace(store, R2, None)
check("gone after a day", not store.q("SELECT 1 FROM settings WHERE key LIKE 'trace:%'"))

print("a single server, which has no VPN to count in")
check("with relays only, the tick is there", "name='ips'" in admin.watch_card(lambda t: t))
store.set_setting("single:" + R1, "1")
check("one of two is single: the tick stays, and nobody's way is opened on that one",
      "name='ips'" in admin.watch_card(lambda t: t) and panel.trace_who(store, 1, R1) is None
      and panel.trace_who(store, 1, R2) is not None)
store.set_setting("single:" + R2, "1")
page = admin.watch_card(lambda t: t)
check("all single: no tick and no ten minutes, the reason in their place, the names as ever",
      "name='ips'" not in page and "value='600'" not in page and "آی‌پی‌ها روی تک‌سرور دیده نمی‌شوند" in page
      and "watch-start" in page and page.count("<select") == page.count("</select>") == 1, page[:900])
went, j2 = act("watch-start", target="ali", seconds="600", ips="1")
check("  asked for anyway, it says why and starts nothing", "m=!" in went and j2["id"] == j["id"], went)
went, j2 = act("watch-start", target="ali", seconds="120")
check("  the names still start", "m=!" not in went and j2["id"] != j["id"] and "uid" not in j2, went)
for r in (R1, R2):
    store.set_setting("single:" + r, "")
lone, admin.one_server = admin.one_server, lambda: True
page = admin.watch_card(lambda t: t)
why = page[page.find("<p class='muted'>آی‌پی‌ها روی تک‌سرور"):].split("</p>")[0]
check("the same on a single server with its own panel", "name='ips'" not in page and why)
check("  its pages swap the words of two servers, and the reason stays as written",
      admin.one_server_words(why) == why, admin.one_server_words(why))
admin.one_server = lone

print("the relay")
said, sync.is_single = [], lambda: False
sync.IPWAY = sync.WATCH = __file__
sync.TRACE_LAST = os.path.join(tmp, "last")
sync.OVPN_DIR = tmp
again = []
sync.ovpn_again = lambda cns: again.append(set(cns))
sync.l2tp_inner = lambda name: "10.68.0.7"


def verb(v, data=None):
    said.append((v, data))
    return {"trace": {"on": True}, "untrace": {"on": False}, "traced": {
        "rows": [["34.107.5.23", 15021, "udp", 5000, False]]}}[v]


sync.ipway_verb = verb
sync.run_watch = lambda j: None
sync.TRACE_EVERY = 0.05


class NoWatch:
    stdout = ['{"t": 1, "ip": "5.120.1.2", "name": "game.example", "v": "direct 34.107.5.23",'
              ' "a": ["34.107.5.23"]}\n', "not json\n", "[]\n"]

    def __init__(self, *a, **k):
        pass

    def poll(self):
        return 0


real_popen, sync.subprocess.Popen = sync.subprocess.Popen, NoWatch
order = {"id": "j1", "target": "ali", "seconds": 600, "trace": who}
sync.start_watch(order)
time.sleep(0.4)
first = said[0]
check("the customer's addresses, the L2TP one as it is now, and how long",
      first[0] == "trace" and first[1]["addrs"] == who["addrs"] + ["10.68.0.7"]
      and 590 <= first[1]["seconds"] <= 600, first)
rep = sync.TRACE["report"]
check("reported while it runs, with the name when one was asked",
      rep["on"] and rep["rows"] == [["34.107.5.23", 15021, "udp", 5000, False, "game.example"]], rep)
clients = {CN: {"udp": "10.67.0.5", "tcp": "10.67.128.5", "routes": []},
           "dd-2-0123456789ab": {"udp": "10.67.0.6", "tcp": "10.67.128.6", "routes": []}}
for proto in ("udp", "tcp"):
    sync.ovpn_ccd(proto, clients)
ccd = lambda proto, cn: open(os.path.join(tmp, "smartdns-ccd-" + proto, cn)).read()
check("OpenVPN: this profile is given the way, no other", all(
    "redirect-gateway" in ccd(p, CN) and "redirect" not in ccd(p, "dd-2-0123456789ab")
    for p in ("udp", "tcp")))
sync.start_watch({"id": "j1", "stop": True})
check("told to close, it closes", said[-1][0] == "untrace" and not sync.TRACE["thread"].is_alive())
check("  the profile as it was, and told to connect again", "redirect" not in ccd("udp", CN)
      and "redirect" not in ccd("tcp", CN) and "ifconfig-push" in ccd("udp", CN) and again == [{CN}], again)
check("  and the last word says so", sync.TRACE["report"]["on"] is False and sync.TRACE["report"]["rows"])
said.clear()
sync.WATCH_DONE["id"] = None
sync.start_watch(order)
check("started anew and asked the same again: not opened", not said)
sync.start_watch(dict(order, id="j2", seconds=10, trace={"addrs": ["8.8.8.8", "10.1.1.1", 5],
                      "cns": ["../../etc", 7], "l2tp": "a b", "ips": ["x"]}))
time.sleep(0.2)
check("what is not a tunnel address of ours is not passed on", said[0][1]["addrs"] == [], said[:1])
sync.stop_watch()


def broken(v, data=None):
    said.append((v, data))
    return {"error": "no nftables"} if v == "trace" else {}


sync.ipway_verb = broken
sync.start_watch(dict(order, id="j3"))
sync.TRACE["thread"].join(5)
check("one that fails says why, and still closes", sync.TRACE["report"]["error"] == "no nftables"
      and said[-1][0] == "untrace")
sync.subprocess.Popen = real_popen
status = ("TITLE,OpenVPN\nHEADER,CLIENT_LIST,Common Name,Real Address,Client ID,Peer ID\n"
          "CLIENT_LIST,%s,1.2.3.4:5,17,0\nCLIENT_LIST,dd-2-0123456789ab,1.2.3.5:5,18,1\nEND\n" % CN)
check("OpenVPN's client ids, this profile's only", sync.ovpn_cids(status, {CN}) == ["17"])
check("at most ten minutes, five for names alone", sync.watch_seconds({"seconds": 9999, "trace": who})
      == 600 and sync.watch_seconds({"seconds": 9999}) == 300)

print("the firewall")
text = way.trace_nft("eth0", True)
check("private networks and port 25 leave the chain before anything is let by",
      text.index("ip daddr @private return") < text.index("tcp dport 25 return")
      < text.index("meta mark set meta mark | 0x40000000"))
check("the addresses have a time limit", "flags timeout" in text)
# Ubuntu 22.04's kernel (5.15.0-46) takes that look-up in prerouting only, and
# refused the whole table: no address was ever shown there.
where = text.index("fib saddr . iif oif missing drop")
check("L2TP's own-address look-up is in prerouting, where every kernel takes it",
      text.count("fib ") == 1 and text.rindex("type filter hook ", 0, where)
      == text.index("type filter hook prerouting"))
for t in (sync.wg_nft_text(1), sync.ovpn_nft_text(), sync.l2tp_nft_text()):
    lines = t.split("chain forward")[1].splitlines()
    check("each lock: the mark, then the drops", "0x40000000 == 0x40000000 accept" in lines[2]
          and "drop" in lines[3] and "drop" in lines[4])

print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
