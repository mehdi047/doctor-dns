#!/usr/bin/env python3
"""d-dns optimize: what it sets, what it keeps, and the way back.

A made-up kernel stands behind it. What has to hold: the values from before
are kept once and come back, a second run does not take its own values for
them, a kernel that refuses one setting still gets the rest, customers' speed
limits are not torn off the card, and our ports are not lent out.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.dont_write_bytecode = True
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
box = tempfile.mkdtemp()
os.environ["SMARTDNS_OPTIMIZE_ROOT"] = box
loader = importlib.machinery.SourceFileLoader("opt", os.path.join(ROOT, "templates", "smartdns-optimize"))
O = importlib.util.module_from_spec(importlib.util.spec_from_loader("opt", loader))
loader.exec_module(O)
fails = []


def check(name, ok, detail=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else " - %s" % (detail,)))
    if not ok:
        fails.append(name)


def put(path, body):
    os.makedirs(os.path.dirname(box + path), exist_ok=True)
    with open(box + path, "w", newline="\n") as fh:
        fh.write(body)


FIRST = {"net.ipv4.tcp_congestion_control": "cubic", "net.core.default_qdisc": "fq",
         "net.core.rmem_max": "33554432", "net.core.wmem_max": "33554432",
         "net.ipv4.tcp_rmem": "4096\t131072\t6291456", "net.ipv4.tcp_wmem": "4096\t16384\t4194304",
         "net.core.rmem_default": "212992", "net.core.wmem_default": "212992", "net.core.somaxconn": "4096",
         "net.ipv4.tcp_max_syn_backlog": "256", "net.core.netdev_max_backlog": "1000",
         "net.ipv4.tcp_max_tw_buckets": "4096", "net.ipv4.tcp_tw_reuse": "2", "net.ipv4.tcp_fin_timeout": "60",
         "net.ipv4.tcp_window_scaling": "1", "net.ipv4.tcp_fastopen": "1",
         "net.ipv4.tcp_slow_start_after_idle": "1", "net.ipv4.tcp_mtu_probing": "0",
         "net.ipv4.tcp_notsent_lowat": "4294967295", "net.netfilter.nf_conntrack_max": "65536",
         "net.netfilter.nf_conntrack_tcp_timeout_established": "432000",
         "net.ipv4.ip_local_reserved_ports": "", "net.ipv4.ip_local_port_range": "32768\t60999"}
K, CARD, REFUSE, CALLS = {}, {}, set(), []


def fake(*a):
    CALLS.append(a)
    done = lambda code=0, out="", err="": subprocess.CompletedProcess(a, code, out, err)
    if a[:2] == ("sysctl", "-n"):
        return done(0, K[a[2]] + "\n") if a[2] in K else done(255, "", "cannot stat")
    if a[:2] == ("sysctl", "-qw"):
        key, _, value = a[2].partition("=")
        if key in REFUSE or key not in K:
            return done(255, "", "sysctl: permission denied on key \"%s\"" % key)
        K[key] = value
        return done()
    if a[:3] == ("ip", "-4", "route"):
        return done(0, "default via 192.0.2.1 dev eth0 proto static\n")
    if a[0] == "tc" and a[2] == "show":
        return done(0, "qdisc %s 1: root refcnt 2\n" % CARD["root"])
    if a[0] == "tc" and a[2] == "del":
        CARD["root"] = K["net.core.default_qdisc"]
        return done()
    if a[0] == "wg":
        return done(0, "45000\n")
    if a[0] == "ss":
        return done(0, 'UNCONN 0 0 0.0.0.0:41194 0.0.0.0:* users:(("openvpn",pid=1,fd=6))\n'
                       'UNCONN 0 0 0.0.0.0:55555 0.0.0.0:* users:(("unbound",pid=2,fd=6))\n')
    return done()


O.run = fake


def fresh(mb=4000, card="fq"):
    K.clear(); K.update(FIRST); CARD["root"] = card; REFUSE.clear(); CALLS.clear()
    for p in (O.CONF, O.MODULES, O.STATE):
        if os.path.exists(p):
            os.unlink(p)
    put("/proc/meminfo", "MemTotal:  %d kB\n" % (mb * 1024))
    put("/proc/net/tcp", "  sl  local_address rem_address   st\n"
                         "   0: 00000000:01BB 00000000:0000 0A 0\n"      # 443, listening
                         "   1: 00000000:F232 00000000:0000 0A 0\n"      # 62002, above the range
                         "   2: 00000000:9C40 00000000:0000 0A 0\n"      # 40000, listening
                         "   3: 0100007F:C350 0100007F:01BB 01 0\n")     # 50000, going out


def do(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = O.main(list(args))
    return rc, out.getvalue()


same = lambda a, b: {k: " ".join(v.split()) for k, v in a.items()} == {k: " ".join(v.split()) for k, v in b.items()}
conf = lambda: open(O.CONF, encoding="utf-8").read()

print("done")
fresh()
rc, out = do()
check("BBR with fq_codel, now", rc == 0 and K["net.ipv4.tcp_congestion_control"] == "bbr"
      and K["net.core.default_qdisc"] == "fq_codel" and CARD["root"] == "fq_codel", out)
check("  and after a reboot", "net.ipv4.tcp_congestion_control = bbr\n" in conf()
      and "net.core.default_qdisc = fq_codel\n" in conf() and "nf_conntrack" in open(O.MODULES).read())
check("the file is read after everyone else's",
      sorted([os.path.basename(O.CONF), "99-sysctl.conf", "99-smartdns-tuning.conf", "99-smartdns-bbr.conf"])[-1]
      == os.path.basename(O.CONF))
check("our ports and a service's are kept, lent-out and far ones are not",
      K["net.ipv4.ip_local_reserved_ports"] == "40000,41194,45000,51820,51830-51837",
      K["net.ipv4.ip_local_reserved_ports"])
check("forwarding is not its business", "ip_forward" not in conf())
check("it says what changed, and the way back", "cubic -> bbr" in out and "d-dns optimize undo" in out, out)

print("done again, and undone")
before = dict(K)
rc, out = do()
check("a second run changes nothing and says so", K == before and "nothing to change" in out, out)
rc, out = do("status")
check("status: all in place", "optimized" in out and "22 of 22" in out, out)
rc, out = do("undo")
check("undo: every value from before, the card's queue too", same(K, FIRST) and CARD["root"] == "fq", K)
check("  and nothing left behind", not any(os.path.exists(p) for p in (O.CONF, O.MODULES, O.STATE)))
check("  a second undo says there is nothing", "nothing to undo" in do("undo")[1])

print("other machines")
fresh(900)
K["net.netfilter.nf_conntrack_max"] = "1048576"
do()
check("a small one: smaller buffers", K["net.core.rmem_max"] == "33554432"
      and K["net.core.rmem_default"] == "524288", K)
check("  and a table bigger already is not made smaller", K["net.netfilter.nf_conntrack_max"] == "1048576")
fresh()
K["net.ipv4.ip_local_reserved_ports"] = "35000-35002"
do()
check("ports somebody reserved stay reserved", K["net.ipv4.ip_local_reserved_ports"].startswith("35000-35002,"))
fresh()
REFUSE.update({"net.core.rmem_max", "net.core.wmem_max"})
rc, out = do()
check("a kernel that refuses two takes the rest", rc == 0 and K["net.ipv4.tcp_congestion_control"] == "bbr"
      and "2 refused" in out and "permission denied" in out, out)
check("  and those are not written for the next boot", "rmem_max" not in conf())
do("undo")
check("  undone the same", same(K, FIRST), K)
fresh(card="htb")
rc, out = do()
check("customers' speed limits stay on the card", CARD["root"] == "htb" and "speed limits" in out
      and not any(c[:3] == ("tc", "qdisc", "del") for c in CALLS), out)
do("undo")
check("  through an undo too", CARD["root"] == "htb")
fresh()
check("an upgrade's run says nothing", do("apply", "--quiet") == (0, "") and os.path.exists(O.CONF))
check("a word it does not know changes nothing", do("statsu")[0] == 2)

print("where it is")
read = lambda p: open(os.path.join(ROOT, p), encoding="utf-8").read()
logic, cli = read("tools/installer-logic.sh"), read("templates/d-dns")
check("installed, and undone before an uninstall takes it",
      "payload SMARTDNS_OPTIMIZE > /usr/local/bin/smartdns-optimize" in logic
      and 0 < logic.index("/usr/local/bin/smartdns-optimize undo") < logic.index('step "Removing files this install created"'))
i = logic.index("payload SMARTDNS_OPTIMIZE | python3 - apply --quiet")
check("an upgrade keeps it, after its own files and before the card's queue",
      logic.index('install_payload SYSCTL_BBR "$BBR_FILE"') < i < logic.index('QDISC_DEV="$('))
check("in the menu, both ways", "|run optimize'" in cli and "optimize undo'" in cli and "do_optimize()" in cli)
for f in ("smartdns-admin", "smartdns-panel", "smartdns-sync", "smartdns-doh"):
    check("%s: more than five may wait" % f, "request_queue_size = 512" in read("templates/" + f))

print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
