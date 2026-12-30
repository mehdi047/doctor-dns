#!/usr/bin/env python3
"""The admin API for what is new: any account's addresses, and the servers.

POST   /admin/users/{id}/ips          {"ip"} or {"ip", "replace"} - no daily limit
DELETE /admin/users/{id}/ips/{ip}
GET    /admin/servers                 each relay: version, tunnel, which DNS it
                                      asks (the servers' own or public), DoQ
Admin keys only; the servers, the owner's key only.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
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

tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
panel.BotAPI.store = store
panel.BotAPI.relays = ("198.51.100.4",)
api = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=api.serve_forever, daemon=True).start()
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('ربات', ?, 'admin', ?)",
          (panel.token_hash("dd_admin"), panel.now()))
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('فروش', ?, 'bot', ?)",
          (panel.token_hash("dd_bot"), panel.now()))


def call(path, payload, key="dd_admin", idem=None, method="POST"):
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


def user(uid):
    return store.one("SELECT * FROM users WHERE id = ?", (uid,))


def account(name, **cols):
    uid = store.create_user(abs(hash(name)) % 10 ** 9, name, name)["id"]
    if cols:
        store.run("UPDATE users SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in cols),
                  tuple(cols.values()) + (uid,))
    return uid



print("addresses")
a = account("ali", status="active", max_ips=1)
b = account("bita", status="active", max_ips=1)
store.set_setting("ip_change_limit", "1")
code, body = call("/admin/users/%d/ips" % a, {"ip": "5.1.2.3"})
check("an address put on an account", code == 200 and body["ok"]
      and store.one("SELECT 1 FROM ips WHERE user_id = ? AND ip = '5.1.2.3'", (a,)), body)
code, body = call("/admin/users/%d/ips" % a, {"ip": "5.1.2.4", "replace": "5.1.2.3"})
check("  swapped for another, past the customer's daily limit", code == 200
      and store.one("SELECT 1 FROM ips WHERE user_id = ? AND ip = '5.1.2.4'", (a,))
      and not store.one("SELECT 1 FROM ips WHERE ip = '5.1.2.3'"), body)
code, body = call("/admin/users/%d/ips" % b, {"ip": "5.1.2.4"})
check("  another account's address refused", code == 409 and body.get("error") == "ip_taken", body)
code, body = call("/admin/users/%d/ips" % a, {"ip": "10.0.0.1"})
check("  a private address refused", code == 400 and body.get("error") == "bad_ip", body)
code, body = call("/admin/users/%d/ips" % a, {"ip": "5.1.2.9", "replace": "9.9.9.9"})
check("  replacing one it does not have", code == 404 and body.get("error") == "ip_not_found", body)
code, body = call("/admin/users/%d/ips/5.1.2.4" % a, None, method="DELETE")
check("an address taken off", code == 200 and not store.one("SELECT 1 FROM ips WHERE ip = '5.1.2.4'"), body)
code, body = call("/admin/users/%d/ips/5.1.2.4" % a, None, method="DELETE")
check("  twice: not found", code == 404, body)
code, body = call("/admin/users/%d/ips" % a, {"ip": "5.1.2.5"}, key="dd_bot")
check("  a customer key may not", code == 403, body)
code, body = call("/admin/users/99999/ips", {"ip": "5.1.2.5"})
check("  nobody: not found", code == 404, body)

print("servers")
R = "198.51.100.4"
store.set_setting("version:" + R, "0.11.3")
store.set_setting("doq:" + R, "1")
store.set_setting("doh_host:" + R, "user.example.com")
store.set_setting("relay_tunnel_state:" + R, json.dumps({"on": True, "running": True, "error": ""}))
store.set_setting("upstream_state:" + R, json.dumps(
    {"applied": ["127.0.0.1#5335"], "error": "", "local": {"using": True, "ms": 78, "error": ""}}))
store.set_setting("dns_upstream", "local 1.1.1.1")
code, body = call("/admin/servers", None, method="GET")
relay = (body.get("relays") or [{}])[0]
check("each relay with its version, tunnel and DoQ", code == 200 and relay.get("ip") == R
      and relay.get("version") == "0.11.3" and relay.get("doq") is True
      and relay.get("tunnel", {}).get("running") is True and relay.get("doh") == "user.example.com", body)
check("  asking the servers' own DNS, and how fast",
      relay.get("resolver") == {"using": "own", "servers": [], "ms": 78, "exit": None,
                                "exits": {}, "error": ""}, relay)
check("  the admin's pick above", body.get("resolver_pick") == "own" and body.get("upstream") == ["1.1.1.1"], body)
store.set_setting("upstream_state:" + R, json.dumps(
    {"applied": ["1.1.1.1"], "error": "DNS خود سرورها جواب نداد", "local": {"using": False, "ms": None}}))
code, body = call("/admin/servers", None, method="GET")
check("  fallen back to public: which, and why",
      body["relays"][0]["resolver"]["using"] == "public"
      and body["relays"][0]["resolver"]["servers"] == ["1.1.1.1"] and body["relays"][0]["resolver"]["error"], body)
code, body = call("/admin/servers", None, key="dd_bot", method="GET")
check("  a customer key may not", code == 403, body)

print()
print("%d failed" % len(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
