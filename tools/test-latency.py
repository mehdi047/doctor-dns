#!/usr/bin/env python3
"""Ping, jitter and loss: what this side can do about them.

The link's own round trip is distance and routing; what is left is the delay
added here. Every tunnel end turns TCP_NODELAY on - BackPack leaves it off,
and Nagle held small packets back a round trip - preset or none, at the
relay, the exit and in the installer's own tunnel. The kernel keeps little
unsent data in each socket (tcp_notsent_lowat), and the installer puts the
chosen queue discipline on the main network card at once, not at the next
reboot: net.core.default_qdisc reaches only interfaces made after it.
"""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import shutil

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" - " + str(detail)) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    return open(os.path.join(ROOT, path), encoding="utf-8").read()


sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")

print("TCP_NODELAY at every tunnel end")
for name, mod in (("relay", sync), ("exit", admin)):
    for side in ("server", "client", "direct"):
        out = mod.tunnel_tuning({"transport": "stealth"}, side)
        check("%s, %s end, no preset: nodelay on" % (name, side), out == "nodelay = true\n", out)
    kcp = mod.tunnel_tuning({"transport": "kcp"}, "server")
    check("%s: a KCP end keeps its drive beside it" % name,
          kcp.startswith("nodelay = true\n") and "kcp_nodelay = 1" in kcp)
    check("%s: a layer-3 end has no TCP to set" % name,
          mod.tunnel_tuning({"transport": "tcp"}, "l3") == "")
    check("%s: a preset still says it once" % name,
          mod.tunnel_tuning({"transport": "tcp", "preset": "balance"}, "server")
          .count("nodelay = true") == 1)
toml = sync.tunnel_toml_text({"transport": "stealth", "direction": "reverse", "port": 8444},
                             "203.0.113.9", "s3cret")
check("  in the relay's file as written", "nodelay = true" in toml)
logic = read("tools/installer-logic.sh")
check("the installer's own tunnel too", "[ \"$side\" != l3 ] && printf 'nodelay = true\\n'" in logic)
bash = shutil.which("bash")
if bash:
    start = logic.index("tunnel_tuning() {")
    end = logic.index("\n}\n", start) + 3
    for side, want in (("server", True), ("client", True), ("direct", True), ("l3", False)):
        r = subprocess.run([bash, "-c", logic[start:end] + "\nTUNNEL_TRANSPORT=tcp; tunnel_tuning %s" % side],
                           capture_output=True, text=True)
        check("  installer, %s end: %s" % (side, "nodelay on" if want else "nothing"),
              ("nodelay = true" in r.stdout) == want, r.stdout + r.stderr)

print("the kernel")
conf = read("common/sysctl-tuning.conf")
check("little unsent data kept in each socket", "net.ipv4.tcp_notsent_lowat = 131072" in conf)
check("the chosen queue put on the main card now, not at the next reboot",
      'tc qdisc del dev "$QDISC_DEV" root' in logic
      and 'QDISC_WANT="$(sysctl -n net.core.default_qdisc' in logic
      and logic.index("QDISC_DEV=") > logic.index('install_payload SYSCTL_BBR "$BBR_FILE"'))

print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
