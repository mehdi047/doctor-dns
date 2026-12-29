#!/usr/bin/env python3
"""The API asked for in #52: customers a page at a time, made, deleted and
handled in bulk; plans, the free trial, a purchase at the bot's own price;
usage by relay and all together; a customer's connections; and the servers,
restarted and hidden. What cannot be undone, or sets its own price, only with
a key made with "full management".
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []
GB = 1024 ** 3


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(HERE, "..", path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
panel.log = lambda *a, **k: None
panel.print = lambda *a, **k: None
panel.BOT_RATE = (10 ** 6, 60)

R, R2 = "198.51.100.4", "198.51.100.5"
store = panel.Store(os.path.join(tempfile.mkdtemp(), "panel.db"))
panel.BotAPI.store = store
panel.BotAPI.relays = (R, R2)
api = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=api.serve_forever, daemon=True).start()
SELLER = store.run("INSERT INTO admins (username, password_hash, password_salt, max_users, created_at)"
                   " VALUES ('foroosh', 'x', 'x', 2, ?)", (panel.now(),)).lastrowid
for key, scope, manage, seller in (("dd_boss", "admin", 1, None), ("dd_admin", "admin", 0, None),
                                   ("dd_bot", "customer", 0, None), ("dd_seller", "admin", 1, SELLER)):
    store.run("INSERT INTO api_tokens (name, token_hash, scope, manage, admin_id, created_at)"
              " VALUES (?, ?, ?, ?, ?, ?)", (key, panel.token_hash(key), scope, manage, seller, panel.now()))


def call(method, path, payload=None, key="dd_boss", idem=None):
    req = urllib.request.Request("http://127.0.0.1:%d/api/v1%s" % (api.server_address[1], path),
                                 data=None if payload is None else json.dumps(payload).encode(),
                                 method=method)
    req.add_header("Authorization", "Bearer " + key)
    req.add_header("Content-Type", "application/json")
    if idem:
        req.add_header("Idempotency-Key", idem)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


TG = [1000]


def account(name, **cols):
    TG[0] += 1
    uid = store.create_user(TG[0], name, name)["id"]
    if cols:
        store.run("UPDATE users SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in cols),
                  tuple(cols.values()) + (uid,))
    return uid


def user(uid):
    return store.one("SELECT * FROM users WHERE id = ?", (uid,))


def ahead(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")


tpl = store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('همه', 1, ?)",
                (panel.now(),)).lastrowid

print("the permission")
v = account("victim", status="active")
for method, path, body in (
        ("DELETE", "/admin/users/%d" % v, None), ("POST", "/admin/plans", {"name": "x"}),
        ("PATCH", "/admin/plans/1", {"name": "x"}), ("DELETE", "/admin/plans/1", None),
        ("PATCH", "/admin/trial", {"enabled": False}),
        ("POST", "/admin/servers/%s/restart" % R, {}),
        ("POST", "/admin/servers/%s/maintenance" % R, {"enabled": True}),
        ("POST", "/users/%d/custom-plan" % user(v)["telegram_id"], {"quota_gb": 1, "days": 1, "price_toman": 0}),
        ("POST", "/users/%d/wallet/buy" % user(v)["telegram_id"], {"plan_id": 1, "price_override": 0})):
    got = [call(method, path, body, key=k) for k in ("dd_admin", "dd_seller")]
    check("%s %s: a key without it may not, nor a reseller's" % (method, path),
          got[0][0] == 403 and got[0][1]["error"] == "manage_only"
          and got[1][1]["error"] in ("manage_only", "user_not_found"), got)
code, body = call("DELETE", "/admin/users/%d" % v, key="dd_bot")
check("a customer key is told admin_only", code == 403 and body["error"] == "admin_only", body)
check("  and nothing happened", user(v) and not store.setting("relay_restart:" + R))

print("the list")
store.run("DELETE FROM users")
ids = [account("u%02d" % n, status="active", used_bytes=n, expires_at=ahead(n + 1)) for n in range(25)]
store.run("UPDATE users SET status = 'expired' WHERE id IN (?, ?)", ids[:2])
code, body = call("GET", "/admin/users", key="dd_admin")
check("as before with nothing asked: twenty, newest first",
      code == 200 and len(body["users"]) == 20 and body["users"][0]["id"] == ids[-1], body)
check("  and now the count", (body["total"], body["page"], body["limit"]) == (25, 1, 20), body)
code, body = call("GET", "/admin/users?page=3&limit=10")
check("the last page", [u["id"] for u in body["users"]] == ids[4::-1], body)
code, body = call("GET", "/admin/users?status=expired")
check("by status", body["total"] == 2 and {u["id"] for u in body["users"]} == set(ids[:2]), body)
code, body = call("GET", "/admin/users?sort=usage_desc&limit=1")
check("the most used first", body["users"][0]["id"] == ids[-1], body)
code, body = call("GET", "/admin/users?sort=expires_asc&limit=1&status=active")
check("the first to end", body["users"][0]["id"] == ids[2], body)
code, body = call("GET", "/admin/users?q=u07")
check("searched", [u["id"] for u in body["users"]] == [ids[7]], body)
check("  a % in it is a letter, not everybody", call("GET", "/admin/users?q=%25")[1]["total"] == 0)
for bad, err in (("status=x", "bad_status"), ("sort=x", "bad_sort"), ("limit=1000", "bad_page"),
                 ("page=0", "bad_page")):
    code, body = call("GET", "/admin/users?" + bad)
    check("  %s refused" % bad, code == 400 and body["error"] == err, body)
check("a reseller's key sees its own only", call("GET", "/admin/users", key="dd_seller")[1]["total"] == 0)

print("plans")
code, body = call("POST", "/admin/plans", {"name": "ماهانه", "days": 30, "quota_gb": 50, "price": 100000})
plan = body.get("plan", {})
check("made, on sale, on the default template", code == 201 and plan["is_active"]
      and plan["template_id"] == tpl and plan["quota_bytes"] == 50 * GB and plan["max_ips"] == 1, body)
for bad, err in (({"days": 30, "price": 1, "quota_gb": 1}, "name_required"),
                 ({"name": "x", "days": 0, "price": 1, "quota_gb": 1}, "bad_days"),
                 ({"name": "x", "days": 30, "price": 1}, "bad_quota"),
                 ({"name": "x", "days": 30, "price": 1, "quota_gb": 0}, "bad_quota"),
                 ({"name": "x", "days": 30, "quota_gb": 1}, "bad_price"),
                 ({"name": "x", "days": 30, "price": -1, "quota_gb": 1}, "bad_price"),
                 ({"name": "x", "days": 30, "price": 1, "quota_gb": 1, "max_ips": 9}, "bad_max_ips"),
                 ({"name": "x", "days": 30, "price": 1, "quota_gb": 1, "template_id": 99}, "template_not_found")):
    code, body = call("POST", "/admin/plans", bad)
    check("  %s" % err, code in (400, 404) and body["error"] == err, body)
code, body = call("PATCH", "/admin/plans/%d" % plan["id"], {"price": 120000, "is_active": False})
check("changed: only what was sent", code == 200 and body["plan"]["price"] == 120000
      and not body["plan"]["is_active"] and body["plan"]["days"] == 30 and body["plan"]["name"] == "ماهانه", body)
code, body = call("GET", "/admin/plans", key="dd_admin")
check("the list has the one switched off too", code == 200 and [p["id"] for p in body["plans"]
      if p["id"] == plan["id"] and not p["is_active"]] and body["templates"], body)
check("  which customers are not shown", plan["id"] not in [p["id"] for p in call("GET", "/plans")[1]["plans"]])
check("  nothing sent: nothing changed", call("PATCH", "/admin/plans/%d" % plan["id"], {})[0] == 400)
code, body = call("PATCH", "/admin/plans/%d" % plan["id"], {"unlimited": True, "is_active": True})
check("  unlimited when it is said", code == 200 and body["plan"]["quota_bytes"] == 0, body)
call("PATCH", "/admin/plans/%d" % plan["id"], {"quota_gb": 50})
store.run("UPDATE users SET plan_id = ? WHERE id = ?", (plan["id"], ids[3]))
code, body = call("DELETE", "/admin/plans/%d" % plan["id"])
check("one a customer holds is taken off sale, not deleted", code == 200 and body["archived"]
      and store.one("SELECT active FROM plans WHERE id = ?", (plan["id"],))["active"] == 0, body)
store.run("UPDATE users SET plan_id = NULL")
code, body = call("DELETE", "/admin/plans/%d" % plan["id"])
check("  with nobody on it, deleted", code == 200 and body["deleted"]
      and not store.one("SELECT 1 FROM plans WHERE id = ?", (plan["id"],)), body)
check("  and then not found", call("DELETE", "/admin/plans/%d" % plan["id"])[0] == 404)
plan = call("POST", "/admin/plans", {"name": "ماهانه", "days": 30, "quota_gb": 50, "price": 100000})[1]["plan"]

print("the free trial")
store.run("DELETE FROM plans WHERE is_trial = 1")
code, body = call("GET", "/admin/trial")
check("none yet", code == 200 and not body["enabled"] and body["plan"] is None, body)
code, body = call("PATCH", "/admin/trial", {"quota_gb": 2, "days": 1})
check("made and on", code == 200 and body["enabled"] and body["plan"]["quota_bytes"] == 2 * GB
      and body["plan"]["price"] == 0 and body["plan"]["is_trial"], body)
code, body = call("PATCH", "/admin/trial", {"enabled": False})
check("off, its size kept", code == 200 and not body["enabled"] and body["plan"]["quota_bytes"] == 2 * GB, body)
code, body = call("PATCH", "/admin/trial", {"days": 3})
check("  and changed while off, still off", not body["enabled"] and body["plan"]["days"] == 3, body)
check("a sale plan is not the trial", call("PATCH", "/admin/trial", {"plan_id": plan["id"]})[0] == 404)
check("  nor the trial a sale plan", call("PATCH", "/admin/plans/%d" % body["plan"]["id"], {"price": 5})[0] == 404)
check("a reseller's key has none of it", call("GET", "/admin/trial", key="dd_seller")[0] == 403)

print("accounts")
code, body = call("POST", "/admin/users", {"name": "رضا", "username": "reza.t", "telegram_id": 777,
                                           "plan_id": plan["id"]}, key="dd_admin", idem="new-1")
check("opened with a plan and a web sign-in", code == 201 and body["username"] == "reza.t"
      and body["password"] and body["user"]["status"] == "active", body)
reza = body["user"]["id"]
check("  which signs in", panel.hash_password(body["password"], user(reza)["password_salt"])
      == user(reza)["password_hash"])
again = call("POST", "/admin/users", {"name": "رضا", "username": "reza.t", "telegram_id": 777,
                                      "plan_id": plan["id"]}, key="dd_admin", idem="new-1")
check("  sent twice with one Idempotency-Key: one account", again[1]["user"]["id"] == reza, again)
code, body = call("POST", "/admin/users", {"telegram_id": 777})
check("the same Telegram again refused", code == 409 and body["error"] == "telegram_in_use", body)
code, body = call("POST", "/admin/users", {"name": "x", "username": "reza.t"})
check("  the same username too", code == 409 and body["error"] == "username_taken", body)
code, body = call("POST", "/admin/users", {"name": "بی‌پلن", "quota_gb": 5, "days": 7})
check("with an allowance of its own", code == 201 and body["user"]["status"] == "active"
      and user(body["user"]["id"])["quota_bytes"] == 5 * GB, body)
count = store.one("SELECT count(*) c FROM users")["c"]
for bad, err in (({}, "name_required"), ({"name": "x", "days": 7}, "bad_allowance"),
                 ({"name": "x", "quota_gb": 5}, "bad_allowance"), ({"name": "x", "plan_id": 999}, "plan_not_found"),
                 ({"name": "x", "telegram_id": "abc"}, "bad_telegram_id"),
                 ({"name": "x", "username": "a b"}, "bad_username")):
    code, body = call("POST", "/admin/users", bad)
    check("  %s %s" % (err, bad), code in (400, 404) and body["error"] == err, body)
check("  and none of those left an account", store.one("SELECT count(*) c FROM users")["c"] == count)
got = [call("POST", "/admin/users", {"name": "s%d" % n}, key="dd_seller")[0] for n in range(3)]
check("a reseller's key: its own, up to its limit", got == [201, 201, 403]
      and store.one("SELECT count(*) c FROM users WHERE owner_admin = ?", (SELLER,))["c"] == 2, got)
check("  not with an allowance it made up", call("POST", "/admin/users", {"name": "x", "quota_gb": 5, "days": 5},
                                                 key="dd_seller")[0] == 403)

o = account("over", status="over_quota", used_bytes=9 * GB, quota_bytes=5 * GB, expires_at=ahead(5))
code, body = call("POST", "/admin/users/%d/reset-usage" % o, {}, key="dd_admin")
check("usage back to zero, and served again", code == 200 and user(o)["used_bytes"] == 0
      and user(o)["status"] == "active" and body["was_bytes"] == 9 * GB, body)

d = account("rich", status="active", wallet=5000)
store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, '5.1.2.3', ?)", (d, panel.now()))
code, body = call("DELETE", "/admin/users/%d" % d)
check("one with money is not deleted by mistake", code == 409 and body["error"] == "has_money" and user(d), body)
code, body = call("DELETE", "/admin/users/%d?force=1" % d)
check("  with force it is, its addresses too", code == 200 and not user(d)
      and not store.one("SELECT 1 FROM ips WHERE ip = '5.1.2.3'"), body)
check("  and then not found", call("DELETE", "/admin/users/%d" % d)[0] == 404)

print("in bulk")
before = {i: user(i)["expires_at"] for i in ids}
code, body = call("POST", "/admin/users/bulk", {"action": "extend", "filter": {"status": "active"},
                                                "user_ids": ids[:5] + [99999], "params": {"days": 3}},
                  key="dd_admin")
check("the named ones of that status, and the rest left", code == 200 and body["done"] == 3
      and user(ids[3])["expires_at"] > before[ids[3]] and user(ids[0])["expires_at"] == before[ids[0]]
      and user(ids[9])["expires_at"] == before[ids[9]], body)
check("  who was not, and why", {"id": 99999, "error": "user_not_found"} in body["skipped_users"], body)
code, body = call("POST", "/admin/users/bulk", {"action": "suspend", "user_ids": ids[5:8]})
check("suspended", body["done"] == 3 and all(user(i)["status"] == "suspended" for i in ids[5:8]), body)
code, body = call("POST", "/admin/users/bulk", {"action": "activate", "filter": {"status": "suspended"}})
check("  and back", body["done"] == 3 and all(user(i)["status"] == "active" for i in ids[5:8]), body)
code, body = call("POST", "/admin/users/bulk", {"action": "suspend", "filter": {"status": "all"}, "dry_run": True})
check("a dry run only counts", body["matched"] == store.one("SELECT count(*) c FROM users")["c"]
      and not store.one("SELECT 1 FROM users WHERE status = 'suspended'"), body)
for bad, err in (({"action": "suspend"}, "nobody_picked"), ({"action": "suspend", "filter": {}}, "nobody_picked"),
                 ({"action": "delete", "user_ids": ids}, "bad_action"),
                 ({"action": "extend", "user_ids": ids}, "bad_days"),
                 ({"action": "suspend", "user_ids": "all"}, "bad_user_ids")):
    code, body = call("POST", "/admin/users/bulk", bad)
    check("  %s" % err, code == 400 and body["error"] == err, body)
mine = [r["id"] for r in store.q("SELECT id FROM users WHERE owner_admin = ?", (SELLER,))]
code, body = call("POST", "/admin/users/bulk", {"action": "suspend", "user_ids": ids[:3]}, key="dd_seller")
check("a reseller's key reaches nobody else's", body["done"] == 0 and user(ids[2])["status"] == "active", body)

print("another price, and a purchase of its own")
w = account("wallet", status="pending", wallet=200000)
tg = user(w)["telegram_id"]
code, body = call("POST", "/users/%d/wallet/buy" % tg, {"plan_id": plan["id"], "price_override": 60000,
                                                       "note": "مشتری قدیمی"})
row = store.one("SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC", (w,))
check("a plan at the bot's price", code == 200 and body["balance"] == 140000 and row["amount"] == 60000
      and "مشتری قدیمی" in row["note"] and user(w)["plan_id"] == plan["id"], body)
for bad in ({"price_override": 200000}, {"discount_toman": 200000}, {"discount_toman": -5},
            {"price_override": 1, "discount_toman": 1}, {"price_override": 1, "code": "x"}):
    code, body = call("POST", "/users/%d/wallet/buy" % tg, dict(bad, plan_id=plan["id"]))
    check("  %s refused, nothing taken" % bad, code == 400 and user(w)["wallet"] == 140000, body)
was = user(w)
code, body = call("POST", "/users/%d/custom-plan" % tg, {"quota_gb": 50, "days": 15, "price_toman": 90000,
                                                        "note": "حجم اضافه"}, idem="c1")
fresh = user(w)
check("gigabytes and days added to a running account, and paid", code == 200 and body["added"]
      and fresh["wallet"] == 50000 and fresh["quota_bytes"] == was["quota_bytes"] + 50 * GB
      and fresh["plan_id"] == plan["id"] and panel.parse_ts(fresh["expires_at"])
      - panel.parse_ts(was["expires_at"]) == timedelta(days=15), body)
call("POST", "/users/%d/custom-plan" % tg, {"quota_gb": 50, "days": 15, "price_toman": 90000,
                                           "note": "حجم اضافه"}, idem="c1")
check("  sent twice: paid once", user(w)["wallet"] == 50000)
code, body = call("POST", "/users/%d/custom-plan" % tg, {"quota_gb": 5, "days": 5, "price_toman": 90000})
check("not enough money: nothing given, nothing taken", code == 402 and body["error"] == "wallet_short"
      and user(w)["quota_bytes"] == fresh["quota_bytes"] and user(w)["wallet"] == 50000
      and store.one("SELECT count(*) c FROM transactions WHERE user_id = ?", (w,))["c"] == 2, body)
n = account("lapsed", status="expired", wallet=1000, used_bytes=GB, quota_bytes=GB, expires_at=ahead(-3),
            plan_id=plan["id"])
code, body = call("POST", "/users/%d/custom-plan" % user(n)["telegram_id"],
                  {"quota_gb": 10, "days": 10, "price_toman": 1000})
check("on an ended one it starts afresh", code == 200 and not body["added"] and user(n)["status"] == "active"
      and user(n)["quota_bytes"] == 10 * GB and user(n)["used_bytes"] == 0 and user(n)["plan_id"] is None
      and user(n)["expires_at"] > ahead(9), body)
s = account("blocked", status="suspended", wallet=1000, expires_at=ahead(3), quota_bytes=GB)
call("POST", "/users/%d/custom-plan" % user(s)["telegram_id"], {"quota_gb": 1, "days": 1, "price_toman": 0})
check("a blocked account stays blocked", user(s)["status"] == "suspended")
code, body = call("GET", "/admin/receipts?status=all")
check("the receipts list still reads, plan or none", code == 200, body)

print("usage")
store.run("DELETE FROM usage")
store.run("DELETE FROM user_server_usage")
moment = datetime.now(timezone.utc)
today = panel.usage_buckets(moment)
yesterday = panel.usage_buckets(moment - timedelta(days=1))
for uid, b, up, down in ((ids[3], today, 1, 9), (ids[4], today, 0, 5), (ids[4], yesterday, 0, 7)):
    for grain in ("1h", "1d"):
        store.run("INSERT INTO usage (user_id, grain, bucket, up, down) VALUES (?, ?, ?, ?, ?)",
                  (uid, grain, b[grain], up, down))
for uid, relay, b in ((ids[3], R, 10), (ids[4], R2, 5)):
    store.run("INSERT INTO user_server_usage (user_id, day, kind, server, up, down)"
              " VALUES (?, ?, 'relay', ?, 0, ?)", (uid, today["1d"], relay, b))
code, body = call("GET", "/admin/usage/summary?days=7", key="dd_admin")
check("everybody's, day by day", code == 200 and body["total_bytes"] == 22 and len(body["daily"]) == 7
      and [x["bytes"] for x in body["daily"][-2:]] == [7, 15] and body["daily"][-1]["day"] == today["1d"], body)
check("  today's hours beside yesterday's", len(body["hourly_today"]) == 24
      and sum(h["bytes"] for h in body["hourly_today"]) == 15
      and sum(h["bytes"] for h in body["hourly_yesterday"]) == 7
      and body["hourly_today"][int(today["1h"][11:13])]["bytes"] == 15, body)
check("  who used the most", [t["id"] for t in body["top_users"]] == [ids[4], ids[3]], body["top_users"])
store.set_setting("server_note:" + R, "تهران")
code, body = call("GET", "/admin/usage/summary?days=1")
check("  by relay, by its name", [(r["ip"], r["down"]) for r in body["by_relay"]] == [(R, 10), (R2, 5)]
      and body["by_relay"][0]["label"] == "تهران", body["by_relay"])
check("  days out of range refused", call("GET", "/admin/usage/summary?days=0")[0] == 400)
check("  a reseller's key: its own only", call("GET", "/admin/usage/summary", key="dd_seller")[1]["total_bytes"] == 0)
code, body = call("GET", "/users/%d/usage" % user(ids[3])["telegram_id"], key="dd_bot")
check("one customer's by relay", [r["ip"] for r in body["by_relay"]] == [R], body.get("by_relay"))
code, body = call("GET", "/admin/activity")
check("the day's activity by relay too", len(body["by_relay"]) == 2, body.get("by_relay"))

print("connections")
c = ids[6]
store.run("INSERT INTO ips (user_id, ip, added_at, dns_seen_at) VALUES (?, '5.9.9.9', ?, ?)",
          (c, panel.now(), panel.now()))
store.run("INSERT INTO l2tp_sessions (relay, user_id, ip, since) VALUES (?, ?, '5.9.9.8', ?)", (R, c, panel.now()))
store.run("INSERT INTO panel_sessions (token, user_id, created_at, expires_at) VALUES ('t', ?, ?, ?)",
          (c, panel.now(), ahead(1)))
code, body = call("GET", "/admin/users/%d/activity" % c)
got = {(x["ip"], x["protocol"], x["relay"], x["active"]) for x in body["sessions"]}
check("where it is connected from", got == {("5.9.9.9", "dns", None, True), ("5.9.9.8", "l2tp", R, True)}, got)
doh = user(c)["doh_token"]
code, body = call("DELETE", "/admin/users/%d/sessions" % c, key="dd_admin")
check("ended: web signed out, a new DoH address", code == 200 and body["web_sessions"] == 1
      and user(c)["doh_token"] != doh and body["configs_removed"] == 0
      and store.one("SELECT 1 FROM ips WHERE user_id = ?", (c,)), body)
store.run("INSERT INTO l2tp_accounts (user_id, name, password, created_at) VALUES (?, 'n', 'p', ?)", (c, panel.now()))
code, body = call("DELETE", "/admin/users/%d/sessions?configs=1" % c)
check("  its configs only when asked", body["configs_removed"] == 1, body)

print("servers")
store.run("INSERT INTO metrics (host, at, cpu, mem_used, mem_total, rx_bps, tx_bps, uptime)"
          " VALUES (?, ?, 12.5, 1, 4, 100, 200, 3600)", (R, panel.now()))
store.run("UPDATE users SET last_seen = ?, last_server = ? WHERE id = ?", (panel.now(), R, ids[3]))
code, body = call("GET", "/admin/servers", key="dd_admin")
one, two = body["relays"]
check("each with its load and who is on it", (one["cpu_pct"], one["ram_pct"], one["rx_bps"], one["tx_bps"],
      one["uptime_sec"], one["online_users"], one["maintenance"]) == (12.5, 25.0, 100, 200, 3600, 1, False), one)
check("  one never heard from: nothing, not zero", two["cpu_pct"] is None and two["online_users"] == 0, two)
code, body = call("POST", "/admin/servers/%s/maintenance" % R, {"enabled": True})
check("hidden from customers, as the panel's tick does", code == 200
      and json.loads(store.setting("server_hidden")) == [R]
      and call("GET", "/admin/servers")[1]["relays"][0]["maintenance"], body)
call("POST", "/admin/servers/%s/maintenance" % R, {"enabled": False})
check("  and back", json.loads(store.setting("server_hidden")) == [])
check("  a word in place of true refused", call("POST", "/admin/servers/%s/maintenance" % R, {"enabled": "no"})[0] == 400)
check("  a server that is not ours", call("POST", "/admin/servers/9.9.9.9/restart", {})[0] == 404)
code, body = call("POST", "/admin/servers/%s/restart" % R, {})
token = panel.restart_order(store, R)
check("a restart is asked of that relay only", code == 200 and token and panel.restart_order(store, R2) is None, body)
store.set_setting("relay_restart:" + R, "%d-00000000" % (time.time() - 3600))
check("  and not of one that was away when it was asked", panel.restart_order(store, R) is None)

print("the relay's end")
sync = load("templates/smartdns-sync", "sync")
sync.log = lambda *a, **k: None
sync.RESTART_DONE = os.path.join(tempfile.mkdtemp(), "restart-done")
ran = []
sync.sh = lambda *a: ran.append(a) or type("X", (), {"returncode": 3 if "is-active" in a else 0,
                                                    "stdout": "", "stderr": ""})()
restarts = lambda: [a for a in ran if a[0] == "systemd-run"]
sync.start_restart(token)
sync.start_restart(token)
check("restarted once for one asking, in a unit of its own", len(restarts()) == 1
      and restarts()[0][-1].endswith("smartdns-restart"), ran)
for junk in (None, "", "1; reboot", ["x"], {"a": 1}):
    sync.start_restart(junk)
check("  anything else is not one", len(restarts()) == 1)
sync.start_restart("%d-abcdef01" % time.time())
check("  asked again: again", len(restarts()) == 2)

print("events and the form")
seen = []
panel.emit_admin, kept = (lambda st, ev, data: seen.append((ev, data))), panel.emit_admin
panel.alert(store, "silent:" + R, False, "down")
panel.alert(store, "silent:" + R, True, "up")
panel.emit_admin = kept
check("a server's event names it", [(e, x["server"]) for e, x in seen if e.startswith("server.")]
      == [("server.down", R), ("server.up", R)], seen)
src = open(os.path.join(HERE, "..", "templates", "smartdns-admin"), encoding="utf-8").read()
check("the key form has the tick, off by itself",
      "<input type='checkbox' name='manage' value='1'>" in src and "manage = one(\"manage\") == \"1\"" in src)
docs = open(os.path.join(HERE, "..", "docs", "bot-api.md"), encoding="utf-8").read()
for path in ("POST /admin/users`", "/admin/users/bulk", "/reset-usage", "/admin/plans", "/admin/trial",
             "/custom-plan", "/admin/usage/summary", "/sessions", "/restart", "/maintenance", "manage_only"):
    check("  the guide has %s" % path, path in docs)

api.shutdown()
print()
if fails:
    print("%d failed" % len(fails))
    sys.exit(1)
print("all passed")
