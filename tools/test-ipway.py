#!/usr/bin/env python3
"""The operator's own IP addresses, by the customers' tunnels to an exit.

What has to hold: the admin's list takes addresses, ranges and first-last with
a note, and refuses private, huge and the relay's own; a WireGuard config
names a template's addresses only once the relay has a way to an exit, and the
customer is told when theirs is out of date; OpenVPN is given them as it
connects; a relay is told only active customers, its own template's list each,
an exit only what is listed; L2TP carries everything only when ticked, an
address of its own for each account then, and its lock opens only while
smartdns-ipway is up; the relay goes on by itself with the panel down; and
the firewall it writes lets nothing else pass. test-ipway-net.py has the same
with real packets.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import sys
import tempfile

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


def read(path):
    return open(os.path.join(ROOT, path), encoding="utf-8").read()


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")
way = load("templates/smartdns-ipway", "ipway")
doctor = load("templates/smartdns-doctor", "doctor")
panel.log = sync.log = admin.log = lambda *a: None

print("what the admin may type")
R1, R2, MAIN, NODE = "203.0.113.5", "203.0.113.6", "198.51.100.1", "198.51.100.2"
got = panel.ipway_parse("34.107.0.0/17  Creative servers\n\n# a remark\n34.1.2.3\n"
                        "34.5.0.1 - 34.5.0.2 two\n34.107.5.9/24", [R1])
check("an address, a range, first-last, each with its note",
      got == [("34.107.0.0/17", "Creative servers"), ("34.1.2.3/32", ""), ("34.5.0.1/32", "two"),
              ("34.5.0.2/32", "two"), ("34.107.5.0/24", "")], got)
for text, why in (("10.1.2.3", "private"), ("192.168.1.0/24", "private"), ("0.0.0.0/0", "everything"),
                  ("32.0.0.0/7", "too wide"), ("203.0.113.0/24", "the relay's own"),
                  ("example.com", "a name"), ("2001:db8::1", "IPv6"), ("1.2.3.9-1.2.3.4", "backwards"),
                  ("224.0.0.1", "multicast"), ("\n".join("5.%d.0.0/16" % i for i in range(201)), "too many"),
                  ("\n".join("%d.0.0.0/8" % i for i in range(20, 30)), "too much in all")):
    try:
        panel.ipway_parse(text, [R1])
        check("refused: " + why, False)
    except ValueError:
        check("refused: " + why, True)

print("in the panel")
db = os.path.join(tempfile.mkdtemp(), "panel.db")
store = panel.Store(db)
now = panel.now()
for name, default in (("کامل", 1), ("بازی", 0)):
    store.run("INSERT INTO templates (name, is_default, created_at) VALUES (?, ?, ?)",
              (name, default, now))
for name, status, tid in (("ali", "active", 1), ("reza", "active", 2), ("sara", "suspended", 2)):
    store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
              " VALUES (?, ?, ?, 1, '2099-01-01T00:00:00+00:00', ?)", (name, now, status, tid))
user = lambda uid: store.one("SELECT * FROM users WHERE id = ?", (uid,))
for uid, ip in ((1, "10.66.0.2"), (2, "10.66.0.3"), (3, "10.66.0.4")):
    priv, pub = panel.wg_keypair()
    store.run("INSERT INTO wg_devices (user_id, relay, address, public_key, private_key,"
              " created_at) VALUES (?, ?, ?, ?, ?, ?)",
              (uid, R1, ip, pub, panel.seal(priv.encode()), now))
    store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (?, ?, ?, 1)", (uid, ip, now))
for cidr in ("34.107.0.0/17", "34.107.5.0/24"):
    store.run("INSERT INTO custom_ips (cidr, added_at, group_id) VALUES (?, ?, 1)", (cidr, now))
store.run("INSERT INTO custom_groups (id, name, created_at) VALUES (1, 'بازی', ?)", (now,))
check("in a template only when its group is ticked; the default has them all",
      panel.ipway_lists(store) == {1: ["34.107.0.0/17"]}, panel.ipway_lists(store))
tick = lambda key: store.run("INSERT INTO template_services (template_id, service_key, group_key)"
                             " VALUES (2, ?, 'main')", (key,))
tick("cg1")
store.run("INSERT INTO custom_ips (cidr, added_at) VALUES ('5.5.5.5/32', ?)", (now,))
check("one in no group goes with the ungrouped domains",
      panel.ipway_lists(store)[2] == ["34.107.0.0/17"])
tick("custom")
check("  and does once they are ticked",
      panel.ipway_lists(store)[2] == ["5.5.5.5/32", "34.107.0.0/17"], panel.ipway_lists(store))
off = lambda cidr: store.run("INSERT INTO template_domains_off (template_id, domain)"
                             " VALUES (2, ?)", (cidr,))
off("5.5.5.5/32")
check("  unless switched off there, one at a time",
      panel.ipway_lists(store)[2] == ["34.107.0.0/17"]
      and "5.5.5.5/32" not in store.bypass_for(2, panel.live_catalogue(store, panel.CATALOGUE)))
store.run("DELETE FROM custom_ips WHERE cidr = '5.5.5.5/32'")
# From here on the default template has none, as a template of its own would.
real_lists = panel.ipway_lists
panel.ipway_lists = lambda s: {t: v for t, v in real_lists(s).items() if t != 1}
relays, nodes = [R1, R2], [NODE]


def relay_spec(relay=R1, off=()):
    by_ip, _ = store.profiles(panel.CATALOGUE, 1)
    return panel.ipway_relay_spec(store, relay, relays, nodes, MAIN, by_ip, set(off))


check("nothing is built while no tunnel is on", not relay_spec()["links"]
      and not panel.ipway_exit_spec(store, MAIN, relays)["relays"])
store.set_setting("wg_on", "1")
spec = relay_spec()
check("a relay gets a link to every exit, the main one first",
      [l["exit"] for l in spec["links"]] == [MAIN, NODE] and spec["order"] == [0, 1]
      and [l["port"] for l in spec["links"]] == [51830, 51831], spec)
check("  the list once, without overlaps", spec["lists"] == {"2": ["34.107.0.0/17"]}, spec["lists"])
check("  and only active customers whose template lists any",
      spec["clients"] == {"10.66.0.3": "2"}, spec["clients"])
check("  not one who is off this relay", relay_spec(off=[2])["clients"] == {})
second = relay_spec(R2)
check("another relay: its own address and key, the same exits",
      second["addr"] == "10.69.0.2" and second["priv"] != spec["priv"]
      and [l["peer"] for l in second["links"]] == [l["peer"] for l in spec["links"]])
check("asked again: the same keys", relay_spec() == spec)
store.run("UPDATE users SET exit = ? WHERE id = 2", (NODE,))
check("a customer's own exit", relay_spec()["custom"] == {"10.66.0.3": 1})
store.run("UPDATE users SET exit = NULL WHERE id = 2")
ends = {h: panel.ipway_exit_spec(store, h, relays) for h in (MAIN, NODE)}
check("an exit is told the relays, its port on them, and what is listed",
      [(r["ip"], r["addr"], r["port"]) for r in ends[NODE]["relays"]]
      == [(R1, "10.69.0.1", 51831), (R2, "10.69.0.2", 51831)]
      and ends[NODE]["nets"] == ["34.107.0.0/17"] and ends[MAIN]["addr"] == "10.69.255.1", ends)
check("no private key goes to the other end",
      spec["priv"] not in json.dumps(ends) and ends[MAIN]["priv"] not in json.dumps(spec))
check("the keys are counted among the sealed", ("ip_way_ends", "private_key") in panel.SEALED_KEYS
      and ("ip_way_ends", "private_key") in admin.SEALED_KEYS)

print("the addresses the program comes with")
kept_cat, kept_rows = panel.CATALOGUE, store.q("SELECT * FROM custom_ips")
shipped = [g for s in json.loads(read("domains/services.json"))["services"] for g in s["groups"] if g.get("ips")]
check("every range of theirs is one an admin could have typed", shipped and all(
    [c for c, _ in panel.ipway_parse("\n".join(g["ips"]), [R1])] == g["ips"] for g in shipped))
panel.CATALOGUE = [{"key": "steam", "groups": [
    {"key": "main", "domains": ["steam.example"]},
    {"key": "cs2", "domains": [], "ips": ["155.133.226.0/24", "162.254.196.0/24"]},
    {"key": "rare", "domains": [], "ips": ["9.9.9.0/24"], "opt_in": True}]}]
store.run("DELETE FROM custom_ips")
store.run("DELETE FROM template_services WHERE service_key = 'steam'")
check("the default template has them, but what is off until asked for",
      real_lists(store) == {1: ["155.133.226.0/24", "162.254.196.0/24"]}, real_lists(store))
store.run("INSERT INTO template_services (template_id, service_key, group_key) VALUES (2, 'steam', 'cs2')")
store.run("INSERT INTO template_domains_off (template_id, domain) VALUES (2, '162.254.196.0/24')")
check("another only when ticked, without what was taken out",
      real_lists(store)[2] == ["155.133.226.0/24"], real_lists(store))
store.run("DELETE FROM template_services WHERE service_key = 'steam'")
store.run("DELETE FROM template_domains_off WHERE domain = '162.254.196.0/24'")
panel.CATALOGUE = kept_cat
for r in kept_rows:
    store.run("INSERT INTO custom_ips (cidr, note, added_at, group_id) VALUES (?, ?, ?, ?)",
              (r["cidr"], r["note"], r["added_at"], r["group_id"]))

print("the customer's config")
dev = lambda uid=2: store.one("SELECT * FROM wg_devices WHERE user_id = ?", (uid,))
check("no way up yet: nothing named, nothing out of date",
      panel.wg_routes(store, dev()) == [] and not panel.wg_stale(store, dev()))
panel.record_ipway_state(store, R1, {"on": True, "links": {"0": None}})
check("  nor while the relay reaches no exit", not panel.ipway_ready(store, R1))
panel.record_ipway_state(store, R1, {"on": True, "links": {"0": 12, "1": None, "9": 3}})
check("the relay reached one: ready, which one kept",
      panel.ipway_ready(store, R1) and json.loads(store.setting("ipway_state:" + R1))["links"]
      == {MAIN: True, NODE: False})
check("now the list goes in, and the old config is out of date",
      panel.wg_routes(store, dev()) == ["34.107.0.0/17"] and panel.wg_stale(store, dev()))
check("  another template's customer: not", panel.wg_routes(store, dev(1)) == []
      and not panel.wg_stale(store, dev(1)))
store.set_setting("wg_key:" + R1, panel.wg_keypair()[1])
conf = panel.wg_config(store, dev()["id"])
if conf:
    check("  AllowedIPs has the relay and the list",
          "AllowedIPs = %s/32, 34.107.0.0/17" % R1 in conf, conf.split("[Peer]")[-1])
panel.wg_taken(store, dev())
check("taken: up to date", not panel.wg_stale(store, dev()))
store.run("DELETE FROM custom_ips WHERE cidr = '34.107.0.0/17'")
check("the list changes: out of date again", panel.wg_stale(store, dev()))
check("the page and the bot say so", 'd.get("stale")' in read("templates/smartdns-sync")
      and 'd.get("stale")' in read("examples/telegram-bot/bot.py")
      and '"stale": wg_stale(store, d)' in read("templates/smartdns-panel"))

print("OpenVPN")
cc = sync.clean_ovpn_clients([{"cn": "c" * 8, "udp": "10.67.0.2", "tcp": "10.67.128.2",
                               "routes": ["34.107.5.0/24", "0.0.0.0/0", "x\npush y"]}])
src = read("templates/smartdns-sync")
check("the list is pushed as the app connects, valid ranges only",
      'push \\"route %s %s\\"' in src
      and all([str(n) for n in v.get("routes") or []] == ["34.107.5.0/24"]
              for v in cc.values()), cc)

print("L2TP carrying everything")
store.set_setting("l2tp_on", "1")
store.set_setting("l2tp_psk", "My-Key.2026!")
for uid in (1, 2):
    panel.l2tp_account(store, uid)
panel.l2tp_addresses(store)
fours = lambda: store.q("SELECT user_id, ip FROM ips WHERE wg = 4 ORDER BY user_id")
check("off by default: no addresses, nothing carried", not fours()
      and relay_spec()["through"] is None and "addr" not in json.dumps(
          panel.l2tp_spec(store, R1)["accounts"]))
store.set_setting("l2tp_through", "1")
panel.l2tp_addresses(store)
panel.l2tp_addresses(store)
held = {r["user_id"]: r["ip"] for r in fours()}
check("ticked: one address for each account, once", sorted(held) == [1, 2]
      and len(set(held.values())) == 2 and all(v.startswith("10.68.") for v in held.values()), held)
spec = relay_spec()
check("the relay carries the active ones, each by their template",
      spec["through"] == sorted(held.values()) and spec["clients"].get(held[2]) == "2", spec)
ls = panel.l2tp_spec(store, R1)
check("and is told each account's address", ls["through"] is True
      and {a["addr"] for a in ls["accounts"]} == set(held.values()), ls)
store.run("UPDATE users SET status = 'expired' WHERE id = 1")
check("the plan over: out of the carried at once", relay_spec()["through"] == [held[2]])
store.run("UPDATE users SET status = 'active' WHERE id = 1")
addresses = sync.clean_l2tp_addresses(ls["accounts"])
accounts = sync.clean_l2tp_accounts(ls["accounts"])
secrets = sync.l2tp_secrets_text("", accounts, addresses)
check("each account only on its own address",
      all(re.search(r'"%s" \S+ "\S+" %s #' % (n, re.escape(a)), secrets)
          for n, a in addresses.items()) and len(addresses) == 2, secrets)
check("  one with none has no line", "dd" not in sync.l2tp_secrets_text("", accounts, {}))
check("  xl2tpd gives none of its own", "assign ip = no" in sync.l2tp_xl2tpd_text(True)
      and "ip range" not in sync.l2tp_xl2tpd_text(True)
      and "ip range = 10.68.0.2" in sync.l2tp_xl2tpd_text())
shut, opened = sync.l2tp_nft_text(True, False), sync.l2tp_nft_text(True, True)
check("the lock: as it was, or the relay's own services alone",
      "hook forward" in shut and "hook forward" not in opened
      and "th dport { %s } accept" % sync.L2TP_OPEN in opened and "22" not in sync.L2TP_OPEN)
sync.IPWAY_STATE["report"] = {"on": False, "error": "x"}
check("it opens only while smartdns-ipway is up", not sync.ipway_through())
sync.IPWAY_STATE["report"] = {"on": True, "through": True}
check("  and then it does", sync.ipway_through())
store.set_setting("l2tp_through", "0")
panel.l2tp_addresses(store)
check("unticked: every address off", not fours())
store.set_setting("l2tp_through", "1")
panel.l2tp_addresses(store)
check("  ticked again: the same ones", {r["user_id"]: r["ip"] for r in fours()} == held)
store.run("DELETE FROM l2tp_accounts WHERE user_id = 1")
check("an account deleted takes its address", [r["user_id"] for r in fours()] == [2])
store.set_setting("l2tp_through", "0")
panel.l2tp_addresses(store)

print("on the relay, the panel down")
ran = []
sync.IPWAY = __file__
sync.is_single = lambda: False
sync.run_ipway = lambda s: (ran.append(s), {"on": True, "pick": len(ran)})[1]
sync.IPWAY_STATE.update(spec=None, report=None)
sync.apply_ipway(None)
check("a panel that never said anything: nothing is touched", ran == [])
sync.apply_ipway({"role": "relay", "links": []})
sync.apply_ipway(None)
check("no answer: the last thing said, looked after again", len(ran) == 2 and ran[0] == ran[1])

print("the firewall")
k = panel.wg_keypair()
raw = {"role": "relay", "priv": k[0], "addr": "10.69.0.1", "order": [1, 0],
       "links": [{"slot": 0, "port": 51830, "peer": k[1]}, {"slot": 1, "port": 51831, "peer": k[1]},
                 {"slot": 2, "port": 51832, "peer": "bad; drop"}],
       "lists": {"2": ["34.107.0.0/17", "10.0.0.0/8", "0.0.0.0/0"], "x;": ["34.1.1.1/32"]},
       "clients": {"10.66.0.3": "2", "8.8.8.8": "2", "10.66.0.9": "7"},
       "custom": {"10.66.0.3": 0}, "through": None}
clean = way.clean_relay(raw)
check("only what is valid is taken", clean["lists"] == {"2": ["34.107.0.0/17"]}
      and clean["clients"] == {"10.66.0.3": "2"} and [l["slot"] for l in clean["links"]] == [0, 1],
      clean)
check("the first exit that answers, or the first", way.pick_slot([1, 0], {0}) == 0
      and way.pick_slot([1, 0], set()) == 1 and way.pick_slot([], set()) is None)
text = way.relay_nft(clean, "eth0", 1, True)
check("only a listed address of the customer's own template is marked",
      "ip saddr @c2 ip daddr @n2 meta mark set 0xdd0002" in text and text.count("meta mark set 0x") == 2)
check("  the rest is dropped both ways", 'oifname "ddip*" drop' in text
      and 'iifname "ddip*" drop' in text and 'iifname "eth0" oifname "eth0" drop' in text)
check("  L2TP is nowhere in it unless ticked", "ppp" not in text)
full = way.relay_nft(way.clean_relay(dict(raw, through=["10.68.0.2", "10.66.0.3"])), "eth0", 1, False)
check("  ticked: no private address, no email port, only who is let in",
      "ip daddr @private drop" in full and "tcp dport 25 drop" in full
      and "ip saddr != @through drop" in full and "elements = { 10.68.0.2 }" in full)
exit_text = way.exit_nft(way.clean_exit(ends[MAIN]), "ens5", True)
check("an exit passes only what is listed", "ip saddr @relays ip daddr @nets" in exit_text
      and 'iifname "ddip*" drop' in exit_text)
try:
    way.clean_exit(dict(ends[MAIN], priv="x"))
    check("a bad key is refused", False)
except ValueError:
    check("a bad key is refused", True)

print("the admin panel")
admin.CFG = {"ADMIN_PATH": "p"}
store.db.close()
admin.STORE = admin.Store(db)
admin.STORE.db.execute("PRAGMA foreign_keys")
admin.relay_list = lambda: relays
admin.exit_address = lambda: MAIN
admin.one_server = lambda: False
admin.panel_mod = lambda: panel
admin.seller = lambda: None
panel.ipway_lists = real_lists


class Rec:
    """The admin's pages and saves, without a browser."""
    action, one = admin.Admin.action, staticmethod(admin.Admin.one)
    domains, template_editor = admin.Admin.domains, admin.Admin.template_editor

    def redirect(self, path, headers=None):
        self.went = path

    def __getattr__(self, name):
        return lambda *a, **kw: None


