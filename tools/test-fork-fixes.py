#!/usr/bin/env python3
"""What the 0.11.0 additions left open, each held to its fix.

1. An OpenVPN profile is bound to its customer's registered addresses, like
   a WireGuard config: the relay lets only those reach the listeners, and a
   profile used from anywhere else is cut off and that address kept out.
2. The DoH subscription page shows an account's allowance and its end, never
   its username or name - it opens for whoever holds the DoH address.
3. A custom tunnel port never leads to the far end's own services or to an
   inside address, and while access control is on it answers registered
   addresses only.
4. WireGuard, OpenVPN, the tunnels and the custom ports are checked against
   each other, so no two of them are given one port.
5. No real-looking card number in the tests.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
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


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
sync = load("templates/smartdns-sync", "sync")
for m in (panel, admin, sync):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None

tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
admin.STORE = store
admin.CFG = {"ADMIN_PATH": "p", "ADMIN_PORT": "9443"}


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.returncode, self.stderr = out, rc, ""


print("1. OpenVPN bound to registered addresses")
text = sync.ovpn_nft_text({"udp": 1194, "tcp": 443}, True, {"203.0.113.5"})
check("both listeners drop addresses not in the set",
      "udp dport 1194 ip saddr != @ok drop" in text and "tcp dport 443 ip saddr != @ok drop" in text,
      text)
check("and the ones kept out for a while", "udp dport 1194 ip saddr @deny drop" in text)
check("the set holds the customers' addresses", "elements = { 203.0.113.5 }" in text)
check("the forward lock is still there", 'iifname "ovpn-*" oifname != "ddip*" drop' in text)
loose = sync.ovpn_nft_text({"udp": 1194}, False, ())
check("unbound: no door, only the lock", "chain input" not in loose and 'iifname "ovpn-*" oifname != "ddip*" drop' in loose)
peers = sync.ovpn_peer_ips([{"cn": "dd-1-aaaaaaaaaaaa", "ips": ["203.0.113.5", "junk"]},
                            {"cn": "bad name", "ips": ["203.0.113.9"]}])
check("each profile's addresses, bad entries dropped",
      peers == {"dd-1-aaaaaaaaaaaa": {"203.0.113.5"}}, peers)
killed, added = [], []
sync.ovpn_kill = lambda proto, cns: killed.append((proto, tuple(cns)))
sync.nft = lambda *a: added.append(a) or R()
sync.OVPN_DENY.clear()
caught = sync.ovpn_police(peers, {"dd-1-aaaaaaaaaaaa": {"ep": "198.51.100.77"}}, stamp=1000)
check("a profile used from another address is cut off on both listeners",
      ("udp", ("dd-1-aaaaaaaaaaaa",)) in killed and ("tcp", ("dd-1-aaaaaaaaaaaa",)) in killed, killed)
check("and that address is kept out", caught == ["198.51.100.77"]
      and any("deny" in a and "198.51.100.77" in " ".join(a) for a in added), added)
killed.clear()
check("its own address is fine",
      sync.ovpn_police(peers, {"dd-1-aaaaaaaaaaaa": {"ep": "203.0.113.5"}}, stamp=1001) == []
      and not killed)

store.create_web_user("ovuser", "کاربر", "password-123")
uid = store.user_by_username("ovuser")["id"]
store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, '203.0.113.5', 'x')", (uid,))
store.run("INSERT INTO ovpn_devices (user_id, relay, address, address_tcp, cn, cert, private_key,"
          " created_at) VALUES (?, '198.51.100.1', '10.67.0.5', '10.67.128.5',"
          " 'dd-1-aaaaaaaaaaaa', 'c', x'00', 'x')", (uid,))
panel.ovpn_on = lambda s: True
panel.ovpn_relay_enabled = lambda s, r: True
panel.ovpn_pki = lambda s, create=True: {"ca": "a", "cert": "b", "key": "c", "tc": "d"}
spec = panel.ovpn_spec(store, "198.51.100.1")
check("the panel tells the relay it is bound, with each profile's addresses",
      spec.get("bind") is True and spec["clients"][0].get("ips") == ["203.0.113.5"], spec)
store.set_setting("wg_bind_ip", "0")
spec = panel.ovpn_spec(store, "198.51.100.1")
check("and not, when the admin turned binding off",
      spec.get("bind") is False and "ips" not in spec["clients"][0], spec)

print("2. the subscription page")
store.run("UPDATE users SET doh_token = 'TokenToken123', used_bytes = 5, quota_bytes = 10"
          " WHERE id = ?", (uid,))
info = panel.sub_info(store, "TokenToken123")
check("the allowance and its end are given", info.get("ok") and info.get("quota_bytes") == 10, info)
check("never the username or the name", "username" not in info and "first_name" not in info, info)
check("the relay does not ask for them either",
      "username" not in sync.SUB_USER_TAGS and "name" not in sync.SUB_USER_TAGS)
vals = sync.site_sub_values({"doh_token": "TokenToken123"}, "TokenToken123",
                            {"ok": True, "username": "ovuser", "first_name": "کاربر",
                             "status": "active", "used_bytes": 5, "quota_bytes": 10})
check("and does not show them even if they came", "ovuser" not in str(vals)
      and "کاربر" not in str(vals), vals)

print("3. custom tunnel ports")
check("a destination inside the far end is refused",
      not sync.custom_ok("2083=127.0.0.1:22", 8444) and not sync.custom_ok("2083=10.0.0.5:80", 8444))
check("so is the far end's own sync API, ssh or admin panel",
      not sync.custom_ok("2083=8443", 8444) and not sync.custom_ok("2222=22", 8444)
      and not sync.custom_ok("9443", 8444))
check("an ordinary port, or a public address, is fine",
      sync.custom_ok("2083", 8444) and sync.custom_ok("2096=1.1.1.1:443", 8444)
      and sync.custom_ok("2000-2010", 8444))
ok, why = admin.custom_ports("2083=8443", "198.51.100.1", "203.0.113.200", 8444)
check("the admin panel refuses the same, and says why", ok is None and "8443" in why, why)
ok, why = admin.custom_ports("2096=192.168.1.1:443", "198.51.100.1", "203.0.113.200", 8444)
check("  and an inside address", ok is None and "192.168.1.1" in why, why)

tdir = os.path.join(tmp, "tunnel")
os.makedirs(tdir)
sync.TUNNEL_TOML = os.path.join(tdir, "tunnel.toml")
sync.RELAY_TUNNEL_DIR = os.path.join(tmp, "relay-tunnels")
with open(sync.TUNNEL_TOML, "w") as fh:
    fh.write('[server]\nbind_addr = "0.0.0.0:8444"\n'
             'ports = ["127.0.0.1:18443=443", "2083", "2000-2010"]\naccept_udp = true\n')
ports = sync.custom_listening()
check("the custom ports are read from the running config, not the service's own",
      ports == {"tcp": [(2000, 2010), (2083, 2083)], "udp": [(2000, 2010), (2083, 2083)]}, ports)
gate = sync.custom_gate_text(ports, {"203.0.113.5"})
check("and answer registered addresses only",
      "tcp dport { 2000-2010, 2083 } ip saddr != @ok drop" in gate
      and "udp dport { 2000-2010, 2083 } ip saddr != @ok drop" in gate
      and "elements = { 203.0.113.5 }" in gate and 'iif "lo" accept' in gate, gate)
calls = []
sync.nft = lambda *a: calls.append(a) or R(rc=1 if a[:1] == ("list",) else 0)
sync.CUSTOM_NFT = os.path.join(tmp, "44-custom.conf")
sync.ENFORCE_FILE = os.path.join(tmp, "30-enforce.conf")
open(sync.ENFORCE_FILE, "w").close()
sync.apply_custom_gate({"203.0.113.5"})
check("with access control on, the gate is loaded", os.path.exists(sync.CUSTOM_NFT)
      and ("-f", sync.CUSTOM_NFT) in calls, calls)
os.remove(sync.ENFORCE_FILE)
calls.clear()
sync.apply_custom_gate({"203.0.113.5"})
check("with it off, the gate is taken away", not os.path.exists(sync.CUSTOM_NFT)
      and ("delete", "table", "inet", sync.CUSTOM_TABLE) in calls, calls)

print("4. one port, one listener")
store.set_setting("relay_tunnel:198.51.100.1:203.0.113.200",
                  '{"transport": "tcp", "direction": "reverse", "port": 8444,'
                  ' "custom": ["2083"], "custom_udp": true}')
admin.installer_tunnel = lambda: None
admin.exit_address = lambda: "203.0.113.200"
check("WireGuard cannot take a custom tunnel port",
      "تونل دلخواه" in admin.relay_port_taken(2083, "wg", "udp"))
check("but UDP 443 is free for it - only TCP 443 is the proxy's",
      admin.relay_port_taken(443, "wg", "udp") == "")
check("OpenVPN cannot take a tunnel's own port", "تونل" in admin.relay_port_taken(8444, "ovpn"))
store.set_setting("ovpn_udp", "1194")
check("a custom port cannot take OpenVPN's",
      admin.custom_ports("1194", "198.51.100.1", "203.0.113.201", 8445)[0] is None)
check("nor WireGuard's",
      admin.custom_ports("51820", "198.51.100.1", "203.0.113.201", 8445)[0] is None)
check("a reverse tunnel cannot listen on OpenVPN's port",
      admin.tunnel_port_problem(1194, "198.51.100.1", "reverse", "203.0.113.201") != "")
check("the relay's own ports are off-limits to OpenVPN",
      all(not panel.ovpn_port_ok(p) and not admin.ovpn_port_ok(p)
          for p in (8445, 8446, 8402, 3478, 11119, 18119)))
check("a free port is still free", admin.relay_port_taken(30000) == "")

print("5. the card number in the tests")
for f in ("tools/test-telegram-bot.py", "tools/test-premium-emoji.py"):
    with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
        body = fh.read()
    check("%s has none" % f, "6219861847420634" not in body and "۶۲۱۹-۸۶۱۸" not in body)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
