#!/usr/bin/env python3
"""DNS over QUIC (RFC 9250), beside DoH and DoT on the relay.

smartdns-doh serves it on UDP 853 itself - nginx speaks QUIC only for HTTP/3 -
with the certificate nginx's DoT block uses, and the same rules as DoT: the
address a query comes from picks the template, an address not let in gets
the gate's answers, the rate and the counts are the address's with DoT's.
The relay tells the panel while DoQ is up; only then is quic:// offered, on
the customer page, in the API and in the bot. Without python3-aioquic, DoQ is
off and nothing else changes.
"""
import importlib.machinery
import importlib.util
import json
import os
import struct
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


doh = load("templates/smartdns-doh", "doh")
doh.log = lambda *a: None
tmp = tempfile.mkdtemp()

CUSTOMER, STRANGER = "203.0.113.5", "198.51.100.77"
state_path = os.path.join(tmp, "doh.json")
with open(state_path, "w", encoding="utf-8") as fh:
    json.dump({"tokens": {}, "ips": {CUSTOMER: 5301}, "allowed": [CUSTOMER],
               "enforcing": True, "self": ["192.0.2.1"]}, fh)
state = doh.State(state_path)
asked = []


def fake_ask(query, port):
    asked.append(port)
    # an answer: the query with QR set, one A record for the relay
    return (query[:2] + b"\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + query[12:]
            + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + bytes([192, 0, 2, 1]))


doh.ask = fake_ask


def query(name="chatgpt.com", qid=0):
    q = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    for part in name.split("."):
        q += bytes([len(part)]) + part.encode()
    return q + b"\x00\x00\x01\x00\x01"


def framed(q):
    return struct.pack("!H", len(q)) + q


print("a query on a stream")
out = doh.doq_reply(CUSTOMER, framed(query()), state)
check("a registered address is answered, framed as RFC 9250 sends it",
      out is not None and struct.unpack("!H", out[:2])[0] == len(out) - 2 and out[4] & 0x80)
check("  from its own template's resolver, as DoT", asked[-1:] == [5301])
check("  the message ID kept at zero", out[2:4] == b"\x00\x00")
got = doh.STATS.take()
check("  counted as DoQ, by address - on its own, not with DoT",
      got["doq"].get(CUSTOMER) == 1 and not got["dot"].get(CUSTOMER))
gate = []
doh.gate_answer = lambda q, kind, who: gate.append((kind, who)) or doh.refused(q)
before = len(asked)
out = doh.doq_reply(STRANGER, framed(query()), state)
check("an address not let in gets the gate's answer, never a resolver's",
      gate == [("doq", STRANGER)] and len(asked) == before and out is not None)
for label, data in (("nothing", b""), ("a length that is not the query's", b"\x00\x40" + query()),
                    ("too short to be DNS", framed(b"\x00" * 6)),
                    ("too big", framed(b"\x00" * (doh.MAX_QUERY + 1)))):
    check("not a query (%s): the stream is dropped" % label, doh.doq_reply(CUSTOMER, data, state) is None)
seen = []
doh.LIMIT = doh.Limiter(rate=0.0001, burst=1)
doh.doq_reply(CUSTOMER, framed(query()), state)
out = doh.doq_reply(CUSTOMER, framed(query()), state)
check("held to the address's rate, the same bucket as DoT's",
      out is not None and out[2 + 3] & 0x0F == 5)
doh.LIMIT = doh.Limiter()
notes = []
doh.WATCH.note = lambda kind, key, q, r, st: notes.append((kind, key))
doh.doq_reply(CUSTOMER, framed(query()), state)
check("shown in smartdns-watch as DoQ, by address", notes[-1:] == [("doq", CUSTOMER)])
watch = read("templates/smartdns-watch")
check("  which smartdns-watch takes, by address like DoT",
      'kind not in ("doh", "dot", "doq")' in watch and 'if kind in ("dot", "doq"):' in watch)
check("the connection's own address: a mapped one read as IPv4",
      doh.peer_ip(("::ffff:203.0.113.5", 4433, 0, 0)) == CUSTOMER
      and doh.peer_ip(("203.0.113.5", 4433)) == CUSTOMER and doh.peer_ip(None) == "")

