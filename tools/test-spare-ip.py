#!/usr/bin/env python3
"""A spare address on the relay, for when its own is filtered (#16).

The admin panel sets another address of the relay machine; the relay answers
routed names with it, listens on it too, and tells the panel, which gives it
to customers as their DNS. An empty box puts everything back. An address
that is not on the machine is refused there, and nothing changes.
"""
import importlib.machinery
import importlib.util
import os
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
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


sync = load("templates/smartdns-sync", "sync")
panel = load("templates/smartdns-panel", "panel")
for m in (sync, panel):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

print("on the relay")
tmp = tempfile.mkdtemp()
dirs = [os.path.join(tmp, d) for d in ("dnsmasq.d", "base", "profiles")]
for d in dirs:
    os.makedirs(d)
sync.ANSWER_FILES_GLOB = tuple(dirs)
main = os.path.join(dirs[0], "smart-dns.conf")
open(main, "w").write("bind-interfaces\nlisten-address=127.0.0.1,198.51.100.1\n"
                      "address=/youtube.com/198.51.100.1\naddress=/a.example/b.example/198.51.100.1\n"
                      "server=/np.playstation.net/#\naddress=/blocked.example/\n")
prof = os.path.join(dirs[2], "2.conf")
open(prof, "w").write("address=/spotify.com/198.51.100.1\naddress=/other.example/203.0.113.9\n")
sync.CFG = {"SELF_IP": "198.51.100.1"}
calls, env = [], {}


class R:
    def __init__(self, out=""):
        self.returncode, self.stdout, self.stderr = 0, out, ""


def sh(*a):
    calls.append(a)
    if a[:3] == ("ip", "-4", "-o"):
        return R("2: eth0    inet 198.51.100.1/32 scope global eth0\n"
                 "2: eth0    inet 198.51.100.77/32 scope global secondary eth0\n")
    if a[:2] == ("systemctl", "list-units"):
        return R("smartdns-dns@2.service loaded active running x\n")
    return R()


sync.sh = sh
sync.set_sync_env = lambda values: (env.update(values), sync.CFG.update(values))
check("an address not on the machine is refused, nothing changes",
      sync.apply_answer_ip("203.0.113.50") is False and "198.51.100.1" in open(main).read()
      and "ANSWER_IP" not in env)
check("switched to a spare of the machine's own", sync.apply_answer_ip("198.51.100.77"))
text = open(main).read()
check("every routed name answered with it",
      "address=/youtube.com/198.51.100.77" in text and "address=/a.example/b.example/198.51.100.77" in text
      and "address=/spotify.com/198.51.100.77" in open(prof).read())
check("  nothing else touched", "address=/blocked.example/\n" in text and "server=/np.playstation.net/#" in text
      and "address=/other.example/203.0.113.9" in open(prof).read())
check("  dnsmasq listens there too, and on its own still",
      "listen-address=127.0.0.1,198.51.100.1,198.51.100.77" in text)
check("  remembered, and the resolvers restarted",
      env.get("ANSWER_IP") == "198.51.100.77" and ("systemctl", "restart", "dnsmasq") in calls
      and ("systemctl", "restart", "smartdns-dns@2.service") in calls)
check("what is written from now on answers with it too", sync.answer_ip() == "198.51.100.77")
check("the same address again changes nothing", sync.apply_answer_ip("198.51.100.77") is False)
check("an empty box: back to its own", sync.apply_answer_ip("")
      and "address=/youtube.com/198.51.100.1" in open(main).read() and env.get("ANSWER_IP") == "")
check("a panel that says nothing leaves it", sync.apply_answer_ip(None) is False)
src = read("templates", "smartdns-sync")
check("the sync says which address customers are given, and takes the panel's word",
      '"dns_ip": answer_ip(),' in src and 'apply_answer_ip(answer.get("answer_ip"))' in src)
check("the 443 list and the gate follow the answering address",
      "    me = answer_ip()" in src and "gate_conf_text(names, upstream, answer_ip()," in src)

print("in the panel")
store = panel.Store(os.path.join(tmp, "p.db"))
check("customers are given the relay's own address", panel.relay_dns(store, ["198.51.100.1"]) == ["198.51.100.1"])
store.set_setting("relay_dns:198.51.100.1", "198.51.100.77")
check("  or the spare it answers on", panel.relay_dns(store, ["198.51.100.1"]) == ["198.51.100.77"])
psrc = read("templates", "smartdns-panel")
check("the relay is told, and what it reports kept",
      '"answer_ip": self.store.setting("relay_answer_ip:" + who) or "",' in psrc
      and 'self.store.set_setting("relay_dns:" + who, dns_ip)' in psrc)
check("both places customers are shown their DNS use it",
      psrc.count('"dns": relay_dns(') == 2)

print("the admin panel and the installer")
asrc = read("templates", "smartdns-admin")
check("the relays card has a spare address per relay, and its action",
      "spare_cell(p, ip)" in asrc and 'if rest == "relay-spare":' in asrc and '"relay-spare": "nodes"' in asrc)
inst = read("tools", "installer-logic.sh")
check("a re-run keeps the spare address while it is on the machine",
      "ANSWER_IP=\"$(sed -n 's/^ANSWER_IP=//p' /etc/smart-dns/sync.env" in inst
      and "${ANSWER_IP:-$RELAY_IP}" in inst)
# A first install has no sync.env yet: under set -e and pipefail, sed failing
# on the missing file made the assignment fail, and the installer stopped
# silently right after the nginx step.
import re as _re
reads = [l for l in inst.splitlines()
         if _re.search(r'="\$\(sed [^)]*/etc/smart-dns/sync\.env[^)]*\| *head', l)]
check("reading sync.env never stops a first install, where there is none yet",
      reads and all("|| true" in l for l in reads), [l for l in reads if "|| true" not in l])

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
