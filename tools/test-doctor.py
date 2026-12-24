#!/usr/bin/env python3
"""smartdns-doctor: finds what is wrong, and fixes only what is on its list.

Its commands are stand-ins, so each machine it looks at can be made well or
ill. What it must never do matters as much: change anything by itself, or run
something it was handed.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "templates", "smartdns-doctor")
SRC = open(TOOL, encoding="utf-8").read()
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


tmp = tempfile.mkdtemp()
etc = os.path.join(tmp, "etc")
os.makedirs(etc)
os.environ["SMARTDNS_ETC"] = etc
os.environ["SMARTDNS_DB"] = os.path.join(tmp, "panel.db")
loader = importlib.machinery.SourceFileLoader("doctor", TOOL)
d = importlib.util.module_from_spec(importlib.util.spec_from_loader("doctor", loader))
loader.exec_module(d)


def put(name, text):
    with open(os.path.join(etc, name), "w") as fh:
        fh.write(text)


print("which machine this is")
check("nothing here: none", not d.role())
put("panel.env", "RELAY_IP=203.0.113.2\n")
check("the exit", d.role() == "exit")
put("sync.env", "X=1\n")
check("both: a single machine", d.role() == "single")
os.remove(os.path.join(etc, "sync.env"))

print("the sentences")
missing = [k for k, v in d.TEXT.items() if len(v) != 2 or not all(v)
           # A command to type is the same in both.
           or v[0] != v[1] and not re.search(r"[\u0600-\u06ff]", v[1]) or re.search(r"[\u0600-\u06ff]", v[0])]
check("each is there in English and in Persian", not missing, missing)
holes = lambda t: sorted(re.findall(r"%\((\w+)\)|\{(\w+)", t))
odd = [k for k, v in d.TEXT.items() if holes(v[0]) != holes(v[1])]
check("with the same values in both", not odd, odd)

print("the services")
states = {}
d.unit_states = lambda names: {n: states.get(n, (True, "active", "enabled")) for n in names}
names = d.service_names("exit")
check("the exit's own services are looked at", {"smartdns-panel", "smartdns-admin", "nginx"} <= set(names), names)
f = d.check_services("exit")
check("all well: nothing bad", not [x for x in f if x["state"] == "bad"], f)
states["smartdns-panel"] = (True, "failed", "enabled")
f = [x for x in d.check_services("exit") if x["state"] == "bad"]
check("one is down: said, with its restart", f and f[0].get("fix", {}).get("action") == "restart"
      and f[0]["fix"]["arg"] == "smartdns-panel", f)
check("it is data the panel can take", json.loads(json.dumps(f)) == f)

print("what it may run")
check("a restart of this machine's service", d.fix_command("restart", "nginx", "exit")
      == ["systemctl", "restart", "nginx.service"])
for action, arg in (("restart", "ssh"), ("restart", "nginx; reboot"), ("restart", ""), ("restart", "--now"),
                    ("renew", "evil.example"), ("renew", ""), ("tunnel-on", "x"), ("sh", "id"), ("", "")):
    check("not %r %r" % (action, arg), d.fix_command(action, arg, "exit") is None)
check("no shell anywhere", "shell=True" not in SRC and "os.system" not in SRC)

print("a check that breaks")


def broken(kind):
    raise RuntimeError("boom")


d.CHECKS, keep = (broken, lambda kind: []), d.CHECKS
f = d.examine("exit")
check("is a line, not a traceback", len(f) == 1 and f[0]["state"] == "warn", f)
d.CHECKS = keep

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