print("the certificate and the flag")
cert, key = os.path.join(tmp, "full.pem"), os.path.join(tmp, "key.pem")
conf = os.path.join(tmp, "cert.conf")
with open(conf, "w") as fh:
    fh.write("ssl_certificate     %s;\nssl_certificate_key %s;\n" % (cert, key))
check("no certificate yet: no DoQ", doh.doq_cert(conf) is None)
for p in (cert, key):
    open(p, "w").close()
check("the certificate nginx's DoT block uses", doh.doq_cert(conf) == (cert, key))
check("no include at all: no DoQ", doh.doq_cert(os.path.join(tmp, "none")) is None)
flag = os.path.join(tmp, "doq")
doh.doq_flag(True, flag)
check("up: the flag says so, for smartdns-sync", open(flag).read().strip() == "853")
doh.doq_flag(False, flag)
check("down: gone", not os.path.exists(flag))
src = read("templates/smartdns-doh")
check("ALPN doq, UDP 853, idle like DoT",
      'alpn_protocols=["doq"]' in src and 'DOQ_ADDR = ("0.0.0.0", 853)' in src)
check("a renewed certificate is picked up: the server starts again on it",
      "st_mtime_ns" in src and "server.close()" in src)
check("without python3-aioquic: DoQ off, DoH and DoT go on",
      "except ImportError" in src and 'DoQ off: python3-aioquic is not installed' in src)
check("DoQ runs beside the other two", "threading.Thread(target=run_doq, daemon=True)" in src)
check("a P-384 certificate - what Let's Encrypt gives a relay - signs: aioquic 0.9.25 "
      "offers P-256 only", "quic_ecdsa_curves()" in src and '"ECDSA_SECP384R1_SHA384"' in src)
# Its behaviour, with a stand-in aioquic: the curves aioquic lacks, and only those.
class FakeAlgs:
    ECDSA_SECP256R1_SHA256, ECDSA_SECP384R1_SHA384, ECDSA_SECP521R1_SHA512 = 0x403, 0x503, 0x603
class FakeKey:
    def __init__(self, curve):
        self.curve = type("C", (), {"name": curve})()
class FakeCtx:
    def __init__(self, key):
        self.certificate_private_key = key
    def _signature_algorithms_for_private_key(self):
        return [FakeAlgs.ECDSA_SECP256R1_SHA256] if self.certificate_private_key.curve.name \
            == "secp256r1" else []
saved = (doh.QuicConnectionProtocol, getattr(doh, "quic_tls", None), getattr(doh, "quic_ec", None))
doh.QuicConnectionProtocol = object
doh.quic_tls = type("T", (), {"Context": FakeCtx, "SignatureAlgorithm": FakeAlgs})
doh.quic_ec = type("E", (), {"EllipticCurvePrivateKey": FakeKey})
check("  taught once", doh.quic_ecdsa_curves() is True and doh.quic_ecdsa_curves() is False)
pick = lambda curve: FakeCtx(FakeKey(curve))._signature_algorithms_for_private_key()
check("  P-384 and P-521 now sign; P-256 as aioquic does it",
      pick("secp384r1") == [0x503] and pick("secp521r1") == [0x603] and pick("secp256r1") == [0x403])
doh.QuicConnectionProtocol, doh.quic_tls, doh.quic_ec = saved
if doh.QuicConnectionProtocol is None:
    print("  --   (aioquic is not installed here: the QUIC handshake itself is checked on a relay)")

print("the relay tells the panel")
sync = load("templates/smartdns-sync", "sync")
sync.DOQ_FLAG = flag
sync.doh_public_name = lambda: "dns.example.com"
check("no flag: not on", sync.doq_on() is False)
open(flag, "w").close()
check("the flag and a name: on", sync.doq_on() is True)
sync.doh_public_name = lambda: ""
check("a flag with no name to offer: not on", sync.doq_on() is False)
ssrc = read("templates/smartdns-sync")
check("  said in every sync", '"doq": doq_on(),' in ssrc)