def act(rest, **form):
    r = Rec()
    r.action(rest, {k: v if isinstance(v, list) else [v] for k, v in form.items()})
    return r.went


held = lambda: {x["cidr"]: (x["group_id"], x["note"]) for x in admin.STORE.q(
    "SELECT * FROM custom_ips")}
game = admin.STORE.one("SELECT * FROM templates WHERE id = 2")
page = Rec().domains()
check("the domains page has them, and how each relay is doing",
      "34.107.5.0/24" in page and R1 in page and MAIN in page and "/ips-add'" in page)
act("ips-add", ips="1.2.3.0/24", note="<b>x</b>")
act("ips-add", ips="1.2.4.4, 1.2.5.1 - 1.2.5.2  1.2.6.0/24")
check("added, with a note, in no group", held()["1.2.3.0/24"] == (None, "<b>x</b>")
      and held()["1.2.4.4/32"] == (None, None), held())
check("  several in one go, a range written with spaces among them",
      {"1.2.5.1/32", "1.2.5.2/32", "1.2.6.0/24"} <= set(held()), held())
for c in ("1.2.5.1/32", "1.2.5.2/32", "1.2.6.0/24"):
    act("ips-del", cidr=c)
page = Rec().domains()
check("  shown as typed, safely", "&lt;b&gt;x" in page and "<b>x" not in page
      and "<code dir='ltr'>1.2.4.4</code>" in page)
