#!/usr/bin/env python3
"""d-dns: every command in one place, and each one it runs is real.

Driven the way a person drives it - numbers and answers on stdin - against
stand-ins for every tool, which write down what they were asked to do. Then
held to the installer, so it never offers a command that is not installed, and
to the README, so a command documented there is never missing from it.
"""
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
ROOT = os.path.join(HERE, "..")
TOOL = os.path.join(ROOT, "templates", "d-dns")
SRC = open(TOOL, encoding="utf-8").read()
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


tmp = tempfile.mkdtemp()
fake = os.path.join(tmp, "bin")
os.makedirs(fake)
CALLS = os.path.join(tmp, "calls")


def tool(name, body):
    p = os.path.join(fake, name)
    with open(p, "w", newline="\n") as fh:
        fh.write("#!/bin/bash\n" + body + "\n")
    os.chmod(p, 0o755)


tool("id", 'echo "${FAKE_UID:-0}"')
TOOLS = ["smartdns", "smartdns-acl", "smartdns-logs", "smartdns-rules", "smartdns-watch",
         "smartdns-shape", "smartdns-ipway", "smartdns-optimize", "smartdns-tunnel", "smartdns-restart", "smartdns-cert", "smartdns-access",
         "smartdns-bot-logs", "smartdns-doctor", "smartdns-admin"]
for t in TOOLS:
    tool(t, 'echo "%s $*" >> "$CALLS"' % t)
tool("smartdns-acl", 'echo "smartdns-acl $*" >> "$CALLS"\n'
     '[ "$1" != list ] || printf "ADDRESS NAME USED\\n5.1.2.3 ali 1G\\n5.1.2.4 reza 2G\\n"')
tool("smartdns-assistant", '[ "$1" != figures ] || { echo "3 online, 1.5 GB today"; exit; }\n'
     'echo "smartdns-assistant $*" >> "$CALLS"')
tool("smartdns-manage", '[ "$1" != pick ] || { case "$2" in users) printf "u1\\tali\\tactive\\nu2\\treza  (online)\\tactive\\n" ;;\n'
     ' own_templates) printf "3\\tGames\\t\\n" ;; vpn) printf "wireguard\\twireguard\\ton\\n" ;;'
     ' services) printf "steam.main\\t[x] Steam\\t15 of 15\\nnetflix.main\\t[ ] Netflix\\tdirect\\n" ;;'
     ' vpn_plans) printf "7\\t[x] Gold\\t\\n" ;; vpn_fields) printf "port\\tport: 51820\\tUDP port\\nkey\\tkey: set\\tshared\\n" ;;'
     ' bot_fields) printf "language\\tlanguage: fa\\tfa or en\\n" ;;'
     ' plans) printf "7\\tGold\\t30 days\\n" ;; tickets) printf "5\\tslow\\t\\n" ;; esac; exit; }\n'
     'echo "smartdns-manage $*" >> "$CALLS"')
tool("df", 'printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/x 100 16 84 16%% /\\n"')
tool("systemctl", 'shift; for u in "$@"; do [ "$u" = "${FAKE_DOWN:-}" ] && echo failed || echo active; done')
vfile = os.path.join(tmp, "version")
open(vfile, "w").write("0.9.9\n")


def machine(role):
    etc = tempfile.mkdtemp(dir=tmp)
    open(os.path.join(etc, "sync.env" if role == "relay" else "panel.env"), "w").write("X=1\n")
    return etc


RELAY, EXIT = machine("relay"), machine("exit")
SINGLE = machine("relay")
open(os.path.join(SINGLE, "panel.env"), "w").write("X=1\n")


