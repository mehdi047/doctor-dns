#!/usr/bin/env python3
"""Call of Duty through the service.

What has to hold: Demonware - Call of Duty's network layer, whose lobby and
STUN are not on 443 - resolves directly, on the main resolver and in every
template, never routed: routed, MW III and Warzone stop at "Networking failed
to start" (HUENEME - NEGEV). The one exception is its HTTPS object store, which
is on 443 and carries Warzone's texture streaming: a longer rule, so it is
routed while the login service next to it stays direct. cdn.callofduty.com is
plain HTTP, carried on port 80 by the exit. And `smartdns bypass` on a name
that is routed itself says it cannot work, rather than claiming it did.
"""
import json
import os
import sys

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


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


print("Demonware")
check("the main resolver asks for it directly",
      "server=/demonware.net/#" in read("common/bypass.conf").splitlines())
OBJECT_STORE = "objectstore-publishers-rex.prod.demonware.net"
# The game's content, asked for as it starts (seen 2026-12-21 on a PC): the
# same object store, on Google's cloud - direct, it answers Iran with nothing.
CONTENT_STORE = "objectstore-publishers-content-in-cloud-media-prod-rex.egcp.demonware.net"
LOGIN = "rex-steam-loginservice.prod.demonware.net"
listed = [l.strip() for l in read("domains/domains.txt").splitlines()]
COD_HTTPS = {"user-consent.prod.demonware.net", "objectstore-publishers-cod.prod.demonware.net",
        "objectstore-cloud-prod-rex.egcp.demonware.net", "rex-gvs.prod.demonware.net",
        OBJECT_STORE, CONTENT_STORE}
# Five Demonware names are plain HTTPS on 443 and answer Iran with 403 (#17):
# those are routed, as longer matches than the bypass; nothing else is.
check("only its HTTPS names are on the shared routed list",
      {l for l in listed if l == "demonware.net" or l.endswith(".demonware.net")} == COD_HTTPS)
services = json.loads(read("domains/services.json"))["services"]
routed = [d for s in services if s["key"] != "bypass" for g in s["groups"] for d in g["domains"]
          if d == "demonware.net" or d.endswith(".demonware.net")]
check("nor more of it in any service a template can route", set(routed) == COD_HTTPS, routed)
group = next(g for s in services if s["key"] == "bypass" for g in s["groups"]
             if g["key"] == "demonware")
check("every template bypasses it, the group being locked",
      group["domains"] == ["demonware.net"] and group.get("locked"))
cod = next(g for s in services for g in s["groups"] if "callofduty.com" in g["domains"])
check("while Call of Duty's sites and accounts stay routed",
      "activision.com" in cod["domains"] and "callofduty.com" in cod["domains"])
https = next(g for s in services if s["key"] == "blizzard" for g in s["groups"]
             if g["key"] == "cod-https")
check("the object store is its own group, routed by default and not locked",
      https["domains"] == [CONTENT_STORE, OBJECT_STORE] and not https.get("opt_in") and not https.get("locked"))
cod_game = next(g for g in json.loads(read("domains/games.json"))["games"] if g["key"] == "cod")
check("and ticking Call of Duty ticks it", "blizzard/cod-https" in cod_game["needs"])


def answered_by(name, rules):
    """What dnsmasq does with `name`: the longest rule that covers it wins."""
    best = None
    for rule in rules:
        kind, _, rest = rule.partition("=/")
        domain, _, target = rest.partition("/")
        if name == domain or name.endswith("." + domain):
            if best is None or len(domain) > len(best[0]):
                best = (domain, "direct" if target == "#" else "relay")
    return best and best[1]


rules = ["address=/%s/203.0.113.1" % d for d in listed] + [
    l.strip() for l in read("common/bypass.conf").splitlines() if l.startswith("server=/")]
check("the object store goes through the relay", answered_by(OBJECT_STORE, rules) == "relay"
      and answered_by(CONTENT_STORE, rules) == "relay")
check("the login service and the rest of Demonware stay direct",
      answered_by(LOGIN, rules) == "direct"
      and answered_by("lsg.prod.demonware.net", rules) == "direct")

print("the relay and the exit")
stream = read("templates/relay-nginx.conf")
stream = stream[stream.index("\nstream {"):]
check("the relay's stream maps take long names", "map_hash_bucket_size 256;" in stream.split("log_format")[0])
check("cdn.callofduty.com is carried on 80 by the exit",
      "cdn\\.callofduty\\.com" in read("templates/exit-nginx.conf").split("include /etc/nginx/smartdns-exit-http.conf;")[1].split("}")[0])

print("smartdns bypass")
cli = read("templates/smartdns")
check("a routed name is refused, with what to do instead",
      'elif grep -qxF "address=/$d/$IP" "$CONF"; then' in cli
      and "is routed itself" in cli)
body = cli[cli.index("  bypass)"):cli.index("  unbypass)")]
check("  and dnsmasq is restarted only when a bypass was added",
      '[ -n "$changed" ] || exit 0' in body and body.count("changed=1") == 1
      and body.index('[ -n "$changed" ] || exit 0') < body.index("systemctl restart dnsmasq"))

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