went, n = act("ips-add", ips="7.7.7.7 10.0.0.1"), len(held())
check("one bad line: nothing is saved, and it says which",
      "10.0.0.1" in went and "7.7.7.7/32" not in held(), went)
check("nothing typed, or a group that is not there", "!" in act("ips-add", ips="")
      and "!" in act("ips-add", ips="7.7.7.7", group="99") and len(held()) == n)
act("ips-add", ips="1.2.4.4", group="1")
check("added again with a group: moved to it", held()["1.2.4.4/32"][0] == 1)
check("  the same again: said to be there", "!" in act("ips-add", ips="1.2.4.4", group="1"))
act("ips-add", ips="1.2.4.4", note="hey", group="1")
editor = Rec().template_editor(game)
check("a template's page: a group's with its domains, the others at the foot",
      "name='d' value='1.2.4.4/32' checked" in editor and "name='c' value='1.2.3.0/24' checked"
      in editor, "")
act("template-rules", id="2")
check("unticked at the foot: out of this template only",
      "1.2.3.0/24" not in panel.ipway_lists(admin.STORE)[2]
      and "1.2.3.0/24" in panel.ipway_lists(admin.STORE)[1])
act("template-rules", id="2", c=["1.2.3.0/24"])
check("  ticked: back", "1.2.3.0/24" in panel.ipway_lists(admin.STORE)[2])
act("template-save", id="2", g=["cg1.main"], d=["34.107.5.0/24"])
check("one of a group's unticked: only that one out",
      panel.ipway_lists(admin.STORE)[2] == ["1.2.3.0/24", "34.107.5.0/24"],
      panel.ipway_lists(admin.STORE))