def drive(etc, answers, *argv, **env):
    if os.path.exists(CALLS):
        os.remove(CALLS)
    e = dict(os.environ, PATH=posix(fake) + ":" + os.environ.get("PATH", ""),
             SMARTDNS_ETC=posix(etc), SMARTDNS_VERSION_FILE=posix(vfile), CALLS=posix(CALLS))
    e.update(env)
    r = subprocess.run([BASH, posix(TOOL), *argv], capture_output=True, timeout=60, env=e,
                       input=("\n".join(answers) + "\n").encode())
    out = r.stdout.decode("utf-8", "replace")
    calls = open(CALLS).read() if os.path.exists(CALLS) else ""
    # The dashboard counts the registered addresses each time it is drawn.
    calls = "\n".join(l for l in calls.splitlines() if l != "smartdns-acl list")
    return r.returncode, out, calls


print("the command itself")
check("it parses", subprocess.run([BASH, "-n", posix(TOOL)], capture_output=True).returncode == 0)
rc, out, _ = drive(RELAY, [], "help", FAKE_UID="1000")
check("help lists every command, without needing root", rc == 0 and all(
    re.search(r"^    %s\b" % c, out, re.M) for c in
    ("status", "doctor", "logs", "customers", "domains", "backup", "restore", "assistant",
     "proposals", "tunnel", "update", "uninstall")), out)
rc, out, _ = drive(RELAY, [], "version", FAKE_UID="1000")
check("version says it", rc == 0 and out.strip() == "0.9.9", out)
rc, out, _ = drive(RELAY, ["0"], FAKE_UID="1000")
check("the menu wants root", rc != 0)
rc, out, _ = drive(tempfile.mkdtemp(dir=tmp), ["0"])
check("a machine without doctor dns is told so", rc != 0)
rc, out, calls = drive(RELAY, [], "nonsense")
check("an unknown command is refused", rc != 0 and calls == "")
rc, out, _ = drive(RELAY, [], "completion")
p = os.path.join(tmp, "comp")
open(p, "w", newline="\n").write(out + "\nCOMP_WORDS=(d-dns do); COMP_CWORD=1; _d_dns; echo ${COMPREPLY[*]}\n"
                                "COMP_WORDS=(d-dns tunnel o); COMP_CWORD=2; _d_dns; echo ${COMPREPLY[*]}\n")
r = subprocess.run([BASH, posix(p)], capture_output=True, text=True)
check("its completion works", r.stdout.split("\n")[:2] == ["doctor domains", "on off"], r.stdout + r.stderr)

print("commands, typed")
for argv, want, etc in (
        (["logs", "-e"], "smartdns-logs -e", RELAY), (["report"], "smartdns-logs --report", RELAY),
        (["customers", "add", "5.1.2.3", "ali"], "smartdns-acl add 5.1.2.3 ali", RELAY),
        (["domains", "test", "a.com"], "smartdns test a.com", RELAY),
        (["speed"], "smartdns-shape list", RELAY), (["tunnel", "off"], "smartdns-tunnel off", RELAY),
        (["ipway"], "smartdns-ipway status", EXIT), (["optimize"], "smartdns-optimize", RELAY),
        (["optimize", "undo"], "smartdns-optimize undo", EXIT),
        (["doctor", "--json"], "smartdns-doctor --json", RELAY), (["admin"], "smartdns-access", EXIT),
        (["proposals", "apply", "3"], "smartdns-assistant proposals apply 3", EXIT),
        (["mcp", "--show-names"], "smartdns-assistant mcp --show-names", EXIT),
        (["users", "extend", "ali", "5"], "smartdns-manage users extend ali 5", EXIT),
        (["stats", "30"], "smartdns-manage stats 30", EXIT),
        (["domains", "add", "a.com; touch /tmp/x"], "smartdns add a.com; touch /tmp/x", RELAY)):
    rc, out, calls = drive(etc, [], *argv)
    check("d-dns %s" % " ".join(argv), calls.strip() == want, calls)
rc, out, calls = drive(EXIT, [], "customers")
check("what belongs on the relay is refused on the exit", rc != 0 and calls == "", calls)
rc, out, calls = drive(RELAY, [], "users")
check("so are the panel's jobs, on a relay", rc != 0 and calls == "", calls)
rc, out, calls = drive(RELAY, [], "backup")
check("and the other way round", rc != 0 and calls == "", calls)

