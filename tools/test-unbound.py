#!/usr/bin/env python3
"""The servers' own resolver: unbound on the exit, the relays asking it
through the tunnel.

The admin panel's pick "local" (only ever first, with a public one after it)
puts each relay's dnsmasq on its own unbound - a cache that asks the exit's
over nginx, through the tunnel - while that answers a name nobody has
cached, and on the public pick after it once it has failed twice in a row,
and back the moment it answers. A single machine asks its own unbound
directly. The admin panel's TTLs and buffers reach every unbound, held to
their range. Nodes and the exit's nginx keep asking the public pick.
"""
import importlib.machinery
import importlib.util
import os
import re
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


def read(path):
    return open(os.path.join(ROOT, path), encoding="utf-8").read()


sync = load("templates/smartdns-sync", "sync")
sync.log = lambda *a, **k: None
tmp = tempfile.mkdtemp()
sync.UPSTREAM_CONF = os.path.join(tmp, "upstream.conf")
sync.UNBOUND_CONF = os.path.join(tmp, "unbound.conf.d", "smartdns.conf")
sync.UNBOUND_TUNING = os.path.join(tmp, "smartdns-tuning.conf")
sync.UNBOUND_BIN = os.path.join(tmp, "unbound")
open(sync.UNBOUND_BIN, "w").close()
sync.CFG = {"SELF_IP": "192.0.2.1"}
sync.is_single = lambda: False

ran = []
running = {"unbound": False}


class Done:
    def __init__(self, code=0, out=""):
        self.returncode, self.stdout, self.stderr = code, out, ""


def fake_sh(*cmd):
    ran.append(cmd)
    if cmd[:2] == ("systemctl", "is-active"):
        return Done(0, "active" if running["unbound"] else "inactive")
    if cmd[:2] == ("systemctl", "restart") and cmd[2] == "unbound":
        running["unbound"] = True
    if cmd[:2] == ("systemctl", "stop") and cmd[2] == "unbound":
        running["unbound"] = False
    return Done()


sync.sh = fake_sh
answers = {"local": 40}
sync.local_probe = lambda: answers["local"]
sync.dns_probe = lambda server, **k: 20


def reset():
    ran.clear()


print("the pick")
check("local first, with the public one after it",
      sync.wanted_upstream(["local", "9.9.9.9"]) == ["local", "9.9.9.9"])
check("local only ever first", sync.wanted_upstream(["1.1.1.1", "local"]) == ["1.1.1.1"])
check("no name but local", sync.wanted_upstream(["locals"]) == [])

print("\nthe relay on its own resolver")
reset()
changed = sync.apply_upstream(["local", "9.9.9.9"], {"min_ttl": 60, "rcvbuf": 8})
check("dnsmasq restarted on it", changed and ("systemctl", "restart", "dnsmasq") in ran)
check("dnsmasq asks the relay's unbound", sync.current_upstream() == ["127.0.0.1#5335"],
      sync.current_upstream())
conf = open(sync.UNBOUND_CONF).read()
check("the relay's unbound asks the exit through nginx's door",
      "forward-addr: 127.0.0.1@15353" in conf and "tcp-upstream: yes" in conf)
check("loopback only", "interface: 127.0.0.1" in conf and "access-control: 127.0.0.0/8 allow" in conf)
check("checked and started", ("unbound-checkconf",) in ran and running["unbound"])
tuning = open(sync.UNBOUND_TUNING).read()
check("the panel's TTLs and buffers", "cache-min-ttl: 60" in tuning and "so-rcvbuf: 8m" in tuning
      and "cache-max-ttl: 86400" in tuning and "sndbuf" not in tuning, tuning)
rep = sync.upstream_report()
check("reported: in use, and how long", rep["local"] == {
      "using": True, "ms": 40, "error": "", "exit": "", "exits": {}}, rep)
reset()
check("nothing again when nothing changed",
      not sync.apply_upstream(["local", "9.9.9.9"], {"min_ttl": 60, "rcvbuf": 8})
      and ("systemctl", "restart", "dnsmasq") not in ran)

print("\nwhen it does not answer")
answers["local"] = None
reset()
check("one miss is not enough", not sync.apply_upstream(["local", "9.9.9.9"], {})
      and sync.current_upstream() == ["127.0.0.1#5335"])
reset()
check("two in a row: the public pick", sync.apply_upstream(["local", "9.9.9.9"], {})
      and sync.current_upstream() == ["9.9.9.9"])
check("and the panel told why", "9.9.9.9" in sync.UPSTREAM["error"]
      and sync.upstream_report()["local"]["using"] is False)
