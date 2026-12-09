#!/usr/bin/env python3
"""A custom tunnel, and PlayStation's STUN.

What has to hold: the admin's own ports are taken as typed - one port, a
range, or to another port or host - and refused when they are a port the
relay serves on, the tunnel's own, one another tunnel of the relay carries,
or twice; the tunnel form offers them; the relay takes only entries of that
shape, adds them to its tunnel's ports beside the service's, and UDP rides
along only when asked and only where the direction has it; and the console's
STUN name is never routed, whatever the template.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []
for m in ("fcntl", "pwd", "grp", "resource", "termios"):
    sys.modules.setdefault(m, types.ModuleType(m))


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, rel):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, rel)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


admin = load("admin", "templates/smartdns-admin")
sync = load("sync", "templates/smartdns-sync")
admin.exit_address = lambda: "203.0.113.9"
others = []
admin.all_tunnels = lambda: others

print("the admin's ports")
got, why = admin.custom_ports("2083, 2000-2010\n8080=80 2096=1.2.3.4:443", "198.51.100.1")
check("one port, a range, to another port, to another host",
      got == ["2083", "2000-2010", "8080=80", "2096=1.2.3.4:443"] and not why, why)
for bad, word in (("443", "پراکسی"), ("53", "DNS"), ("5300", "DNS قالب‌ها"),
                  ("20001", "سر تونل نودها"), ("8444", "خود تونل"), ("2083 2083", "دو بار"),
                  ("2000-2010=80", "بازه"), ("1-2000", "بازه"), ("abc", "درست نیست")):
    got, why = admin.custom_ports(bad, "198.51.100.1", tunnel_port=8444)
    if got is not None or word not in why:
        check("refuses %r" % bad, False, why)
others.append(("198.51.100.1", "93.184.216.20", {"custom": ["3000-3005"]}))
got, why = admin.custom_ports("3003", "198.51.100.1")
check("refused: a port, a range, the relay's own, the tunnel's, one twice - and one its "
      "tunnel to another exit carries", got is None and "93.184.216.20" in why, why)
others.clear()
form = {"custom_on": "1", "custom_ports": "2083", "custom_proto": "both"}.get
check("the form's custom tunnel: its ports, and UDP when asked",
      admin.custom_spec(form, "198.51.100.1", None, "reverse", 8444)
      == ({"custom": ["2083"], "custom_udp": True}, ""))
check("  not on a direct one", admin.custom_spec(form, "198.51.100.1", None, "l3", 8444)[0] is None)
check("  and none when not ticked",
      admin.custom_spec({}.get, "198.51.100.1", None, "reverse", 8444) == ({}, ""))
html = admin.custom_fields({"custom": ["2083", "8080=80"], "custom_udp": True})
check("the tunnel form offers it, filled in",
      "name='custom_on' value='1' checked" in html and "2083, 8080=80" in html
      and "value='both' selected" in html)
src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("  on the Node page's tunnel form and the quick setup's",
      "custom_fields(spec), TUNNEL_PICK" in src and "custom_fields({})" in src
      and src.count("custom_spec(one, ip,") >= 2)

print("on the relay")
spec = sync.clean_tunnel({"on": True, "direction": "reverse", "transport": "tcp", "port": 8444,
                          "custom": ["2083", "8080=80", "443", "x;rm", "9000-9001"],
                          "custom_udp": True})
check("it takes only entries of the one shape, never a port it serves on",
      spec["custom"] == ["2083", "8080=80", "9000-9001"] and spec["custom_udp"], spec)
check("  UDP never on a direct one", "custom_udp" not in sync.clean_tunnel(
    {"on": True, "direction": "l3", "transport": "xdi", "port": 8444, "custom": ["2083"],
     "custom_udp": True}))
sync.CFG = {"SELF_IP": "198.51.100.1"}
sync.tunnel_token = lambda *a, **k: "tok"
toml = sync.tunnel_toml_text(spec, "203.0.113.9", "s3cret")
check("its tunnel carries them beside the service's ports, and UDP",
      '"127.0.0.1:18443=443"' in toml and '"2083", "8080=80", "9000-9001"]' in toml
      and "accept_udp = true" in toml, toml)
plain = sync.clean_tunnel({"on": True, "direction": "reverse", "transport": "tcp", "port": 8444})
check("  and a tunnel without them is as it was",
      "accept_udp" not in sync.tunnel_toml_text(plain, "203.0.113.9", "s3cret") and
      "custom" not in plain)

print("PlayStation's STUN")
cat = json.load(open(os.path.join(ROOT, "domains", "services.json"), encoding="utf-8"))
grp = [g for s in cat["services"] if s["key"] == "bypass" for g in s["groups"]
       if "stun.playstation.net" in g["domains"]]
check("never routed, in every template: a locked bypass group",
      grp and grp[0].get("locked") and grp[0].get("opt_in"))

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