print("on a relay")
rc, out, calls = drive(RELAY, ["0"])
check("it opens on the relay's menu, with its version", rc == 0 and re.search("relay [-·] 0.9.9", out), out[:300])
check("how it is doing is on top", re.search("[*♥] healthy", out) and "disk" in out
      and "2 addresses" in out, out)
check("the top menu quits, and says so", "0) quit" in out, out)
for part in ("Customers", "Domains", "Tunnel", "Health", "Logs", "System"):
    check("it offers %s" % part, re.search(r"^ +\d+\) %s$" % re.escape(part), out, re.M) is not None, out)
check("nothing that belongs on an exit", "Admin panel" not in out and "Backup" not in out)
rc, out, _ = drive(RELAY, ["0"], FAKE_DOWN="nginx")
check("a part that is down is named, and where to go", re.search("nginx is down.* see Health", out) and "healthy" not in out, out)


SEEN = {}


def pick(etc, *path):
    """The numbers to type to reach an item, found by its label."""
    answers = []
    for label in path:
        at = (etc, *answers)
        if at not in SEEN:
            SEEN[at] = drive(etc, answers + ["0"] * 4)[1]
        out = SEEN[at]
        answers.append(re.findall(r"^ +(\d+)\) %s$" % re.escape(label), out, re.M)[-1])
    return answers


def chosen(etc, path, *typed):
    return drive(etc, pick(etc, *path) + list(typed) + ["0"] * 4)


rc, out, calls = drive(RELAY, pick(RELAY, "Domains") + ["0", "0"])
check("a menu under it goes back rather than quitting", "0) back" in out, out[-500:])
rc, out, calls = chosen(RELAY, ("Domains", "Route a domain through the exit"), "example.org", "")
check("routing a domain runs smartdns add with what was typed", calls.strip() == "smartdns add example.org", calls)
check("  and shows the command before it runs", "$ d-dns domains add example.org" in out, out[-400:])
rc, out, calls = chosen(RELAY, ("Domains", "Route a domain through the exit"), "")
check("an empty answer goes back without running anything", calls == "", calls)
rc, out, calls = chosen(RELAY, ("Domains", "Route a domain through the exit"), "$(touch x); a.com `id`", "")
check("what is typed reaches the command as one argument, never as shell",
      calls.strip() == "smartdns add $(touch x); a.com `id`", calls)
rc, out, calls = chosen(RELAY, ("Customers", "Close it: registered addresses only"), "y", "")
check("closing the relay asks first, then runs enforce on", calls.strip() == "smartdns-acl enforce on", calls)
rc, out, calls = chosen(RELAY, ("Customers", "Close it: registered addresses only"), "n")
check("and answering no runs nothing", calls == "", calls)
rc, out, calls = chosen(RELAY, ("Customers", "Register an address"), "5.1.2.9", "sara", "")
check("registering an address passes the address and the name", calls.strip() == "smartdns-acl add 5.1.2.9 sara", calls)
rc, out, calls = chosen(RELAY, ("Customers", "Remove an address"), "2", "y", "")
check("a customer is picked from the list, not typed", calls.strip() == "smartdns-acl del 5.1.2.4", calls)
rc, out, calls = chosen(RELAY, ("Tunnel", "Turn it off"), "y", "")
check("the tunnel goes back to plain TCP from here", calls.strip() == "smartdns-tunnel off", calls)
rc, out, calls = chosen(RELAY, ("Logs", "What a customer asks for, live"), "", "")
check("watching everybody is an empty answer", calls.strip() == "smartdns-watch", calls)
rc, out, calls = chosen(RELAY, ("Health", "Restart"), "y", "")
check("restarting asks first on a relay, where customers notice", calls.strip() == "smartdns-restart", calls)
rc, out, calls = chosen(RELAY, ("Health", "Check & fix"), "")
check("check & fix runs the doctor", calls.strip() == "smartdns-doctor", calls)
rc, out, calls = chosen(RELAY, ("System", "Uninstall"), "yes", "")
check("uninstalling wants the word typed", "nothing was changed" in out, out[-300:])
rc, out, calls = drive(RELAY, ["x", "99", "0"])
check("an answer that is not on the menu is ignored", rc == 0 and calls == "", calls)
rc, out, calls = drive(RELAY, pick(RELAY, "Domains"))
check("running out of input ends it cleanly", rc == 0)

