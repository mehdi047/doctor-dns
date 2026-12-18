#!/usr/bin/env python3
"""War Thunder Mobile through the service.

Its game gateways (mgate-wtm-*.warthunder.com) answer on 8443 and 7853, which
the relay does not carry, so they have to resolve directly - on the main
resolver and in every template - while the rest of warthunder.com stays routed.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []
GATEWAYS = ["mgate-wtm-01.warthunder.com", "mgate-wtm-02.warthunder.com",
            "mgate-wtm-03.warthunder.com", "mgate-wtm-fallback-01.warthunder.com"]


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


spec = importlib.util.spec_from_loader(
    "panel", importlib.machinery.SourceFileLoader(
        "panel", os.path.join(ROOT, "templates", "smartdns-panel")))
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)

cat = json.loads(read("domains/services.json"))["services"]
group = next(g for s in cat if s["key"] == "bypass" for g in s["groups"] if g["key"] == "wtm")

print("the catalogue")
check("the group holds the four gateways and nothing else", group["domains"] == GATEWAYS)
check("it is locked: no template can route what the relay cannot carry",
      group.get("locked") is True and group.get("opt_in") is True)
check("and says why, naming both ports", "۸۴۴۳" in group["note"] and "۷۸۵۳" in group["note"])
check("War Thunder itself is still routed",
      any("warthunder.com" in g["domains"] for s in cat if s["key"] != "bypass"
          for g in s["groups"]))

print("the main resolver")
lines = read("common/bypass.conf").splitlines()
check("each gateway is asked of the usual resolvers",
      all("server=/%s/#" % d in lines for d in GATEWAYS))
check("without bypassing warthunder.com as a whole", "server=/warthunder.com/#" not in lines)
check("the relay carries neither port",
      not any(p in read("templates/relay-nginx.conf") for p in ("listen 8443", "listen 7853")))

print("the templates")
tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
default = store.ensure_default_template(cat)["id"]
check("every template bypasses them", set(GATEWAYS) <= set(store.bypass_for(default, cat)))
check("and none routes them", not set(GATEWAYS) & set(store.routed_for(default, cat)))
shutil.rmtree(tmp, ignore_errors=True)

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
