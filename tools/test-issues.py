#!/usr/bin/env python3
"""Issues reported on GitHub, each held to its fix.

#26  The templates' resolvers (5300-5999) answer registered addresses only.
#18  `smartdns-acl enforce status` cannot say "open" because of pipefail.
#30  443 carries on only the names the relay routes, never any name at all;
#31  and a template nobody is on lends 443 none of its names.
#35  The exit forwards Call of Duty's texture streaming over plain HTTP;
#38  and the Xbox, PC and Battle.net game updates.
#17  Call of Duty's four HTTPS Demonware names are routed, nothing else of it.
#21  THE FINALS' login names are routed.
#24  GTA Online's Rockstar login names go direct.
#36  Enlisted's login servers go direct.
#39  Mortal Kombat 1's two API names are routed, not the match servers.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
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


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sync = load("templates/smartdns-sync", "sync")
sync.log = sync.log_exception = lambda *a, **k: None

print("#26 the templates' resolvers")
acl = read("templates/smartdns-acl")
rules = acl.split("<<'RULES'", 1)[1].split("RULES", 1)[0]
check("5300-5999 is shut to addresses not let in, TCP and UDP",
      "add rule inet smartdns gate ip saddr != @allowed meta l4proto { tcp, udp } th dport 5300-5999 drop"
      in rules)
check("5299, the resolver for those addresses, is not", "5299" not in rules.split("th dport")[-1])

print("#18 enforce status under pipefail")
check("no pipe into grep -q is left in smartdns-acl",
      not re.search(r"\|\s*grep -q", acl), re.findall(r".*\|\s*grep -q.*", acl))

print("#30 / #31 the names 443 carries")
tmp = tempfile.mkdtemp()
me = "198.51.100.1"
sync.CFG = {"SELF_IP": me}
sync.PROFILE_DIR = os.path.join(tmp, "profiles")
sync.DNSMASQ_D = os.path.join(tmp, "dnsmasq.d")
os.makedirs(sync.PROFILE_DIR)
os.makedirs(sync.DNSMASQ_D)


def put(path, lines):
    with open(path, "w", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


put(os.path.join(sync.DNSMASQ_D, "smart-dns.conf"),
    ["address=/google.com/youtube.com/%s" % me, "address=/blocked.example/",
     "address=/elsewhere.example/203.0.113.9", "server=/np.playstation.net/#"])
put(os.path.join(sync.PROFILE_DIR, "2.conf"), ["address=/playstation.net/%s" % me])
put(os.path.join(sync.PROFILE_DIR, "3.conf"), ["address=/netflix.com/%s" % me])
put(os.path.join(sync.PROFILE_DIR, "gate.conf"), ["address=/#/%s" % me])
names = sync.sni_allowed_names({"203.0.113.5"}, {"203.0.113.5": "2"}, True, False)
check("a customer's template: its names", names == {"playstation.net"}, names)
check("a template nobody is on lends none (#31)", "netflix.com" not in names)
check("the gate's catch-all is never a name", "#" not in names)
names = sync.sni_allowed_names({"203.0.113.5", "203.0.113.6"}, {"203.0.113.5": "2"}, True, False)
check("a customer on the main resolver: its names too, only those it answers with the relay",
      names == {"playstation.net", "google.com", "youtube.com"}, names)
check("the relay open to everybody: the main resolver's names",
      {"google.com", "youtube.com"} <= sync.sni_allowed_names(set(), {}, True, True))
check("templates that failed to be made: every template's, so nobody is cut",
      {"playstation.net", "netflix.com"} <= sync.sni_allowed_names({"203.0.113.5"}, {}, False, False))
check("nobody let in: the main resolver's names, for the relay's own checks",
      {"google.com", "youtube.com"} <= sync.sni_allowed_names(set(), {}, True, False))
text = sync.sni_map_text({"google.com"})
check("each name and everything under it", ".google.com 1;" in text)

sync.SNI_MAP = os.path.join(tmp, "sni.map")
calls = []


class R:
    def __init__(self, rc=0):
        self.returncode, self.stdout, self.stderr = rc, "", ""


sync.sh = lambda *a: calls.append(a) or R()
sync.apply_sni_allow({"203.0.113.5"}, {"203.0.113.5": "2"})
check("written, checked by nginx and nginx reloaded",
      ".playstation.net 1;" in open(sync.SNI_MAP).read()
      and ("nginx", "-t") in calls and ("systemctl", "reload", "nginx") in calls, calls)
before = open(sync.SNI_MAP).read()
os.remove(os.path.join(sync.PROFILE_DIR, "2.conf"))
sync.apply_sni_allow({"203.0.113.5"}, {"203.0.113.5": "2"})
check("never emptied while somebody is let in", open(sync.SNI_MAP).read() == before)
put(os.path.join(sync.PROFILE_DIR, "2.conf"), ["address=/xbox.com/%s" % me])
sync.sh = lambda *a: R(1 if a == ("nginx", "-t") else 0)
sync.apply_sni_allow({"203.0.113.5"}, {"203.0.113.5": "2"})
check("a list nginx refuses is put back", open(sync.SNI_MAP).read() == before)

relay = read("templates/relay-nginx.conf")
check("the relay's 443 sends a name not on the list nowhere",
      "include /etc/nginx/smartdns-sni-allow.map;" in relay and "default 127.0.0.1:9;" in relay
      and "default       ${to_exit}_https;" not in relay)
solo = read("templates/exit-nginx.conf")
check("so does a single machine's", "include /etc/nginx/smartdns-sni-allow.map;" in solo
      and "default       $sni_upstream;" in solo)
inst = read("tools/installer-logic.sh")
check("the installer seeds the list before nginx reads it",
      inst.index("SNI_MAP=/etc/nginx/smartdns-sni-allow.map")
      < inst.index("install_payload RELAY_NGINX /etc/nginx/nginx.conf && NGINX_CHANGED=1"))

print("#35 / #38 / #50 the exit's port 80")
pat = re.compile(r"^([a-z0-9._-]+\.(playstation\.(net|com)|xboxlive\.com|gamepass\.com|cdn\.callofduty\.com|"
                 r"delivery\.mp\.microsoft\.com|blizzard\.com|nintendo\.(net|com)|nintendowifi\.net)|cdn\.callofduty\.com)$")
for host in ("cod-assets.cdn.callofduty.com", "dl.delivery.mp.microsoft.com", "level3.blizzard.com",
             "ctest.cdn.nintendo.net", "conntest.nintendowifi.net"):
    check("%s is forwarded, not redirected" % host, pat.match(host) and sync.CONSOLE_HTTP.match(host))
check("an unrelated host still is not", not sync.CONSOLE_HTTP.match("www.example.com"))
check("the exit's nginx has the same names", pat.pattern.replace("^", "~^", 1) in solo.replace("\\\\", "\\"))

print("#17 #21 #24 #36 #39 the lists")
listed = set(read("domains/domains.txt").split())
services = json.loads(read("domains/services.json"))["services"]
svc = {s["key"]: {g["key"]: g for g in s["groups"]} for s in services}
bypass = read("common/bypass.conf").splitlines()
check("#50 the older Nintendos' connection test is routed, like the Switch's",
      {"nintendo.net", "nintendowifi.net"} <= listed
      and {"nintendo.net", "nintendowifi.net"} <= set(svc["nintendo"]["main"]["domains"]))
check("#21 THE FINALS' login names are routed",
      {"embark.net", "es-dis.net"} <= listed
      and {"embark.net", "es-dis.net"} <= set(svc["shooters"]["thefinals"]["domains"]))
check("#39 Mortal Kombat 1's two API names are routed, not wbagora.com itself",
      {"k1-api.wbagora.com", "prod-network-api.wbagora.com"} <= listed
      and "wbagora.com" not in listed)
check("#17 the four Demonware names are routed",
      {"user-consent.prod.demonware.net", "rex-gvs.prod.demonware.net"} <= listed)
for name in ("ros.rockstargames.com", "cloud.rockstargames.com", "prod-locator-cloud.rockstargames.com",
             "mgate-jupiter-01.enlisted.net", "mgate-jupiter-02.enlisted.net"):
    check("#24/#36 %s goes direct" % name, "server=/%s/#" % name in bypass)
check("  and the two are locked groups an operator can see",
      svc["bypass"]["rockstar"].get("locked") and svc["bypass"]["enlisted"].get("locked"))

print("BackPack v2.1.0")
check("the installer pins v2.1.0, with the hashes its release published",
      'BACKPACK_VERSION="v2.1.0"' in inst
      and "40085b14211e496b8f54888d17414544af3ee45e5bf95bef5dcbb858af7c7a38" in inst
      and "fb133132e818f73be0c9fbb93f8b51ad445232b843ff5cf47868e35410acc4cc" in inst
      and "6e38749a1d749cbf11eb293457ddc94142a96659350acf6047fc7ef44a6115d3" not in inst)
check("  and that one only - no older BackPack is fetched for any tunnel",
      "BACKPACK_LEGACY" not in inst and "v1.8.5" not in inst
      and re.findall(r'^BACKPACK_VERSION=.*$', inst, re.M) == ['BACKPACK_VERSION="v2.1.0"'])
admin = load("templates/smartdns-admin", "admin")
check("the admin panel offers no carrier BackPack has dropped",
      admin.TUNNEL_TRANSPORTS["l3"] == ("xdi", "pck", "sni"))

print("#29 the backup password without the bot")
admin = load("templates/smartdns-admin", "admin")
admin.BOT_ENV = os.path.join(tmp, "nobot.env")
admin.BACKUP_PASS_FILE = os.path.join(tmp, "backup.pass")
class _Store:
    def one(self, *a, **k): return None
admin.STORE = _Store()
card = admin.backup_card("p")
check("the card offers the password box with no bot", "name='password'" in card
      and "action='/p/backup-auto'" in card and "سرور پشتیبان" in card)
src_admin = read("templates/smartdns-admin")
check("  and saving it alone saves just the password",
      'if password and not one("on") and not one("days"):' in src_admin)

print("#37 no resolver for a default template nobody is on")
src_sync = read("templates/smartdns-sync")
check("the stand-in is made only while somebody gets the default template",
      "if stand_in and any(ip not in assignment for ip in want):" in src_sync)

print("#20 names that leave from the relay itself")
check("clean names only, each once",
      sync.clean_local_names(["PS5.np.playstation.net.", "bad name", "ps5.np.playstation.net", 7])
      == ["ps5.np.playstation.net"])
sync.LOCAL_MAP = os.path.join(tmp, "local.map")
open(sync.LOCAL_MAP, "w").write("# empty\n")
calls = []
sync.sh = lambda *a: calls.append(a) or R()
check("written for nginx, checked, nginx reloaded",
      sync.apply_local_names(["ps5.np.playstation.net"])
      and "ps5.np.playstation.net 1;" in open(sync.LOCAL_MAP).read()
      and ("nginx", "-t") in calls and ("systemctl", "reload", "nginx") in calls)
sync.sh = lambda *a: R(1 if a == ("nginx", "-t") else 0)
before = open(sync.LOCAL_MAP).read()
check("a list nginx refuses is put back",
      not sync.apply_local_names(["other.example.com"]) and open(sync.LOCAL_MAP).read() == before)
relay = read("templates/relay-nginx.conf")
check("on 443 a listed name goes to its own address from here, resolved by public resolvers",
      "include /etc/nginx/smartdns-local-names.map;" in relay
      and "1       $ssl_preread_server_name:443;" in relay and "resolver 1.1.1.1 9.9.9.9" in relay
      and "default       $share_out;" in relay and "proxy_pass $share_out;" in relay)
ssrc = read("templates/smartdns-sync")
check("and the names are answered with the relay, as the operator's own",
      "clean_local_names(answer.get(\"local_names\"))" in ssrc)
check("the panel sends the admin's list; the admin panel edits it",
      '"local_names": [n for n in' in read("templates/smartdns-panel")
      and "local_names_card(p)" in read("templates/smartdns-admin"))

print("EA FC's QoS forward (#10), taken out again")
import tempfile as _tf
_d = _tf.mkdtemp()
_files = (os.path.join(_d, "smartdns-ea-qos.conf"), os.path.join(_d, "dnsmasq-ea-qos.conf"))
for _f in _files:
    open(_f, "w").write("address=/qoscoordinator.gameservices.ea.com/198.51.100.1\n")
_ran = []
sync.OLD_QOS_FILES = _files
sync.sh = lambda *a: (_ran.append(a), type("R", (), {"stdout": "", "returncode": 0})())[1]
sync.sync_base_dir = lambda: _ran.append(("base",))
check("a relay that had it drops both files and restarts dnsmasq",
      sync.drop_ea_qos() and not any(os.path.exists(f) for f in _files)
      and ("systemctl", "restart", "dnsmasq") in _ran and ("base",) in _ran, str(_ran))
_ran.clear()
check("  and one that never had it is left alone", not sync.drop_ea_qos() and not _ran)
check("nothing serves it any more: no admin column, no nginx port, no gate port",
      "qos_cell" not in read("templates/smartdns-admin")
      and "10010" not in read("templates/exit-nginx.conf")
      and "10010" not in read("templates/smartdns-acl"))
check("the installer removes its files from a relay",
      "rm -f /etc/nginx/smartdns-ea-qos.conf /etc/dnsmasq.d/smartdns-ea-qos.conf"
      in read("tools/installer-logic.sh"))

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