act("template-save", id="2", g=[], d=[])
check("the group unticked: all of its out, the ungrouped as they were",
      panel.ipway_lists(admin.STORE)[2] == ["1.2.3.0/24"])
act("template-save", id="2", g=["cg1.main"], d=[])
act("ips-del", cidr="1.2.3.0/24")
check("deleted", "1.2.3.0/24" not in held() and "34.107.5.0/24" in held())
act("group-del", id="1")
check("a group deleted takes its addresses", held() == {} and not admin.STORE.one(
    "SELECT 1 FROM template_domains_off"), held())
check("a reseller may not change them", {"ips-add", "ips-del"} <= set(admin.RESELLER_NEVER))
act("ips-add", ips="34.107.5.0/24")
page = read("templates/smartdns-admin")
check("L2TP's tick says what it costs", "name='through'" in page and "همهٔ اینترنت مشتری از رله برود"
      in page and '"l2tp_through": "1" if one("through") == "1" else "0"' in page)
fed = []


class Done:
    returncode, stdout, stderr = 0, '{"on": true, "relays": {}}', ""


admin.SMARTDNS_IPWAY = __file__
real = admin.subprocess.run
admin.subprocess.run = lambda *a, **kw: (fed.append(json.loads(kw["input"])), Done)[1]
try:
    admin.ipway_tick()
    admin.ipway_tick()
    check("the main exit is kept up from here, every half minute",
          len(fed) == 1 and [r["ip"] for r in fed[0]["relays"]] == relays, fed)
    admin.STORE.run("DELETE FROM custom_ips")
    for _ in range(3):
        admin.IPWAY_TICK["at"] = 0
        admin.ipway_tick()
    check("the last address gone: told once, then left alone",
          len(fed) == 2 and fed[1]["relays"] == [], len(fed))
