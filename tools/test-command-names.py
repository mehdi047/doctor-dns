#!/usr/bin/env python3
"""The admin types d-dns-watch, not smartdns-watch.

Every command has its d-dns-* name, made by the installer as a link to the
file, and that is the name the help, the menu, the panel and the installer
show. The smartdns-* names go on working: scripts and the parts of the program
use them, and so do the services, whose names are not commands.
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []


def check(name, ok, detail=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok or not detail else "\n       " + detail))
    if not ok:
        fails.append(name)


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8", newline="") as f:
        return f.read()


logic = read("tools", "installer-logic.sh")
CMDS = "acl watch logs restart doctor tunnel access shape optimize rules bot-logs cert ipway".split()

print("the installer gives each command its name")
fn = re.search(r"^d_dns_names\(\) \{\n.*?^\}\n", logic, re.S | re.M)
listed = re.search(r"for c in ([a-z -]+); do", fn.group(0)).group(1).split() if fn else []
check("every command is on its list", sorted(listed) == sorted(CMDS), str(listed))
check("it runs once they are all in place", logic.count("\nd_dns_names\n") == 1
      and logic.index("\nd_dns_names\n") > max(logic.index("payload SMARTDNS_BOT_LOGS > "),
                                               logic.index("payload SMARTDNS_WATCH > ")))
check("uninstall removes a link whose file has gone", '[ -e "$f" ] || [ -L "$f" ]' in logic)

if fn and os.name != "nt":
    tmp = tempfile.mkdtemp()
    for c in ("watch", "logs"):
        with open(os.path.join(tmp, "smartdns-" + c), "w") as f:
            f.write("#!/bin/sh\necho %s $1\n" % c)
        os.chmod(f.name, 0o755)
    body = fn.group(0).replace("/usr/local/bin", tmp)
    run = "set -Eeuo pipefail\nnote_file() { echo \"noted $1\"; }\n" + body + "d_dns_names\nd_dns_names\n"
    r = subprocess.run(["bash", "-c", run], capture_output=True, text=True)
    check("it runs twice without a fault", r.returncode == 0, r.stderr)
    check("and notes them, for uninstall", "noted %s/d-dns-watch" % tmp in r.stdout, r.stdout)
    out = subprocess.run([os.path.join(tmp, "d-dns-watch"), "ali"], capture_output=True, text=True).stdout
    check("d-dns-watch is the command", out == "watch ali\n", out)
    check("a command this machine does not have gets no name", not os.path.lexists(os.path.join(tmp, "d-dns-acl")))

print("and nobody is told the old one")
OLD = r"smartdns-(?:%s)\b" % "|".join(CMDS)
# What a person reads: help, usage, "run as root", <code>, the installer's words.
for c in CMDS:
    src = read("templates", "smartdns-" + c)
    told = [l for l in src.split("\n") if re.search(
        r"(usage:|try:|sudo |^#        |^       )\s*(sudo )?" + OLD + r"(?![.@])", l)
        and "2>&1" not in l]          # one command running another is not telling anybody
    check("smartdns-%s calls itself d-dns-%s" % (c, c), not told and "d-dns-" + c in src, "\n".join(told))
admin = read("templates", "smartdns-admin")
check("the admin panel", not re.search(r"<code>(sudo )?smartdns", admin))
told = [l for l in logic.split("\n") if re.search(r'^\s*(info|step|warn|die) "[^"]*' + OLD + r"(?!\.)", l)
        and "journalctl" not in l]
check("the installer", not told, "\n".join(told))
src = read("templates", "smartdns")
check("the domain list is d-dns domains", "usage: d-dns domains" in src
      and not re.search(r"(usage:|with:|details:)\s+smartdns ", src))

print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