print("on an exit")
rc, out, calls = drive(EXIT, ["0"])
check("it opens on the exit's menu", "exit" in out and "Admin panel" in out and "System" in out
      and "Backup" in out, out[:400])
for part in ("Customers", "Sales", "Tickets & bot", "Domains", "Servers", "VPN", "Statistics", "Settings"):
    check("it offers %s" % part, re.search(r"^ +\d+\) %s$" % re.escape(part), out, re.M) is not None, out)
rc, out, calls = drive(EXIT, pick(EXIT, "Customers") + ["0", "0"])
check("its customers are the panel's, not a relay's addresses", "Give a plan" in out and "Zero every counter" not in out, out)
rc, out, calls = chosen(EXIT, ("Customers", "Open a customer"), "2", "5", "", "0", "0", "0")
check("one is opened, and something done to them", calls.strip() == "smartdns-manage users add-gb u2", calls)
rc, out, calls = chosen(EXIT, ("Customers", "Open a customer"), "1", "3", "1", "", "1", "", "0", "0", "0")
check("  their menu stays open for the next thing", calls.splitlines() == [
    "smartdns-manage users plan u1 7", "smartdns-manage users show u1"], calls)
rc, out, calls = chosen(EXIT, ("Customers", "Give a plan"), "1", "1", "")
check("a plan and a customer are both picked", calls.strip() == "smartdns-manage users plan u1 7", calls)
rc, out, calls = chosen(EXIT, ("Sales", "Turn a code on"), "")
check("an empty list says so", calls == "" and "there is none yet" in out, out[-300:])
rc, out, calls = chosen(EXIT, ("Tickets & bot", "Open a ticket"), "1", "2", "", "0", "0", "0")
check("a ticket is opened and answered", calls.strip() == "smartdns-manage tickets reply 5", calls)
rc, out, calls = chosen(EXIT, ("Domains", "Services of a template"), "1", "1", "2", "0", "0", "0")
check("a template's services are turned over, one after another", calls.splitlines() == [
    "smartdns-manage templates off 3 steam.main", "smartdns-manage templates on 3 netflix.main"], calls)
rc, out, calls = chosen(EXIT, ("VPN", "Which plans have it"), "1", "1", "0", "0", "0")
check("so are the plans of a VPN", calls.strip() == "smartdns-manage vpn deny wireguard 7", calls)
rc, out, calls = chosen(EXIT, ("VPN", "Port and other settings"), "1", "1", "51999", "", "0", "0", "0")
check("its port is asked for and set", calls.strip() == "smartdns-manage vpn set wireguard port 51999", calls)
rc, out, calls = chosen(EXIT, ("VPN", "Port and other settings"), "1", "2", "", "0", "0", "0")
check("its key is left to the tool to ask", calls.strip() == "smartdns-manage vpn set wireguard key", calls)
rc, out, calls = chosen(EXIT, ("Tickets & bot", "Set the bot up"), "")
check("the bot is set up from here", calls.strip() == "smartdns-manage bot setup", calls)
rc, out, calls = chosen(EXIT, ("Tickets & bot", "Change a setting of the bot"), "1", "en", "", "0", "0")
check("and changed", calls.strip() == "smartdns-manage bot set language en", calls)
rc, out, calls = chosen(EXIT, ("Servers", "Add a server"), "2", "5.6.7.8", "")
check("a server is added by kind and address", calls.strip() == "smartdns-manage servers add node 5.6.7.8", calls)
rc, out, calls = chosen(EXIT, ("Settings", "Public DNS"), "2", "")
check("a setting is switched off", calls.strip() == "smartdns-manage settings set public-dns off", calls)
rc, out, calls = chosen(EXIT, ("Domains", "Separate DNS for a domain"), "x.com $(id)", "")
check("a typed domain is one argument", calls.strip() == "smartdns-manage routes dns x.com $(id)", calls)
rc, out, _ = drive(SINGLE, ["0"])
labels = re.findall(r"^ +\d+\) (.+)$", out, re.M)
check("a single server has both sides, no part twice", len(labels) == len(set(labels)) and {
    "Customers", "Addresses", "Domains", "This server's rules"} <= set(labels), str(labels))
