#!/usr/bin/env python3
"""Installing over an install: what it asks, and what it must not lose.

Re-running the installer is normal - it is how a machine is repaired and how
it is upgraded. Two things make it worth stopping to ask first. An upgrade
should be a decision rather than something discovered afterwards, and the
opposite case is the one that actually bites: an old file still sitting in a
home directory, run again months later, quietly putting old configs over new.

And whatever the answer, the customer database has to come through it. That
is the part with nothing to fall back on - configs are regenerated from the
script, certificates are re-issued, but the customers, their usage and their
addresses exist in exactly one file.
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
BUILT = os.path.join(HERE, "..", "doctor-dns.sh")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(label)


BASH = shutil.which("bash")
if BASH is None:
    print("bash not available - skipping")
    sys.exit(0)


def posix(path):
    path = os.path.abspath(path)
    if len(path) > 1 and path[1] == ":":
        path = "/" + path[0].lower() + path[2:]
    return path.replace("\\", "/")


src = open(BUILT, encoding="utf-8").read()
VERSION = re.search(r'^VERSION="([^"]+)"', src, re.M).group(1)
print("this file says it is version %s" % VERSION)
check("the version looks like one",
      re.match(r"^\d+\.\d+\.\d+$", VERSION) is not None, VERSION)

# The real block, lifted out with the handful of things it leans on. Running
# the whole installer is not an option here - it would install.
def section(name):
    """Where `# ---- <name>` starts in the script."""
    m = re.search(r"^# -+ %s$" % re.escape(name), src, re.M)
    assert m, name
    return m.start()


head = src[src.index("if [ -t 1 ]; then"):section("payloads")]
block = src[section("version"):section("questions")]
check("the version block was found", "snapshot_db" in block, block[:120])
check("it is before any question is asked",
      src.index('VERSION_FILE="$STATE_DIR/version"')
      < src.index("Which side is this machine"))
check("and before anything is installed",
      src.index('VERSION_FILE="$STATE_DIR/version"') < src.index("apt-get update"))

tmp = tempfile.mkdtemp()
state = os.path.join(tmp, "state")
backup = os.path.join(tmp, "backup")
os.makedirs(state)
harness = os.path.join(tmp, "version.sh")
open(harness, "w", newline="\n", encoding="utf-8").write(
    "#!/usr/bin/env bash\nset -euo pipefail\n"
    'VERSION="%s"\nSTAMP=fixed\n' % VERSION +
    'STATE_DIR="%s"\nBACKUP_DIR="%s"\n' % (posix(state), posix(backup)) +
    head +
    'info() { printf "    %s\\n" "$*"; }\n'
    'warn() { printf "    %s\\n" "$*"; }\n'
    'die()  { printf "ERROR: %s\\n" "$*" >&2; exit 1; }\n' +
    block + '\nprintf "REACHED-INSTALL\\n"\n')


def put_version(v):
    p = os.path.join(state, "version")
    if v is None:
        if os.path.exists(p):
            os.remove(p)
    else:
        open(p, "w", newline="\n").write(v + "\n")


def make_db(rows=3):
    p = os.path.join(state, "panel.db")
    if os.path.exists(p):
        os.remove(p)
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, phone TEXT)")
    db.executemany("INSERT INTO users (phone) VALUES (?)",
                   [("0912000000%d" % i,) for i in range(rows)])
    db.commit()
    db.close()
    return p


class Ran:
    def __init__(self, r):
        self.returncode = r.returncode
        self.stdout = r.stdout.decode("utf-8", "replace")
        self.stderr = r.stderr.decode("utf-8", "replace")


def run(answer="", **env):
    e = dict(os.environ)
    e.update({k: str(v) for k, v in env.items()})
    # Bytes, not text: on Windows, text mode turns a bare newline into a
    # carriage return and a newline, and the script would then read an
    # answer with a carriage return glued to it - a failure belonging to
    # the test rather than to the script.
    return Ran(subprocess.run([BASH, posix(harness)], input=answer.encode(),
                              capture_output=True, timeout=120, env=e))


print("a machine with nothing on it is not asked anything")
put_version(None)
r = run()
out = r.stdout + r.stderr
check("it goes straight on", "REACHED-INSTALL" in out, out[-200:])
check("and says nothing about versions", "Version" not in out, out[-200:])

print("the same version is a re-run, not an upgrade")
put_version(VERSION)
r = run()
out = r.stdout + r.stderr
check("it goes on", "REACHED-INSTALL" in out, out[-300:])
check("and says it is repairing", "already at %s" % VERSION in out, out[-300:])

print("an older install is offered the upgrade")
put_version("0.1.0")
db = make_db()
r = run(answer="\n")            # just pressing enter
out = r.stdout + r.stderr
check("it names both versions", "0.1.0" in out and VERSION in out, out[-400:])
check("it says it is an upgrade", "upgrade this machine" in out, out[-400:])
check("it promises the data is kept",
      "customers, settings, certificates" in out, out[-400:])
check("enter alone means yes", "REACHED-INSTALL" in out, out[-400:])

print("and the database is copied before anything starts")
copies = [f for f in os.listdir(backup)] if os.path.isdir(backup) else []
check("a copy was written", copies == ["panel.db.fixed"], str(copies))
if copies:
    cp = sqlite3.connect(os.path.join(backup, copies[0]))
    check("the copy has the customers in it",
          cp.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3)
    cp.close()
check("and the original is still there", os.path.exists(db))
orig = sqlite3.connect(db)
check("with its rows untouched",
      orig.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 3)
orig.close()

print("saying no changes nothing")
shutil.rmtree(backup, ignore_errors=True)
put_version("0.1.0")
r = run(answer="n\n")
out = r.stdout + r.stderr
check("it stops", "REACHED-INSTALL" not in out, out[-300:])
check("and says so", "Nothing was changed" in out, out[-300:])
check("no copy was taken either", not os.path.isdir(backup))
check("it exits cleanly, not as a failure", r.returncode == 0, str(r.returncode))

print("an older FILE over a newer install is the dangerous one")
put_version("9.9.9")
r = run(answer="\n")            # enter again
out = r.stdout + r.stderr
check("it says the file is older", "OLDER than what is installed" in out,
      out[-400:])
check("it warns what that costs", "no way to undo" in out, out[-400:])
check("it points at the newest", "releases" in out, out[-400:])
check("and enter alone means NO here", "REACHED-INSTALL" not in out, out[-400:])
check("nothing was changed", "Nothing was changed" in out, out[-300:])

print("but it can still be forced through by hand")
r = run(answer="y\n")
out = r.stdout + r.stderr
check("answering yes goes on", "REACHED-INSTALL" in out, out[-300:])

print("unattended, it takes the safe answer on its own")
put_version("0.1.0")
r = run(ASSUME_YES="1")
out = r.stdout + r.stderr
check("an upgrade proceeds", "REACHED-INSTALL" in out, out[-300:])
check("without waiting for anybody", "ASSUME_YES" in out, out[-300:])
put_version("9.9.9")
r = run(ASSUME_YES="1")
out = r.stdout + r.stderr
check("a downgrade does not", "REACHED-INSTALL" not in out, out[-300:])

print("an upgrade reads its answers back instead of asking")
# The same real block, now with the state file an earlier install left. It
# records the role and both addresses on every run - so an upgrade should come
# out of the version check already knowing all three, and the domain.
harness2 = os.path.join(tmp, "upgrade.sh")
open(harness2, "w", newline="\n", encoding="utf-8").write(
    "#!/usr/bin/env bash\nset -euo pipefail\n"
    'VERSION="%s"\nSTAMP=fixed\n' % VERSION +
    'STATE_DIR="%s"\nBACKUP_DIR="%s"\n' % (posix(state), posix(backup)) +
    'STATE="%s/install-state"\n' % posix(state) +
    "recall() { [ -f \"$STATE\" ] && awk -v k=\"$1\" "
    "'$1 == k { $1 = \"\"; sub(/^ /, \"\"); print }' \"$STATE\"; }\n" +
    head +
    'info() { printf "    %s\\n" "$*"; }\n'
    'warn() { printf "    %s\\n" "$*"; }\n'
    'die()  { printf "ERROR: %s\\n" "$*" >&2; exit 1; }\n' +
    block +
    '\nprintf "ROLE=%s PEER=%s SELF=%s DOMAIN=%s UPGRADE=%s\\n" '
    '"${ROLE:-}" "${PEER_IP:-}" "${SELF_IP:-}" "${PANEL_DOMAIN:-}" "${UPGRADE:-}"\n')


def upgrade_run(state_lines, installed="0.1.0", answer="y\n"):
    put_version(installed)
    sf = os.path.join(state, "install-state")
    if state_lines is None:
        if os.path.exists(sf):
            os.remove(sf)
    else:
        open(sf, "w", newline="\n").write("\n".join(state_lines) + "\n")
    r = subprocess.run([BASH, posix(harness2)], input=answer.encode(),
                       capture_output=True, timeout=120)
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    found = {}
    for line in out.splitlines():
        if line.startswith("ROLE="):
            found = dict(kv.split("=", 1) for kv in line.split())
    return found, out


got, out = upgrade_run(["role relay", "relay-ip 203.0.113.10",
                        "exit-ip 198.51.100.20", "panel-domain panel.example.com"])
check("a relay knows it is a relay", got.get("ROLE") == "relay", out[-300:])
check("and that its peer is the exit", got.get("PEER") == "198.51.100.20", str(got))
check("and its own address", got.get("SELF") == "203.0.113.10", str(got))
check("and its domain", got.get("DOMAIN") == "panel.example.com", str(got))
check("and that this is an upgrade", got.get("UPGRADE") == "1", str(got))
check("and it says it will ask nothing", "nothing to answer" in out, out[-300:])

got, out = upgrade_run(["role exit", "relay-ip 203.0.113.10",
                        "exit-ip 198.51.100.20"])
check("an exit's peer is the relay", got.get("PEER") == "203.0.113.10", str(got))
check("and its own address is the exit's", got.get("SELF") == "198.51.100.20",
      str(got))

got, out = upgrade_run(None, installed=None)
check("a fresh machine is not an upgrade", got.get("UPGRADE") == "", str(got))
check("and knows nothing yet, so the questions still come",
      got.get("ROLE") == "" and got.get("PEER") == "", str(got))

print("and nothing in the questionnaire is asked of an upgrade")
logic = open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()
for what, pat in (
        ("the pairing token", r'SYNC_TOKEN:-\}" \] && \[ -z "\$\{ASSUME_YES:-\}" \] && \[ -z "\$UPGRADE" \]'),
        ("the domain", r'PANEL_DOMAIN:-\}" \] && \[ -z "\$\{ASSUME_YES:-\}" \] && \[ -z "\$UPGRADE" \]'),
        ("proceed?", r'if \[ -z "\$\{ASSUME_YES:-\}" \] && \[ -z "\$UPGRADE" \]; then\n    read -r -p "  proceed\?'),):
    check("%s is skipped" % what, re.search(pat, logic) is not None)
check("swap and BBR are asked of nobody", not re.search(r"read [^\n]*(?:SWAP_GB|BBR|swap file)", logic))
# The block itself, run: a new install, an upgrade and an answer given.
bbr = logic[logic.index('if [ -z "${ENABLE_BBR:-}" ]; then'):logic.index('case "$ENABLE_BBR" in')]
for name, env, running, want in (
        ("a new install turns BBR on", "", "cubic", "yes"),
        ("an upgrade leaves it off where it was off", "UPGRADE=1", "cubic", "no"),
        ("  and on where it was on", "UPGRADE=1", "bbr", "yes"),
        ("a run that asks nothing changes nothing", "ASSUME_YES=1", "cubic", "no"),
        ("ENABLE_BBR=no is kept to", "ENABLE_BBR=no", "bbr", "no")):
    r = subprocess.run([BASH, "-c", "set -eu\nUPGRADE=; BBR_FILE=/nowhere\n%s\nsysctl(){ echo %s; }\n%s\n"
                        "echo $ENABLE_BBR" % (env, running, bbr)], capture_output=True, text=True)
    check(name, r.stdout.strip() == want, r.stdout + r.stderr)
check("the role and addresses need no guard: they are set before the questions",
      logic.index('UPGRADE=""') < logic.index('ROLE="${ROLE:-}"; PEER_IP'))
check("apt runs only when something is missing",
      "if [ -n \"$missing\" ]; then\n    apt-get update -qq" in logic)
check("and never reinstalls the whole list",
      "apt-get install -y -qq $WANT" not in logic)

print("the version is recorded only by a run that finished")
tail = src[src.index('if [ "$fail" = 0 ]; then'):]
tail = tail[:tail.index("else")]
check("it is written in the success branch",
      '> "$VERSION_FILE"' in tail, tail[:300])
check("and written nowhere else",
      src.count('> "$VERSION_FILE"') == 1,
      str(src.count('> "$VERSION_FILE"')))
check("the summary line says which version",
      "is installed and working, version" in tail)

print("uninstall takes the note with it")
un = src[src.index("uninstall() {"):]
un = un[:un.index("\ncase \"${1:-}\" in")]
check("it removes the version file", 'rm -f "$STATE_DIR/version"' in un)
check("and still leaves the database alone",
      "database left where it is" in un)

print("an upgrade does not forget the domain the machine already has")
# Everything TLS is gated on PANEL_DOMAIN, including the admin panel and its
# restart. An upgrade that did not repeat the domain skipped the lot and still
# announced success - the operator was left on the old admin panel, showing a
# stale catalogue, with nothing said. The state file cannot answer this: it is
# truncated at the start of every run.
recall = src.index('PANEL_DOMAIN="${PANEL_DOMAIN:-}"')
check("it looks in the relay's sync.env",
      "/etc/smart-dns/sync.env" in src[recall:recall + 900])
check("and in the exit's admin.env, which is all that side keeps",
      "/etc/smart-dns/admin.env" in src[recall:recall + 900])
check("it says so rather than doing it silently",
      "keeping the domain this machine already has" in src)
for name, pat in (("the certificate step", 'step "HTTPS certificate'),
                  ("the admin panel", 'step "Admin web panel"'),
                  ("the admin restart", "systemctl restart smartdns-admin.service"),
                  ("the renewal timer", "enable_service smartdns-cert.timer")):
    check("%s comes after it" % name, src.index(pat) > recall)
check("the state file is not what it asks",
      "recall panel-domain" not in src[recall:recall + 900])

print("every optional summary variable is read defensively")
# The script runs under `set -u`, and the variables that carry the end-of-run
# summary are set only on the paths that have something to say. One of them
# was read bare after the panel stopped being served without a certificate,
# and the whole install died on its last line with "unbound variable" - after
# doing every bit of its work, so the version was never recorded either.
for var in sorted(set(re.findall(r"^\s*([A-Z_]+_OUT)=", src, re.M))):
    check("%s is set before any path can skip it" % var,
          re.search(r'^%s=""$' % var, src, re.M) is not None)

print("--version and --help answer without root")
# The first version of this compared against apt-get, which both flags come
# before anyway - so it passed while the script still told an ordinary user
# to go and find sudo before it would tell them its own version.
check("the flags are handled", "--version|-V" in src)
check("before the root check, not after",
      src.index("--version|-V") < src.index('[ "$(id -u)" = 0 ]'))
check("and --help too",
      src.index("--help|-h") < src.index('[ "$(id -u)" = 0 ]'))
check("neither is handled twice",
      src.count("--version|-V") == 1 and src.count("--help|-h") == 1,
      "%d %d" % (src.count("--version|-V"), src.count("--help|-h")))

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
