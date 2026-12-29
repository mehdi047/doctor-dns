#!/usr/bin/env python3
"""The installer leaves dnsmasq on our config, answering customers - not on the
distribution's, which answers only askers on the machine's own subnet."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


BASH = shutil.which("bash")
if BASH is None:
    print("bash not available - skipping")
    sys.exit(0)

src = open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()
code = "\n".join(re.search(r"^%s\(\) \{\n.*?^\}" % f, src, re.M | re.S).group(0)
                 for f in ("dnsmasq_ours", "dnsmasq_open"))
tmp = tempfile.mkdtemp()

# dnsmasq played by files: what it is running on now (`on`), and what a restart
# makes of it - ours when it reads the directory, by CONFIG_DIR or dnsmasq.conf.
SCENE = r"""
set -Eeuo pipefail
cd "$(dirname "$0")"
LISTEN_IP=5.6.7.8
info() { echo "info $*"; }
warn() { echo "warn $*"; }
backup_file() { echo "backup $1"; }
ss() {
    if [ "$(cat on)" = ours ]; then
        printf 'UNCONN 0 0 127.0.0.1:53 0.0.0.0:*\nUNCONN 0 0 5.6.7.8:53 0.0.0.0:*\n'
    else printf 'UNCONN 0 0 0.0.0.0:53 0.0.0.0:*\n'; fi
}
systemctl() {
    echo "systemctl $*"
    if [ -e broken ]; then echo default > on
    elif [ -e config_dir ] || grep -q '^conf-dir=' dnsmasq.conf; then echo ours > on; fi
}
"""


def scene(on, *files):
    d = tempfile.mkdtemp(dir=tmp)
    for name, text in (("on", on), ("dnsmasq.conf", "# all comments\n#conf-dir=/etc/dnsmasq.d\n")):
        with open(os.path.join(d, name), "w", newline="\n") as fh:
            fh.write(text)
    for name in files:
        open(os.path.join(d, name), "w").close()
    with open(os.path.join(d, "run.sh"), "w", newline="\n", encoding="utf-8") as fh:
        fh.write(SCENE + code.replace("/etc/dnsmasq.conf", "dnsmasq.conf") + "\ndnsmasq_open\necho end\n")
    r = subprocess.run([BASH, "run.sh"], cwd=d, capture_output=True, text=True, timeout=30)
    return (r.stdout + r.stderr, open(os.path.join(d, "on")).read().strip(),
            open(os.path.join(d, "dnsmasq.conf")).read())


out, on, conf = scene("ours", "config_dir")
check("on our config: left alone", "systemctl" not in out and out.strip().endswith("end"), out)
out, on, conf = scene("default", "config_dir")
check("started before our files: a restart, and no more",
      on == "ours" and out.count("systemctl restart dnsmasq") == 1 and "\nconf-dir" not in conf, out)
out, on, conf = scene("default")
check("/etc/dnsmasq.d not read on this machine: told to, once",
      on == "ours" and conf.count("\nconf-dir=/etc/dnsmasq.d/,*.conf\n") == 1 and "backup" in out, out)
out, on, conf = scene("default", "broken")
check("still not: a warning, and the installer goes on",
      "warn " in out and out.strip().endswith("end"), out)
check("the installer does it once the services are started, and checks it",
      re.search(r"systemctl start dnsmasq[^\n]*\n    dnsmasq_open\n", src)
      and "$(dnsmasq_ours && echo yes || echo no)" in src)

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