answers["local"] = 35
reset()
check("back the moment it answers", sync.apply_upstream(["local", "9.9.9.9"], {})
      and sync.current_upstream() == ["127.0.0.1#5335"] and sync.UPSTREAM["error"] == "")

print("\nbadly-sized numbers")
t = sync.resolver_tuning({"min_ttl": 99999, "max_ttl": 5, "rcvbuf": 256, "sndbuf": "x"})
check("held to their range", t == {"min_ttl": 3600, "max_ttl": 3600, "rcvbuf": 32, "sndbuf": 0}, t)
check("nothing at all is the defaults",
      sync.resolver_tuning(None) == {"min_ttl": 0, "max_ttl": 86400, "rcvbuf": 0, "sndbuf": 0})

print("\nback to public resolvers")
reset()
check("dnsmasq on them", sync.apply_upstream(["1.1.1.1", "9.9.9.9"])
      and sync.current_upstream() == ["1.1.1.1", "9.9.9.9"])
check("the relay's unbound off", not running["unbound"]
      and ("systemctl", "disable", "unbound") in ran)
check("no report of it", sync.upstream_report()["local"] is None)

print("\na single machine")
sync.is_single = lambda: True
os.unlink(sync.UNBOUND_CONF)
reset()
check("dnsmasq asks its own unbound", sync.apply_upstream(["local", "1.1.1.1"], {})
      and sync.current_upstream() == ["127.0.0.1#5335"])
check("no forwarder written: the installer's full resolver stays",
      not os.path.exists(sync.UNBOUND_CONF))
sync.is_single = lambda: False

print("\nthe installer and nginx")
inst = read("tools/installer-logic.sh")
relay_text = sync.unbound_conf_text().replace(sync.UNBOUND_TUNING, "/etc/unbound/smartdns-tuning.conf")
m = re.search(r"# written by doctor dns \(smartdns-sync\).*?\nUNBOUND\n", inst, re.S)
check("the installer writes the relay's config to the byte",
      m and m.group(0)[:-len("UNBOUND\n")] == relay_text)
check("the installer's tuning file is the defaults to the byte",
      sync.unbound_tuning_text({}) == "# written by doctor dns from the admin panel's settings - do not edit\n"
      "cache-min-ttl: 0\ncache-max-ttl: 86400\n")
check("config before the package, so it never starts on port 53",
      inst.index('note_file "$UNBOUND_CONF"') < inst.index("apt-get install -y -qq unbound"))
check("the root key made first", "root_trust_anchor_update" in inst)
check("never the machine's own resolver", "unbound-resolvconf.service" in inst)
check("taken away on uninstall", "rm -f /etc/unbound/unbound.conf.d/smartdns.conf" in inst
      and "python3-aioquic unbound" in inst)
check("the door's own certificate", "/etc/smart-dns/resolver.key" in inst)
exit_conf, relay_conf = read("templates/exit-nginx.conf"), read("templates/relay-nginx.conf")
check("the exit hands our name to its unbound",
      "resolver.doctor-dns.invalid  127.0.0.1:8653;" in exit_conf
      and "listen 127.0.0.1:8653 ssl;" in exit_conf and "proxy_pass 127.0.0.1:5335;" in exit_conf)
check("the relay's door: loopback, TLS, the tunnel-first way",
      "listen 127.0.0.1:15353;" in relay_conf and "proxy_ssl_name resolver.doctor-dns.invalid;" in relay_conf
      and re.search(r"listen 127\.0\.0\.1:15353;.*?proxy_pass to_resolver;", relay_conf, re.S))

print("\nthe admin panel and the panel")
admin, panel = read("templates/smartdns-admin"), read("templates/smartdns-panel")
check("own resolver offered", "DNS خود سرورها (unbound)" in admin)
check("a public one always after it", "picks.append(LOCAL_FALLBACK)" in admin)
check("tested before it is saved", "unbound_here()" in admin)
check("nginx here never asks 'local'", "ip != LOCAL_PICK] or [LOCAL_FALLBACK]" in admin)
check("not timed as an address", "ip != LOCAL_PICK and ip not in ips" in admin
      and "valid_ip(ip) and ip not in ips" in panel)
check("tuning sent to relays and nodes", panel.count('"resolver": resolver_spec(self.store)') == 2)
check("tuning page registered", '"dns-tuning": "settings"' in admin)
check("ports kept from tunnels", "5335: \"unbound\"" in admin and "15353:" in admin)

print()
if fails:
    print("%d failed" % len(fails))
    sys.exit(1)
print("all passed")
