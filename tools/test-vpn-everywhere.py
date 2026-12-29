#!/usr/bin/env python3
"""WireGuard, OpenVPN, L2TP and the console proxy in every place a customer
or the operator looks: the bot API, the admin API, the bot, the customer's
panel and the command line's list."""
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:600]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(HERE, "..", path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel, admin = load("templates/smartdns-panel", "panel"), load("templates/smartdns-admin", "admin")
sync, bot = load("templates/smartdns-sync", "sync"), load("examples/telegram-bot/bot.py", "bot")
panel.log = panel.print = admin.log = bot.log = lambda *a, **k: None
panel.BOT_RATE = (10 ** 6, 60)
R, R2 = "198.51.100.4", "198.51.100.5"
tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
admin.DB, admin.CFG = os.path.join(tmp, "panel.db"), {"ADMIN_PATH": "p", "ADMIN_PORT": "9443"}
admin.STORE = admin.Store(admin.DB)
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
with open(admin.PANEL_ENV, "w") as fh:
    fh.write("RELAY_IP=%s,%s\n" % (R, R2))
admin.REQ.admin = None
admin.panel_mod = lambda: panel
panel.ADMIN_CODE[0] = admin
n = [0]


def fake_cert(cn, kind, ca=None):
    n[0] += 1
    return "CERT %s %d\n" % (cn, n[0]), "KEY %d\n" % n[0]


panel.ovpn_make_cert = fake_cert
panel.BotAPI.store, panel.BotAPI.relays = store, (R, R2)
api = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=api.serve_forever, daemon=True).start()
SELLER = store.run("INSERT INTO admins (username, password_hash, password_salt, max_users, created_at)"
                   " VALUES ('foroosh', 'x', 'x', 2, ?)", (panel.now(),)).lastrowid
for key, scope, manage, seller in (("boss", "admin", 1, None), ("admin", "admin", 0, None),
                                   ("bot", "customer", 0, None), ("seller", "admin", 1, SELLER)):
    store.run("INSERT INTO api_tokens (name, token_hash, scope, manage, admin_id, created_at)"
              " VALUES (?, ?, ?, ?, ?, ?)", (key, panel.token_hash(key), scope, manage, seller, panel.now()))


def call(method, path, payload=None, key="boss"):
    req = urllib.request.Request("http://127.0.0.1:%d/api/v1%s" % (api.server_address[1], path),
                                 data=None if payload is None else json.dumps(payload).encode(),
                                 method=method)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('t', 1, ?)", (panel.now(),))
plans = [store.run("INSERT INTO plans (name, template_id, days, created_at) VALUES (?, 1, 30, ?)",
                   (name, panel.now())).lastrowid for name in ("Gold", "Silver")]
TG = 1001
UID = store.create_user(TG, "ali", "ali")["id"]
store.run("UPDATE users SET status = 'active', plan_id = ?, expires_at = '2099-01-01T00:00:00+00:00'"
          " WHERE id = ?", (plans[0], UID))
store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (?, '5.1.1.1', ?, 0)", (UID, panel.now()))
for r in (R, R2):
    store.set_setting("wg_pub:" + r, "s" * 43 + "=")
U = "/users/%d" % TG
AU = "/admin/users/%d" % UID

print("everything off")
code, me = call("GET", U, key="bot")
check("the account says so", not any(me["user"][k] for k in ("wg_on", "ovpn_on", "l2tp_on", "proxy_on")), me)
for path, err in (("/proxy", "proxy_off"), ("/l2tp", "l2tp_off")):
    code, res = call("GET", U + path, key="bot")
    check("  %s refused" % path, code == 409 and res["error"] == err, res)

print("the settings, by API")
code, res = call("GET", "/admin/vpn", key="admin")
check("all four, off, and this key may only look", code == 200 and not res["can_change"]
      and [(v["name"], v["on"]) for v in res["vpn"]] == [
          ("wireguard", False), ("openvpn", False), ("l2tp", False), ("console-proxy", False)], res)
check("a seller's key does not see them", call("GET", "/admin/vpn", key="seller")[0] == 403)
check("a customers' key neither", call("GET", "/admin/vpn", key="bot")[0] == 403)
for key in ("admin", "seller", "bot"):
    check("  nor may %s change one" % key,
          call("PATCH", "/admin/vpn/wireguard", {"on": True}, key)[0] == 403
          and store.setting("wg_on") != "1")