finally:
    admin.subprocess.run = real

print("the health check")


class Said:
    returncode, stderr = 0, ""

    def __init__(self, state):
        self.stdout = json.dumps(state)


doctor.IPWAY = __file__
for state, level in (({"on": False}, None),
                     ({"on": True, "locked": True, "forwarding": True,
                       "links": {"ddip0": {"k": 9}, "ddip1": {"k": None}}}, "ok"),
                     ({"on": True, "locked": True, "forwarding": True,
                       "links": {"ddip0": {"k": None}}}, "bad"),
                     ({"on": True, "locked": False, "forwarding": True, "links": {}}, "bad"),
                     ({"on": True, "locked": True, "forwarding": False, "links": {}}, "bad")):
    # Under its own run(), so what that returns is tried too.
    doctor.subprocess.run = lambda *a, **kw: Said(state)
    try:
        out = doctor.check_ipway("relay")
    finally:
        doctor.subprocess.run = real
    check("%s: %s" % (state, level), level in json.dumps(out) if level else out == [], out)

print("the port with the shortest way")
way.DIR = tempfile.mkdtemp()
way.EXIT_IF = "ddip"
state = {"port": 50000, "asked": [], "ms": {}, "bytes": 0, "add": 0}


def fake_run(*a, **k):
    out = ""
    if a[:2] == ("wg", "set"):
        state["port"] = int(a[-1])
    elif a[-1] == "listen-port":
        out = str(state["port"])
    elif a[-1] == "allowed-ips":
        out = "K1\t10.69.0.1/32\nK2\t10.69.0.2/32\n"
    elif a[-1] == "transfer":
        state["bytes"] += state["add"]
        out = "K1\t%d\t0\n" % state["bytes"]
    return type("R", (), {"returncode": 0, "stdout": out, "stderr": ""})


