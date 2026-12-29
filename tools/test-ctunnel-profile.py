#!/usr/bin/env python3
"""C-Tunnel's performance profiles: ECO, TURBO, HYPER and AUTO.

The engine reads PROFILE from its settings. AUTO is C-Tunnel's own manager's
work, which doctor dns does not run, so our agent at each end does the same:
ECO while quiet, TURBO under sustained load, HYPER under heavy load on a big
enough machine, ECO again after a quiet minute, never two changes within 90
seconds - the engine restarted on each. A kernel tunnel with no engine stays
on ECO. A port-forwarding tunnel on ECO is written as it always was.
"""
import importlib.machinery
import importlib.util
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


def posix(path):
    path = os.path.abspath(path)
    if len(path) > 1 and path[1] == ":":
        path = "/" + path[0].lower() + path[2:]
    return path.replace("\\", "/")


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
sync = load("templates/smartdns-sync", "sync")
admin.log = panel.log = sync.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

BASH = shutil.which("bash")
HELPER = posix(os.path.join(ROOT, "templates", "smartdns-ctunnel"))


def helper(cmd, transport, direction, port="8462", **extra):
    env = dict(os.environ, ROLE="relay", RELAY_IP="198.51.100.1", EXIT_IP="203.0.113.2",
               TUNNEL_TRANSPORT=transport, TUNNEL_DIRECTION=direction, TUNNEL_PORT=port,
               CTUNNEL_NAME="ddns", CTUNNEL_INDEX="7", **extra)
    for k in ("CTUNNEL_PROFILE", "CTUNNEL_LIVE"):
        if k not in extra:
            env.pop(k, None)
    r = subprocess.run([BASH, HELPER, cmd, "s3cret"], capture_output=True, env=env, timeout=60)
    return r.stdout.decode().replace("\r\n", "\n")


print("what the engine is told")
if BASH:
    out = helper("iface", "stealth-tcp", "reverse")
    check("a network method with no profile: ECO, as before", 'PROFILE="eco"' in out
          and "profile auto" not in out)
    check("  TURBO and HYPER as picked",
          'PROFILE="turbo"' in helper("iface", "stealth-tcp", "reverse", CTUNNEL_PROFILE="turbo")
          and 'PROFILE="hyper"' in helper("iface", "stealth-ws", "reverse", CTUNNEL_PROFILE="hyper"))
    out = helper("iface", "stealth-tcp", "reverse", CTUNNEL_PROFILE="auto", CTUNNEL_LIVE="hyper")
    check("  AUTO: the tier our agent picked, marked as AUTO's",
          'PROFILE="hyper"' in out and "# doctor dns: profile auto" in out, out)
    out = helper("iface", "stealth-tcp", "reverse", CTUNNEL_PROFILE="auto")
    check("  AUTO before it has picked: ECO", 'PROFILE="eco"' in out)
    out = helper("iface", "gre", "direct", "0", CTUNNEL_PROFILE="turbo")
    check("a kernel tunnel run direct stays on ECO - TURBO would carry it otherwise",
          'PROFILE="eco"' in out and "turbo" not in out)
    check("a port-forwarding tunnel on ECO: no line, written as it always was",
          "PROFILE" not in helper("l4", "pck", "reverse", "8460"))
    check("  on TURBO it says so", 'PROFILE="turbo"' in helper("l4", "pck", "reverse", "8460",
                                                              CTUNNEL_PROFILE="turbo"))
    check("  a profile it does not know is ECO",
          "PROFILE" not in helper("l4", "pck", "reverse", "8460", CTUNNEL_PROFILE="warp"))
else:
    print("  (bash not here - the helper's part skipped)")

logic = open(os.path.join(ROOT, "tools", "installer-logic.sh"), encoding="utf-8").read()
check("the installer keeps its tunnel's profile at both ends",
      "set_env_key /etc/smart-dns/sync.env CTUNNEL_PROFILE" in logic
      and "set_env_key /etc/smart-dns/panel.env CTUNNEL_PROFILE" in logic)
check("  asks it on the exit, after the method, and hands the relay its AUTO tier on a rerun",
      "    ask_ctunnel_profile\n}" in logic and logic.count('CTUNNEL_LIVE="$(cat "/var/lib/smart-dns/ctunnel-tier/$CTUNNEL_NAME"') == 2)
