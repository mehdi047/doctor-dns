#!/usr/bin/env python3
"""OpenVPN beside WireGuard.

What has to hold: like a WireGuard config, a profile reaches one relay and
through it only that relay - its DNS and the services it routes - so it is
never a VPN: the relay locks forwarding in and out of its tun whatever
ip_forward says, and runs no OpenVPN when the lock does not load. One CA for
the service, kept sealed; every profile its own client certificate signed by
it, and a relay lets in only the profiles it is told of (ccd-exclusive), each
at its fixed address. Each profile has two addresses, one per listener, in
the upper and lower half of 10.67.0.0/16, registered beside typed addresses
(ips.wg = 2) so the allowed list, counters, quota and gate treat them the
same; the rows come and go together. Customers get a UDP and a TCP .ovpn per
server, from their page and the bot; the admin turns it on, picks ports and
relays, and makes, shows and deletes profiles; the installer puts openvpn on
relays and uninstall takes everything away.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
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
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
admin = load("templates/smartdns-admin", "admin")
admin.panel_mod = lambda: panel
panel.log = sync.log = admin.log = lambda *a: None

RELAY, OTHER = "198.51.100.1", "198.51.100.2"
OPENSSL = shutil.which("openssl")

if not OPENSSL:
    # No openssl here: certificates stand in, the rest is the same.
    n = [0]

    def fake_cert(cn, kind, ca=None):
        n[0] += 1
        return ("-----BEGIN CERTIFICATE-----\n%s %s %d\n-----END CERTIFICATE-----\n"
                % (kind, cn, n[0]),
                "-----BEGIN EC PRIVATE KEY-----\n%d\n-----END EC PRIVATE KEY-----\n" % n[0])
    panel.ovpn_make_cert = admin.ovpn_make_cert = fake_cert
    print("(no openssl here: certificates are stand-ins)")

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
now = panel.now()
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('کامل', 1, ?)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
          " VALUES ('ali', ?, 'active', 2, '2099-01-01T00:00:00+00:00', 1)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips) VALUES ('sara', ?,"
          " 'suspended', 1)", (now,))
ALI, SARA = 1, 2
relays = [RELAY, OTHER]
ali = store.one("SELECT * FROM users WHERE id = 1")

print("the ports")
check("the relay's own ports are not for OpenVPN",
      not any(panel.ovpn_port_ok(p) for p in (53, 80, 443, 853, 8443, 4070, 1119, 5299, 5600,
                                              5999, 20000, 20999, 51820, 18443, 14070)))
check("  1194 and the like are", all(panel.ovpn_port_ok(p) for p in (1194, 1195, 8080, 2083)))
check("  defaults: 1194 for both", panel.ovpn_port(store, "udp") == 1194
      and panel.ovpn_port(store, "tcp") == 1194)
store.set_setting("ovpn_tcp", "0")
check("  zero is that listener off", panel.ovpn_port(store, "tcp") == 0)
store.set_setting("ovpn_tcp", "443")
check("  a port the relay uses falls back to the default", panel.ovpn_port(store, "tcp") == 1194)
store.set_setting("ovpn_tcp", "2083")

print("the customer's profiles")
r = panel.ovpn_handout_all(store, ali, relays)
check("refused while OpenVPN is off", r.get("error") == "ovpn_off", str(r))
check("  and not offered", not panel.ovpn_view(store, ali, relays)["on"])
store.set_setting("ovpn_on", "1")
check("on: offered", panel.ovpn_view(store, ali, relays)["on"])
r = panel.ovpn_handout_all(store, ali, relays)
check("a profile made on every server at once", r.get("ok") and len(r["configs"]) == 2, str(r))
devs = panel.ovpn_devices_of(store, ALI)
check("  each on its relay, its addresses in the two halves",
      [d["relay"] for d in devs] == relays and devs[0]["address"] == "10.67.0.2"
      and devs[0]["address_tcp"] == "10.67.128.2" and devs[1]["address"] == "10.67.0.3")
rows = store.q("SELECT ip, wg FROM ips WHERE user_id = 1 ORDER BY ip")
check("  every address registered beside typed ones, marked 2",
      sorted(x["ip"] for x in rows) == sorted([devs[0]["address"], devs[0]["address_tcp"],
                                               devs[1]["address"], devs[1]["address_tcp"]])
      and all(x["wg"] == 2 for x in rows))
again = panel.ovpn_handout_all(store, ali, relays)
check("  asked again: the same ones, none made twice",
      len(panel.ovpn_devices_of(store, ALI)) == 2 and again["configs"][0]["id"] == devs[0]["id"])
c = r["configs"][0]
udp, tcp = c["files"]["udp"]["config"], c["files"]["tcp"]["config"]
check("a UDP and a TCP file, named for the profile",
      c["files"]["udp"]["file"] == "doctor-dns-%d-udp.ovpn" % c["id"]
      and c["files"]["tcp"]["file"] == "doctor-dns-%d-tcp.ovpn" % c["id"])
check("  UDP to the relay on its port, TCP on the other",
      "proto udp\n" in udp and "remote %s 1194\n" % RELAY in udp
      and "proto tcp-client\n" in tcp and "remote %s 2083\n" % RELAY in tcp)
check("  everything inline: CA, its certificate and key, tls-crypt",
      all(t in udp for t in ("<ca>", "<cert>", "<key>", "<tls-crypt>", "BEGIN OpenVPN Static key"))
      and "remote-cert-tls server" in udp and "verify-x509-name doctor-dns-server name" in udp)
check("  not a VPN: no redirect-gateway", "redirect-gateway" not in udp + tcp)
check("  the key in it is the one kept, sealed or not",
      panel.unseal(devs[0]["private_key"]).decode("ascii") in udp)
pki = panel.ovpn_pki(store, create=False)
check("one CA for the service, kept in the database", pki and pki["ca"] in udp
      and pki["ca"] in panel.ovpn_config(store, devs[1], "udp"))
check("  each profile its own certificate", devs[0]["cert"] != devs[1]["cert"]
      and devs[0]["cn"] != devs[1]["cn"] and devs[0]["cn"].startswith("dd-1-"))
if OPENSSL:
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "ca.pem"), "w").write(pki["ca"])
        open(os.path.join(d, "c.pem"), "w").write(devs[0]["cert"])
        open(os.path.join(d, "s.pem"), "w").write(pki["cert"])
        v = subprocess.run([OPENSSL, "verify", "-CAfile", "ca.pem", "-purpose", "sslclient",
                            "c.pem"], cwd=d, capture_output=True, text=True)
        check("  the client's certificate verifies against the CA, for a client",
              v.returncode == 0, v.stdout + v.stderr)
        v = subprocess.run([OPENSSL, "verify", "-CAfile", "ca.pem", "-purpose", "sslserver",
                            "s.pem"], cwd=d, capture_output=True, text=True)
        check("  the relays' certificate too, for a server", v.returncode == 0, v.stdout + v.stderr)
one = panel.ovpn_handout(store, ALI, devs[0]["id"], "tcp")
check("one file at a time, the customer's own only",
      one.get("ok") and one["config"] == tcp
      and panel.ovpn_handout(store, SARA, devs[0]["id"], "tcp").get("ok") is False
      and panel.ovpn_handout(store, ALI, devs[0]["id"], "ftp").get("ok") is False)
sara = store.one("SELECT * FROM users WHERE id = 2")
check("a suspended account gets none", panel.ovpn_handout_all(store, sara, relays).get(
    "error") == "suspended" and not panel.ovpn_view(store, sara, relays)["on"])
store.set_setting("ovpn_relays", '["%s"]' % RELAY)
check("only the relays the admin left on", panel.ovpn_relays_for(store, ali, relays) == [RELAY])
store.set_setting("ovpn_relays", "")

print("what a relay is told")
spec = panel.ovpn_spec(store, RELAY)
check("on, its ports, its profiles by name and addresses",
      spec["on"] and spec["udp"] == 1194 and spec["tcp"] == 2083 and spec["relay"] == RELAY
      and [{k: c[k] for k in ("cn", "udp", "tcp")} for c in spec["clients"]]
      == [{"cn": devs[0]["cn"], "udp": "10.67.0.2", "tcp": "10.67.128.2"}]
      and "bind" in spec)
check("  and the certificates, while it does not have them",
      set(spec["pki"]) == {"ca", "cert", "key", "tc"} and "ca_key" not in spec["pki"])
panel.record_ovpn_state(store, RELAY, {"on": True, "pki": spec["pki_hash"], "error": "",
                                       "clients": {devs[0]["cn"]: {"ep": "5.209.9.9"},
                                                   "bogus": {"ep": "1.1.1.1"}}})
check("  not once it says it has them", "pki" not in panel.ovpn_spec(store, RELAY))
seen = store.one("SELECT * FROM ovpn_devices WHERE id = ?", (devs[0]["id"],))
check("who is connected, and from where, kept", seen["last_seen"]
      and seen["last_endpoint"] == "5.209.9.9")
check("  and online on the customer's page",
      panel.ovpn_view(store, ali, relays)["devices"][0]["online"])
store.set_setting("ovpn_relays", '["%s"]' % OTHER)
check("a relay the admin left off is told off", panel.ovpn_spec(store, RELAY) == {"on": False})
store.set_setting("ovpn_relays", "")

print("the plans that have it")
store.set_setting("ovpn_plans", '["9"]')
check("a plan the admin did not tick: not offered, no profile, none on the relay",
      not panel.ovpn_offered(store, ali, relays) and not panel.ovpn_view(store, ali, relays)["on"]
      and panel.ovpn_handout_all(store, ali, relays).get("error") == "ovpn_plan"
      and panel.ovpn_spec(store, RELAY)["clients"] == [])
store.set_setting("ovpn_plans", "")
check("  all plans again: back as it was", panel.ovpn_offered(store, ali, relays)
      and len(panel.ovpn_spec(store, RELAY)["clients"]) == 1)
asrc_plans = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("the admin's OpenVPN tab has the plans, saved as WireGuard's and L2TP's are",
      "<h3>پلن‌هایی که OpenVPN دارند</h3>" in asrc_plans and '"ovpn_plans": "" if one("plans_mode")'
      in asrc_plans and 'only = wg_list("ovpn_plans")' in asrc_plans)

print("on the relay")
work = tempfile.mkdtemp()
sync.OVPN_BIN = sys.executable          # something that exists, for os.access
sync.OVPN_DIR = work
sync.OVPN_KEYS = os.path.join(work, "smartdns")
sync.OVPN_NFT = os.path.join(work, "43-smartdns-ovpn.conf")
sync.CFG = {"SELF_IP": RELAY}
sync.is_single = lambda: False


class R:
    def __init__(self, out="", rc=0, err=""):
        self.stdout, self.returncode, self.stderr = out, rc, err


calls, state = [], {"active": set(), "nft_rc": 0}


def fake_sh(*args):
    calls.append(args)
    if args[:1] == ("/usr/sbin/nft",) and args[1:2] == ("-f",):
        return R(rc=state["nft_rc"], err="nft broke" if state["nft_rc"] else "")
    if args[:2] == ("systemctl", "is-active"):
        return R(rc=0 if args[2] in state["active"] else 3)
    if args[:2] == ("systemctl", "restart"):
        state["active"].add(args[2])
    if args[:3] == ("systemctl", "disable", "--now"):
        state["active"].discard(args[3])
    return R()


sync.sh = fake_sh
killed = []
sync.ovpn_kill = lambda proto, cns: killed.append((proto, list(cns))) if cns else None
q = contextlib.redirect_stdout(io.StringIO())
spec = panel.ovpn_spec(store, RELAY)
store.set_setting("ovpn_pki:" + RELAY, "")
spec = panel.ovpn_spec(store, RELAY)
with q:
    sync.apply_ovpn(spec)
ran = [" ".join(map(str, c)) for c in calls]
check("on: both listeners started", any(c == "systemctl restart openvpn-server@smartdns-udp"
                                        for c in ran)
      and any(c == "systemctl restart openvpn-server@smartdns-tcp" for c in ran))
udp_conf = open(os.path.join(work, "smartdns-udp.conf"), encoding="utf-8").read()
tcp_conf = open(os.path.join(work, "smartdns-tcp.conf"), encoding="utf-8").read()
check("  UDP on its port and net, TCP on its own",
      "port 1194\nproto udp\n" in udp_conf and "server 10.67.0.0 255.255.128.0" in udp_conf
      and "port 2083\nproto tcp-server\n" in tcp_conf
      and "server 10.67.128.0 255.255.128.0" in tcp_conf)
check("  only the profiles it is told of, each at its address",
      "ccd-exclusive" in udp_conf and open(os.path.join(work, "smartdns-ccd-udp", devs[0]["cn"]))
      .read() == "ifconfig-push 10.67.0.2 255.255.128.0\n"
      and open(os.path.join(work, "smartdns-ccd-tcp", devs[0]["cn"])).read()
      == "ifconfig-push 10.67.128.2 255.255.128.0\n")
check("  only the relay through the tunnel: its route and its DNS, no gateway",
      'push "route %s 255.255.255.255"' % RELAY in udp_conf
      and 'push "dhcp-option DNS %s"' % RELAY in udp_conf and "redirect-gateway" not in udp_conf)
nft_text = open(sync.OVPN_NFT, encoding="utf-8").read()
check("  and the lock: nothing forwarded into or out of its tuns",
      'iifname "ovpn-*" oifname != "ddip*" drop' in nft_text
      and 'oifname "ovpn-*" iifname != "ddip*" drop' in nft_text
      and "hook forward" in nft_text and any(c.endswith("-f " + sync.OVPN_NFT) for c in ran))
check("  the certificates kept as the panel sent them, the hash the panel's",
      sync.OVPN_REPORT["state"]["pki"] == spec["pki_hash"] and sync.OVPN_REPORT["state"]["on"],
      str(sync.OVPN_REPORT["state"]))
calls.clear()
with q:
    sync.apply_ovpn(dict(spec, pki=None))
check("nothing new: nobody restarted", not any(c[:2] == ("systemctl", "restart") for c in calls))
with q:
    sync.apply_ovpn(dict(spec, pki=None, clients=[]))
check("a profile deleted: its file gone, it is cut off, nobody else restarted",
      not os.listdir(os.path.join(work, "smartdns-ccd-udp"))
      and ("udp", [devs[0]["cn"]]) in killed
      and not any(c[:2] == ("systemctl", "restart") for c in calls))
check("bad entries from the panel are left out", sync.clean_ovpn_clients([
    {"cn": "../etc", "udp": "10.67.0.9", "tcp": "10.67.128.9"},
    {"cn": "dd-1-0123456789ab", "udp": "10.67.128.9", "tcp": "10.67.0.9"},
    {"cn": "dd-1-0123456789ab", "udp": "10.67.0.1", "tcp": "10.67.128.9"}, "junk",
    {"cn": "dd-1-0123456789ab", "udp": "10.67.1.1", "tcp": "10.67.129.1"}])
    == {"dd-1-0123456789ab": {"udp": "10.67.1.1", "tcp": "10.67.129.1", "routes": []}})
calls.clear()
with q:
    sync.apply_ovpn(dict(spec, pki=None, tcp=0))
check("TCP off: only its listener stopped",
      any(c[:3] == ("systemctl", "disable", "--now") and c[3].endswith("tcp") for c in calls)
      and not os.path.exists(os.path.join(work, "smartdns-tcp.conf"))
      and os.path.exists(os.path.join(work, "smartdns-udp.conf")))
os.unlink(sync.OVPN_NFT)
state["nft_rc"] = 1
with q:
    sync.apply_ovpn(spec)
check("the lock not loaded: no OpenVPN at all, and the panel told why",
      not os.path.exists(os.path.join(work, "smartdns-udp.conf"))
      and sync.OVPN_REPORT["state"]["on"] is False and "قفل" in sync.OVPN_REPORT["state"]["error"])
state["nft_rc"] = 0
calls.clear()
with q:
    sync.apply_ovpn(None)
check("a panel too old to say: left as it is", calls == [])
with q:
    sync.apply_ovpn(spec)
with q:
    sync.apply_ovpn({"on": False})
check("off: both listeners and the lock gone",
      not any(os.path.exists(os.path.join(work, "smartdns-%s.conf" % p)) for p in ("udp", "tcp"))
      and not os.path.exists(sync.OVPN_NFT) and sync.OVPN_REPORT["state"] == {"on": False})
sync.is_single = lambda: True
with q:
    sync.apply_ovpn(spec)
check("a single machine has no OpenVPN",
      not os.path.exists(os.path.join(work, "smartdns-udp.conf")))
sync.is_single = lambda: False
status = ("TITLE,OpenVPN\nHEADER,CLIENT_LIST,Common Name,Real Address,Virtual Address,"
          "Virtual IPv6 Address,Bytes Received,Bytes Sent,Connected Since,Connected Since "
          "(time_t),Username\nCLIENT_LIST,%s,5.209.9.9:4242,10.67.0.2,,1,2,x,1,UNDEF\nEND\n"
          % devs[0]["cn"])
sync.read_text = lambda path: status if path.endswith("status-smartdns-udp.log") else None
check("who is connected read from the status file",
      sync.ovpn_status("udp") == {devs[0]["cn"]: {"ep": "5.209.9.9"}})
# Bound: a profile used from somebody else's address is cut off on the
# listeners that run, and that address stays off when the lock is made anew.
killed.clear()
added = []
real_nft = sync.nft
sync.nft = lambda *a: added.append(a) or R()
sync.OVPN_DENY.clear()
sync.ovpn_police({devs[0]["cn"]: {"203.0.113.9"}}, {devs[0]["cn"]: {"ep": "5.209.9.9"}},
                 sides={"udp": 1194})
check("a profile used from another address: cut off on the running listener only",
      killed == [("udp", [devs[0]["cn"]])] and "5.209.9.9" in sync.OVPN_DENY, killed)
added.clear()
os.path.exists(sync.OVPN_NFT) and os.unlink(sync.OVPN_NFT)
status_read = sync.read_text
sync.read_text = lambda path: (open(path, encoding="utf-8").read()
                               if os.path.exists(path) else None)
with q:
    sync.apply_ovpn(dict(spec, bind=True, clients=[dict(c, ips=["203.0.113.10"])
                                                   for c in spec["clients"]]))
check("  and still kept off when the lock is made anew",
      any(a[:5] == ("add", "element", "inet", sync.OVPN_TABLE, "deny") and "5.209.9.9" in a[5]
          for a in added), added)
sync.nft = real_nft
sync.read_text = status_read
sync.OVPN_DENY.clear()
ssrc = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("every sync applies it and reports it",
      'apply_ovpn(answer.get("ovpn"))' in ssrc
      and 'payload["ovpn_state"] = OVPN_REPORT["state"]' in ssrc)

print("the rows together")
store.run("DELETE FROM ovpn_devices WHERE id = ?", (devs[1]["id"],))
check("a profile deleted: both its addresses go",
      not store.one("SELECT 1 FROM ips WHERE ip IN (?, ?)",
                    (devs[1]["address"], devs[1]["address_tcp"])))
store.run("DELETE FROM ips WHERE ip = ?", (devs[0]["address_tcp"],))
check("  an address deleted: its profile and the other address go",
      not panel.ovpn_devices_of(store, ALI)
      and not store.one("SELECT 1 FROM ips WHERE ip = ?", (devs[0]["address"],)))

print("the admin panel")
admin.DB = db
admin.CFG = {"ADMIN_PATH": "p"}
admin.STORE = admin.Store(db)
admin.PANEL_ENV = os.path.join(tmp, "panel.env")
open(admin.PANEL_ENV, "w").write("RELAY_IP=%s\n" % RELAY)
admin.REQ.admin = None


class Rec:
    path = "/p/settings"
    headers = {}

    def redirect(self, where, headers=None):
        self.to = where


Rec.one = admin.Admin.__dict__["one"]
rec = Rec()
SAVE = {"on": ["1"], "udp": ["1195"], "tcp": ["8080"], "endpoint": ["ip"], "relay": [RELAY]}
admin.Admin.action(rec, "ovpn-save", SAVE)
check("turned on, its ports saved", store.setting("ovpn_on") == "1"
      and store.setting("ovpn_udp") == "1195" and store.setting("ovpn_tcp") == "8080"
      and rec.to.startswith("openvpn?m=") and "m=!" not in rec.to, rec.to)
for bad in (dict(SAVE, udp=["443"]), dict(SAVE, tcp=["53"]), dict(SAVE, udp=["x"]),
            dict(SAVE, udp=["0"], tcp=["0"])):
    admin.Admin.action(rec, "ovpn-save", bad)
    check("  UDP %s, TCP %s refused, nothing changed" % (bad["udp"][0], bad["tcp"][0]),
          rec.to.startswith("openvpn?m=!") and store.setting("ovpn_udp") == "1195", rec.to)
tab = admin.ovpn_admin_page("p")
check("its own tab: the switch, the ports, each relay",
      "action='/p/ovpn-save'" in tab and "value='1195'" in tab and "value='8080'" in tab
      and RELAY in tab and "name='endpoint'" in tab)
src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("  a tab in the menu beside WireGuard, the settings section's",
      '("wireguard", "وایرگارد"),\n                    ("openvpn", "OpenVPN")' in src
      and admin.PAGE_SECTION["openvpn"] == "settings" and admin.PAGE_SECTION["ovpn"] == "users")
admin.Admin.action(rec, "user-ovpn-new", {"id": ["1"]})
made = store.one("SELECT * FROM ovpn_devices WHERE user_id = 1")
check("a profile made for a customer", made is not None and "m=!" not in rec.to, rec.to)
admin.Admin.action(rec, "user-ovpn-new", {"id": ["1"]})
check("  a second on the same relay refused", "m=!" in rec.to)
page = admin.ovpn_page("/p/ovpn?u=1")
check("its page: UDP and TCP to copy and download, and delete",
      "/p/ovpn-udp/%d" % made["id"] in page and "/p/ovpn-tcp/%d" % made["id"] in page
      and "remote %s 1195" % RELAY in page.replace("&#x27;", "'")
      and "user-ovpn-del" in page)
check("  the panel's file and the admin's the same",
      admin.ovpn_config(admin.STORE, made, "udp") == panel.ovpn_config(store, made, "udp"))
cell = admin.devices_cell("p", store.one("SELECT * FROM users WHERE id = 1"))
check("the users table links to them", "/p/ovpn?u=1" in cell)
admin.Admin.action(rec, "user-ovpn-del", {"id": ["1"], "dev": [str(made["id"])]})
check("deleted, with its addresses", not store.one("SELECT 1 FROM ovpn_devices")
      and not store.one("SELECT 1 FROM ips WHERE wg = 2"))

print("the customer's page and the bot")
box = sync.ovpn_box({"ovpn": {"on": True, "devices": [{"id": 1, "relay": RELAY,
                                                      "server": "سرور 1", "online": True}]}})
check("a box on the setup page, with the way to the files",
      "OpenVPN" in box and "href='/ovpn'" in box and "OpenVPN Connect" in box)
check("  none when it is not offered", sync.ovpn_box({"ovpn": {"on": False}}) == "")
pg = sync.ovpn_all_page({"configs": [{"id": 7, "server": "سرور 1",
                                      "files": {"udp": {}, "tcp": {}}}]})
check("  its page: a UDP and a TCP file for each server",
      "/ovpn/7-udp.ovpn" in pg and "/ovpn/7-tcp.ovpn" in pg)
check("  and the files served from the panel", "/user-ovpn-config" in ssrc
      and r"/ovpn/(\d{1,12})-(udp|tcp)\.ovpn" in ssrc and "ovpn_box(info)" in ssrc)
psrc = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
check("the bot's API: every profile at once", '/ovpn$"), "ovpn_all")' in psrc
      and '"ovpn_on":' in psrc)
bsrc = open(os.path.join(ROOT, "examples", "telegram-bot", "bot.py"), encoding="utf-8").read()
check("  the bot's button sends both files",
      bsrc.count('"callback_data": "ovpn"') == 2 and '"/users/%d/ovpn"' in bsrc
      and 'kind == "ovpn"' in bsrc)

print("the installer")
inst = open(os.path.join(ROOT, "tools", "installer-logic.sh"), encoding="utf-8").read()
check("openvpn on relays, and among what uninstall can remove",
      'WANT="$WANT openvpn"' in inst
      and "certbot \\\n               openvpn " in inst)
check("  uninstall takes its listeners, certificates and lock away",
      "openvpn-server@smartdns-$side" in inst and "smartdns_ovpn" in inst
      and "/etc/openvpn/server/smartdns" in inst)

asrc = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
reserved = re.search(r"TUNNEL_RESERVED = \{(.*?)\}", asrc, re.S).group(1)
check("a TCP listener may not take a port the relay itself listens on",
      all(re.search(r"\b%d:" % port, reserved) for port in
          (5297, 5298, 8054, 8055, 8453, 8454, 8853, 15353, 5335)))
check("  nor UDP unbound's", re.search(r"RELAY_UDP_RESERVED = \{[^}]*5335:", asrc) is not None)

print()
print("%d failed" % len(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