def fake_ping(addrs, count, gap):
    state["asked"].append((state["port"], tuple(addrs)))
    return state["ms"].get(state["port"], state["far"])


sys.modules.setdefault("fcntl", type(sys)("fcntl"))
kept = way.run, way.ping_min, way.time.sleep, way.ours_up, way.handshakes, way.random.sample
way.run, way.ping_min, way.time.sleep = fake_run, fake_ping, lambda s: None
way.ours_up, way.handshakes = lambda: ["ddip"], lambda n: {"K1": 5, "K2": None}
way.random.sample = lambda r, n: list(r)[:n]
opened = way.os.open
way.os.open = lambda p, *a: opened(p, *a) if os.path.isfile(p) or p.endswith(".new") else opened(os.devnull, os.O_RDONLY)
f = sys.modules["fcntl"]
if not hasattr(f, "flock") or os.name != "posix":
    f.LOCK_EX = f.LOCK_NB = 0
    f.flock = lambda *a: None
state.update(far=76.0, ms={61005: 65.0, 61009: 70.0})
got = way.tune()
check("the first time it tries some and keeps the best", got.get("port") == 61005 and state["port"] == 61005, got)
check("  timing only relays that are connected", {a for _, a in state["asked"]} == {("10.69.0.1",)})
check("  its config names it from then on", "ListenPort = 61005" in way.exit_conf(
    {"priv": "k", "relays": []}, way.tuned()["port"]) and "ListenPort" not in way.exit_conf({"priv": "k", "relays": []}))
