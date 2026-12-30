# API ربات — Bot API

این API برای وصل کردن یک ربات فروش تلگرام (مال خودتان یا کس دیگری) به پنل است: ثبت‌نام مشتری با آیدی تلگرام، دیدن حساب، ثبت آی‌پی، دیدن پلن‌ها، فرستادن رسید و تیکت پشتیبانی. تأیید رسید مثل همیشه با شماست، در صفحهٔ رسیدهای پنل ادمین؛ با تأیید، پلن خودکار روی حساب مشتری می‌نشیند و ربات در درخواست بعدی‌اش آن را می‌بیند.

*A door for a Telegram sales bot: open a customer by Telegram id, read their account, register their address, list plans, send a receipt, open and answer support tickets. Approving receipts stays in the admin panel. JSON over HTTPS, one key per bot.*

## راه‌اندازی

1. پنل ادمین → **API** → «کلید تازه». یک اسم بدهید و اگر آی‌پی سرور ربات ثابت است، آن را هم بنویسید تا کلید از جای دیگری کار نکند.
2. کلید (با `dd_` شروع می‌شود) **فقط همان یک بار** نشان داده می‌شود. آن را در تنظیمات ربات بگذارید.
3. آدرس API روی همان صفحه نوشته شده: `https://<دامنهٔ پنل>:8445/api/v1/`. اگر فایروال سرور یا دیتاسنتر دارید، پورت **8445** را باز کنید.

کلید به جای **همهٔ** مشتری‌ها کار می‌کند — ربات می‌گوید کدام مشتری، با آیدی تلگرامش — پس مثل رمز پنل از آن نگهداری کنید. اگر لو رفت، همان صفحه → «باطل کردن»؛ فوراً از کار می‌افتد.