print("the panel offers it")
panel = load("templates/smartdns-panel", "panel")
panel.log = lambda *a: None
store = panel.Store(os.path.join(tmp, "panel.db"))
now = panel.now()
store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('t', 1, ?)", (now,))
store.run("INSERT INTO users (username, created_at, status, max_ips, expires_at, template_id)"
          " VALUES ('ali', ?, 'active', 1, '2099-01-01T00:00:00+00:00', 1)", (now,))
user = store.one("SELECT * FROM users WHERE id = 1")
R1, R2 = "198.51.100.1", "198.51.100.2"
store.set_setting("doh_host:" + R1, "a.example.com")
store.set_setting("doh_host:" + R2, "b.example.com")
store.set_setting("doq:" + R1, "1")
store.set_setting("doq:" + R2, "0")
servers = {s["ip"]: s for s in panel.customer_servers(store, user, [R1, R2])}
check("quic:// for a relay that serves it", servers[R1]["doq"] == "quic://a.example.com")
check("none for one that does not", servers[R2]["doq"] is None)
check("the bot's view carries it", panel.doh_view(store, user, [R1, R2]).get("doq")
      == "quic://a.example.com")
psrc = read("templates/smartdns-panel")
check("  set from the relay's word, and only with a name",
      'doq = "1" if doh_host and body.get("doq") is True else "0"' in psrc)

print("the customer page")
info = {"servers": [{"ip": R1, "dot": "a.example.com", "doh": "https://a.example.com/dns-query/x",
                     "doq": "quic://a.example.com", "n": 1},
                    {"ip": R2, "dot": "b.example.com", "doh": "https://b.example.com/dns-query/x",
                     "doq": "quic://evil.example.org", "n": 2}]}
got = sync.servers_doh(info)
check("the address the panel gave, for that server's own name only",
      got[0]["doq"] == "quic://a.example.com" and got[1]["doq"] == "")
box = sync.servers_doh_box(info, got)
check("  shown with the server's DoH and DoT", "quic://a.example.com" in box
      and "evil.example.org" not in box and box.count("DNS over QUIC") == 1)
check("one relay's page: offered while it serves DoQ",
      "if doq_on() else" in ssrc and "copy_field(doq_url(host)" in ssrc)

print("the settings: on or off, and the port")
check("smartdns-doh: on until the panel says off",
      doh.State(state_path).doq_wanted() is True)
with open(os.path.join(tmp, "off.json"), "w") as fh:
    json.dump({"doq": False}, fh)
check("  off: not served", doh.State(os.path.join(tmp, "off.json")).doq_wanted() is False
      and "doq_cert() if STATE_NOW.doq_wanted() else None" in src)
check("the panel sends on and 853 by default", panel.doq_spec(store) == {"on": True, "port": 853})
store.set_setting("doq_on", "0")
store.set_setting("doq_port", "8853")
check("  and what the admin saved", panel.doq_spec(store) == {"on": False, "port": 8853})
store.set_setting("doq_port:" + R1, "8853")
servers = {s["ip"]: s for s in panel.customer_servers(store, user, [R1, R2])}
check("a customer's address carries the port the relay has open",
      servers[R1]["doq"] == "quic://a.example.com:8853")

class R:
    def __init__(self, code=0, out=""):
        self.returncode, self.stdout, self.stderr = code, out, ""

fw = {"chain": False, "rule": ""}
calls = []
def fake_nft(*a):
    calls.append(a)
    if a[0] == "list":
        return R(0, fw["rule"]) if fw["chain"] else R(1)
    if a[:2] == ("add", "chain"):
        fw["chain"] = True
    elif a[0] == "flush":
        fw["rule"] = ""
    elif a[:2] == ("add", "rule"):
        fw["rule"] = " ".join(a[5:])
    return R()
sync.nft, sync.log = fake_nft, lambda *a: None
sync.apply_doq(None)
check("a panel from before the settings: on, 853, the firewall left alone",
      sync.DOQ_WANT == {"on": True, "port": 853} and [c[0] for c in calls] == ["list"])
sync.apply_doq({"on": True, "port": 8853})
check("another port is sent to 853, which stays open itself",
      fw["rule"] == 'iifname != "lo" udp dport 8853 redirect to :853' and sync.doq_door() == 8853)