check("  not again before its time", way.tune().get("why") == "not yet")


def later(seconds, **more):
    g = dict(way.tuned(), **more)
    g["at"] = int(way.time.time()) - seconds
    way.write(os.path.join(way.DIR, way.TUNE_FILE), json.dumps(g), 0o600)
    state["asked"] = []


later(7 * 3600)
state["add"] = 10 ** 6
check("while somebody plays it is left alone", way.tune().get("why") == "in use" and not state["asked"])
state["add"] = 0
check("when nobody does, one look at the port it has is enough while that is as good",
      way.tune().get("tuned") and len(state["asked"]) == 1, state["asked"])
later(7 * 3600)
state["ms"] = {61002: 66.0}
got = way.tune()
check("the way got longer: another is found", got.get("port") == 61002 and state["port"] == 61002, got)
later(25 * 3600)
state.update(add=10 ** 6, ms={})
got = way.tune()
check("in use for a day, it is done all the same; nothing better, it stays as it was",
      got.get("port") == 61002 and state["port"] == 61002 and len(state["asked"]) > 10, got)
later(7 * 3600)
state.update(add=0, far=None)
got = way.tune()
check("a relay that does not answer changes nothing, and is asked again soon",
      got.get("why") == "no answer" and state["port"] == 61002 and way.tuned()["port"] == 61002
      and way.tuned()["wait"] == way.TUNE_AGAIN, (got, way.tuned()))