for name, body in (("wireguard", {"on": True, "port": 51821, "customers_make": True}),
                   ("openvpn", {"on": True, "udp_port": 1195, "tcp_port": None}),
                   ("l2tp", {"on": True, "psk": "Admin#Key9"}),
                   ("console-proxy", {"on": True, "port": 3129, "max_connections": 80})):
    code, res = call("PATCH", "/admin/vpn/" + name, body)
    v = res.get("vpn") or {}
    check("%s turned on" % name, code == 200 and all(
        v.get(k) == x for k, x in body.items() if k != "psk"), res)
check("  the L2TP key is never shown", "Admin#Key9" not in json.dumps(call("GET", "/admin/vpn")[1])
      and store.setting("l2tp_psk") == "Admin#Key9")
check("  what was not sent stays", store.setting("ovpn_udp") == "1195" and store.setting("wg_port") == "51821"
      and panel.proxy_port(store) == 3129)
for name, body in (("wireguard", {}), ("wireguard", {"port": 0}), ("wireguard", {"port": "x"}),
                   ("wireguard", {"nope": 1}), ("wireguard", {"on": "yes"}), ("openvpn", {"mtu": 9}),
                   ("openvpn", {"udp_port": None}), ("l2tp", {"psk": "a b"}), ("l2tp", {"dns": "x"}),
                   ("console-proxy", {"port": 443}), ("console-proxy", {"other_sites": "x"}),
                   ("console-proxy", {"relays": ["9.9.9.9"]}), ("console-proxy", {"plans": [999]}),
                   ("console-proxy", {"max_connections": 3}), ("console-proxy", {"on": True, "relays": []})):
    before = store.q("SELECT key, value FROM settings ORDER BY key")
    code, res = call("PATCH", "/admin/vpn/" + name, body)
    check("  %s %s refused, nothing changed" % (name, body), code == 400 and res.get("message")
          and [tuple(r) for r in before] == [tuple(r) for r in store.q(
              "SELECT key, value FROM settings ORDER BY key")], (code, res))
check("  one there is not", call("PATCH", "/admin/vpn/pptp", {"on": True})[0] == 404)

print("the customer, by API")
panel.proxy_report(store, R, {"port": 3129, "error": "", "on": [["5.1.1.1", 3]]})
code, me = call("GET", U, key="bot")
check("the account says all four are on", all(me["user"][k] for k in ("wg_on", "ovpn_on", "l2tp_on", "proxy_on")),
      {k: me["user"][k] for k in ("wg_on", "ovpn_on", "l2tp_on", "proxy_on")})
code, px = call("GET", U + "/proxy", key="bot")
check("the proxy: only the server that has it on", code == 200
      and [(s["relay"], s["port"]) for s in px["servers"]] == [(R, 3129)], px)
code, ov = call("GET", U + "/ovpn", key="bot")
check("OpenVPN: a profile for each server", code == 200 and len(ov["configs"]) == 2, ov)
dev = ov["configs"][0]
code, res = call("POST", U + "/ovpn/%d/renew" % dev["id"], key="bot")
check("  one just made is not made again", code == 429 and res["error"] == "ovpn_fresh", res)
store.run("UPDATE ovpn_devices SET created_at = '2026-01-01T00:00:00+00:00'")
was = [r["address"] for r in store.q("SELECT address FROM ovpn_devices")]
code, res = call("POST", U + "/ovpn/%d/renew" % dev["id"], key="bot")
rows = store.q("SELECT * FROM ovpn_devices WHERE user_id = ?", (UID,))
check("  made anew: same server, another certificate, the old one gone", code == 200
      and res["configs"][0]["relay"] == dev["relay"] and res["configs"][0]["files"] != dev["files"]
      and len(rows) == 2 and dev["id"] not in [r["id"] for r in rows]
      and store.one("SELECT count(*) c FROM ips WHERE user_id = ? AND wg = 2", (UID,))["c"] == 4, res)
old = store.one("SELECT * FROM ovpn_devices WHERE id = ?", (res["device_id"],))
check("  on other addresses, so whoever holds the old file is cut off", old["address"] not in was)
store.run("UPDATE ovpn_devices SET created_at = '2026-01-01T00:00:00+00:00'")


def broken(*a):
    raise OSError("disk")


panel.ovpn_make_cert = broken
code, res = call("POST", U + "/ovpn/%d/renew" % old["id"], key="bot")
panel.ovpn_make_cert = fake_cert
check("  a certificate that cannot be made leaves the old profile as it was", code == 500
      and store.one("SELECT cn FROM ovpn_devices WHERE id = ?", (old["id"],))["cn"] == old["cn"], res)
check("  not somebody else's", call("POST", U + "/ovpn/9999/renew", key="bot")[0] == 404)
code, l1 = call("GET", U + "/l2tp", key="bot")
code, l2 = call("POST", U + "/l2tp/reset", key="bot")
check("L2TP: a new password, the same name", code == 200 and l2["name"] == l1["name"]
      and l2["password"] != l1["password"] and l2["message"]
      and call("GET", U + "/l2tp", key="bot")[1]["password"] == l2["password"], l2)