rc, out, calls = chosen(EXIT, ("Admin panel", "Show its address"), "")
check("the admin panel's address is one choice away", calls.strip() == "smartdns-access", calls)
rc, out, calls = chosen(EXIT, ("System", "What the assistant proposed"), "")
check("and the assistant's proposals", calls.strip() == "smartdns-assistant proposals", calls)
rc, out, calls = drive(EXIT, pick(EXIT, "Logs") + ["0", "0"])
check("its logs menu has no relay-only tools", "What a customer asks" not in out, out)

print("the backup")
tool("smartdns-admin", 'echo "smartdns-admin $*" >> "$CALLS"; [ "$1" != --backup ] || echo data > "$2"')
bdir = os.path.join(tmp, "backups")
rc, out, calls = drive(EXIT, [], "backup", SMARTDNS_BACKUPS=posix(bdir))
made = os.listdir(bdir) if os.path.isdir(bdir) else []
check("it is saved under its date", rc == 0 and len(made) == 1 and made[0].startswith("doctor-dns-"), out)
one = posix(os.path.join(bdir, made[0])) if made else "x"
rc, out, calls = drive(EXIT, ["n"], "restore", one)
check("restoring shows what is in it, and no means no", "--inspect" in calls and "--restore" not in calls, calls)
rc, out, calls = drive(EXIT, ["y"], "restore", one)
check("yes puts it back", calls.splitlines()[-1:] == ["smartdns-admin --restore " + one], calls)
rc, out, calls = drive(EXIT, ["y"], "restore", "/nowhere.db")
check("a file that is not there is refused", rc != 0 and calls == "", calls)

print("with the arrows, in a real terminal")
try:
    import pty
    import select
except ImportError:
    pty = None
    print("  --   no terminals to open here - skipped")