if BASH:
    import re as _re
    body = _re.search(r"^ask_ctunnel_profile\(\) \{.*?^\}", logic, _re.M | _re.S).group(0)
    l4 = _re.search(r"^ctunnel_l4\(\) .*$", logic, _re.M).group(0)
    us = _re.search(r"^ctunnel_userspace\(\) .*$", logic, _re.M).group(0)
    lists = "\n".join(_re.findall(r"^CTUNNEL_(?:L4|USERSPACE)\w*=.*$", logic, _re.M))
    def ask(transport, direction, answer, cur=""):
        code = ('die() { echo DIE; exit 1; }\n%s\n%s\n%s\n%s\nTUNNEL_TRANSPORT=%s TUNNEL_DIRECTION=%s '
                'CUR_PROFILE=%s\nask_ctunnel_profile >/dev/null; echo "$CTUNNEL_PROFILE"'
                % (lists, l4, us, body, transport, direction, cur))
        r = subprocess.run([BASH, "-c", code], input=answer.encode(), capture_output=True, timeout=60)
        return r.stdout.decode().strip()
    check("  enter: AUTO; 3: TURBO; a rerun's enter keeps what it had",
          ask("pck", "reverse", "\n") == "auto" and ask("pck", "reverse", "3\n") == "turbo"
          and ask("pck", "reverse", "\n", "hyper") == "hyper", [ask("pck", "reverse", "\n")])
    check("  a kernel tunnel run direct is not asked: ECO", ask("gre", "direct", "") == "eco")

print("the installer's own tunnel on AUTO")
d = tempfile.mkdtemp()
f = os.path.join(d, "tunnel.env")
open(f, "w").write('NAME="ddns"\nPROFILE="eco"\n# doctor dns: profile auto\n')
sync.CT_INSTALLER_FILES = (os.path.join(d, "none.env"), f)
restarts = []
saved_run = sync.subprocess.run
sync.subprocess.run = lambda cmd, **kw: restarts.append(cmd) or type(
    "R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
real_step = sync.ct_auto_step
sync.ct_auto_step = lambda name, unit, dev, now=None: (
    sync.CT_AUTO_STATE.setdefault(name, {"mbps": 40}) and "turbo")
sync.ct_auto_installer()
check("a new tier: written into its settings, the tunnel restarted",
      'PROFILE="turbo"' in open(f).read() and "# doctor dns: profile auto" in open(f).read()
      and restarts and restarts[-1][:2] == ["systemctl", "restart"], restarts)
open(f, "w").write('NAME="ddns"\nPROFILE="turbo"\n')
restarts.clear()
sync.ct_auto_installer()
check("  without the mark (not on AUTO): left alone", 'PROFILE="turbo"' in open(f).read() and not restarts)
sync.subprocess.run = saved_run
sync.ct_auto_step = real_step
sync.CT_AUTO_STATE.clear()

print("AUTO's rules, C-Tunnel's")
st = {"tier": "eco"}
check("quiet: stays ECO", sync.ct_auto_decide(st, 0, 2, True) is None)
check("busy, but not for 15 seconds yet", sync.ct_auto_decide(st, 10, 30, True) is None
      and sync.ct_auto_decide(st, 20, 30, True) is None)
check("  15 seconds of it: TURBO", sync.ct_auto_decide(st, 25, 30, True) == "turbo")
st.update(tier="turbo", changed=25)
check("heavier still, but within 90 seconds of the last change: waits",
      sync.ct_auto_decide(st, 60, 200, True) is None and sync.ct_auto_decide(st, 100, 200, True) is None)
check("  after it: HYPER", sync.ct_auto_decide(st, 116, 200, True) == "hyper")
small = {"tier": "turbo", "changed": -1000}
check("a small machine never goes HYPER", sync.ct_auto_decide(small, 0, 500, False) is None
      and sync.ct_auto_decide(small, 30, 500, False) is None)
st = {"tier": "hyper", "changed": 0}
check("quiet again: not before a minute", sync.ct_auto_decide(st, 100, 1, True) is None
      and sync.ct_auto_decide(st, 140, 1, True) is None)
check("  a burst sets the minute back", sync.ct_auto_decide(st, 150, 50, True) is None
      and sync.ct_auto_decide(st, 160, 1, True) is None and sync.ct_auto_decide(st, 200, 1, True) is None)
check("  a quiet minute: ECO", sync.ct_auto_decide(st, 221, 1, True) == "eco")

tmp = tempfile.mkdtemp()
sync.CT_TIER_DIR = os.path.join(tmp, "tier")
sync.ct_big_host = lambda: True
counter = {"rx": 0, "tx": 0}
sync.ct_bytes = lambda unit, dev: (counter["rx"], counter["tx"])
sync.CT_AUTO_STATE.clear()
t = 0
picked = []
for second in range(0, 40, 5):
    counter["rx"] += 30 * 1e6 / 8 * 5          # 30 Mbps down
    picked.append(sync.ct_auto_step("ddns", "u", "", now=second))
check("measured from the counters: TURBO after 15 seconds of 30 Mbps",
      picked.count("turbo") == 1 and sync.ct_live("ddns") == "turbo", picked)
check("  and kept for the next restart", open(os.path.join(sync.CT_TIER_DIR, "ddns")).read().strip()
      == "turbo")
sync.ct_auto_forget("ddns")
check("  forgotten when the tunnel is not on AUTO any more", sync.ct_live("ddns") == "eco")

print("the relay's end")
clean = sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "pck",
                           "direction": "reverse", "port": 8460, "profile": "auto"})
