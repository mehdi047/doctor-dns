#!/usr/bin/env python3
"""The installer never stops without a word.

Reported from a server where it ended right after the kernel step, with no
error: in a container there is no net.core.default_qdisc, sysctl failed, and
set -e closed the script. The step has to go on there, and any other command
that fails with nobody looking has to be named on the screen.
"""
import os
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BASH = shutil.which("bash")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)[:600]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


logic = open(os.path.join(ROOT, "tools", "installer-logic.sh"), encoding="utf-8").read()


def between(start, end):
    i = logic.index(start)
    return logic[i:logic.index(end, i)]


tmp = tempfile.mkdtemp()


def run(script):
    path = os.path.join(tmp, "s.sh")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(script)
    r = subprocess.run([BASH, path.replace("\\", "/")], capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


HEAD = 'set -euo pipefail\nB=; G=; Y=; RD=; N=; exec 3>&1 4>&2\ninfo() { printf "%s\\n" "$*"; }\n'
QUEUE = between('QDISC_DEV="$(ip route', "\n# ---------------------------------------------------------------- nginx")
TRAPS = between('LOG_FILE=/var/log/', "step_done() {")

print("the kernel step")
for name, fake in (
        ("in a container, with no default_qdisc of its own",
         'sysctl() { case "$*" in *qdisc*) return 255;; esac; echo bbr; }; ip() { echo "default via 10.0.0.1 dev eth0"; }; tc() { :; }'),
        ("where sysctl answers nothing at all", 'sysctl() { return 255; }; ip() { :; }; tc() { return 1; }'),
        ("with no ip command", 'sysctl() { echo fq; }; ip() { return 127; }; tc() { :; }')):
    rc, out, err = run(HEAD + fake + "\n" + QUEUE + "\necho went on\n")
    check(name + ": the installer goes on", rc == 0 and "went on" in out and "congestion=" in out, (rc, out, err))
rc, out, err = run(HEAD + 'sysctl() { case "$*" in *qdisc*) echo fq;; *) echo bbr;; esac; }\n'
                   'ip() { echo "default via 10.0.0.1 dev eth0"; }\n'
                   'NOW=pfifo_fast; tc() { case "$2" in show) echo "qdisc $(cat "$F") 0: root";; *) echo fq > "$F";; esac; }\n'
                   'F="$(mktemp)"; echo pfifo_fast > "$F"\n' + QUEUE + "\nrm -f \"$F\"; echo went on\n")
check("on an ordinary server: the queue is changed as before",
      rc == 0 and "eth0 now queues with fq" in out and "congestion=bbr qdisc=fq" in out, (rc, out, err))

print("a command that fails with nobody looking")
rc, out, err = run(HEAD + TRAPS + 'CUR_STEP="Some step"\nf() { local x; x="$(printf secret-value; false)"; }\nf\necho not here\n')
check("it stops, with the command's own code", rc == 1 and "not here" not in out, (rc, out))
check("  and says so: the line, the step, where to report it",
      "the installer stopped (code 1) at line" in err and "Some step" in err and "/issues" in err, err)
check("  the command as it is written, not what is in it", "$(printf secret-value; false)" in err or "x=" in err, err)
rc, out, err = run(HEAD + TRAPS + 'TOKEN=hunter2\nfalse "$TOKEN"\n')
check("  a value in it is not shown", '"$TOKEN"' in err and "hunter2" not in err, err)
rc, out, err = run(HEAD + TRAPS + 'false || true\nif false; then :; fi\necho fine\n')
check("one that was allowed to fail says nothing", rc == 0 and "stopped" not in err, (rc, err))
rc, out, err = run(HEAD + TRAPS + 'false || true\nexit 3\n')
check("nor does an ending the script chose", rc == 3 and "stopped" not in err, (rc, err))

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