print("a link that is down")
sent, way.open_way = [], lambda port, ends: sent.append((port, ends))
real_run, retry_file = way.run, os.path.join(way.DIR, way.RETRY_FILE)
way.run = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": "K1\t5.5.5.5:51830\nK2\t(none)\n"}) \
    if a[-1] == "endpoints" else real_run(*a, **k)
way.random.sample = kept[-1]
moves = lambda seen, times: [t for t in times if way.retry(seen, t)]
check("both reached: nothing is done", not moves({"a": 5, "b": 9}, range(0, 9000, 30)) and not os.path.exists(retry_file))
got = moves({"a": None}, range(0, 7200, 30))
check("none reached: another port in a minute, then less and less often",
      got[0] <= 60 and got[1] - got[0] <= 120 and max(b - a for a, b in zip(got, got[1:])) == 900, got)
check("  opened with other packets before WireGuard has it", sent and sent[-1] == (state["port"], [("5.5.5.5", 51830)]), sent[-2:])
check("  and kept for the next start", way.tuned()["port"] == state["port"] and "at" not in way.tuned(), way.tuned())
way.retry({"a": 3}, 8000)
check("reached again: it starts from the beginning", not os.path.exists(retry_file))
got = moves({"a": 3, "b": 999}, range(0, 14400, 30))
check("one of two reached: seldom, the other is in use", got[0] >= 600 and 5 <= len(got) + 1 <= 8, got)
way.write(retry_file, "{broken", 0o600)
check("a broken file is begun anew", not way.retry({"a": None}, 100) and json.loads(way.read(retry_file))["since"] == 100)
check("the relays of a config are read", way.ends_of(way.exit_conf({"priv": "k", "relays": [
    {"pub": "p", "addr": "10.69.0.1", "ip": "5.5.5.5", "port": 51831}]}, 61000)) == [("5.5.5.5", 51831)])
check("a checksum as UDP has it", way.checksum(b"\x45\x00\x00\x73\x00\x00\x40\x00\x40\x11\x00\x00"
                                               b"\xc0\xa8\x00\x01\xc0\xa8\x00\xc7") == 0xb861)
way.run, way.ping_min, way.time.sleep, way.ours_up, way.handshakes, way.random.sample = kept
way.os.open = opened
rel = way.relay_nft({"lists": {"3": ["34.107.0.0/17"]}, "clients": {}, "custom": {}, "through": None,
                     "links": [{"slot": 0}, {"slot": 1}], "addr": "10.69.0.1"}, "eth0", 0, False)
check("the relay answers each exit's ping by the way it came", all(
    'iifname "ddip%d" icmp type echo-request ct mark set 0x%x' % (n, way.MARK + n + 1) in rel for n in (0, 1))
    and "icmp type echo-reply meta mark set ct mark" in rel)

print("installed and removed")
logic = read("tools/installer-logic.sh")
check("the installer puts it on every kind of server",
      "payload SMARTDNS_IPWAY > /usr/local/bin/smartdns-ipway" in logic
      and "note_file /usr/local/bin/smartdns-ipway" in logic)
check("removal takes it down before its program goes",
      logic.index("smartdns-ipway off") < logic.index('step "Removing files this install created"'))

print("\n%s" % ("%d FAILED" % len(fails) if fails else "all passed"))
sys.exit(1 if fails else 0)
