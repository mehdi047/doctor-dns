"""Render sample admin and user pages to static HTML for a visual check."""
import importlib.machinery
import importlib.util
import sys
import types

root, out = sys.argv[1], sys.argv[2]
for m in ("fcntl", "pwd", "grp", "resource", "termios"):
    sys.modules.setdefault(m, types.ModuleType(m))


def load(name, rel):
    loader = importlib.machinery.SourceFileLoader(name, root + "/" + rel)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


sync = load("sync_mod", "templates/smartdns-sync")
admin = load("admin_mod", "templates/smartdns-admin")

user_inner = """<h1>حساب شما</h1><div class="sub">آخرین به‌روزرسانی: همین الان</div>
<div class="msg good">آدرس شما ثبت شد.</div>
<div class="row"><span class="k">آدرس</span><span class="v"><code>5.120.33.7</code></span></div>
<div class="row"><span class="k">باقی‌مانده</span><span class="v">۳۴ گیگ از ۵۰</span></div>
<div class="bar"><i style="width:68%"></i></div>
<div class="tiles"><div class="tile"><span class="k">امروز</span><span class="v">۱٫۲ GB</span><small>دانلود</small></div>
<div class="tile"><span class="k">این ماه</span><span class="v">۱۶ GB</span><small>دانلود</small></div></div>
<form onsubmit="return false"><label>آدرس جدید</label><input placeholder="1.2.3.4">
<button>ثبت آدرس</button></form><a class="btn ghost" href="#">خروج</a>"""
from datetime import datetime, timedelta, timezone
_now = datetime.now(timezone.utc)
_ips = {"devices": 3, "ip_list": [
    {"ip": "5.120.33.7", "dns_seen_at": (_now - timedelta(seconds=40)).isoformat()},
    {"ip": "2.180.14.92", "dns_seen_at": (_now - timedelta(minutes=4)).isoformat()},
    {"ip": "91.98.120.5", "dns_seen_at": (_now - timedelta(hours=5)).isoformat()}]}
user_inner = user_inner.replace('<div class="tiles">',
                                sync.connected_ips_box(_ips, "5.120.33.7") + '<div class="tiles">', 1)
sync.is_single = lambda: False
sync.brand = lambda: "doctor dns"
open(out + "/user.html", "w", encoding="utf-8").write(sync.polish_html(sync.user_page(user_inner)))

admin.font_face = lambda base: ""
body = """<div class="msg good">تغییرات ذخیره شد.</div><div class="msg err">این آدرس مال حساب دیگری است.</div>
<div class="card"><h2>وضعیت</h2><div class="grid">
<div class="stat"><div class="n">۱۲۴</div><div class="l">کاربر فعال</div><div class="bar"><i style="width:62%"></i></div></div>
<div class="stat"><div class="n">۳٫۴ TB</div><div class="l">مصرف این ماه</div><div class="bar"><i class="warn" style="width:84%"></i></div></div>
<div class="stat"><div class="n">۲</div><div class="l">نود</div><div class="bar"><i style="width:30%"></i></div></div></div></div>
<div class="card wide"><h2>کاربران</h2><table class="users"><tr><th>نام کاربری</th><th>آی‌پی</th><th>سهمیه GB</th><th>سرعت Mb</th><th>روز</th><th>قالب</th><th>وضعیت</th><th></th></tr>
<tr><td class="who"><span class="dot on"></span><code>aliiii</code>COPYBTN<small>client-4536</small></td><td><code>5.119.80.62</code></td>
<td>STEP_Q</td><td>STEP_S</td><td>STEP_D</td><td><select><option>کامل</option></select></td>
<td><span class="pill warn">در انتظار پلن</span></td>
<td class="acts"><button>ثبت</button><button class="del">مسدود کن</button><details class="more"><summary>⋯</summary></details></td></tr></table></div>
<div class="card"><h2>تنظیمات</h2><div class="f"><label>نام سرویس</label><input value="Doctor DNS"></div>
<div class="f"><label><input type="checkbox" checked> فعال</label></div>
<div class="f"><label><input type="checkbox"> DNS عمومی</label></div><div class="row"><button>اعمال تغییرات</button>
<button class="ghost">انصراف</button><a class="dl" href="#">دانلود بکاپ</a></div></div>"""
_link = "https://dns.example.com/dns-query/AbCdEf123456"
body = (body.replace("COPYBTN", "<button type='button' class='copy-sub' data-copy='%s'>%s<span>لینک ساب</span></button>"
                     % (_link, admin.svg_icon("copy")))
        .replace("STEP_Q", admin.stepper("<input name='quota_gb' value='0' size='3'>", 5))
        .replace("STEP_S", admin.stepper("<input name='speed_mb' value='0' size='3'>", 1))
        .replace("STEP_D", admin.stepper("<input name='days' size='5' placeholder='بی‌نهایت'>", 1)))
open(out + "/user-login.html", "w", encoding="utf-8").write(
    sync.polish_html(sync.user_page(sync.login_form())))
admin.tickets_waiting = lambda: 3
admin.page_allowed = lambda path: True
admin.one_server = lambda: False
admin.is_owner = lambda: False
admin.REQ = types.SimpleNamespace()
page = admin.page("خانه", body, {"ADMIN_PATH": "x"}, "")
open(out + "/admin.html", "w", encoding="utf-8").write(admin.polish_html(page))
open(out + "/login.html", "w", encoding="utf-8").write(
    admin.polish_html(admin.login_page({"ADMIN_PATH": "x"}, error=None)))
print("ok")
