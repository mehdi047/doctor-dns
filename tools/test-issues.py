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
    def __init__(self, rc=0, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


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

print("#35 / #38 the exit's port 80")
pat = re.compile(r"^([a-z0-9._-]+\.(playstation\.(net|com)|xboxlive\.com|gamepass\.com|cdn\.callofduty\.com|"
                 r"delivery\.mp\.microsoft\.com|blizzard\.com)|cdn\.callofduty\.com)$")
for host in ("cod-assets.cdn.callofduty.com", "dl.delivery.mp.microsoft.com", "level3.blizzard.com"):
    check("%s is forwarded, not redirected" % host, pat.match(host) and sync.CONSOLE_HTTP.match(host))
check("an unrelated host still is not", not sync.CONSOLE_HTTP.match("www.example.com"))
check("the exit's nginx has the same names", pat.pattern.replace("^", "~^", 1) in solo.replace("\\\\", "\\"))

print("#17 #21 #24 #36 #39 the lists")
listed = set(read("domains/domains.txt").split())
services = json.loads(read("domains/services.json"))["services"]
svc = {s["key"]: {g["key"]: g for g in s["groups"]} for s in services}
bypass = read("common/bypass.conf").splitlines()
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

print("BackPack v2.0.0")
check("the installer pins v2.0.0, with the hashes its release published",
      'BACKPACK_VERSION="v2.0.0"' in inst
      and "6e38749a1d749cbf11eb293457ddc94142a96659350acf6047fc7ef44a6115d3" in inst
      and "7f709943079b257856349ddbb370cdd1b386ea7059e11584d9ae1fcab40616fe" in inst)
check("a machine whose tunnel v2.0.0 removed keeps v1.8.5, and is told the way out",
      'BACKPACK_LEGACY_VERSION="v1.8.5"' in inst and "backpack_pick" in inst
      and "grep -q '^\\[direct\\]'" in inst and 'carrier = "(udp|quic)"' in inst)
admin = load("templates/smartdns-admin", "admin")
check("the admin panel offers no carrier v2.0.0 removed",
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
      and "default       $sni_out;" in relay and "proxy_pass $sni_out;" in relay)
ssrc = read("templates/smartdns-sync")
check("and the names are answered with the relay, as the operator's own",
      "clean_local_names(answer.get(\"local_names\"))" in ssrc)
check("the panel sends the admin's list; the admin panel edits it",
      '"local_names": [n for n in' in read("templates/smartdns-panel")
      and "local_names_card(p)" in read("templates/smartdns-admin"))

print("#10 EA FC's QoS coordinator")
nginx, dns = sync.qos_texts("198.51.100.9", "203.0.113.1")
check("the relay forwards both ports from the given address to the exit",
      "listen 198.51.100.9:10010;" in nginx and "listen 198.51.100.9:11000;" in nginx
      and "proxy_pass 203.0.113.1:$server_port;" in nginx)
check("  and answers that one name with it",
      dns.endswith("address=/qoscoordinator.gameservices.ea.com/198.51.100.9\n"))
check("  off: nothing listens", "listen" not in sync.qos_texts("", "203.0.113.1")[0])
sync.QOS_NGINX = os.path.join(tmp, "qos.conf")
sync.QOS_DNS = os.path.join(tmp, "qos-dns.conf")
open(sync.QOS_NGINX, "w").write(sync.qos_texts("", "")[0])
sync.current_exit_ip = lambda: "203.0.113.1"
sync.sync_base_dir = lambda: False
calls = []
def sh_q(*a):
    calls.append(a)
    if a[:3] == ("ip", "-4", "-o"):
        return R(0, "2: eth0    inet 198.51.100.9/32 scope global eth0\n")
    return R()
sync.sh = sh_q
check("an address not on this machine is refused",
      not sync.apply_qos_ip("192.0.2.77") and "listen" not in open(sync.QOS_NGINX).read())
check("one of its own: forward written, nginx checked and reloaded, resolvers restarted",
      sync.apply_qos_ip("198.51.100.9") and "listen 198.51.100.9:10010;" in open(sync.QOS_NGINX).read()
      and ("nginx", "-t") in calls and ("systemctl", "restart", "dnsmasq") in calls
      and "198.51.100.9" in open(sync.QOS_DNS).read())
check("the same again changes nothing", not sync.apply_qos_ip("198.51.100.9"))
check("empty: off again", sync.apply_qos_ip("") and "listen" not in open(sync.QOS_NGINX).read()
      and "address=" not in open(sync.QOS_DNS).read())
exitconf = read("templates/exit-nginx.conf")
check("the exit sends 10010 and 11000 on to EA's own host, for relays only",
      "listen 10010;" in exitconf and "listen 11000;" in exitconf
      and "default qoscoordinator.gameservices.ea.com:$server_port;" in exitconf
      and "proxy_pass $ea_qos;" in exitconf)
check("customers only, on the relay's gate and counters",
      "1119, 4070, 10010, 11000 } drop" in read("templates/smartdns-acl")
      and read("templates/nftables-smartdns.conf").count("4070, 10010, 11000 }") == 2)
check("the relay's nginx has a place for it, the installer makes it, the panels set it",
      "include /etc/nginx/smartdns-ea-qos.conf;" in read("templates/relay-nginx.conf")
      and "/etc/nginx/smartdns-ea-qos.conf" in read("tools/installer-logic.sh")
      and '"qos_ip": self.store.setting("relay_qos_ip:" + who)' in read("templates/smartdns-panel")
      and "qos_cell(p, ip)" in read("templates/smartdns-admin"))

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
