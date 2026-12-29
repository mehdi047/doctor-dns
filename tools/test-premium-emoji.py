#!/usr/bin/env python3
"""Premium emoji in the bot, and the admin's panel in it.

What has to hold: each emoji the bot knows becomes its premium one in a
message - the text otherwise escaped as Telegram's HTML, the ordinary emoji
kept underneath - and a button's leading emoji becomes its icon, with the
words alone on it; a press of such a keyboard button still finds its way;
a refusal over the emoji turns them off and the message still goes; the
admin panel can switch them off; an admin gets a panel message with the
day's figures and buttons for what is waiting.
"""
import importlib.machinery
import importlib.util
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


def load(name, rel):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, rel)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bot = load("bot", "examples/telegram-bot/bot.py")
bot.log = lambda *a: None

print("in a message")
out = bot.premium_html("🛒 خرید <b> & ⛔ تمام")
check("a known emoji becomes its premium one, the ordinary one inside",
      '<tg-emoji emoji-id="5258024802010026053">🛒</tg-emoji>' in out)
check("  with or without the variation selector",
      '<tg-emoji emoji-id="5350470691701407492">⛔</tg-emoji>' in out
      and "5350470691701407492" in bot.premium_html("⛔️"))
check("  the rest escaped, so nothing in it is taken as markup", "&lt;b&gt; &amp;" in out)
check("  a keycap is one emoji", bot.premium_html("1️⃣").count("<tg-emoji") == 1)
check("  an emoji it does not know is left alone", bot.premium_html("📡 DNS") == "📡 DNS")

print("on buttons")
m = bot.premium_markup({"keyboard": [[bot.B_ACCOUNT, "انصراف"]], "resize_keyboard": True})
b = m["keyboard"][0][0]
check("a keyboard button's emoji becomes its icon, the words alone on it",
      b == {"text": "حساب من", "icon_custom_emoji_id": "5231200819986047254"}
      and m["keyboard"][0][1] == "انصراف" and m["resize_keyboard"])
m = bot.premium_markup({"inline_keyboard": [[{"text": "✅ تأیید", "callback_data": "ok:1"}]]})
check("  and an inline one keeps its data",
      m["inline_keyboard"][0][0] == {"text": "تأیید", "callback_data": "ok:1",
                                     "icon_custom_emoji_id": "5987885383646451415"})
m = bot.premium_markup({"inline_keyboard": [[{"text": "❌ لغو", "callback_data": "cancel",
                                               "style": "danger"},
                                              {"text": "📝 کپی", "copy_text": {"text": "1"}}]]})
check("  its colour and what it copies kept",
      m["inline_keyboard"][0][0]["style"] == "danger"
      and m["inline_keyboard"][0][1]["copy_text"] == {"text": "1"})
check("the card number read out of the payment text, Persian digits and groups too",
      bot.card_number("کارت ۱۲۳۴-۵۶۷۸-۹۰۱۲-۳۴۵۶ به نام") == "1234567890123456"
      and bot.card_number("1234 5678 9012 3456") == "1234567890123456"
      and bot.card_number("شبا IR12 0000") == "")
check("  a button that is only an emoji keeps it as its words",
      bot.premium_split("✅") == ("✅", None))

print("sending")
sent = []


class Tg(bot.Telegram):
    def __init__(self, refuse=None):
        self.premium = True
        self.refuse = refuse

    def call(self, method, http_timeout=30, **params):
        sent.append(params)
        if self.refuse and params.get("parse_mode"):
            raise RuntimeError("telegram sendMessage: " + self.refuse)
        return {}


tg = Tg()
tg.send(1, "✅ شد", {"keyboard": [[bot.B_BUY]]})
check("a message goes as HTML with premium emoji and icons",
      sent[-1]["parse_mode"] == "HTML" and "tg-emoji" in sent[-1]["text"]
      and sent[-1]["reply_markup"]["keyboard"][0][0]["icon_custom_emoji_id"])
tg = Tg("Bad Request: can't parse entities: custom emoji")
sent.clear()
tg.send(1, "✅ شد")
check("refused over the emoji: sent plain, and plain from then on",
      len(sent) == 2 and "parse_mode" not in sent[1] and sent[1]["text"] == "✅ شد"
      and tg.premium is False)
tg = Tg("Forbidden: bot was blocked by the user")
try:
    tg.send(1, "✅")
    raised = False
except RuntimeError:
    raised = True
check("  refused for another reason: that is not hidden", raised and tg.premium)
check("on unless the panel switched it off",
      bot.settings({"BOT_TOKEN": "t", "API_URL": "u", "API_KEY": "k"})["premium"]
      and not bot.settings({"BOT_TOKEN": "t", "API_URL": "u", "API_KEY": "k",
                            "PREMIUM_EMOJI": "0"})["premium"])
asrc = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
check("  which its bot page writes", '"PREMIUM_EMOJI": "0" if one("premium") == "0" else "1"'
      in asrc and "name='premium'" in asrc)

print("the keyboard's presses, and the admin's panel")


class Panel:
    def call(self, method, path, body=None):
        if path == "/admin/stats":
            return {"users": 40, "by_status": {"active": 26}, "new_today": 3,
                    "receipts_pending": 2, "approved_today": 5, "income_today": 450000,
                    "income_7d": 2100000, "tickets_open": 1, "trials_today": 4}
        return {}


said = []
b = bot.Bot({"admins": {7}, "lang": "fa", "pay": "", "support": "", "channel": ""},
            panel=Panel(), telegram=type("T", (), {"send": lambda s, c, t, m=None:
                                                   said.append((c, t, m))})())
check("a press of an iconed button finds its way back",
      b.back.get("حساب من") == bot.B_ACCOUNT and b.back.get("پنل مدیریت") == bot.B_ADMIN)
b.admin_menu(7)
chat, text, markup = said[-1]
datas = [x["callback_data"] for row in markup["inline_keyboard"] for x in row]
check("the admin's panel: the day's figures, and buttons for what waits",
      "پنل مدیریت" in text and "کاربرها: 40" in text and "رسید در انتظار: 2" in text
      and datas == ["adm:receipts", "adm:stats", "adm:vpn", "adm:menu"])
b.say(7, "x", bot.MENU)
b.say(8, "x", bot.MENU)
check("  an admin's keyboard has the way to it, a customer's does not",
      said[-2][2] is bot.ADMIN_MENU and said[-1][2] is bot.MENU
      and bot.B_ADMIN in sum(bot.ADMIN_MENU["keyboard"], []))

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
