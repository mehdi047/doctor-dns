#!/usr/bin/env python3
"""Online and per-game statistics for the operator's key (#33, #34).

After the reporter's online-stats and game-names branches
(karimialireza36-cmd/doctor-dns), fitted to this version. The relay counts
how each connection ended - carried, a name 443 does not carry, no exit
reached - by the name it asked for, and sends the counts; the panel keeps
them by the catalogue's own names (never the host a customer asked for),
keeps who was online each five minutes and builds days, sessions and peaks
from it, and gives them to a key with admin rights only.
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
ROOT = os.path.join(HERE, "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sync = load("templates/smartdns-sync", "sync")
panel = load("templates/smartdns-panel", "panel")
for m in (sync, panel):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

print("on the relay")
check("nginx writes how each connection ended, last on the line",
      "$upstream_addr $status';" in open(os.path.join(ROOT, "templates", "relay-nginx.conf"),
                                         encoding="utf-8").read())
parts, status = sync.split_status("203.0.113.5 443 www.youtube.com 100 200 127.0.0.1:18443 200".split())
check("a line's status read off its end", status == "200" and parts[-1] == "127.0.0.1:18443")
parts, status = sync.split_status("203.0.113.5 443 www.youtube.com 100 200 127.0.0.1:18443".split())
check("  a line from before the field has none, and its fields are left whole",
      status is None and len(parts) == 6)
check("carried, refused on 443, no exit reached",
      sync.verdict_of("127.0.0.1:18443", "200") == "ok"
      and sync.verdict_of("127.0.0.1:9", "502") == "sni_denied"
      and sync.verdict_of("127.0.0.1:18443, 198.51.100.9:443", "502") == "exit_failed"
      and sync.verdict_of("127.0.0.1:18443", None) is None)
tmp = tempfile.mkdtemp()
sync.CFG = {}
sync.USAGE_TAKEN = os.path.join(tmp, "usage.taken")
sync.USAGE_LOG = os.path.join(tmp, "usage")
with open(sync.USAGE_TAKEN, "w") as fh:
    fh.write("203.0.113.5 443 www.youtube.com 100 900 127.0.0.1:18443 200\n"
             "203.0.113.5 443 www.youtube.com 50 50 127.0.0.1:18443 200\n"
             "203.0.113.5 443 instagram.com 10 0 127.0.0.1:9 502\n"
             "203.0.113.5 443 cod.example 5 5 127.0.0.1:18443, 198.51.100.9:443 502\n")
sync.USAGE_PENDING.clear(); sync.VERDICT_PENDING.clear(); sync.EXIT_PENDING.clear()
sync.take_usage()
v = sync.VERDICT_PENDING.get("203.0.113.5", {})
check("counted by name: connections and bytes",
      v.get("www.youtube.com", {}).get("ok") == [2, 1100]
      and v.get("instagram.com", {}).get("sni_denied") == [1, 10]
      and v.get("cod.example", {}).get("exit_failed") == [1, 10], v)
check("  and the usage by name as before", sync.USAGE_PENDING["203.0.113.5"]["www.youtube.com"] == 1100)
sync.VERDICT_PENDING.clear()
for i in range(sync.VERDICT_NAMES_MAX + 20):
    sync.count_verdict("198.51.100.1", "n%d.example" % i, "ok", 1)
check("a machine asking for names without end is kept to a few hundred",
      len(sync.VERDICT_PENDING["198.51.100.1"]) == sync.VERDICT_NAMES_MAX + 1
      and "_other" in sync.VERDICT_PENDING["198.51.100.1"])
src = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("sent with the sync and cleared only once the panel has them",
      'payload["verdicts"]' in src and 'if "verdicts" in payload:\n        VERDICT_PENDING.clear()' in src)

print("in the panel")
store = panel.Store(os.path.join(tmp, "panel.db"))
uid = store.create_user(42, "ali", "علی")["id"]
store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, '203.0.113.5', ?)", (uid, panel.now()))
catalogue = [{"key": "youtube", "label": "YouTube", "groups": [
    {"key": "main", "label": "همه", "domains": ["youtube.com", "googlevideo.com"]}]},
    {"key": "blizzard", "label": "Blizzard", "groups": [
        {"key": "main", "label": "همه", "domains": ["battle.net", "callofduty.com"]}]}]
panel.record_verdicts(store, {"203.0.113.5": {
    "www.youtube.com": {"ok": [3, 3000]}, "www.callofduty.com": {"exit_failed": [2, 0]},
    "secret-site.example": {"sni_denied": [1, 10]}}}, catalogue)
rows = {r["service"]: r for r in store.q("SELECT * FROM usage_verdict WHERE user_id = ?", (uid,))}
check("kept by the catalogue's own name, never the host asked for",
      "youtube/main|youtube.com" in rows and "blizzard/main|callofduty.com" in rows
      and not any("secret-site" in k or "www." in k for k in rows), list(rows))
check("  a name in no service under the one 'other'", "_other" in rows)
panel.record_verdicts(store, {"198.51.100.200": {"youtube.com": {"ok": [1, 1]}}}, catalogue)
check("an address nobody registered is not counted",
      store.one("SELECT count(*) n FROM usage_verdict")["n"] == len(rows))
check("five minutes of being online kept", 'INSERT OR IGNORE INTO online_5m' in
      open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read())
m, s, first, last = panel.online_stretches(["2026-12-19T10:00", "2026-12-19T10:05", "2026-12-19T11:00"])
check("a day's five minutes: minutes, sessions split at a gap, first and last",
      (m, s, first, last) == (15, 2, "10:00", "11:05"), (m, s, first, last))
now_t = datetime.now(timezone.utc)
b = panel.usage_buckets(now_t)["5m"]
store.run("INSERT INTO online_5m (user_id, bucket) VALUES (?, ?)", (uid, b))
panel.build_online(store, now_t)
check("days and the peak built from them",
      store.one("SELECT minutes FROM online_daily WHERE user_id = ?", (uid,))["minutes"] == 5
      and store.one("SELECT peak FROM online_peak")["peak"] == 1)
panel.GAMES[:] = [{"key": "cod", "en": "Call of Duty", "needs": ["blizzard/main"]},
                  {"key": "ow", "en": "Overwatch", "needs": ["blizzard/main"]}]
store.run("UPDATE users SET last_seen = ?, last_server = 'r1' WHERE id = ?", (panel.now(), uid))
view = panel.activity_view(store, store.one("SELECT * FROM users WHERE id = ?", (uid,)), catalogue)
games = {g["label"]: g for g in view["games"]}
check("a customer's activity: online now, setup, seven days",
      view["online"] and view["setup"]["ips"] == 1 and len(view["days"]) == 7)
check("  each game by name - Call of Duty out of Blizzard's shared group - with its results",
      games.get("Call of Duty", {}).get("exit_failed") == 2 and games.get("YouTube", {}).get("ok") == 3,
      list(games))
check("  and when no exit was last reached", view["setup"]["failed_at"] is not None
      and games["Call of Duty"]["failed_at"] is not None)

print("the operator's key, and nobody else's")
panel.CATALOGUE = catalogue
panel.BotAPI.store = store
panel.BotAPI.relays = ("198.51.100.4",)
api = panel.BotServer(("127.0.0.1", 0), None, None)
threading.Thread(target=api.serve_forever, daemon=True).start()
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('a', ?, 'admin', ?)",
          (panel.token_hash("dd_admin"), panel.now()))
store.run("INSERT INTO api_tokens (name, token_hash, scope, created_at) VALUES ('b', ?, 'bot', ?)",
          (panel.token_hash("dd_bot"), panel.now()))


def get(path, key="dd_admin"):
    req = urllib.request.Request("http://127.0.0.1:%d/api/v1%s" % (api.server_address[1], path))
    req.add_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


code, body = get("/admin/online")
check("GET /admin/online: who is online, and the peaks",
      code == 200 and body["count"] == 1 and "today" in body["peaks"], body)
code, body = get("/admin/users/%d/activity" % uid)
check("GET /admin/users/{id}/activity", code == 200 and body["user_id"] == uid and body["games"], body)
code, body = get("/admin/activity?day=%s" % panel.usage_buckets(now_t)["1d"])
check("GET /admin/activity?day=: the day across customers",
      code == 200 and body["active_users"] == 1 and body["games_failed"], body)
check("  a day in another shape refused", get("/admin/activity?day=yesterday")[0] == 400)
check("a key without admin rights gets none of it",
      get("/admin/online", key="dd_bot")[0] in (401, 403, 404)
      and get("/admin/users/%d/activity" % uid, key="dd_bot")[0] in (401, 403, 404))
doc = open(os.path.join(ROOT, "docs", "bot-api.md"), encoding="utf-8").read()
check("documented", "/admin/online" in doc and "/admin/activity" in doc)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