گواهی همان گواهی پنل ادمین است (Let's Encrypt)، پس ربات می‌تواند مثل هر سایت دیگری گواهی را چک کند، و لازم نیست چک را خاموش کند.

## قواعد کلی

- هر درخواست سرآیند `Authorization: Bearer dd_...` دارد.
- بدنه‌ها JSON است، با `Content-Type: application/json`.
- هر جواب `ok` دارد. جواب ناموفق `error` (کدی برای ربات) و `message` (متن فارسی که می‌شود عیناً به مشتری نشان داد) هم دارد:

```json
{"ok": false, "error": "ip_taken", "message": "این آی‌پی به حساب دیگری ثبت شده است"}
```

- webhook تغییرمسیر (۳۰۲ و مانند آن) را دنبال نمی‌کند؛ آدرس نهایی را بدهید.
- سقف: ۳۰۰ درخواست در دقیقه برای هر کلید. بیشتر از آن `429` با سرآیند `Retry-After` می‌گیرد. ۲۰ کلید اشتباه از یک آدرس در ۵ دقیقه هم همین‌طور.
- حجم‌ها به بایت است و قیمت‌ها به تومان. `quota_bytes: 0` یعنی نامحدود — ولی فقط وقتی `status` برابر `active` است؛ حساب `pending` هم حجمش صفر است و هیچ چیز نمی‌گیرد. **همیشه اول `status` را نگاه کنید.**
- زمان‌ها ISO 8601 و UTC هستند، مثل `2026-10-21T17:52:55+00:00`.

### درخواست تکراری — `Idempotency-Key`

به هر `POST` و `PATCH` می‌شود سرآیند `Idempotency-Key` داد (حداکثر ۱۰۰ نویسه، مثلاً `receipt-<telegram_id>-<message_id>`). اگر همان درخواست با همان کلید دوباره برسد — ربات بعد از قطعی دوباره فرستاده، یا مشتری دو بار دکمه را زده — **همان جواب اول** برمی‌گردد (با سرآیند `Idempotent-Replayed: true`) و کار دوباره انجام نمی‌شود. همان کلید برای درخواستی متفاوت `422` می‌گیرد. جواب‌ها ۷ روز نگه داشته می‌شوند. اگر پنل درست وسط کار قطع شده باشد و معلوم نباشد انجام شده یا نه، تکرار آن `409` با `idempotency_unknown` می‌گیرد؛ اول وضعیت مشتری را ببینید و اگر انجام نشده با کلید تازه بفرستید.

برای رسیدها حتماً از آن استفاده کنید.

## دستورها

در مثال‌ها:

```sh
API=https://panel.example.com:8445/api/v1
KEY=dd_...
```

### `GET /` — امتحان کلید

```sh
curl -s -H "Authorization: Bearer $KEY" $API/
```
```json
{"ok": true, "version": "0.6.0"}
```

### `GET /plans` — پلن‌های در حال فروش

```sh
curl -s -H "Authorization: Bearer $KEY" $API/plans
```
```json
{"ok": true, "plans": [
  {"id": 1, "name": "گیمینگ ماهانه", "template": "بازی", "days": 30,
   "quota_bytes": 107374182400, "price": 200000, "speed_kbps": 0,
   "note": "فقط بازی‌ها و پلی‌استیشن",
   "games": ["والورانت", "فورتنایت", "کال آو دیوتی", "استیم"]},
  {"id": 2, "name": "کامل ماهانه", "template": "کامل", "days": 30,
   "quota_bytes": 0, "price": 500000, "speed_kbps": 0, "note": null,
   "games": ["والورانت", "فورتنایت", "..."]}
]}
```

به ترتیب قالب و بعد ارزان به گران. `quota_bytes: 0` یعنی حجم نامحدود. `speed_kbps: 0` یعنی بدون سقف سرعت.

کنار پلن‌ها `pay_text` (اطلاعات پرداخت)، `wallet_on` (شارژ کیف پول باز است یا نه) و `topup_min`/`topup_max` (کمترین و بیشترین مبلغ شارژ، تومان) هم می‌آید.

`games` اسم بازی‌هایی است که آن پلن پوشش می‌دهد — همان چیزی که مشتری می‌فهمد، به‌جای اسم سرویس‌ها. یک بازی وقتی در این فهرست می‌آید که **همهٔ** سرویس‌های لازمش در آن قالب روشن باشند (نیمِ والورانت، والورانت نیست). فهرست می‌تواند بلند باشد؛ در ربات چند تای اول را نشان بدهید و بقیه را بشمارید. اگر پنل قدیمی باشد این فیلد نیست، پس با `plan.get("games", [])` بخوانیدش.

### `POST /users` — ثبت‌نام (یا پیدا کردن) مشتری

```sh
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"telegram_id": 123456789, "name": "علی"}' $API/users
```

مشتری تازه `201` می‌گیرد، و اگر با این آیدی از قبل هست `200` — همان حساب، نه یک حساب دوم. پس لازم نیست ربات اول بپرسد هست یا نه؛ در `/start` همین را صدا بزنید.

اگر مشتری با لینک دعوت کسی آمده (`/start ref_<code>`)، کد را در `"ref": "<code>"` بفرستید. معرف فقط برای حسابی ثبت می‌شود که همین درخواست می‌سازد، و فقط وقتی ادمین «دعوت از دوستان» را روشن کرده باشد.

```json
{"ok": true, "created": true, "user": { ... }}
```

حساب تازه `pending` است و تا وقتی پلنی رویش ننشیند سرویس نمی‌گیرد.

### `GET /users/{telegram_id}` — حساب مشتری

```sh
curl -s -H "Authorization: Bearer $KEY" $API/users/123456789
```
```json
{"ok": true, "user": {
  "id": 7, "telegram_id": 123456789, "name": "علی", "username": "ali_gamer",
  "panel_url": "https://user.example.com/",
  "status": "active",
  "plan": {"id": 1, "name": "گیمینگ ماهانه"}, "template": "بازی",
  "unlimited": false, "quota_bytes": 107374182400, "used_bytes": 5368709120,
  "remaining_bytes": 102005473280, "speed_kbps": 0,
  "expires_at": "2026-10-21T17:52:55+00:00",
  "reserved": ["کامل ماهانه"], "reserve_done": null,
  "ips": ["5.120.1.2"], "max_ips": 1, "wallet": 0,
  "dns": ["203.0.113.4"],
  "doh": {"url": "https://user.example.com/dns-query/Xk3...", "dot_host": "user.example.com"},
  "tickets_answered": 0,
  "trial": null,
  "receipt_waiting": null
}}
```

`reserved` پلن‌هایی است که مشتری در حالی که پلن فعلی‌اش هنوز تمام نشده خریده: به ترتیب، هر کدام وقتی پلن قبلی (روز یا حجمش) تمام شد خودکار فعال می‌شود. `reserve_done` تا سه روز بعد از فعال شدن یکی از آن‌ها `{"plan": "...", "at": "..."}` است، وگرنه `null`.

| `status` | یعنی |
|---|---|
| `pending` | ثبت‌نام کرده، هنوز پلنی ندارد |
| `active` | سرویس دارد |
| `over_quota` | حجمش تمام شده |
| `expired` | مدتش تمام شده |
| `suspended` | ادمین مسدودش کرده |

- `dns` همان آدرسی است که مشتری باید در کنسول یا مودم به‌عنوان DNS بگذارد (آدرس رله‌ها).
- `doh` آدرس‌های DNS رمزگذاری‌شدهٔ خود مشتری: `url` برای DoH (آیفون، ویندوز، مرورگرها) و `dot_host` برای DoT («DNS خصوصی» اندروید). تا وقتی هیچ رله‌ای DoH روشن نکرده `null` است. مثل DNS معمولی فقط روی آی‌پی ثبت‌شده کار می‌کند؛ توکن داخل آدرس فقط می‌گوید قالب کدام مشتری را جواب بدهد. مخصوص همان مشتری است و نباید جای دیگری نشان داده شود.
- `receipt_waiting` اگر رسیدی منتظر تأیید باشد: `{"id", "created_at", "amount", "plan"}`.
- `wallet` موجودی کیف پول، تومان.
- `ref` لینک دعوت مشتری، تا وقتی ادمین «دعوت از دوستان» را روشن کرده (وگرنه `null`): `{"percent", "mode", "code", "bot_link", "web_link", "invited", "earned"}`. `mode` یکی از `every` (هر خرید) یا `first` (فقط اولین خرید). `bot_link` وقتی پنل آدرس ربات را می‌داند و `web_link` وقتی آدرس پنل مشتری را.
- مشتری ناشناس: `404` با `user_not_found`.

### `GET /users/{telegram_id}/usage` — مصرف مشتری

```sh
curl -s -H "Authorization: Bearer $KEY" $API/users/123456789/usage
```
```json
{"ok": true,
 "live": {"up_bps": 120000, "down_bps": 4800000, "at": "2026-09-24T21:35"},
 "week": {"up": 1200000000, "down": 38000000000},
 "last_week": {"up": 900000000, "down": 31000000000},
 "month": {"up": 4100000000, "down": 150000000000},
 "last_month": {"up": 0, "down": 0},
 "runs_out_days": 12, "expires": "2026-10-21",
 "quota": 107374182400, "used": 5368709120, "today": "2026-09-24",
 "days": [{"day": "2026-09-24", "up": 210000000, "down": 6100000000}],
 "hours": [{"hour": "2026-09-24T21:00", "up": 40000000, "down": 900000000}]}
```

روز و ساعت به وقت تهران. `days` تا ۶۰ روز و `hours` تا ۷ روز. `runs_out_days` یعنی با سرعت مصرف ۷ روز اخیر حجم چند روز دیگر تمام می‌شود (`null` برای نامحدود یا بی‌مصرف). `live` میانگین ۵ دقیقهٔ اخیر است، نه لحظه‌ای. مصرف به تفکیک سرویس اینجا نیست: آن را فقط خود مشتری در پنل وب می‌بیند. جواب یک `by_relay` هم دارد: مصرف ۳۰ روز اخیر به تفکیک رله، بیشترین اول — `{"ip", "label", "up", "down"}` (`label` همان توضیحی است که ادمین برای آن سرور نوشته، وگرنه «سرور ۱»).

### `POST /users/{telegram_id}/doh-reset` — آدرس DoH تازه

آدرس DoH شخصی مشتری را عوض می‌کند، برای وقتی که به دست کس دیگری افتاده. آدرس قبلی تا یک دقیقه بعد (همگام‌سازی بعدی رله) از کار می‌افتد. جواب همان `user` است با `doh` تازه.

### وایرگارد — `GET|POST /users/{telegram_id}/wg`، `GET /users/{telegram_id}/wg/all`، `GET|DELETE /users/{telegram_id}/wg/{id}`

وایرگارد کنار DNS: گوشی مشتری با برنامهٔ WireGuard فقط به رله وصل می‌شود و از راه آن فقط سرویس‌هایی که این سرویس باز می‌کند؛ VPN نیست. برای هر سرور یک کانفیگ، مثل یک آدرس DNS برای هر سرور، هر چند دستگاه هم که پلن داشته باشد؛ اگر ادمین تیک «فقط روی آی‌پی‌های ثبت‌شده» را گذاشته باشد (`bind`)، کانفیگ فقط از آی‌پی‌های ثبت‌شدهٔ مشتری کار می‌کند. `user.wg_on` می‌گوید دکمه‌اش را نشان بدهید یا نه.

- `GET /users/{telegram_id}/wg` — `{"wg": {"on", "self", "bind", "room", "relays": [{"ip", "label", "note"}], "devices": [{"id", "address", "name", "relay", "server", "note", "file", "last", "online", "blocked", "stale"}]}}`. `stale` یعنی آی‌پی‌های قالب مشتری بعد از آخرین دریافت کانفیگ عوض شده و باید دوباره بگیردش. `self` یعنی ادمین گذاشته مشتری خودش بسازد و حذف کند؛ `relays` سرورهایی که هنوز کانفیگ ندارد و `room` تعدادشان؛ `server` اسم سرور («سرور 1»، همان شماره‌ای که کنار DNS دارد) و `note` توضیحی که ادمین برای آن سرور نوشته.
- `POST /users/{telegram_id}/wg` — بدون بدنه برای همهٔ سرورهایی که کانفیگ ندارد یک‌جا کانفیگ می‌سازد؛ با `{"relay": "IP"}` فقط برای همان سرور. `201` با `device_ids` و `configs` (کانفیگ‌های تازه، هر کدام مثل `GET .../wg/{id}`). وقتی برای همهٔ سرورها کانفیگ دارد `409` با `wg_have`؛ وقتی ادمین ساختن را به مشتری نداده `403` با `wg_admin_only`؛ پلنی که وایرگارد ندارد `400` با `wg_plan`.
- `GET /users/{telegram_id}/wg/all` — `{"configs": [...]}`: همهٔ کانفیگ‌های مشتری به ترتیب سرورها، هر کدام با `server` و `note` و آنچه `GET .../wg/{id}` می‌دهد؛ برای اینکه همه را پشت سر هم بفرستید، هر کدام با اسم و توضیح سرورش بالای QR.
- `GET /users/{telegram_id}/wg/{id}` — `{"config": متن کانفیگ, "file": "doctor-dns-12.conf", "qr": PNG به base64 یا ""}`؛ عکس QR را بفرستید تا در برنامه اسکن شود و متن را به شکل فایل با همان `file`.
- `DELETE /users/{telegram_id}/wg/{id}` — حذف؛ بعد می‌شود برای همان سرور دوباره ساخت.

### OpenVPN — `GET /users/{telegram_id}/ovpn`

- `GET /users/{telegram_id}/ovpn` — برای هر سروری که مشتری هنوز پروفایل ندارد پروفایل می‌سازد و همه را برمی‌گرداند: `{"configs": [{"id", "relay", "server", "note", "last", "online", "files": {"udp": {"file", "config"}, "tcp": {"file", "config"}}}]}`. هر `config` یک فایل `.ovpn` کامل است (گواهی‌ها داخلش)؛ با همان `file` به شکل فایل بفرستید. وقتی OpenVPN خاموش است یا حساب مسدود است `409`. در `GET /users/{telegram_id}` فیلد `ovpn_on` می‌گوید دکمه را نشان بدهید یا نه.
- `POST /users/{telegram_id}/ovpn/{id}/renew` — پروفایل همان سرور از نو ساخته می‌شود، برای فایلی که گم شده یا به دست کس دیگری افتاده: `{"message", "device_id", "configs": [پروفایل تازه، به شکل بالا]}`. فایل قبلی تا یک دقیقه بعد از کار می‌افتد. پروفایلی که کمتر از یک دقیقه پیش ساخته شده `429` با `ovpn_fresh`؛ ناموجود `404` با `ovpn_not_found`.

### L2TP — `GET /users/{telegram_id}/l2tp`، `POST /users/{telegram_id}/l2tp/reset`

- `GET /users/{telegram_id}/l2tp` — `{"name", "password", "psk", "ipsec", "through", "servers": [{"relay", "server", "note", "connected"}], "online", "endpoint"}`؛ حساب بار اول ساخته می‌شود. `through` یعنی ادمین گذاشته همهٔ اینترنت مشتری از رله برود (Send All Traffic روشن). وقتی برای این حساب روشن نیست `409` با `l2tp_off`. فیلد `l2tp_on` در `GET /users/{telegram_id}` می‌گوید دکمه را نشان بدهید یا نه.
- `POST /users/{telegram_id}/l2tp/reset` — رمز تازه؛ جواب همان بالا با رمز تازه و `message`. رمز قبلی تا یک دقیقه بعد از کار می‌افتد.

### پروکسی کنسول — `GET /users/{telegram_id}/proxy`

پروکسی HTTP برای PS5 و PS4. رمز ندارد؛ فقط آی‌پی ثبت‌شدهٔ مشتری اجازه دارد.

- `GET /users/{telegram_id}/proxy` — `{"servers": [{"relay", "server", "note", "address", "port"}]}`: آدرس (`address`) و پورتی که مشتری در کنسول می‌نویسد. وقتی برای این حساب روشن نیست `409` با `proxy_off`. فیلد `proxy_on` در `GET /users/{telegram_id}` می‌گوید دکمه را نشان بدهید یا نه؛ `servers[].proxy` هم پورت همان سرور است، یا `null`.

### `POST /users/{telegram_id}/ips` — ثبت آی‌پی

```sh
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"ip": "5.120.1.2"}' $API/users/123456789/ips
```

سرویس فقط روی آی‌پی ثبت‌شده کار می‌کند. هر حساب `max_ips` آی‌پی دارد (معمولاً ۱)؛ آی‌پی تازه جای قدیمی‌ترین را می‌گیرد، پس «آی‌پی‌ام عوض شد» همین یک درخواست است.

- آی‌پی عمومی لازم است؛ `192.168.x.x` و مثل آن `400` با `bad_ip` می‌گیرد.
- آی‌پی‌ای که مال حساب دیگری است: `409` با `ip_taken`.

ربات آی‌پی مشتری را خودش نمی‌بیند؛ مشتری باید بگوید (از صفحهٔ مودم یا یک سایت «آی‌پی من چیست» روی همان اینترنت). راه ساده‌تر برای مشتری، پنل وب رله است که آی‌پی را خودش تشخیص می‌دهد.

### `DELETE /users/{telegram_id}/ips/{ip}` — حذف آی‌پی

```sh
curl -s -X DELETE -H "Authorization: Bearer $KEY" $API/users/123456789/ips/5.120.1.2
```

آی‌پی‌ای که روی این حساب نیست: `404` با `ip_not_found`.

### `POST /users/{telegram_id}/receipts` — فرستادن رسید

```sh
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -H "Idempotency-Key: receipt-123456789-4521" \
     -d "{\"plan_id\": 1, \"content_type\": \"image/jpeg\", \"data\": \"$(base64 -w0 slip.jpg)\"}" \
     $API/users/123456789/receipts
```

| فیلد | |
|---|---|
| `plan_id` | پلنی که خریده. تا وقتی پلنی در حال فروش است لازم است (`plan_required`)؛ پلن خاموش یا حذف‌شده `409` با `plan_not_on_sale` |
| `content_type` | `image/jpeg`، `image/png`، `image/webp` یا `application/pdf` |
| `data` | خود فایل، base64 — حداکثر ۴ مگابایت |
| `note` | اختیاری، تا ۲۰۰ نویسه |

```json
{"ok": true, "message": "رسید فرستاده شد. پس از بررسی حسابتان شارژ می‌شود",
 "receipt": {"id": 31, "amount": 200000, "status": "pending",
             "plan": {"id": 1, "name": "گیمینگ ماهانه"},
             "created_at": "2026-09-21T18:03:10+00:00", "decided_at": null}}
```

- مبلغ از خود پلن می‌آید، نه از درخواست.
- هر مشتری یک رسید در انتظار دارد؛ رسید تازه جای قبلی را می‌گیرد.
- با تأیید ادمین: خرید دوبارهٔ **همان** پلن پیش از تمام شدنش تمدید است (روزها و حجم روی باقی‌مانده اضافه می‌شوند). پلن **دیگر** از لحظهٔ تأیید از نو شروع می‌شود و باقی‌ماندهٔ قبلی از بین می‌رود — این را پیش از خرید به مشتری بگویید.
- فایل تلگرام را ربات با `getFile` می‌گیرد و base64 می‌کند.

### `GET /users/{telegram_id}/receipts` — رسیدهای مشتری

```sh
curl -s -H "Authorization: Bearer $KEY" $API/users/123456789/receipts
```

بیست رسید آخر، تازه‌ترین اول. `status` هر کدام `pending`، `approved` یا `rejected` است.

### ورود به پنل وب برای مشتری‌های ربات

مشتری‌ای که از ربات آمده، با این سه دستور پنل وب هم دارد:

| | |
|---|---|
| `POST /users/{telegram_id}/credentials` | `{"username": "ali_gamer", "name": "علی"}` — نام کاربری و اسم را می‌گذارد و یک رمز تصادفی می‌سازد: `{"username", "password", "panel_url"}`. نام کاربری همان قاعدهٔ ثبت‌نام وب را دارد (۳ تا ۳۲ حرف انگلیسی، عدد، `.`، `-`، `_`)؛ بد: `400` با `bad_username`، تکراری: `409` با `username_taken`، حسابی که از قبل نام کاربری دارد: `409` با `has_username` |
| `POST /users/{telegram_id}/password` | رمز تصادفی تازه؛ هر جا با رمز قبلی وارد بود خارج می‌شود |
| `POST /users/{telegram_id}/login-link` | لینک یک‌بارمصرف ورود: `{"url", "minutes": 10}`. مشتری بازش می‌کند و بدون رمز وارد حسابش می‌شود — برای ثبت آی‌پی، لینک را با همان اینترنتی باز کند که سرویس را رویش می‌خواهد |

`panel_url` (در حساب مشتری هم هست) آدرس پنل مشتری است؛ سرور ایران خودش به پنل می‌گوید. تا وقتی سرور ایرانی همگام نشده، `null` است و `login-link` جواب `503` با `no_panel` می‌دهد.

لینک ورود را **بدون پیش‌نمایش** بفرستید (`link_preview_options: {"is_disabled": true}` در `sendMessage`). باز کردن آدرس لینک را مصرف نمی‌کند — صفحه خودش آن را برمی‌گرداند — ولی بهتر است تلگرام هم سراغش نرود.

### `POST /users/{telegram_id}/trial` — تست رایگان

اگر ادمین پلنی را با تیک «🎁 تست رایگان» ساخته باشد، مشتری با یک درخواست، بدون رسید، می‌گیردش:

```sh
curl -s -X POST -H "Authorization: Bearer $KEY" $API/users/123456789/trial
```
```json
{"ok": true, "message": "🎁 تست رایگان فعال شد. پلن «تست یک‌روزه» فعال شد تا 2026-09-23",
 "user": { ... }}
```

هر تلگرام و هر حساب فقط یک بار (حتی اگر حساب حذف یا تلگرامش جدا شود). کسی که همین حالا سرویس فعال دارد نمی‌گیردش تا باقی‌ماندهٔ پلنش از بین نرود. پلن تست در `GET /plans` نیست؛ در حساب مشتری، فیلد `trial` می‌گوید هست یا نه:

- `null`: تستی نیست، یا این مشتری قبلاً گرفته.
- `{"plan": {...}, "available": true, "why": null}`: می‌تواند بگیرد — دکمه‌اش را نشان دهید.
- `{"plan": {...}, "available": false, "why": "..."}`: الان نمی‌تواند؛ `why` متن فارسی دلیلش است.

خطاها: `404` با `trial_none`، `409` با `trial_used` یا `trial_running`.

### کیف پول و دعوت از دوستان

| | |
|---|---|
| `GET /users/{telegram_id}/wallet` | `{"balance", "wallet_on", "topup_min", "topup_max", "moves", "ref"}` — `moves` بیست گردش آخر، تازه‌ترین اول: `{"at", "amount", "balance", "kind", "what", "note"}`؛ `kind` یکی از `topup`، `purchase`، `referral`، `admin` |
| `POST /users/{telegram_id}/wallet/buy` | `{"plan_id": 1}` — خرید پلن از کیف پول، بدون رسید و فوری: `{"message", "balance", "user"}`. موجودی کم: `402` با `wallet_short` (متنش می‌گوید چقدر کم است). با `"code": "OFF20"` کد تخفیف پنل هم حساب می‌شود (نادرست: `bad_code`). کلید «مدیریت کامل» به جای کد می‌تواند `"discount_toman": 20000` یا `"price_override": 80000` بدهد، با یک `"note"` که در گردش کیف پول می‌ماند؛ فقط یکی از این سه، و مبلغ از صفر تا قیمت پلن (`bad_price`) |
| `POST /users/{telegram_id}/custom-plan` | فقط کلید «مدیریت کامل»: `{"quota_gb": 50, "days": 15, "price_toman": 80000, "note": "حجم اضافه"}` — حجم و روز دلخواه با قیمتی که خود ربات حساب کرده. پول و سرویس در یک تراکنش‌اند: یا هر دو انجام می‌شود یا هیچ‌کدام. اگر سرویس مشتری هنوز روز دارد، به حجم و روزش **اضافه** می‌شود (`"added": true`)، وگرنه از همین حالا یک سرویس تازه شروع می‌شود. موجودی کم `402` با `wallet_short`؛ حساب نامحدودِ فعال `409` با `unlimited`. جواب: `balance`، `added`، `quota_bytes`، `expires_at`، `message`، `user`. حتماً `Idempotency-Key` بدهید |
| `POST /users/{telegram_id}/receipts` | با `{"kind": "topup", "amount": 500000, ...}` رسید **شارژ کیف پول** است، بی‌پلن. با تأیید ادمین همان مبلغ (یا مبلغی که ادمین درستش کند) به کیف پول اضافه می‌شود. بسته بودن شارژ: `400` با `wallet_off`؛ مبلغ بیرون از حد: `bad_amount` |

پورسانت دعوت از **خرید پلن** حساب می‌شود، چه با رسید چه از کیف پول؛ شارژ کیف پول پورسانت ندارد. درصد و اینکه هر خرید یا فقط اولی را ادمین در صفحهٔ «پرداخت» تعیین می‌کند.

### `POST /link` — وصل کردن حساب وب به تلگرام

مشتری‌ای که از پنل وب ثبت‌نام کرده آیدی تلگرام ندارد. در صفحهٔ حسابش «اتصال حساب به تلگرام»، با رمز فعلی حساب، یک کد هشت‌حرفی می‌دهد (۱۵ دقیقه اعتبار). مشتری همان‌جا می‌تواند تلگرام را جدا هم کند (مثلاً وقتی تلگرامش عوض شده)، و ادمین هم از صفحهٔ کاربران. مشتری کد را برای ربات می‌فرستد و ربات آن را به پنل می‌دهد:

```sh
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"telegram_id": 123456789, "code": "k7m2pq9x"}' $API/link
```
```json
{"ok": true, "message": "حساب شما به تلگرام وصل شد", "user": { ... }}
```

اگر در پنل ادمین (صفحهٔ API) «آدرس ربات برای مشتری‌ها» را بگذارید (مثلاً `https://t.me/MyBot`)، دکمهٔ پنل مشتری ربات را مستقیم باز می‌کند و ربات پیام `/start link_k7m2pq9x` می‌گیرد؛ کد همان بعد از `link_` است.

- کد اشتباه یا استفاده‌شده: `400` با `bad_code`؛ منقضی: `400` با `code_expired`.
- این تلگرام از قبل به حساب دیگری وصل است: `409` با `telegram_in_use`.

بعد از اتصال، اگر مشتری رمز پنل وب را فراموش کند، در صفحهٔ ورود «بازیابی با تلگرام» را می‌زند و پنل یک کد شش‌رقمی با خبر `password.reset_code` برای ربات می‌فرستد (پایین‌تر). ربات فقط باید آن را برای مشتری بفرستد.

### تیکت‌ها

مشتری از ربات هم می‌تواند تیکت بفرستد؛ همان تیکت در پنل وب مشتری و در صفحهٔ «تیکت‌ها»ی پنل ادمین دیده می‌شود، و جواب ادمین هر سه جا.

`status` هر تیکت می‌گوید نوبت کیست: `open` منتظر جواب ادمین، `answered` ادمین جواب داده، `closed` بسته. پیام تازهٔ مشتری در تیکت بسته دوباره بازش می‌کند. `tickets_answered` در حساب مشتری تعداد تیکت‌هایی است که جوابشان آمده — ربات می‌تواند با آن به مشتری خبر بدهد.

| | |
|---|---|
| `GET /users/{telegram_id}/tickets` | فهرست تیکت‌ها (پنجاه تای آخر)، اول آن‌هایی که جواب آمده |
| `POST /users/{telegram_id}/tickets` | تیکت تازه: `{"subject": "...", "body": "..."}` — جواب `201` با خود تیکت |
| `GET /users/{telegram_id}/tickets/{id}` | یک تیکت با همهٔ پیام‌هایش |
| `POST /users/{telegram_id}/tickets/{id}/messages` | پیام تازه: `{"body": "..."}` |
| `POST /users/{telegram_id}/tickets/{id}/close` | بستن |
| `GET /users/{telegram_id}/tickets/{id}/messages/{message_id}/image` | عکس یک پیام: `{"image_type", "image_data"}` (base64) |

هر پیام می‌تواند یک عکس داشته باشد: `"image_type": "image/jpeg"` (یا png، webp) و `"image_data"` به base64، حداکثر ۴ مگابایت. پیامی که عکس دارد متن نمی‌خواهد — اسکرین‌شات خطا به‌تنهایی کافی است.

```sh
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"subject": "بازی وصل نمی‌شود", "body": "از دیشب FC26 بالا نمی‌آید"}' \
     $API/users/123456789/tickets
```
```json
{"ok": true, "message": "تیکت ثبت شد؛ جواب همین‌جا می‌آید",
 "ticket": {"id": 12, "subject": "بازی وصل نمی‌شود", "status": "open",
            "created_at": "...", "updated_at": "...",
            "messages": [{"id": 40, "from": "customer", "body": "از دیشب FC26 بالا نمی‌آید",
                          "has_image": false, "created_at": "..."}]}}
```

`from` هر پیام `customer` یا `admin` است. محدودیت‌ها: موضوع ۸۰ نویسه، پیام ۲۰۰۰ نویسه، هر مشتری حداکثر ۳ تیکت باز (`409` با `too_many_tickets`) و ۲۰ پیام در ساعت (`429`). عکس‌های تیکت بسته ۳۰ روز بعد پاک می‌شوند؛ متن می‌ماند.

## خبر دادن پنل به ربات — webhook

به جای اینکه ربات مدام وضعیت همه را بپرسد، پنل خودش خبر می‌دهد. پنل ادمین → **API** → «خبر دادن به ربات»: آدرس ربات را جلوی کلیدش بنویسید و ذخیره کنید. یک **رمز امضا** (`whsec_...`) یک بار نشان داده می‌شود؛ آن را در ربات بگذارید. دکمهٔ «ارسال آزمایشی» یک خبر `ping` می‌فرستد و پایین همان صفحه دیده می‌شود رسید یا نه.

آدرس باید `https` باشد؛ `http` فقط وقتی ربات روی همان سرور است (`http://127.0.0.1:...`). گواهی ربات چک می‌شود، پس گواهی درست لازم است.

هر خبر یک `POST` با بدنهٔ JSON است:

```json
{"id": 57, "event": "receipt.approved", "created_at": "2026-09-22T10:14:03+00:00",
 "telegram_id": 123456789, "user_id": 7,
 "data": {"receipt_id": 31, "plan": {"id": 1, "name": "گیمینگ ماهانه"},
          "expires_at": "2026-10-22T10:14:03+00:00", "quota_bytes": 107374182400,
          "text": "رسید پرداخت شما تأیید شد. پلن «گیمینگ ماهانه» فعال شد تا 2026-10-22"}}
```

`data.text` یک متن فارسی آماده است؛ ربات ساده می‌تواند همان را برای `telegram_id` بفرستد و کار تمام است.

| `event` | کی | در `data` |
|---|---|---|
| `receipt.approved` | ادمین رسید را تأیید کرد | `receipt_id`، `plan`، `expires_at`، `quota_bytes` |
| `receipt.rejected` | ادمین رسید را رد کرد | `receipt_id` |
| `plan.activated` | ادمین دستی پلن داد (مثلاً پرداخت نقدی) | `plan`، `expires_at`، `quota_bytes` |
| `ticket.answered` | ادمین به تیکت جواب داد | `ticket_id`، `subject`، `body`، `has_image`، `message_id` (عکسش از `GET /users/{telegram_id}/tickets/{id}/messages/{message_id}/image`) |
| `quota.warning` | ۸۰٪ یا ۹۵٪ حجم مصرف شد | `percent`، `quota_bytes`، `used_bytes`، `remaining_bytes` |
| `quota.exhausted` | حجم تمام شد و سرویس قطع است | `quota_bytes`، `used_bytes` |
| `plan.expiring` | ۳ روز یا کمتر به پایان دوره مانده | `expires_at`، `days_left` |
| `plan.expired` | دوره تمام شد | `expires_at` |
| `plan.reserved_started` | پلن فعلی تمام شد و پلنی که مشتری از قبل خریده بود (رزرو) خودکار فعال شد | `plan`، `expires_at`، `quota_bytes` |
| `password.reset_code` | مشتری در پنل وب «بازیابی رمز» زد | `code` (شش رقم)، `minutes` |
| `wallet.referral` | کسی که با لینک این مشتری آمده بود خرید کرد و پورسانتش به کیف پول رفت | `amount`، `balance` |
| `wallet.changed` | ادمین دستی موجودی را عوض کرد | `amount` (منفی یعنی کم شد)، `balance` |
| `plan.extended` | ادمین روز به پایان اشتراک اضافه کرد | `days`، `revived`، `expires_at` |
| `plan.quota_added` | ادمین حجم به حساب اضافه کرد | `gb`، `quota_bytes`، `reactivated` |
| `account.guide` | ادمین برای مشتری‌ای که ثبت‌نام کرده ولی هیچ‌وقت وصل نشده «راهنمای اتصال» فرستاد | `text`، `manual` |
| `broadcast` | ادمین «پیام همگانی» فرستاد؛ برای هر گیرنده یک خبر | `broadcast_id`، `text` (ممکن است خالی باشد)، و اگر عکس یا فیلم دارد `media`: فهرست نوع‌ها به ترتیب، مثل `["photo", "video"]` |
| `ping` | دکمهٔ «ارسال آزمایشی» | — (`telegram_id` خالی است) |

هر اتفاق **یک بار** خبر داده می‌شود و فقط برای مشتری‌ای که آیدی تلگرام دارد.

**عکس و فیلم پیام همگانی:** وقتی `data.media` هست، هر فایل را با شمارهٔ جایش (از ۰) بگیرید: `GET /broadcasts/{broadcast_id}/media/{n}` → `{"ok": true, "kind": "photo", "data": "<base64>"}`. فقط کلیدی جواب می‌گیرد که این پیام همگانی برایش فرستاده شده؛ بقیه `404` با `media_not_found`. فایل‌ها یک هفته نگه داشته می‌شوند. یک فایل را با `sendPhoto` یا `sendVideo` بفرستید، چند تا (تا ۱۰) را با `sendMediaGroup` به شکل آلبوم. بهتر است ربات فایل‌ها را یک بار بگیرد، برای اولین مشتری آپلود کند و برای بقیه همان `file_id`های تلگرام را بفرستد. متن تا ۱۰۲۴ نویسه زیر عکس یا فیلم (در آلبوم زیر اولی) جا می‌شود؛ بلندتر را جدا بفرستید.

**تحویل:** هر جواب `2xx` یعنی رسید. غیر از آن (یا جواب ندادن در ۱۰ ثانیه) دوباره فرستاده می‌شود، با فاصله‌های ۳۰ ثانیه، ۱ دقیقه، ۲ دقیقه … تا حداکثر یک ساعت، روی هم حدود یک روز. پس ربات باید زود جواب بدهد و کار سنگین را بعداً بکند. ممکن است یک خبر دو بار برسد (مثلاً جواب ربات در راه گم شده)؛ `id` هر خبر ثابت است و ربات می‌تواند تکراری‌ها را کنار بگذارد.

**امضا:** سرآیند `X-DoctorDNS-Signature` این شکل است: `t=1758536043,v1=<hex>`، که `v1` برابر HMAC-SHA256 رشتهٔ `"<t>.<بدنهٔ خام>"` با رمز امضاست. ربات باید آن را چک کند و خبرهایی را که `t`شان خیلی قدیمی است (مثلاً بیش از ۵ دقیقه) نپذیرد. سرآیندهای `X-DoctorDNS-Event` و `X-DoctorDNS-Delivery` هم نوع خبر و `id` را دارند.

```python
import hashlib, hmac, time

def from_panel(secret, header, body):      # body: bytes، همان‌طور که رسیده
    parts = dict(p.split("=", 1) for p in header.split(","))
    want = hmac.new(secret.encode(), (parts["t"] + ".").encode() + body,
                    hashlib.sha256).hexdigest()
    return (hmac.compare_digest(want, parts.get("v1", ""))
            and abs(time.time() - int(parts["t"])) < 300)
```

## ربات ادمین — کارهای خود اپراتور

کلیدی که با تیک **«دسترسی ادمین»** ساخته شود (پنل ادمین → API → کلید تازه)، علاوه بر همهٔ دستورهای بالا به این‌ها هم دسترسی دارد. کلید معمولی برای این‌ها `403` با `admin_only` می‌گیرد. این کلید پول و حساب‌ها را جابه‌جا می‌کند: فقط برای ربات خودتان بسازید و حتماً به آی‌پی سرور ربات محدودش کنید.

**مدیریت کامل:** چند کار برگشت ندارند یا قیمت را به دست ربات می‌دهند؛ این‌ها تیک دوم **«مدیریت کامل»** را هم می‌خواهند که خودش خاموش است: حذف مشتری، ساختن و عوض کردن و حذف پلن، تست رایگان، خرید با قیمت دلخواه، و ری‌استارت و پنهان کردن سرور. کلید ادمین بی این تیک `403` با `manage_only` می‌گیرد. کلیدهایی که قبلاً ساخته‌اید این تیک را ندارند؛ کلید تازه بسازید. کلید فروشنده هیچ‌وقت آن را ندارد.

اینجا کاربرها با **شمارهٔ حساب** (`id`) نام برده می‌شوند، نه آیدی تلگرام — بعضی مشتری‌ها تلگرام ندارند.

| | |
|---|---|
| `GET /admin/stats` | آمار: کاربرها به تفکیک وضعیت، ثبت‌نام امروز، رسید در انتظار، تأیید و درآمد امروز، درآمد ۷ روز، تیکت منتظر، دوره‌های نزدیک به پایان — و `text` آماده |
| `GET /admin/receipts?status=pending` | رسیدها؛ `status` یکی از `pending` (پیش‌فرض، قدیمی اول)، `approved`، `rejected`، `all`. هر رسید یک `text` هم دارد: همهٔ جزئیاتش در چند خط (مشتری، پلن، مدت، حجم، سرعت، دستگاه، قالب، قیمت، کد تخفیف، مبلغ، یادداشت، پلن فعلی مشتری) برای زیر عکس |
| `GET /admin/receipts/{id}/image` | عکس رسید: `{"content_type", "data"}` (بعد از تصمیم پاک می‌شود) |
| `POST /admin/receipts/{id}/approve` | تأیید — پلن رسید خودکار روی حساب می‌نشیند، دقیقاً مثل پنل. رسید شارژ کیف پول (`"kind": "topup"`) مبلغش به کیف پول می‌رود؛ با `{"amount": 450000}` مبلغ درست را بدهید اگر رسید چیز دیگری می‌گوید |
| `POST /admin/receipts/{id}/reject` | رد |
| `GET /admin/users?q=&status=&sort=&page=&limit=` | مشتری‌ها، صفحه‌به‌صفحه: `users`، `total`، `page`، `limit`. همه اختیاری: `q` جستجو با نام، نام کاربری، شماره، آیدی تلگرام، شمارهٔ حساب یا آی‌پی؛ `status` یکی از `all`، `active`، `expired`، `over_quota`، `suspended`، `pending`؛ `sort` یکی از `created_desc` (پیش‌فرض)، `created_asc`، `usage_desc`، `expires_asc`؛ `limit` تا ۱۰۰ (پیش‌فرض ۲۰) |
| `POST /admin/users` | ساختن حساب: `{"name", "username"?, "telegram_id"?, "plan_id"?}`، یا به جای پلن `"quota_gb"` (یا `"unlimited": true`) با `"days"`. دست‌کم یکی از `name`، `username` یا `telegram_id`. با `username` یک رمز هم ساخته می‌شود که **فقط همین یک بار** در جواب می‌آید: `username`، `password`، `panel_url`. تکراری `409` با `telegram_in_use` یا `username_taken`. جواب موفق `201` |
| `DELETE /admin/users/{id}` | **مدیریت کامل.** حذف همیشگی حساب با آی‌پی‌ها، کانفیگ‌ها، رسیدها و تیکت‌هایش. حسابی که موجودی کیف پول یا رسید منتظر دارد `409` با `has_money`؛ با `?force=1` باز هم حذف می‌شود |
| `POST /admin/users/{id}/reset-usage` | مصرف صفر می‌شود؛ حسابی که حجمش تمام شده بود دوباره فعال می‌شود. جواب: `was_bytes`، `message`، `user` |
| `POST /admin/users/bulk` | یک کار روی چند حساب: `{"action": "extend", "filter": {"status": "active"}, "params": {"days": 3, "note": "جبران قطعی"}}`. `action` یکی از `extend` (`days`)، `add_quota` (`gb`)، `reset_usage`، `suspend`، `activate`. حساب‌ها با `filter.status` یا `"user_ids": [1, 2]`، یا هر دو با هم؛ برای همه باید `"all"` بفرستید. با `"dry_run": true` فقط می‌شمارد. حداکثر ۲۰۰۰ حساب (`too_many`). جواب: `matched`، `done`، `skipped` و `skipped_users` با `id` و `error` هر کدام که نشد |
| `GET /admin/plans` | همهٔ پلن‌ها، آن‌ها که از فروش برداشته شده‌اند هم: `price`، `days`، `quota_bytes`، `unlimited`، `speed_kbps`، `max_ips`، `note`، `template_id`، `is_active`، `is_trial`، `sort_order`، `users` (چند مشتری دارند) — و `templates` |
| `POST /admin/plans` | **مدیریت کامل.** لازم: `name`، `days`، `price`، و `quota_gb` یا `quota_bytes` یا `"unlimited": true`. اختیاری: `speed_kbps` (صفر یعنی بی‌حد)، `max_ips` (۱ تا ۵)، `template_id` (وگرنه قالب پیش‌فرض)، `note`، `is_active`، `sort_order`. جواب `201` |
| `PATCH /admin/plans/{id}` | **مدیریت کامل.** فقط چیزی که می‌فرستید عوض می‌شود، برای خریدهای بعدی |
| `DELETE /admin/plans/{id}` | **مدیریت کامل.** پلنی که مشتری، رزرو یا رسید منتظر دارد حذف نمی‌شود، از فروش برداشته می‌شود: `"archived": true` |
| `GET /admin/trial`، `PATCH /admin/trial` | تست رایگان: `enabled`، `plan`، `plans`. عوض کردنش **مدیریت کامل** می‌خواهد: `{"enabled": true, "quota_gb": 2, "days": 1}`، یا `"plan_id"` برای انتخاب از پلن‌های تست. فقط کلید صاحب سرویس |
| `GET /admin/usage/summary?days=7` | مصرف همه با یک درخواست (۱ تا ۶۰ روز تهران): `total_bytes`، `daily` (`day`، `bytes`)، `hourly_today` و `hourly_yesterday` (۲۴ ساعت: `hour`، `bytes`)، `top_users` (بیست تا: `id`، `telegram_id`، `label`، `bytes`)، `by_relay`. ساعت‌ها فقط تا ۷ روز نگه داشته می‌شوند |
| `GET /admin/users/{id}` | یک حساب |
| `POST /admin/users/{id}/status` | `{"status": "suspended"}` یا `{"status": "active"}` |
| `POST /admin/users/{id}/plan` | `{"plan_id": 1}` — دادن پلن بدون رسید (مثلاً پرداخت نقدی) |
| `POST /admin/users/{id}/wallet` | `{"amount": "50000", "note": "هدیه"}` — اضافه کردن به کیف پول؛ `"-50000"` کم می‌کند. کمتر از صفر نمی‌شود (`409` با `wallet_short`). به مشتری خبر `wallet.changed` می‌رود |
| `POST /admin/users/{id}/extend` | `{"days": 3, "note": "جبران قطعی"}` — روز به **پایان فعلی** اضافه می‌شود (۱ تا ۹۰)؛ حجم دست نمی‌خورد و پلن رزرو بعد از پایان تازه شروع می‌شود. حساب تمام‌شده فقط با `"revive": true` برمی‌گردد (از همین حالا)، وگرنه `409` با `expired`؛ حساب بی تاریخ پایان `409` با `no_end`. مسدود، مسدود می‌ماند. جواب: `days`، `revived`، `expires_at`، `message`، `user`. خبر `plan.extended` |
| `POST /admin/users/{id}/quota` | `{"gb": 10, "note": "بستهٔ حجم اضافه"}` — گیگ‌ها به **حجم فعلی** اضافه می‌شوند (۱ تا ۱۰۰۰)؛ روز، پلن و مصرف دست نمی‌خورند. حسابی که حجمش تمام شده و دوباره حجم دارد همان لحظه فعال می‌شود. نامحدود `409` با `unlimited`، تمام‌شده `409` با `expired`. مسدود، مسدود می‌ماند. جواب: `gb`، `reactivated`، `quota_bytes`، `used_bytes`، `message`، `user`. خبر `plan.quota_added` |
| `POST /admin/users/{id}/ips` | `{"ip": "5.1.2.3"}` — ثبت آی‌پی روی هر حسابی، بدون سقف روزانهٔ مشتری؛ با `"replace": "قبلی"` جای آن آی‌پی می‌نشیند. آی‌پی حساب دیگر `409` با `ip_taken`، آدرس کانفیگ `409` با `ip_config`، قبلیِ ناموجود `404` با `ip_not_found`. جواب: `message` و `user` |
| `DELETE /admin/users/{id}/ips/{ip}` | حذف یک آی‌پی ثبت‌شده از حساب (آدرس کانفیگ‌ها نه). ناموجود `404` با `ip_not_found` |
| `GET /admin/users/{id}/connections` | راه‌های اتصال یک مشتری کنار DNS، برای حساب بی‌تلگرام هم: `wireguard`، `openvpn`، `l2tp`، `console_proxy` — هر کدام به شکل API مشتری |
| `POST /admin/users/{id}/wg` | کانفیگ وایرگارد برای همهٔ سرورهایی که ندارد، یا با `{"relay": "IP"}` فقط همان؛ حتی وقتی ساختن به خود مشتری داده نشده. `201` با `device_ids` و `configs` |
| `GET /admin/users/{id}/wg/{dev}`، `DELETE …` | گرفتن یک کانفیگ (`config`، `file`، `qr`) یا حذفش |
| `GET /admin/users/{id}/ovpn` | پروفایل‌های OpenVPN با فایل‌ها؛ برای سروری که ندارد ساخته می‌شود |
| `POST /admin/users/{id}/ovpn/{dev}/renew`، `DELETE /admin/users/{id}/ovpn/{dev}` | ساختن از نو، یا حذف |
| `POST /admin/users/{id}/l2tp/reset` | رمز تازهٔ L2TP |
| `GET /admin/vpn` | فقط کلید صاحب سرویس: تنظیمات `wireguard`، `openvpn`، `l2tp` و `console-proxy` و حالشان روی هر رله (`state`). `can_change` یعنی این کلید می‌تواند عوضشان کند. کلید مشترک L2TP نشان داده نمی‌شود، فقط `psk_set` |
| `PATCH /admin/vpn/{name}` | **مدیریت کامل.** فقط چیزی که می‌فرستید عوض می‌شود، با همان بررسی‌های پنل. برای همه: `on`، `plans` (`"all"` یا فهرست شناسه‌ها)، `relays` (`"all"` یا فهرست آی‌پی‌ها). وایرگارد: `port`، `mtu`، `dns`، `keepalive`، `ips_per_day`، `unused_days`، `tunnel_name`، `endpoint` (`ip` یا `domain`)، `customers_make`، `registered_ips_only`. OpenVPN: `udp_port`، `tcp_port`، `mtu`، `dns`، `endpoint`. L2TP: `ipsec`، `psk`، `all_traffic`، `mtu`، `dns`. پروکسی: `port`، `max_connections`، `guide`، `other_sites` (`direct` یا `block`). عدد `null` یعنی خاموش یا پیش‌فرض. ناشناس `404` با `vpn_not_found`؛ مقدار نادرست `400` با `bad_field` یا `refused` |
| `GET /admin/servers` | فقط کلید صاحب سرویس: هر رله با `ip`، `version`، `last_seen`، `tunnel` (`on`، `running`، `error`)، `resolver` (`using`: `own` یعنی DNS خود سرورها — unbound سرور خارج از داخل تونل — یا `public`؛ `servers`، `ms` آخرین آزمون اسم تازه، `error`)، `doh` (اسم DoH یا خالی) و `doq`؛ بالایش `resolver_pick` و `upstream` انتخاب ادمین. برای نظارت: `label`، `online_users`، `cpu_pct`، `ram_pct`، `rx_bps`، `tx_bps`، `uptime_sec` (آخرین گزارش رله؛ بی گزارش `null`) و `maintenance`. با چند سرور خارج: `exit` سروری که رله رویش است، `tunnels` یک ردیف برای تونل به هر سرور خارج (`exit`، `engine`، `transport`، `running`، `error`، `carries` یعنی داده رد می‌شود، `ms`، `checked_at`)، و در `resolver`: `exit` سروری که الان جواب DNS می‌دهد و `exits` زمان هر کدام. بالای جواب `resolver_exit` (`auto` یا آی‌پی) و `exits`: هر سرور خارج با `ip`، `main`، `version`، `last_seen`، `cpu_pct`، `rx_bps`، `tx_bps`، `unbound` (`on`، `ms`) و `google` (`country`، `way`، `ok`، `through` اگر سایت‌های گوگلش از سرور دیگری می‌روند؛ بی گزارش `null`) |
| `POST /admin/servers/{ip}/restart` | **مدیریت کامل.** سرویس‌های آن رله (نه خود ماشین) ری‌استارت می‌شوند، در همگام‌سازی بعدی و یک بار. رله‌ای که ۱۰ دقیقه جواب ندهد دیگر برای این درخواست ری‌استارت نمی‌شود |
| `POST /admin/servers/{ip}/maintenance` | **مدیریت کامل.** `{"enabled": true}` — همان تیک «پنهان» پنل: سرور به مشتری‌ها نشان داده نمی‌شود، ولی کسی که از قبل رویش است قطع نمی‌شود |
| `GET /admin/online` | آمار آنلاین (#33): `count`، `users` (هر کدام `id`، `telegram_id`، `label`، `last_seen`، `server`؛ آنلاین = همان آزمون `last_seen` سه دقیقه)، و `peaks` امروز و دیروز (`peak` بیشترین هم‌زمان در یک خانهٔ پنج‌دقیقه‌ای، `at` ساعت تهران) |
| `GET /admin/activity?day=YYYY-MM-DD` | یک روز تهران (پیش‌فرض امروز): `active_users`، `top_users` (بیشترین دقیقهٔ آنلاین، بیست تا، با `sessions`، `first`، `last`)، `peak`، و `games_ok`، `games_denied`، `games_failed` (هر بازی با همان کلیدها و `kind` بخش کاربر: `conns`، `users` یک بار برای هر مشتری، `bytes`) و `by_relay` (مصرف آن روز به تفکیک رله). روز نادرست `400` با `bad_day` |
| `GET /admin/users/{id}/activity` | یک مشتری: `online`، `last_seen`، `server`؛ `setup` (`ips`، `dns_seen_at`، `game_ok_at`، و از کامیت شکست: `failed_at` آخرین باری که خروجی در دسترس نبود)؛ `days` هفت روز از امروز (`minutes`، `sessions`، `first`، `last`، `bytes`)؛ `games` هفت روز به ازای هر بازی (شاخهٔ `game-names`: کلید `game:<key>` برای بازی، `platform:<key>` برای بخش مشترک لانچر یا کنسول، و `service/group` برای بقیه؛ `kind` یکی از `game`، `platform`، `group`؛ نام در `label`). نام‌ها هر بار از فهرست زنده ساخته می‌شوند: `services.json`، `games.json` و گروه‌های خود ادمین در پنل؛ دامنه‌های فهرست که نام بازی دارند (`callofduty.com`) آن بازی‌اند و بقیهٔ گروه مشترک مال لانچر است: `ok`، `sni_denied` (نام بیرون فهرست 443)، `exit_failed` (خروجی در دسترس نبود)، `bytes`، `last_at` (آخرین اتصال، هر حکمی)، `failed_at` (آخرین `exit_failed` همان بازی؛ بی شکست `null`). نام سایتی که مشتری خواست ذخیره نمی‌شود، فقط نام خود فهرست (`service/group|domain`)؛ نگه‌داری: حکم‌ها ۳۰ روز، روزها ۹۰ روز. نشست تازه پس از ۱۰ دقیقه بی‌آنلاین. `sessions`: در ۲۴ ساعت اخیر از کجا وصل بوده — `ip`، `protocol` (`dns`، `doh`، `wireguard`، `openvpn`، `l2tp`، `proxy`)، `relay`، `last_seen_at`، `active` (۵ دقیقهٔ اخیر). برای `dns` و `doh` رله نگه داشته نمی‌شود (`null`) و `doh` آی‌پی هم ندارد |
| `DELETE /admin/users/{id}/sessions` | مشتری از پنل وب بیرون می‌رود و آدرس DoHاش عوض می‌شود (باید آدرس تازه را در دستگاهش بگذارد). با `?configs=1` کانفیگ‌های WireGuard و OpenVPN و L2TP هم حذف می‌شوند تا دوباره بسازد. آی‌پی‌های ثبت‌شده می‌مانند |
| `GET /admin/tickets?status=open` | تیکت‌ها؛ `open` (پیش‌فرض)، `answered`، `closed`، `all` |
| `GET /admin/tickets/{id}` | یک تیکت با پیام‌ها و صاحبش |
| `GET /admin/tickets/{id}/messages/{message_id}/image` | عکس یک پیام تیکت: `{"content_type", "data"}` (base64) |
| `POST /admin/tickets/{id}/reply` | جواب: `{"body": "...", "image_type"?, "image_data"?}` |
| `POST /admin/tickets/{id}/close` | بستن |

```sh
curl -s -X POST -H "Authorization: Bearer $ADMIN_KEY" $API/admin/receipts/31/approve
```
```json
{"ok": true, "message": "رسید تأیید شد؛ پلن «گیمینگ ماهانه» فعال شد تا 2026-10-22",
 "receipt": {"id": 31, "status": "approved", "amount": 200000, "plan": {...}, "user": {...}}}
```

رسیدی که قبلاً تصمیمش گرفته شده: `409` با `already_decided` — دو بار زدن دکمه چیزی را دو بار تمدید نمی‌کند. هر کار با اسم کلید در لاگ پنل ثبت می‌شود. تأیید رسید، جواب تیکت و دادن پلن، مثل پنل، به ربات مشتری هم خبر داده می‌شود.

**خبرهای ادمین** فقط به کلیدهای ادمینی که webhook دارند می‌رسد؛ `telegram_id` در آن‌ها خالی است و `"audience": "admin"` دارند:

| `event` | کی | در `data` |
|---|---|---|
| `receipt.submitted` | رسید تازه رسید | `receipt_id`، `user_id`، `amount`، `kind` (`card`، `topup` یا `device`)، `plan`؛ `text` همان جزئیات کامل `GET /admin/receipts` است |
| `wallet.bought` | مشتری پلن را از کیف پول خرید | `user_id`، `amount`، `plan` |
| `ticket.opened` | تیکت تازه | `ticket_id`، `user_id`، `subject`، `body`، `message_id`، `has_image` |
| `ticket.message` | مشتری در تیکتی نوشت | `ticket_id`، `user_id`، `subject`، `body`، `message_id`، `has_image` — عکسش از `GET /admin/tickets/{id}/messages/{message_id}/image` |
| `user.created` | مشتری تازه ثبت‌نام کرد | `user_id`، `via` (`web`، `bot` یا `api`) |
| `server.down`، `server.up` | یک رله یا تونلش قطع شد، و وقتی برگشت | `key` (چه چیزی، مثل `silent:IP`)، `server` (آی‌پی، یا `null`) |
| `trial.started` | مشتری تست رایگان گرفت | `user_id`، `plan` |
| `report.daily` | هر روز ساعت ۹ صبح به وقت ایران | همان عددهای `/admin/stats` |

هر کدام `text` فارسی آماده دارند، برای فرستادن به تلگرام خودتان.

اگر دنبال این خبرها می‌گردید، از قبل با اسم دیگری هستند: `relay.down` و `relay.recovered` همان `server.down` و `server.up`؛ `quota_low` همان `quota.warning`؛ `over_quota` همان `quota.exhausted`؛ `expiring_soon` همان `plan.expiring`؛ `expired` همان `plan.expired`.

## کدهای خطا

| HTTP | `error` | |
|---|---|---|
| 400 | `bad_json`، `bad_request` | بدنه JSON درستی نیست |
| 400 | `bad_telegram_id`، `bad_ip` | ورودی نادرست |
| 400 | `plan_required`، `bad_type`، `bad_file`، `empty_file` | رسید ناقص |
| 400 | `wallet_off`، `bad_amount`، `not_for_wallet` | شارژ کیف پول بسته، مبلغ نادرست، پلنی که با کیف پول خریدنی نیست |
| 402 | `wallet_short` | موجودی کیف پول برای این پلن کافی نیست |
| 400 | `bad_code`، `code_expired` | کد اتصال تلگرام |
| 403 | `telegram_required` | ادمین خرید بدون تلگرام را بسته؛ مشتری پنل وب باید اول تلگرامش را وصل کند |
| 400 | `bad_idempotency_key` | بیش از ۱۰۰ نویسه |
| 400 | `subject_required`، `body_required` | تیکت بی‌موضوع یا بی‌متن |
| 401 | `unauthorized` | کلید نیست، اشتباه است یا باطل شده |
| 403 | `ip_not_allowed` | کلید از این آدرس پذیرفته نمی‌شود |
| 403 | `admin_only` | این کار کلید ادمین می‌خواهد |
| 403 | `manage_only` | این کار کلیدی با تیک «مدیریت کامل» می‌خواهد |
| 403 | `owner_only`، `seller_full` | فقط کلید صاحب سرویس؛ ظرفیت فروشنده پر است |
| 400 | `bad_status`، `bad_sort`، `bad_page`، `bad_action`، `nobody_picked`، `too_many`، `bad_user_ids` | فهرست و کار گروهی مشتری‌ها |
| 400 | `name_required`، `bad_days`، `bad_quota`، `bad_gb`، `bad_allowance`، `bad_price`، `bad_max_ips`، `bad_speed_kbps`، `bad_sort_order`، `bad_is_active`، `bad_enabled`، `nothing_to_change` | مقدارهای پلن، حساب یا تست رایگان |
| 404 | `plan_not_found`، `template_not_found`، `server_not_found` | |
| 409 | `has_money`، `username_taken`، `unlimited` | |
| 404 | `not_found`، `user_not_found`، `ip_not_found`، `ticket_not_found`، `image_not_found` | |
| 405 | `method_not_allowed` | |
| 409 | `ip_taken`، `plan_not_on_sale`، `too_many_tickets`، `telegram_in_use`، `already_decided` | |
| 413 | `too_big` | بیش از حد بزرگ |
| 409 | `idempotency_unknown` | پنل وسط همان درخواست قطع شده؛ اول وضعیت را ببینید |
| 422 | `idempotency_key_reused` | |
| 429 | `slow_down` | کمی صبر؛ `Retry-After` می‌گوید چقدر |

خبر `password.reset_code` کدی دارد که با آن رمز حساب عوض می‌شود: فقط برای همان `telegram_id` بفرستید، جای دیگری نگهش ندارید و در لاگ ربات ننویسید. کد ۱۰ دقیقه و ۵ بار امتحان اعتبار دارد.
