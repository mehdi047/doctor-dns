#!/usr/bin/env python3
"""A template's resolver exists for somebody, and a bad pass changes nothing.

What has to hold: a profile no address of this relay is on gets no resolver;
when one profile cannot be built the others still are, and nothing is
retired on the strength of a pass that did not finish; a config is written
whole or not at all; and an answer with no list of profiles stops the pass
instead of reading as "no templates", which stopped every resolver.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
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


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


spec = importlib.util.spec_from_loader(
    "sync", importlib.machinery.SourceFileLoader(
        "sync", os.path.join(ROOT, "templates", "smartdns-sync")))
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)
sync.log = sync.log_exception = lambda *a, **k: None

tmp = tempfile.mkdtemp()
d_prof = os.path.join(tmp, "profiles")
os.makedirs(d_prof)
sync.PROFILE_DIR = d_prof
sync.sync_base_dir = lambda: False
sync.base_settings = lambda: []
sync.epic_pin_lines = lambda: []
sync.CFG = {"SELF_IP": "198.51.100.1"}


class R:
    def __init__(self, out=""):
        self.stdout, self.returncode, self.stderr = out, 0, ""


systemctl = []


def fake_sh(*args):
    systemctl.append(args)
    if args[:2] == ("systemctl", "is-active"):
        return R("active\n")
    if args[:2] == ("systemctl", "list-units"):
        return R("".join("smartdns-dns@%s.service loaded active running\n" % k
                         for k in sorted(os.path.basename(f)[:-5] for f in os.listdir(d_prof)
                                         if f.endswith(".conf"))))
    return R()


sync.sh = fake_sh
sync.apply_redirects = lambda *a, **k: None

print("who a profile is for")
spec_a = {"routed": ["a.example"], "bypass": [], "custom": []}
got = sync.profiles_in_use({"2": spec_a, "3": spec_a, "default": spec_a},
                           {"10.0.0.1": "2", "10.0.0.2": "default"})
check("only the profiles an address is on", sorted(got) == ["2", "default"], sorted(got))
check("none when nobody is on any", sync.profiles_in_use({"2": spec_a}, {}) == {})
check("a template whose only customer uses DoH keeps its resolver",
      sorted(sync.profiles_in_use({"2": spec_a, "3": spec_a}, {},
                                  {"h1": {"uid": 7, "profile": "3"}})) == ["3"])

print("a pass that goes wrong")
quiet = contextlib.redirect_stdout(io.StringIO())
with quiet:
    sync.apply_profiles({"2": spec_a, "3": spec_a}, {"1.1.1.1": "2", "1.1.1.2": "3"})
good = open(os.path.join(d_prof, "2.conf")).read()
check("each profile has its config", os.path.exists(os.path.join(d_prof, "3.conf")))

real = sync.template_rules


def broken(spec):
    if spec.get("explode"):
        raise ValueError("bad spec")
    return real(spec)


sync.template_rules = broken
systemctl.clear()
with quiet:
    ports = sync.apply_profiles({"2": dict(spec_a, routed=["b.example"]),
                                 "3": dict(spec_a, explode=True)},
                                {"1.1.1.1": "2", "1.1.1.2": "3"})
check("the profile that could not be built keeps its config and its resolver",
      os.path.exists(os.path.join(d_prof, "3.conf"))
      and not any(a[:2] == ("systemctl", "stop") for a in systemctl))
check("the other is still brought up to date",
      "b.example" in open(os.path.join(d_prof, "2.conf")).read()
      and "b.example" not in good)
check("and the ports are still handed back", set(ports) == {"2", "3"}, ports)
sync.template_rules = real

print("a profile nobody is on")
systemctl.clear()
with quiet:
    sync.apply_profiles({"2": spec_a}, {"1.1.1.1": "2"})
check("is retired, with its config", not os.path.exists(os.path.join(d_prof, "3.conf"))
      and any(a[:3] == ("systemctl", "stop", "smartdns-dns@3") for a in systemctl))

print("writing")
target = os.path.join(d_prof, "w.conf")
sync.write_atomic(target, "one\n")
sync.write_atomic(target, "two\n")
check("a config is replaced whole, leaving no temporary file",
      open(target).read() == "two\n" and not os.path.exists(target + ".tmp"))

print("the answer")
src = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("an answer with no profiles stops the pass",
      'if not isinstance(answer.get("profiles"), dict):' in src
      and "has no profiles" in src)
check("a pass that fails does not rewrite the DoH state from nothing",
      "if ports is not None:" in src and "ports = None" in src)

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
