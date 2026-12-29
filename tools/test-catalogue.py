#!/usr/bin/env python3
"""The routed catalogue stays one list, with no name in two places.

domains/domains.txt is what a relay routes when it has no panel to ask, and
domains/services.json is what the panel shows and routes per template. They
have to say the same thing, or a relay on its own and a relay with a panel
route different names. Every group that is on by default belongs in both;
an opt-in group in neither list's default.

The list grew by several hundred names at once (the sanctioned-domain lists),
and a list that size hides mistakes a short one would show: a name filed under
two services, a routed name that is also one the relay must never route, or a
parent that swallows a child someone carefully split out. These checks keep
it honest as it grows.
"""
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


cat = json.loads(read("domains/services.json"))
listed = read("domains/domains.txt").split()

routed, optin, where = set(), set(), {}
dups = []
for svc in cat["services"]:
    for g in svc["groups"]:
        for d in g["domains"]:
            here = svc["key"] + "/" + g["key"]
            if d in where:
                dups.append((d, where[d], here))
            where[d] = here
            (optin if g.get("opt_in") or svc["key"] == "bypass" else routed).add(d)

check("no name is filed under two groups", not dups, str(dups[:3]))
check("domains.txt holds no name twice", len(listed) == len(set(listed)),
      str(len(listed) - len(set(listed))))
check("domains.txt is the default groups, exactly",
      set(listed) == routed,
      "missing %s, extra %s" % (sorted(routed - set(listed))[:3],
                                sorted(set(listed) - routed)[:3]))
check("domains.txt stays sorted", listed == sorted(listed))

name = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
bad = [d for d in routed | optin if not name.match(d)]
check("every name is a plain lower-case hostname", not bad, str(bad[:3]))


def under(d, parent):
    return d == parent or d.endswith("." + parent)


never = set(re.findall(r"^server=/([^/]+)/#", read("common/bypass.conf"), re.M))
# A name the same as one that must stay direct can never be right. A name
# under one is a carve-out - Call of Duty's HTTPS hosts under Demonware,
# PlayStation's package hosts under np.dl - and the games have them on
# purpose, each found by testing. Nothing outside the games is meant to.
direct = never | optin
same = sorted(routed & direct)
check("no routed name is also one that must stay direct", not same, str(same[:3]))
section = {}
for svc in cat["services"]:
    for g in svc["groups"]:
        section[svc["key"] + "/" + g["key"]] = svc.get("section")
clash = sorted(d for d in routed - direct for b in direct
               if under(d, b) and section[where[d]] != "games")
check("and none outside the games sits under one", not clash, str(clash[:3]))

print("the sanctioned-domain additions")
for d, grp in (("deepl.com", "otherai/main"), ("cpanel.net", "hosting/main"),
               ("api.wordpress.org", None), ("wordpress.org", "wordpress/main"),
               ("jetbrains.ai", "jetbrains/main"), ("mikrotik.com", "hardware/network"),
               ("snapcraftcontent.com", "linux/download"),
               ("dropboxusercontent.com", "storage/main")):
    if grp is None:
        check("%s is covered by a routed parent" % d,
              any(under(d, r) for r in routed))
    else:
        check("%s is in %s" % (d, grp), where.get(d) == grp, str(where.get(d)))

too_broad = ("amazonaws.com", "microsoft.com", "google.com", "youtube.com",
             "facebook.com", "instagram.com", "whatsapp.com", "fastly.com",
             "akamaized.net", "jsdelivr.net", "firebaseio.com", "live.com")
taken = [d for d in too_broad if d in routed]
check("the whole-platform parents were left out on purpose", not taken, str(taken))

# A whole CDN filed under one service takes other services' downloads along:
# edgesuite.net sat under the Xbox's store, so its game downloads - which go
# by assets1.xboxlive.com.edgesuite.net too - used the relay with the
# downloads tick off.
cdns = ("edgesuite.net", "edgekey.net", "akamai.net", "akamaiedge.net", "akamaihd.net",
        "akamaized.net", "akadns.net", "trafficmanager.net", "azureedge.net", "fastly.net",
        "fastlylb.net", "llnwd.net", "delivery.microsoft.com", "globalcdn.co")
whole = [(d, where[d]) for d in cdns if d in routed]
check("no service holds a whole CDN, other services' downloads and all", not whole, str(whole))
for d in [x for s in cat["services"] for g in s["groups"] if g.get("section") == "downloads"
          for x in g["domains"]]:
    alias = [r for r in routed if any(under("%s.%s" % (d, c), r) for c in cdns)]
    if alias:
        check("%s is routed by no name of its CDN's" % d, False, str(alias))
check("the Xbox home's collections are in", where.get("collections.dds.microsoft.com") == "xbox/online")
# Direct, Microsoft saw an Iranian address at sign-in: a region error, before
# the console had asked for anything of the Xbox's own.
signin = ("login.live.com", "account.live.com", "signup.live.com", "logincdn.msftauth.net")
check("and so is its sign-in", all(where.get(d) == "xbox/online" for d in signin),
      str([where.get(d) for d in signin]))

groups = {s["key"]: s for s in cat["services"]}
heavy = [("linux", "download"), ("storage", "main")]
light = [k for k, g in heavy
         if [x.get("section") for x in groups.get(k, {"groups": []})["groups"]
             if x["key"] == g] != ["downloads"]]
check("the heavy new groups sit under downloads, where they can be turned off",
      not light, str(light))

i18n = json.loads(read("domains/i18n-en.json"))
labels = {g["label"] for s in cat["services"] for g in s["groups"]
          if re.search(r"[\u0600-\u06ff]", g["label"])}
untranslated = sorted(l for l in labels if l not in i18n)
check("every Persian group label has its English", not untranslated,
      str(untranslated[:3]))

if fails:
    print("\n%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("\nall ok")