if pty:
    import fcntl
    import struct
    import termios

    def keys(etc, *presses, size=(24, 80)):
        """Each press sent once the screen has gone quiet; all that was drawn."""
        if os.path.exists(CALLS):
            os.remove(CALLS)
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update(PATH=fake + ":" + os.environ["PATH"], SMARTDNS_ETC=etc, CALLS=CALLS,
                              SMARTDNS_VERSION_FILE=vfile, TERM="xterm-256color", LC_ALL="C.UTF-8")
            os.execv(BASH, [BASH, TOOL])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
        out = b""

        def drain(quiet=0.4):
            nonlocal out
            while select.select([fd], [], [], quiet)[0]:
                try:
                    got = os.read(fd, 65536)
                except OSError:
                    return
                if not got:
                    return
                out += got
                if len(out) > 2000000:
                    return
        drain()
        for p in presses:
            try:
                os.write(fd, p.encode())
            except OSError:
                break
            drain()
        os.close(fd)
        _, status = os.waitpid(pid, 0)
        calls = open(CALLS).read() if os.path.exists(CALLS) else ""
        calls = "\n".join(l for l in calls.splitlines() if l != "smartdns-acl list")
        return status, out.decode("utf-8", "replace"), calls
    U, D, R, L, ESC = "\x1b[A", "\x1b[B", "\x1b[C", "\x1b[D", "\x1b"

    def shown(text):
        """The last picture drawn, without its colours."""
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text.split("\x1b[H")[-1])
    parts = re.findall(r"^ +\d+\) (.+)$", drive(RELAY, ["0"])[1], re.M)
    down = [D] * parts.index("Health")
    status, out, calls = keys(RELAY, *down, "\r", "\r", "\n", "q")
    check("down to a part, into it, and enter runs its first", "smartdns-doctor" in calls and status == 0,
          calls + repr(out[-300:]))
    status, out, calls = keys(RELAY, *down, R, D, D, U, "\r", "\n", "q")
    check("right goes to the other side, up and down move there", "smartdns status" in calls, calls)
    status, out, calls = keys(RELAY, R, D, L, *down, R, "\r", "\n", "q")
    check("and left comes back", "smartdns-doctor" in calls, calls)
    status, out, calls = keys(RELAY, *"check fix", "\r", "\n", "q")
    check("typing finds it wherever it is", calls.strip() == "smartdns-doctor", calls)
    status, out, calls = keys(RELAY, *"zzz", "\r", ESC, "q")
    check("nothing found: enter does nothing, esc clears it", calls == "" and "nothing here by that name" in out
          and status == 0, calls)
    status, out, calls = keys(RELAY, *"*[$(", "\x7f", "\x7f", "\x7f", "\x7f", "q")
    check("signs in a search are only text", status == 0 and calls == "" and "Customers" in out, repr(out[-300:]))
    status, out, calls = keys(RELAY, *"remove an", "\r", *"reza", "\r", "y\n", "\n", "q")
    check("a customer is found by typing their name", calls.strip().endswith("smartdns-acl del 5.1.2.4"), calls)
    status, out, calls = keys(RELAY, *"stop routing")
    check("the chosen one says its command", "d-dns domains del <domain>" in shown(out), shown(out))
    for size, sign, not_ in (((45, 120), "  ██████╗   ██████╗", None), ((24, 80), "██████╗  ██████╗  ██████╗████████╗", None),
                             ((20, 42), "╔╦╗╔═╗╔═╗", "██████╗")):
        for press in ((), (R,)):
            out = keys(RELAY, *press, size=size)[1]
            pic = shown(out).replace("\r", "").split("\n")
            check("%dx%d%s: the name fits it, and so does the rest" % (size[1], size[0], " inside a part" if press else ""),
                  sign.strip() in out and (not_ is None or not_ not in out) and len(pic) <= size[0]
                  and max(map(len, pic)) <= size[1], "\n".join(pic))
    status, out, calls = keys(EXIT, *"services of", "\r", "\r", D, "\r", "\r", "q", "q")
    check("Enter turns one over, and the next Enter is still on it", calls.splitlines() == [
        "smartdns-manage templates on 3 netflix.main"] * 2 and status == 0, calls)
    status, out, calls = keys(EXIT, *"open a cust", "\r", *"reza", "\r", *"add traf", "\r", "\n", "q", "q", "q")
    check("on the exit a customer is found by name, then what to do", calls.strip() == "smartdns-manage users add-gb u2"
          and status == 0, calls)
    for size in ((45, 120), (24, 80), (20, 42)):
        out = keys(EXIT, *[D] * 30, size=size)[1]
        pic = shown(out).replace("\r", "").split("\n")
        check("%dx%d: all the exit's parts can be reached" % (size[1], size[0]), len(pic) <= size[0]
              and max(map(len, pic)) <= size[1] and all(p in out for p in ("Customers", "Sales", "System")), "\n".join(pic))
    check("the name is blue", "\x1b[38;5;39m" + " ╔╦╗" in out, repr(out[:200]))
    out = keys(RELAY, "q")[1]
    check("the cursor is given back", out.rstrip().endswith("\x1b[?25h"), repr(out[-60:]))

print("every command it runs is installed")
logic = open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()
name = re.findall(r"^ +' ( *[█╚][^']*)'", SRC, re.M)
check("the large name is the installer's own", len(name) == 6 and all("'  " + n in logic for n in name), str(name))
ran = set(re.findall(r"\b(smartdns(?:-[a-z-]+)?) (?:\"\$@\"|[a-z-]+)", "\n".join(
    l for l in SRC.splitlines() if re.match(r"do_|    smartdns", l)))) - {"smartdns-dns"}
