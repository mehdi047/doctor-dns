#!/usr/bin/env python3
"""Two checks in the admin panel: whether each relay's tunnel carries
anything, and one domain tried from the exit and every relay.

What has to hold: the relay records each call through its tunnel - how long
it took, or since when nothing passes - and reports it whoever set the
tunnel up; the panel keeps it, written when it turns and not on every sync;
the relays card shows it green or red, and grey when the relay has gone
quiet. The domain test finds the group a name is in, says for each template
whether it goes through the relay, and starts a check the relays pick up.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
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


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
sync = load("templates/smartdns-sync", "sync")
for m in (panel, admin, sync):
    m.log = lambda *a, **k: None

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
RELAY = "198.51.100.77"

print("the relay")
sync.note_tunnel(False, 140)
check("a call through the tunnel: how long it took", sync.TUNNEL_HEALTH["ms"] == 140
      and sync.TUNNEL_HEALTH["checked_at"] and sync.TUNNEL_HEALTH["down_since"] is None)
sync.note_tunnel(True)
first = sync.TUNNEL_HEALTH["down_since"]
sync.note_tunnel(True)
check("nothing passes: since when, kept from the first miss",
      first and sync.TUNNEL_HEALTH["down_since"] == first and sync.TUNNEL_DOWN["down"])
sync.note_tunnel(False, 90)
check("passes again: the time cleared", sync.TUNNEL_HEALTH["down_since"] is None)
SRC = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("reported for any tunnel, the installer's too",
      'payload["tunnel_health"] = dict(TUNNEL_HEALTH, down=TUNNEL_DOWN["down"])' in SRC
      and "if TUNNEL_HEALTH[\"checked_at\"] and tunnel_engine_on():" in SRC)
check("  timed around the call through the tunnel",
      "note_tunnel(False, int((time.monotonic() - began) * 1000))" in SRC)

print("the panel")
stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
panel.keep_tunnel_health(store, RELAY, {"down": False, "ms": 120, "checked_at": stamp})
kept = json.loads(store.setting("relay_tunnel_health:" + RELAY))
check("kept", kept["ms"] == 120 and kept["down"] is False)
panel.keep_tunnel_health(store, RELAY, {"down": False, "ms": 300, "checked_at": stamp})
check("not written again on every sync",
      json.loads(store.setting("relay_tunnel_health:" + RELAY))["ms"] == 120)
panel.keep_tunnel_health(store, RELAY, {"down": True, "down_since": stamp, "checked_at": stamp})
check("written at once when it turns",
      json.loads(store.setting("relay_tunnel_health:" + RELAY))["down"] is True)
panel.keep_tunnel_health(store, "9.9.9.9", {"down": "x", "ms": "nonsense", "checked_at": "<b>"})
bad = json.loads(store.setting("relay_tunnel_health:9.9.9.9"))
check("what is not a time or a number is dropped", bad["ms"] is None and bad["checked_at"] is None)

print("the relays card")
panel.keep_tunnel_health(store, RELAY, {"down": True, "down_since": stamp, "checked_at": stamp})
line = admin.tunnel_health_line(RELAY)
check("red when nothing passes, with since when", "🔴" in line and "مستقیم" in line, line)
store.set_setting("relay_tunnel_health:" + RELAY, json.dumps(
    {"down": False, "ms": 95, "checked_at": stamp, "at": stamp}))
line = admin.tunnel_health_line(RELAY)
check("green when it carries, with the time", "🟢" in line and "95" in line, line)
old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
store.set_setting("relay_tunnel_health:" + RELAY, json.dumps(
    {"down": False, "ms": 95, "checked_at": old, "at": old}))
check("grey when the relay has gone quiet", "⚪" in admin.tunnel_health_line(RELAY))
check("nothing for a relay that never said", admin.tunnel_health_line("1.2.3.4") == "")

print("one domain")
admin.CATALOGUE = [
    {"key": "cod", "label": "Call of Duty", "groups": [
        {"key": "main", "label": "همه", "domains": ["callofduty.com", "demonware.net"]}]},
    {"key": "custom", "label": "دلخواه", "groups": [{"key": "main", "label": "همه", "domains": []}]}]
now = panel.now()
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (now,))
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('سبک', 0, ?)", (now,))
store.run("INSERT INTO template_services (template_id, service_key, group_key) VALUES (1, 'cod', 'main')")
owner = admin.domain_owner("prod.demonware.net")
check("a name under a catalogue domain is found in its group",
      owner and owner[0] == "cod" and owner[4] == "demonware.net", owner)
check("a name in no group", admin.domain_owner("example.org") is None)
check("for each template, whether it goes through the relay",
      admin.domain_templates(owner) == [("کامل", True), ("سبک", False)], admin.domain_templates(owner))
store.run("INSERT INTO template_domains_off (template_id, domain) VALUES (1, 'demonware.net')")
check("  a domain switched off in the template is not",
      admin.domain_templates(owner) == [("کامل", False), ("سبک", False)])

admin.probe_all = lambda hosts, address=None: {h: ["ok", "tls", 42] for h in hosts}
started = []
admin.threading = type("T", (), {"Thread": lambda *a, **k: type("X", (), {
    "start": lambda self: started.append(k)})()})


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]


def act(what, **form):
    r = Rec()
    admin.Admin.action(r, what, {k: [str(v)] for k, v in form.items()})
    return r.to


said = act("domain-test", domain="https://Prod.Demonware.net/path")
check("started, the name cleaned of the scheme and path",
      started and started[-1]["args"][0] == "prod.demonware.net" and "!" not in said, said)
admin.DIAG["running"] = False
admin.run_domain_test("prod.demonware.net", "prod.demonware.net")
job = json.loads(store.setting("probe_job"))
check("the job the relays pick up: just this name",
      job["single"] == "prod.demonware.net" and job["hosts"] == ["prod.demonware.net"])
check("  the panel hands it to the relays", panel.probe_job(store)["hosts"] == ["prod.demonware.net"]
      if isinstance(panel.probe_job(store), dict) else False, panel.probe_job(store))
check("  the exit's own answer kept", store.one(
    "SELECT data FROM probe_results WHERE source = 'exit'") is not None)
page = admin.diagnose_page()
check("the page shows the name, its group and the templates",
      "تست یک دامنه" in page and "demonware.net" in page and "Call of Duty" in page)
check("what is not a domain refused", act("domain-test", domain="not a domain").startswith("diagnose?m=!"))

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
