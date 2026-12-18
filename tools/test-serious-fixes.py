#!/usr/bin/env python3
"""The ten serious problems found in the 0.11.0 review, each held to its fix.

1. An admin's own change-password form (fields "current" and "new") is never
   written to the journal.
2. Sealed WireGuard and OpenVPN keys count as sealed data, so a lost db.key is
   never quietly replaced while they exist.
3. The password re-check is throttled before the password is looked at, so
   the right guess is held up as well.
4. The sample bot refuses every webhook when it has no secret.
5. nginx never puts the decoded $uri in a redirect.
6. `smartdns-acl enforce on` flushes and refills the gate in one nft file.
7. A sync answer without a list of addresses leaves the allowlist alone.
8. register_ip is one transaction, and never takes a config's own address.
9. The installer survives a failed `smartdns-acl save`, keeps a relay opened
   by hand open, and retries the full-chain check while a tunnel comes up.
10. marketingplatform.google.com is spelled right.
"""
import contextlib
import hashlib
import hmac
import importlib.machinery
import importlib.util
import io
import os
import re
import sys
import tempfile
import threading
import time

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


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


panel = load("templates/smartdns-panel", "panel")
admin = load("templates/smartdns-admin", "admin")
sync = load("templates/smartdns-sync", "sync")
bot = load("examples/telegram-bot/bot.py", "bot")
for m in (panel, admin, sync):
    m.log = lambda *a, **k: None
panel.print = lambda *a, **k: None
quiet = contextlib.redirect_stdout(io.StringIO())

tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))

print("1. the admin's own change-password form")
line = admin.describe({"current": ["old-secret-1"], "new": ["new-secret-2"]})
check("neither password reaches the journal",
      "old-secret-1" not in line and "new-secret-2" not in line, line)
check("both fields are still named, as ***",
      "current=***" in line and "new=***" in line, line)
check("a field that only contains the word is not hidden for it",
      "renew=7" in admin.describe({"renew": ["7"]}))

print("2. sealed keys count as sealed")
if panel.libcrypto() is not None:
    panel.KEY_FILE = os.path.join(tmp, "db.key")
    panel.SEALED_CHECK[:] = [lambda: panel.count_sealed(store.db)]
    check("a key is made while nothing is sealed", panel.db_key() is not None)
    store.create_web_user("wguser", "کاربر", "password-123")
    uid = store.user_by_username("wguser")["id"]
    store.run("INSERT INTO wg_devices (user_id, relay, address, public_key, private_key,"
              " created_at) VALUES (?, 'r', '10.66.0.9', 'pub', ?, 'x')",
              (uid, panel.seal(b"private-key")))
    check("a sealed WireGuard key is counted", panel.count_sealed(store.db) == 1,
          panel.count_sealed(store.db))
    os.remove(panel.KEY_FILE)
    check("with it sealed and the key file gone, no new key is made",
          panel.db_key() is None and not os.path.exists(panel.KEY_FILE))
    check("the admin panel counts the same columns",
          set(admin.SEALED_KEYS) == set(panel.SEALED_KEYS)
          and ("wg_devices", "private_key") in admin.SEALED_KEYS
          and ("ovpn_devices", "private_key") in admin.SEALED_KEYS)
else:
    print("  skip (no libcrypto here)")

print("3. the password re-check is throttled first")
store.create_web_user("victim", "قربانی", "right-password")
victim = store.user_by_username("victim")
panel.THROTTLE = panel.Throttle()
for _ in range(8):
    panel.password_again(victim, "wrong-guess")
held = panel.password_again(victim, "right-password")
check("after eight wrong guesses the right one is held up too",
      held is not None and held.get("error") == "slow_down", held)
panel.THROTTLE = panel.Throttle()
check("and before them it passes", panel.password_again(victim, "right-password") is None)

print("4. the bot with no webhook secret")
body = b'{"event":"ping"}'
stamp = int(time.time())


def sign(key):
    return "t=%d,v1=%s" % (stamp, hmac.new(key, ("%d." % stamp).encode() + body,
                                           hashlib.sha256).hexdigest())


check("a message signed with an empty key is refused", not bot.signed("", sign(b""), body))
check("a properly signed one still passes", bot.signed("s3cret", sign(b"s3cret"), body))

print("5. nginx redirects")
for conf in ("templates/relay-nginx.conf", "templates/exit-nginx.conf"):
    text = read(conf)
    check("%s: no redirect carries the decoded $uri" % conf,
          not re.search(r"return\s+30\d[^;]*\$uri\b", text))
    check("%s: the token is taken by a strict pattern" % conf,
          '"~^/dns-query/(?<doh_t>[A-Za-z0-9_-]{1,64})$"' in text)