check("  offered with it", sync.doq_url("a.example.com") == "quic://a.example.com:8853")
calls.clear()
sync.apply_doq({"on": True, "port": 8853})
check("  and not touched again while it stands", [c[0] for c in calls] == ["list"])
for bad in (53, 443, 5301, 20001, 0, 70000, "8853", True):
    sync.apply_doq({"on": True, "port": bad})
    if fw["rule"] or sync.DOQ_WANT["port"] != 853:
        check("a port it cannot take is refused: %r" % (bad,), False)
check("ports it cannot take are refused, 853 kept", not fw["rule"])
sync.apply_doq({"on": True, "port": 784})
sync.apply_doq({"on": False, "port": 784})
check("off: the port is closed too", not fw["rule"] and sync.DOQ_WANT["on"] is False)
check("  and smartdns-doh is told", '"doq": DOQ_WANT["on"],' in ssrc)
check("  before its state is written", ssrc.index('apply_doq(answer.get("doq"))')
      < ssrc.index('write_doh_state(answer.get("doh")'))
info["servers"][0]["doq"] = "quic://a.example.com:8853"
check("the customer page takes the address with its port",
      sync.servers_doh(info)[0]["doq"] == "quic://a.example.com:8853")

adm = load("templates/smartdns-admin", "admin")
adm.DB = os.path.join(tmp, "panel.db")
adm.CFG = {"ADMIN_PATH": "p"}
adm.STORE = adm.Store(adm.DB)
adm.relay_list = lambda: [R1, R2, "198.51.100.3"]


class Rec:
    def redirect(self, where, headers=None):
        self.to = where


Rec.one = adm.Admin.__dict__["one"]


def save(**form):
    r = Rec()
    adm.Admin.action(r, "doq-save", {k: [v] for k, v in form.items()})
    return r.to


check("saved from the settings page", not save(on="1", port="8853").startswith("settings?m=!")
      and adm.setting("doq_on") == "1" and adm.doq_door() == 8853)
card = adm.doq_card("p")
check("the card: a relay that has it, one that has not yet, one with no name",
      "quic://a.example.com:8853" in card and "هنوز اعمال نشده" in card
      and "دامنه و گواهی ندارد" in card and "value='8853'" in card)
check("nobody else is given its port, and it can be saved again",
      adm.relay_port_taken(8853, "wg", "udp") == "DoQ" and adm.vpn_ports("udp").get(8853) == "DoQ"
      and adm.doq_port_problem(8853) == "")
check("a port that is taken, or not one, is refused and nothing changes",
      all(save(on="1", port=x).startswith("settings?m=!")
          for x in ("53", "443", "500", "5301", "20001", "0", "70000", "abc", str(adm.wg_port())))
      and adm.setting("doq_port") == "8853")
check("the box empty: off, and its port is free", not save(port="8853").startswith("settings?m=!")
      and adm.setting("doq_on") == "0" and adm.doq_door() == 0)
asrc = read("templates/smartdns-admin")
check("on the settings page, for who may change settings",
      "out.append(doq_card(p))" in asrc and '"doq-save": "settings"' in asrc)

print("the bot")
bot = read("examples/telegram-bot/bot.py")
check("in the account's DNS and in each server's lines",
      'if doh.get("doq"):' in bot and 'if s.get("doq"):' in bot)

print("the machine")
nft = read("templates/nftables-smartdns.conf")
check("billed like DoT: UDP 853 in both directions",
      "ip saddr @allowed udp dport 853 update @up" in nft
      and "ip daddr @allowed udp sport 853 update @down" in nft)
admin = read("templates/smartdns-admin")
check("UDP 853 kept from a relay's tunnels", '1701: "L2TP", 853: "DoQ"' in admin)
logic = read("tools/installer-logic.sh")
check("the installer adds python3-aioquic on a relay, and goes on without it",
      "apt-get install -y -qq python3-aioquic" in logic
      and "DNS over QUIC stays off; DoH and DoT work as before" in logic)
check("  and uninstall can take it away", "xl2tpd python3-aioquic unbound \\\n" in logic)

print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
