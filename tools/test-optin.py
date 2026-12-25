#!/usr/bin/env python3
"""Opt-in groups: visible in the panel, routed by nobody until ticked.

Epic's game backend is the first of them. Routing it breaks Fortnite
matchmaking, so it belongs in the catalogue where an operator can see it and
decide - but a group that arrives already switched on has decided for them, in
the direction that breaks something.

The default template means "everything, now and later", so it has to be taught
this one exception. And the group has to be the very zones the main resolver
sends direct, whole: a name missing from it is routed for every template, and
Fortnite then never finds a server.
"""
import importlib.machinery
import importlib.util
import json
import re
import os
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + detail) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(
            mod, os.path.join(HERE, "..", "templates", name)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("smartdns-panel", "panel")
sync = load("smartdns-sync", "sync")

print("the catalogue that ships")
cat = json.load(open(os.path.join(HERE, "..", "domains", "services.json"),
                     encoding="utf-8"))["services"]
epic = next(s for s in cat if s["key"] == "epic")
check("Epic itself is the store and its downloads, not the game backend",
      [g["key"] for g in epic["groups"]] == ["main", "download"],
      str([g["key"] for g in epic["groups"]]))

# One home for everything the installer deliberately keeps out of the hijack.
# They were scattered before: Epic's backend was a group under Epic Games and
# the other six were in bypass.conf and nowhere an operator could see them.
byp = next(s for s in cat if s["key"] == "bypass")
groups = {g["key"]: g for g in byp["groups"]}
check("the bypass category has a group per thing kept out of the hijack",
      set(groups) == {"ea", "demonware", "wtm", "psn-stun", "playstation", "epic", "azure", "voice",
                      "steam", "rockstar", "enlisted"},
      str(set(groups)))
check("every one of them is opt-in",
      all(g.get("opt_in") is True for g in byp["groups"]))
check("and every one says why, in its own words",
      all(g.get("note") for g in byp["groups"]),
      str([g["key"] for g in byp["groups"] if not g.get("note")]))
check("the notes are not all the same sentence",
      len({g["note"] for g in byp["groups"]}) == len(byp["groups"]))

bypass_conf = open(os.path.join(HERE, "..", "common", "bypass.conf"),
                   encoding="utf-8").read()
catalogued = {d for g in byp["groups"] for d in g["domains"]}
# The parents in bypass.conf are wildcards; the Epic group names the leaf
# hosts under them, which is the same ground by a longer route.
loose = [re.findall(r"^server=/([^/]+)/", bypass_conf, re.M)]
absent = [d for d in sorted(set(loose[0]))
          if d not in catalogued
          and not any(x.endswith("." + d) for x in catalogued)]
check("every name in bypass.conf is reachable from the catalogue",
      not absent, str(absent))
# The other way round for the locked groups: the relay's main resolver -
# every customer on the default template - knows only bypass.conf, so a
# locked name missing there was routed after all (stun.playstation.net,
# which broke the PS5's NAT test, #27).
listed = set(loose[0])
unlisted = [d for g in byp["groups"] if g.get("locked") for d in g["domains"]
            if d not in listed]
check("every locked name is in bypass.conf, for the main resolver",
      not unlisted, str(unlisted))

zones = groups["epic"]["domains"]
check("Epic's group is the same zones the main resolver sends direct",
      sorted(zones) == sorted(d for d in listed if re.search(r"(^|\.)epicgames\.(com|dev)$", d)),
      str(zones))
# What a PS5 asked for on its way into a match. Any of these routed, or pinned
# to an address of our choosing, and it stays on "Finding server".
asked = ["account-public-service-prod.ol.epicgames.com", "party-service-prod.ol.epicgames.com",
         "account-public-service-prod.ak.epicgames.com",
         "fn-service-discovery-live-public.ogs.live.on.epicgames.com",
         "content-service.bfda.live.use1a.on.epicgames.com",
         "publickey-service-live.ecosec.on.epicgames.com",
         "followers-service-prod.social.live.on.epicgames.com",
         "global-profile-service.game-social.epicgames.com",
         "api.epicgames.dev", "connect.epicgames.dev"]
out_of = [a for a in asked if not any(a == z or a.endswith("." + z) for z in zones)]
check("and they cover every name the game asks for", not out_of, str(out_of))
check("whole, the site and the store too, as on the servers it was seen to work on",
      sorted(zones) == ["epicgames.com", "epicgames.dev"], str(zones))
routed = [d for s in cat if s["key"] != "bypass" for g in s["groups"] if not g.get("opt_in")
          for d in g["domains"]]
check("nothing under them is routed by default",
      not [d for d in routed if any(d == z or d.endswith("." + z) for z in zones)])
check("while Fortnite's and Unreal's own sites still are",
      {"fortnite.com", "unrealengine.com"} <= set(routed))
here = os.path.join(HERE, "..")
check("nothing pins an address any more",
      not os.path.exists(os.path.join(here, "templates", "epic-pin"))
      and "epic_pin" not in open(os.path.join(here, "templates", "smartdns-sync"),
                                 encoding="utf-8").read())
logic = open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()
check("and an upgrade takes the old pins off, timer first",
      0 < logic.find("disable --now epic-pin.timer")
      < logic.find("/etc/dnsmasq.d/epic-pins.conf\n        systemctl daemon-reload"))

print("no template routes it by accident")
tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
default = store.ensure_default_template(cat)["id"]

backend = set(groups["epic"]["domains"])
bypass = set(store.bypass_for(default, cat))
check("the default template does not route it",
      backend <= bypass, str(sorted(backend - bypass)[:2]))
check("but the default still routes everything else",
      "fortnite.com" not in bypass and "spotify.com" not in bypass,
      str(sorted(bypass - backend)[:3]))

cur = store.run("INSERT INTO templates (name, is_default, created_at)"
                " VALUES ('تازه', 0, ?)", (panel.now(),))
fresh = cur.lastrowid
for svc in cat:
    for g in svc["groups"]:
        store.run("INSERT INTO template_services (template_id, service_key,"
                  " group_key) VALUES (?, ?, ?)", (fresh, svc["key"], g["key"]))
store.run("DELETE FROM template_services WHERE template_id = ? AND"
          " service_key = 'bypass' AND group_key = 'epic'", (fresh,))
check("a template that ticked everything but this does not route it",
      backend <= set(store.bypass_for(fresh, cat)))

print("a template that does tick it, routes it")
store.run("INSERT INTO template_services (template_id, service_key, group_key)"
          " VALUES (?, 'bypass', 'epic')", (fresh,))
check("it is no longer bypassed",
      not (backend & set(store.bypass_for(fresh, cat))))

print("and the relay is told so, for exactly that template")
# A template only becomes a profile once somebody is actually on it - an
# unused template costs a resolver on every relay for nobody.
store.run("INSERT INTO users (phone, first_name, created_at, template_id)"
          " VALUES ('09120000001', 'کاربر', ?, ?)", (panel.now(), fresh))
store.run("INSERT INTO ips (user_id, ip, added_at)"
          " VALUES ((SELECT id FROM users WHERE phone='09120000001'),"
          " '198.51.100.5', ?)", (panel.now(),))
by_ip, profiles = store.profiles(cat, default)
check("the ticking template bypasses none of it",
      not (backend & set(profiles[str(fresh)]["bypass"])))

store.run("DELETE FROM template_services WHERE template_id = ? AND"
          " service_key = 'bypass' AND group_key = 'epic'", (fresh,))
_, profiles = store.profiles(cat, default)
check("a template that has not ticked it bypasses all of it",
      backend <= set(profiles[str(fresh)]["bypass"]))

print("a template made in the panel does not tick it either")
adm_spec = importlib.util.spec_from_loader(
    "admin", importlib.machinery.SourceFileLoader(
        "admin", os.path.join(HERE, "..", "templates", "smartdns-admin")))
admin = importlib.util.module_from_spec(adm_spec)
adm_spec.loader.exec_module(admin)
admin.STORE = admin.Store(os.path.join(tmp, "panel.db"))
admin.CATALOGUE = cat
admin.CFG = {"ADMIN_PATH": "p"}


class Rec:
    def __init__(self):
        self._headers_buffer = []
        self.sent = {}

    def send_response(self, code):
        self.sent["code"] = code

    def send_header(self, k, v):
        ("%s: %s\r\n" % (k, v)).encode("latin-1")
        self.sent[k] = v

    def end_headers(self):
        pass

    class _W:
        def write(self, b):
            pass
    wfile = _W()


for n in ("action", "redirect", "send", "templates",
          "template_editor"):
    setattr(Rec, n, getattr(admin.Admin, n))
Rec.one = staticmethod(admin.Admin.one)
Rec.path = "/p/templates"

Rec().action("template-new", {"name": ["از پنل"]})
made = store.one("SELECT id FROM templates WHERE name = 'از پنل'")
check("the template was created", made is not None)
ticks = store.template_groups(made["id"])
check("it ticked the ordinary groups", ("epic", "main") in ticks)
check("it did NOT tick the opt-in one", ("bypass", "epic") not in ticks,
      str(sorted(t for t in ticks if t[0] == "epic")))
check("so it does not route the backend",
      backend <= set(store.bypass_for(made["id"], cat)))

print("nor does the default template carry a tick nobody made")
check("the default has no opt-in row",
      ("bypass", "epic") not in store.template_groups(default))

print("and the editor draws the group the way it actually behaves")
# A tick on that page means "routed". An unticked group whose drawer is full
# of ticked domains says the opposite of the summary right beside it, which
# already reads 0 of 16 - and it is what made this look switched on.
rec = Rec()
rec.path = "/p/templates?t=%d" % made["id"]
html_out = rec.templates()


def drawer(page, first_domain):
    """The <details> block the given domain sits in."""
    i = page.index(first_domain)
    start = page.rindex("<details", 0, i)
    return page[start:page.index("</details>", i)]


back = drawer(html_out, "name='d' value='%s'" % sorted(backend)[0])
check("the opt-in group's own box is not ticked",
      "name='g' value='bypass.epic' checked" not in back and
      "value='bypass.epic'" in back)
check("and none of its domains are ticked either",
      back.count("name='d'") == len(backend) and " checked" not in back,
      "%d of %d ticked" % (back.count("checked"), len(backend)))

ordinary = drawer(html_out, "spotify.com")
check("while a routed group still shows its domains ticked",
      ordinary.count(" checked") == ordinary.count("name='d'") + 1,
      "%d ticks for %d domains" % (ordinary.count(" checked"),
                                   ordinary.count("name='d'")))

print("and saving a service with no domains named means all of them")
# What the form sends with the helper script blocked. Read as subtraction it
# would tick the service and route nothing; nobody means that.
Rec().action("template-save", {"id": [str(made["id"])], "g": ["spotify.main"]})
left = set(store.bypass_for(made["id"], cat))
check("spotify is routed, not bypassed", "spotify.com" not in left)
check("and every one of its domains is",
      not any(d in left for s in cat if s["key"] == "spotify"
              for g in s["groups"] for d in g["domains"]))
check("the rest of the catalogue went off with it",
      "epicgames.com" in left)

print("what each template decides is kept out of the shared mirror")
src = open(os.path.join(HERE, "..", "templates", "smartdns-sync"),
           encoding="utf-8").read()
mirror = src[src.index("def sync_base_dir"):]
mirror = mirror[:mirror.index("return changed")]
check("as it already does the custom domains", "CUSTOM_CONF" in mirror)
# The one that decides whether a tick on the new groups does anything at all.
# bypass.conf names those hosts exactly, and an exact name beats the rule that
# hijacks the parent - so while every profile reads that file, ticking the
# group in a template would change nothing and say nothing.
check("and now the bypass list too", "BYPASS_CONF" in mirror, mirror[:300])
check("which the main resolver still reads",
      'BYPASS_CONF = "/etc/dnsmasq.d/bypass.conf"' in src)

print("so ticking one of them really does route it")
ps = {d for g in byp["groups"] if g["key"] == "playstation" for d in g["domains"]}
ea = {d for g in byp["groups"] if g["key"] == "ea" for d in g["domains"]}
cur = store.run("INSERT INTO templates (name, is_default, created_at)"
                " VALUES ('کامل با PS', 0, ?)", (panel.now(),))
tid = cur.lastrowid
for svc in cat:
    for g in svc["groups"]:
        if not g.get("opt_in"):
            store.run("INSERT INTO template_services (template_id,"
                      " service_key, group_key) VALUES (?,?,?)",
                      (tid, svc["key"], g["key"]))
check("untouched, PlayStation's STUN hosts are bypassed",
      ps <= set(store.bypass_for(tid, cat)))
store.run("INSERT INTO template_services (template_id, service_key, group_key)"
          " VALUES (?, 'bypass', 'playstation')", (tid,))
left = set(store.bypass_for(tid, cat))
check("ticked, not one of them is", not (ps & left), str(sorted(ps & left)))
check("and they are routed instead", ps <= set(store.routed_for(tid, cat)))
check("while the other groups stay bypassed",
      {d for g in byp["groups"] if g["key"] != "playstation" for d in g["domains"]} <= left)

print("EA's game servers are locked: bypassed for every template, never a choice")
# They are not on 443, so routing them can only break EA's games - there is
# no route on which a tick would help. So the group is not drawn where it
# could be ticked, a tick that arrives anyway is not kept, and a tick already
# in the database from before is ignored.
check("the group is marked locked in the catalogue", groups["ea"].get("locked") is True)
check("and the other locked ones are Call of Duty's, War Thunder Mobile's, PlayStation's STUN and two logins",
      [g["key"] for g in byp["groups"] if g.get("locked")]
      == ["ea", "demonware", "wtm", "psn-stun", "rockstar", "enlisted"])
store.run("INSERT INTO template_services (template_id, service_key, group_key)"
          " VALUES (?, 'bypass', 'ea')", (tid,))
check("a tick already in the database does not route them",
      ea <= set(store.bypass_for(tid, cat)) and not (ea & set(store.routed_for(tid, cat))),
      str(sorted(ea & set(store.routed_for(tid, cat)))))
check("nor on the default template", ea <= set(store.bypass_for(default, cat)))
rec = Rec()
rec.path = "/p/templates?t=%d" % tid
page = rec.templates()
check("the template editor does not draw it",
      "value='bypass.ea'" not in page and "gosredirector.ea.com" not in page)
check("while the other opt-in groups are still there to decide",
      "value='bypass.playstation'" in page and "value='bypass.epic'" in page)
Rec().action("template-save", {"id": [str(tid)], "g": ["bypass.ea", "spotify.main"]})
check("a form that sends it anyway is not kept", ("bypass", "ea") not in store.template_groups(tid),
      str(sorted(store.template_groups(tid))))
check("and the rest of that form is", ("spotify", "main") in store.template_groups(tid))
check("so EA stays bypassed", ea <= set(store.bypass_for(tid, cat)))

print("the panel warns before somebody ticks it")
adm = open(os.path.join(HERE, "..", "templates", "smartdns-admin"),
           encoding="utf-8").read()
check("the editor marks opt-in groups", 'g.get("opt_in")' in adm)
check("and says what turning it on costs", "matchmaking" in adm)
check("the default template's page explains the exception",
      "پیش‌فرض خاموش" in adm)

shutil.rmtree(tmp, ignore_errors=True)
print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