print("6. enforce on is one nft transaction")
acl = read("templates/smartdns-acl")
on = acl.split("    on)", 1)[1].split("    off)", 1)[0]
check("the gate is flushed inside the file nft applies",
      "printf 'flush chain %s gate\\n'" in on and "nft flush chain" not in on)
check("a refused file leaves the old rules and the old file",
      'rm -f "$live" "$new"' in on and 'mv -f "$new" "$ENFORCE"' in on)

print("7. a sync answer with no list of addresses")


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.returncode, self.stderr = out, rc, ""


acl_calls = []
for name in ("save_template_names", "save_user_names", "apply_speeds", "close_relay_when_ready",
             "dns_seen", "apply_upstream", "apply_custom_domains", "maybe_check_forwards",
             "write_doh_state", "apply_gate_dns", "follow_public"):
    setattr(sync, name, lambda *a, **k: False)
sync.apply_profiles = lambda *a, **k: {}
sync.current_state = lambda: [{"ip": "203.0.113.5", "up": 0, "down": 0, "total": 0},
                              {"ip": "203.0.113.6", "up": 0, "down": 0, "total": 0}]
sync.acl = lambda *a: acl_calls.append(a) or R()
sync.HEALTH = type("H", (), {"sample": staticmethod(lambda: {})})()
sync.CFG = dict(getattr(sync, "CFG", None) or {}, SELF_IP="198.51.100.1")
for answer in ({}, {"allowed": None}):
    acl_calls.clear()
    sync.post = lambda path, payload, a=answer: dict(a)
    raised = ""
    try:
        with quiet:
            sync.sync_once()
    except Exception as e:
        raised = "%s: %s" % (type(e).__name__, e)
    check("%r: nobody is taken off the relay" % (answer,),
          not any(c[0] == "del" for c in acl_calls), acl_calls)
    check("%r: the cycle fails, for that reason" % (answer,),
          "no list of allowed addresses" in raised, raised)
acl_calls.clear()
sync.post = lambda path, payload: {"allowed": [{"ip": "203.0.113.5", "name": "u1"}]}
with quiet:
    sync.sync_once()
check("a real list still takes off whoever is not on it",
      [c for c in acl_calls if c[0] in ("add", "del")] == [("del", "203.0.113.6")], acl_calls)

print("8. register_ip")
store.create_web_user("alice", "آلیس", "password-123")
store.create_web_user("bob", "باب", "password-123")
alice = store.user_by_username("alice")["id"]
bob = store.user_by_username("bob")["id"]
results = []
barrier = threading.Barrier(2)


def claim(uid):
    barrier.wait()
    results.append((uid, panel.register_ip(store, uid, "203.0.113.50")))


threads = [threading.Thread(target=claim, args=(u,)) for u in (alice, bob)]
for t in threads:
    t.start()
for t in threads:
    t.join()
owners = store.q("SELECT user_id FROM ips WHERE ip = '203.0.113.50'")
won = [u for u, r in results if r.get("ok")]
check("two customers at once: exactly one gets the address", len(won) == 1, results)
check("and keeps it", len(owners) == 1 and won and owners[0]["user_id"] == won[0],
      [dict(o) for o in owners])
store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (?, '10.66.0.20', 'x', 1)", (alice,))
res = panel.register_ip(store, alice, "10.66.0.20")
row = store.one("SELECT wg FROM ips WHERE ip = '10.66.0.20'")
check("a config's own address is refused", not res.get("ok") and res.get("error") == "ip_config", res)
check("and stays a config's address", row is not None and row["wg"] == 1)
check("registering one's own address again is fine",
      bool(won) and panel.register_ip(store, won[0], "203.0.113.50").get("ok"))

print("9. the installer")
inst = read("tools/installer-logic.sh")
check("a failed acl save cannot end the install",
      "{ [ -x /usr/local/bin/smartdns-acl ] && /usr/local/bin/smartdns-acl save 2>/dev/null; } || true"
      in inst)
check("a relay opened by hand stays open on a re-run",
      '[ -f /etc/smart-dns/enforce-off ] && [ "${ENFORCE:-}" != yes ]' in inst
      and "LEFT_OPEN=/etc/smart-dns/enforce-off" in acl
      and ': > "$LEFT_OPEN"' in acl and 'rm -f "$LEFT_OPEN"' in acl)
chain = inst.split('chain=""', 1)[1].split('check "a site loads through the full chain"', 1)[0]
check("the full-chain check is retried while a tunnel comes up",
      "for i in $(seq 1 20)" in chain and ("backpack" in chain or "tunnel_on" in chain))

print("10. the domain list")
for f in ("domains/domains.txt", "domains/services.json"):
    text = read(f)
    check("%s: spelled marketingplatform" % f,
          "marketingplantform" not in text and "marketingplatform.google.com" in text)

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