print("the customer, by the operator")
code, res = call("GET", AU + "/connections", key="admin")
check("all four on one page", code == 200 and res["console_proxy"]["on"] and res["openvpn"]["on"]
      and res["l2tp"]["on"] and res["wireguard"]["on"], res)
store.set_setting("wg_self", "0")
check("the customer may not make configs now", call("POST", U + "/wg", {}, "bot")[0] == 403)
code, res = call("POST", AU + "/wg", {}, "admin")
check("  the operator may, one for each server", code == 201 and len(res["configs"]) == 2, res)
wid = res["device_ids"][0]
check("  not twice", call("POST", AU + "/wg", {}, "admin")[0] == 409)
check("  one of them handed over", "[Interface]" in call("GET", AU + "/wg/%d" % wid, key="admin")[1]["config"])
check("  and deleted", call("DELETE", AU + "/wg/%d" % wid, key="admin")[0] == 200
      and call("DELETE", AU + "/wg/%d" % wid, key="admin")[0] == 404)
code, res = call("GET", AU + "/ovpn", key="admin")
oid = res["configs"][0]["id"]
store.run("UPDATE ovpn_devices SET created_at = '2026-01-01T00:00:00+00:00'")
check("OpenVPN: made anew and deleted", call("POST", AU + "/ovpn/%d/renew" % oid, key="admin")[0] == 200
      and call("DELETE", AU + "/ovpn/%d" % res["configs"][1]["id"], key="admin")[0] == 200)
check("L2TP: a new password", call("POST", AU + "/l2tp/reset", key="admin")[1]["password"] != l2["password"])
for m, path in (("GET", "/connections"), ("POST", "/wg"), ("GET", "/ovpn"), ("POST", "/l2tp/reset")):
    check("  a seller's key only for its own: %s" % path,
          call(m, AU + path, {} if m == "POST" else None, "seller")[0] == 404)
    check("  and a customers' key not at all", call(m, AU + path, {} if m == "POST" else None, "bot")[0] == 403)
code, res = call("GET", AU + "/activity", key="admin")
check("on the proxy now: in where they connect from",
      ("5.1.1.1", "proxy", R) in [(s["ip"], s["protocol"], s["relay"]) for s in res["user"]["sessions"]]
      if "user" in res else ("5.1.1.1", "proxy", R) in [
          (s["ip"], s["protocol"], s["relay"]) for s in res["sessions"]], res)

print("by plan")
call("PATCH", "/admin/vpn/console-proxy", {"plans": [plans[1]]})
check("a plan without it: not shown, not given", call("GET", U + "/proxy", key="bot")[0] == 409
      and not call("GET", U, key="bot")[1]["user"]["proxy_on"])
call("PATCH", "/admin/vpn/console-proxy", {"plans": "all"})
check("  and back", call("GET", U, key="bot")[1]["user"]["proxy_on"])

print("the bot")


class FakePanel:
    key = "admin"

    def call(self, method, path, body=None, idem=None):
        code, res = call(method, path, body, self.key)
        if code >= 400:
            raise bot.ApiError(code, res)
        return res


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def call(self, method, **kw):
        self.sent.append((method, kw))
        return {}

    def document(self, chat, name, blob, caption=""):
        self.sent.append(("document", {"name": name, "blob": blob, "text": caption}))

    def photo(self, chat, blob, caption="", markup=None):
        self.sent.append(("photo", {"text": caption}))


cfg = bot.config({"BOT_TOKEN": "1:x", "PANEL_API": "http://x", "PANEL_KEY": "k", "ADMIN_IDS": str(TG)}) \
    if hasattr(bot, "config") else {}
cfg = dict({"api": "http://x/api/v1", "key": "k", "token": "1:x", "telegram": "http://x", "admins": {TG},
            "support": "", "lang": "fa", "premium": False, "channel": ""}, **cfg)
tg, fp = FakeTelegram(), FakePanel()
b = bot.Bot(cfg, panel=fp, telegram=tg)
said = []
b.say = lambda chat, text, markup=None, *a, **k: said.append((text, markup))
b.is_admin = lambda uid: uid == TG
b.in_channel = lambda uid: True
sender = {"id": TG, "first_name": "ali"}


def press(data):
    said.clear()
    tg.sent.clear()
    b.on_button({"id": "1", "message": {"chat": {"id": TG}, "message_id": 5}, "from": sender, "data": data})
    return "\n".join(t for t, _ in said), [x.get("callback_data") for _, m in said if m
                                           for row in m.get("inline_keyboard", []) for x in row]


