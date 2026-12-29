#!/usr/bin/env python3
"""The admin's own site: name, logo and HTML for the sales and sub pages.

What has to hold: nothing set is the panel's own pages, as before; set, the
panel hands the relays a bundle - with the plans on sale - and a version
that changes when any of it does; the relay fetches it only then, keeps it,
and draws the admin's HTML with every tag filled in, the values escaped
and an unknown tag left empty, their stylesheet in the head of their page
or of one made round it; the sub page shows its customer's figures, found
by the link's own token; the admin page keeps the templates within their
size, offers samples, the tags and a preview that runs in a sandbox.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []
for m in ("fcntl", "pwd", "grp", "resource", "termios"):
    sys.modules.setdefault(m, types.ModuleType(m))


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name, rel):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, rel)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tmp = tempfile.mkdtemp()
panel = load("panel", "templates/smartdns-panel")
panel.print = lambda *a, **k: None
sync = load("sync", "templates/smartdns-sync")
admin = load("admin", "templates/smartdns-admin")
db = os.path.join(tmp, "panel.db")
store = panel.Store(db)
admin.STORE = admin.Store(db)
admin.CFG = {"ADMIN_PATH": "p"}

print("on the panel")
check("nothing set: no bundle, no version - the panel's own pages",
      panel.site_bundle(store) is None and panel.site_version(store) == "")
store.set_setting("site_brand", "سرویس من")
store.set_setting("site_tpl_landing", "<h1>{{brand}}</h1>{{plans}}")
row = store.one("SELECT id FROM templates ORDER BY id LIMIT 1")
if not row:
    cols = [c["name"] for c in store.q("PRAGMA table_info(templates)")]
    store.run("INSERT INTO templates (name%s) VALUES ('کامل'%s)"
              % (", created_at" if "created_at" in cols else "",
                 ", '2026-01-01'" if "created_at" in cols else ""))
    row = store.one("SELECT id FROM templates ORDER BY id LIMIT 1")
tid = row["id"]
store.run("INSERT INTO plans (name, days, quota_bytes, price, template_id, active, is_trial,"
          " created_at) VALUES ('ماهانه', 30, 50000000000, 150000, ?, 1, 0, '2026-01-01')",
          (tid,))
bundle = panel.site_bundle(store)
v1 = panel.site_version(store)
check("set: the bundle, with the plans on sale, and a version",
      bundle["site_brand"] == "سرویس من" and bundle["plans"][0]["name"] == "ماهانه"
      and len(v1) == 16)
store.set_setting("site_css", "h1{color:red}")
check("  a version that changes when any of it does", panel.site_version(store) != v1)
store.run("UPDATE users SET doh_token = NULL")
uid = store.create_user(5, "ali", "علی")["id"]
store.run("UPDATE users SET doh_token = 'TokTokTok123', used_bytes = 5000000000,"
          " quota_bytes = 50000000000, status = 'active' WHERE id = ?", (uid,))
store.set_setting("relay_dns:198.51.100.7", "198.51.100.8")
store.set_setting("server_note:198.51.100.9", "برای بازی")
got = panel.sub_info(store, "TokTokTok123", ["198.51.100.7", "198.51.100.9"])
check("the sub page is told the DNS addresses this customer is given",
      got["dns"] == ["198.51.100.8", "198.51.100.9"]
      and got["servers"][1] == {"ip": "198.51.100.9", "note": "برای بازی", "n": 2, "proxy": None}, got)
check("the sub page's customer, by the link's own token",
      got["ok"] and "first_name" not in got and "username" not in got
      and got["quota_bytes"] == 50000000000
      and not panel.sub_info(store, "nope")["ok"] and not panel.sub_info(store, None)["ok"])
psrc = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
check("  both asked of the relay's own API, and the version in every sync",
      '"/site-bundle"' in psrc and '"/sub-info"' in psrc and '"site": site_version(' in psrc)

print("on the relay")
sync.SITE_FILE = os.path.join(tmp, "site.json")
sync.SITE.clear()
sync.CFG = {"PANEL_DOMAIN": "panel.example.com"}
asked = []
sync.post = lambda path, body: asked.append(path) or json.loads(json.dumps(
    panel.site_bundle(store)))
ver = panel.site_version(store)
sync.site_heard(ver)
sync.site_heard(ver)
check("fetched when the version changed, once", asked == ["/site-bundle"]
      and sync.site()["ver"] == ver and os.path.exists(sync.SITE_FILE))
sync.SITE.clear()
check("  and kept for a restart", sync.site()["site_brand"] == "سرویس من")
check("the name on its pages", sync.brand() == "سرویس من" and "سرویس من" in sync.brand_html())
page = sync.site_page("landing", sync.site_landing_values())
check("the admin's HTML, tags filled in, the stylesheet in a head made round it",
      "<h1>سرویس من</h1>" in page and "dd-plan-name'>ماهانه" in page
      and "<style>h1{color:red}</style></head>" in page and page.startswith("<!doctype html>"))
sync.SITE["site_tpl_landing"] = "<html><head><title>x</title></head><body>{{brand}}{{nope}}</body></html>"
sync.SITE["site_brand"] = "<script>x</script>"
page = sync.site_page("landing", sync.site_landing_values())
check("  their own <html> kept, the stylesheet put in its head; values escaped; "
      "an unknown tag empty",
      "<style>h1{color:red}</style></head>" in page and "&lt;script&gt;" in page
      and "{{nope}}" not in page and page.count("<html") == 1)
sync.SITE["site_css"] = "</style><script>alert(1)</script>"
check("  the stylesheet cannot close its own tag",
      "</style><script>" not in sync.site_page("landing", sync.site_landing_values()))
sync.doh_public_name = lambda: "dns.example.com"
vals = sync.site_sub_values({"doh_token": "TokTokTok123"}, "TokTokTok123",
                            dict(panel.sub_info(store, "TokTokTok123", ["198.51.100.7", "x"])))
check("a page of the admin's own has the main DNS, as a tag and in the ready box",
      vals["dns"] == "198.51.100.8" and "198.51.100.8" in vals["setup"])
check("the sub page: its address, its profile, and its customer's figures",
      vals["doh_url"] == "https://dns.example.com/dns-query/TokTokTok123"
      and vals["profile_url"].endswith(".mobileconfig") and "name" not in vals
      and "username" not in vals
      and vals["percent"] == "10" and vals["status"] == "فعال")
ssrc = open(os.path.join(ROOT, "templates", "smartdns-sync"), encoding="utf-8").read()
check("  drawn instead of the panel's when there is a template; the logo served safely",
      'self.send_site("sub", site_sub_values(info, token, user))' in ssrc
      and 'self.send_site("landing", site_landing_values())' in ssrc
      and "default-src 'none'" in ssrc and 'if path == "/site-logo":' in ssrc)
sync.site_heard("")
check("all of it cleared: the panel's own pages again",
      sync.site()["ver"] == "" and not os.path.exists(sync.SITE_FILE)
      and sync.brand() == "panel.example.com")

print("the admin page")
admin.put_setting("site_tpl_sub", "<p>{{used}} از {{quota}}</p>")
page = admin.site_admin_page("p")
check("the name and logo, the templates, samples, the tags and a preview",
      "action='/p/site-brand'" in page and "name='site_tpl_landing'" in page
      and "name='site_tpl_sub'" in page and "name='site_css'" in page
      and "data-sample='site_tpl_landing'" in page and "{{plans}}" in page
      and "{{days_left}}" in page and "site-preview?k=sub" in page)
check("  the preview fills the tags with sample figures",
      "۱۲٫۴ گیگابایت از ۵۰ گیگابایت" in admin.site_preview("sub"))
asrc = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("  and runs in a sandbox, apart from the panel",
      '"Content-Security-Policy": "sandbox allow-scripts"' in asrc)
check("on the menu, for the owner", '("site", "سایت و ساب")' in asrc
      and "site" not in admin.PAGE_SECTION)

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