check("it runs the tools it should", {"smartdns", "smartdns-acl", "smartdns-logs", "smartdns-restart",
                                      "smartdns-doctor", "smartdns-assistant", "smartdns-manage"} <= ran, str(ran))
for cmd in sorted(ran):
    check("%s is installed by the installer" % cmd,
          re.search(r"(payload \w+|\| sed [^\n]*) > /usr/local/bin/%s\b" % re.escape(cmd), logic) is not None)
check("the installer installs the command itself", "payload D_DNS > /usr/local/bin/d-dns" in logic)
used = set(re.findall(r"(?:[|&;] *run|asked \"[^\"]*\"|confirmed \"[^\"]*\") ([a-z-]+)", SRC))
check("every command a menu item runs is one of d-dns's own", used and all(
    re.search(r"^do_%s\(\)" % u.replace("-", "_"), SRC, re.M) for u in used), str(sorted(used)))
old = open(os.path.join(ROOT, "templates", "smartdns-menu"), encoding="utf-8").read()
check("the old name still opens the menu", "exec d-dns menu" in old
      and "payload SMARTDNS_MENU > /usr/local/bin/smartdns-menu" in logic)

print("every command in the README is in the menu")
# What each tool is called here.
NAMES = {"smartdns": "domains", "smartdns-acl": "customers", "smartdns-logs": "logs",
         "smartdns-rules": "rules", "smartdns-watch": "watch", "smartdns-shape": "speed",
         "smartdns-tunnel": "tunnel", "smartdns-restart": "restart", "smartdns-cert": "cert",
         "smartdns-access": "admin", "smartdns-bot-logs": "bot-logs", "smartdns-optimize": "optimize"}
SAME = {"smartdns-ipway status": "run ipway", "domains status": "run status", "domains resolver": "run resolver",
        "logs --report": "run report", "doctor-dns.sh --tunnel": "installer --tunnel",
        "doctor-dns.sh --uninstall": "installer --uninstall", "doctor-dns.sh --version": "--version"}
EXAMPLES = {"example.com", "api.example.com", "spotify", "5.188.44.19", "ali", "<ip>|--all", "test",
            "gemini.google.com", "500", "9443", "[new]", "panel.example.com", "sudo", "bash"}
# The published README, and only that: the pair is how the published tree is
# told from a working copy, whose README is something else. README_DIR points
# at another tree's pair, to check one before it is published.
docs = os.environ.get("README_DIR") or ROOT
readme = os.path.join(docs, "README.md")
if not (os.path.exists(readme) and os.path.exists(os.path.join(docs, "README.fa.md"))):
    print("  --   not the published tree - skipped")
else:
    text = open(readme, encoding="utf-8").read()
    blocks = re.findall(r"```sh\n(.*?)```", text, re.S)
    wanted = set()
    for block in blocks:
        for line in block.splitlines():
            line = line.split("#")[0].strip()
            words = [w for w in line.split() if w not in EXAMPLES]
            if not words or not re.match(r"(smartdns[\w-]*|d-dns-[\w-]+|doctor-dns\.sh)$", words[0]):
                continue
            if words[0] in ("smartdns-menu",):
                continue
            # d-dns-watch is smartdns-watch by its new name.
            words[0] = re.sub(r"^d-dns-", "smartdns-", words[0])
            wanted.add(" ".join(words))
    check("the README's commands were found", len(wanted) > 20, str(sorted(wanted)))
    for cmd in sorted(wanted):
        tool_, _, args = cmd.partition(" ")
        mine = (NAMES.get(tool_, tool_) + " " + args).strip()
        want = SAME.get(mine, mine)
        check("the menu offers `%s`" % cmd, want in SRC and (want != mine or re.search(
            r'(run|asked "[^"]*"|confirmed "[^"]*") %s' % re.escape(want), SRC) is not None))

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