said.clear()
b.show_dns(TG, sender)
buttons = [x["callback_data"] for _, m in said if m for row in m["inline_keyboard"] for x in row]
check("the DNS message has a button for each of the four", {"wg", "ovpn", "l2tp", "proxy"} <= set(buttons), buttons)
text, _ = press("proxy")
check("the proxy: the address and port", "Address: " + R in text and "Port: 3129" in text and "PS5" in text, text)
text, keys = press("l2tp")
check("L2TP: a button for a new password", "l2tpnew" in keys, keys)
before = call("GET", U + "/l2tp", key="bot")[1]["password"]
text, _ = press("l2tpnew")
check("  which makes one and says it", before not in text
      and call("GET", U + "/l2tp", key="bot")[1]["password"] in text, text)
text, keys = press("ovpn")
again = [k for k in keys if k and k.startswith("ovpnnew:")]
check("OpenVPN: the files, and a button for each server's new one", len(again) == 2
      and any(m == "document" for m, _ in tg.sent), keys)
store.run("UPDATE ovpn_devices SET created_at = '2026-01-01T00:00:00+00:00'")
text, _ = press(again[0])
check("  which sends the new file", text.startswith("✅") and any(m == "document" for m, _ in tg.sent), text)
text, keys = press("adm:vpn")
check("the admin's list: all four, no switches without the right", "3129" in text and "L2TP" in text
      and not any(k.startswith("admvpn") for k in keys), (text, keys))
fp.key = "boss"
text, keys = press("adm:vpn")
check("  with it, a switch for each", sum(k.startswith("admvpn") for k in keys) == 4, keys)
press("admvpn:console-proxy:0")
check("  which works", panel.proxy_port(store) == 0)
press("admvpn:console-proxy:1")
check("  and back, on its old port", panel.proxy_port(store) == 3129)
b.is_admin = lambda uid: False
press("admvpn:console-proxy:0")
check("  for the admin alone", panel.proxy_port(store) == 3129 and not said)

store.set_setting("relay_dns:" + R, "198.51.100.44")
b.is_admin = lambda uid: uid == TG
row = store.one("SELECT * FROM users WHERE id = ?", (UID,))
check("a relay whose own address is filtered: its spare one, in the bot and the panel",
      "Address: 198.51.100.44" in press("proxy")[0] and "198.51.100.44" in sync.proxy_box(
          {"servers": panel.customer_servers(store, row, (R, R2))}))
store.run("DELETE FROM settings WHERE key = ?", ("relay_dns:" + R,))

print("the customer's panel")
page = sync.ovpn_all_page(call("GET", U + "/ovpn", key="bot")[1])
check("OpenVPN: a new file for each server", page.count("action='/ovpn-renew'") == 2)
page = sync.l2tp_box({"l2tp": panel.l2tp_view(store, store.one("SELECT * FROM users WHERE id = ?", (UID,)), (R, R2))})
check("L2TP: a new password", "action='/l2tp-reset'" in page)
store.run("UPDATE users SET doh_token = 'tokentoken' WHERE id = ?", (UID,))
sub = panel.sub_info(store, "tokentoken", (R, R2))
check("the subscription page has the proxy", R in sync.proxy_box(sub) and "3129" in sync.proxy_box(sub), sub)
store.run("UPDATE users SET status = 'suspended' WHERE id = ?", (UID,))
check("  not for a blocked account", sync.proxy_box(panel.sub_info(store, "tokentoken", (R, R2))) == ""
      and call("GET", U + "/proxy", key="bot")[0] == 409)
store.run("UPDATE users SET status = 'active' WHERE id = ?", (UID,))

src = open(os.path.join(HERE, "..", "templates", "smartdns-sync"), encoding="utf-8").read()
psrc = open(os.path.join(HERE, "..", "templates", "smartdns-panel"), encoding="utf-8").read()
check("the two buttons reach the panel, signed in only", '"/user-ovpn-renew", "/user-l2tp-reset"' in psrc
      and re.search(r'if path in \("/ovpn-renew", "/l2tp-reset"\):\n\s+if not self\.session\(\)', src))

docs = open(os.path.join(HERE, "..", "docs", "bot-api.md"), encoding="utf-8").read()
for path in ("/ovpn/{id}/renew", "/l2tp/reset", "/users/{telegram_id}/proxy", "/admin/vpn", "/admin/users/{id}/connections",
             "/admin/users/{id}/wg", "/admin/users/{id}/ovpn", "/admin/users/{id}/l2tp/reset"):
    check("the API's guide has %s" % path, path in docs)

api.shutdown()
print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