check("the panel's profile kept", clean.get("profile") == "auto", clean)
check("  ECO, or one it does not know, left out - as before",
      "profile" not in sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "pck",
                                          "direction": "reverse", "port": 8460, "profile": "eco"})
      and "profile" not in sync.clean_tunnel({"on": True, "engine": "ctunnel", "transport": "pck",
                                              "direction": "reverse", "port": 8460,
                                              "profile": "x"}))
check("a port-forwarding tunnel on AUTO is counted by systemd",
      "IPAccounting=yes" in sync.ctunnel_dropin_text(clean)
      and "IPAccounting" not in sync.ctunnel_dropin_text(dict(clean, profile="turbo")))
env = {}
sync.CFG = {"SELF_IP": "198.51.100.1"}
real_run = sync.subprocess.run
sync.subprocess.run = lambda cmd, **kw: env.update(kw.get("env") or {}) or type(
    "R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
sync.ct_set_live("ddns", "hyper")
sync.ctunnel_helper("l4", clean, "203.0.113.2", "s")
sync.subprocess.run = real_run
check("  the helper is told the profile and AUTO's tier",
      env.get("CTUNNEL_PROFILE") == "auto" and env.get("CTUNNEL_LIVE") == "hyper", env)
applied = []
sync.apply_tunnel = lambda raw: applied.append(raw)
sync.CT_LAST["raw"] = {"on": True, "engine": "ctunnel", "transport": "pck", "direction": "reverse",
                       "port": 8460, "profile": "auto"}
sync.ct_auto_step = lambda name, unit, dev, now=None: "eco"
sync.CT_AUTO_STATE["ddns"] = {"mbps": 1}
sync.ct_auto_tick()
check("a new tier: the tunnel applied again, so its engine restarts on it", len(applied) == 1)
sync.CT_LAST["raw"]["profile"] = "turbo"
sync.ct_auto_tick()
check("  not on AUTO: nothing measured, nothing kept",
      len(applied) == 1 and "ddns" not in sync.CT_AUTO_STATE)

print("the admin panel")
form = admin.ctunnel_fields({})
check("the form offers the four, AUTO first and picked for a new tunnel",
      form.index("value='auto'") < form.index("value='eco'") < form.index("value='turbo'")
      < form.index("value='hyper'") and "value='auto' selected" in form)
old = admin.ctunnel_fields({"engine": "ctunnel", "transport": "pck", "direction": "reverse",
                            "port": 8460})
check("  a tunnel from before shows ECO, as it runs", "value='eco' selected" in old)
src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("saved with the tunnel; the exit's end through the helper with it",
      'prof = one("ct_profile") or "eco"' in src
      and "CTUNNEL_PROFILE=ct_profile(spec), CTUNNEL_LIVE=ct_live(ctunnel_name(relay))" in src)
check("the exit's AUTO runs beside the handover, each relay's end on its own",
      "ct_auto_tick()" in src and '"smartdns-tunnel@%s.service" % ip' in src)
MARK = "# ---------------------------------------------------------- C-Tunnel AUTO"
a = src[src.index(MARK):src.index("\n\ndef ctunnel_helper(cmd, relay, spec, *args):")]
s = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
b = s[s.index(MARK):s.index("\n\ndef ctunnel_helper(cmd, spec, exit_ip, *args):")]
check("the AUTO rules are the relay's, word for word", a == b)

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
