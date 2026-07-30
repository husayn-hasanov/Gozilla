# Gozilla — production-style Telegram media bot

> YouTube media yuklash, musiqa qidirish va aniqlash, playlist, ringtone,
> tarix, trend, anonim chat hamda MTProto orqali katta fayllarni yetkazish
> imkoniyatlarini bitta Python loyihasida birlashtirgan public Telegram bot namunasi.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?logo=telegram&logoColor=white)
![MTProto](https://img.shields.io/badge/Telegram-MTProto-2CA5E0)
![FFmpeg](https://img.shields.io/badge/FFmpeg-required-007808?logo=ffmpeg)
![Admin](https://img.shields.io/badge/admin%20panel-none-success)

Gozilla oddiy “link ol → fayl yubor” skriptidan kattaroq loyiha. U real botda
kerak bo‘ladigan navbatlar, parallel yuklash, kesh, lokalizatsiya, katta
fayllar, media konvertatsiyasi, foydalanuvchi tarixi va xavfsiz terminal
boshqaruvini amaliy kod bilan ko‘rsatadi.

Loyihada web-admin ham, Telegram ichida owner/admin buyruqlari ham yo‘q.
Botdan barcha foydalanuvchilar bir xil foydalanadi. Serverga tegishli MTProto
sozlamalari faqat lokal terminal orqali boshqariladi.

## Nima uchun bu repository foydali?

Bu loyiha orqali quyidagilarni o‘rganish mumkin:

- `python-telegram-bot` bilan katta, callback-heavy bot arxitekturasi;
- `yt-dlp` va FFmpeg bilan video/audio pipeline qurish;
- uzoq davom etadigan vazifalarni `asyncio` yordamida boshqarish;
- Telegram Bot API fayl limitidan MTProto storage kanal orqali o‘tish;
- Pyrogram/Kurigram session stringlarini shifrlab saqlash;
- SQLite asosida tarix, sevimlilar, trend va anonim chat holatini yuritish;
- QR-login va servis konfiguratsiyasini web-panelsiz terminalga ko‘chirish;
- bir botni bir nechta til, private chat, guruh va inline rejimda ishlatish.

## Imkoniyatlar

### Media va YouTube

- YouTube linkidan mavjud sifatlarni oldindan aniqlash;
- video sifati va taxminiy hajmini inline tugmalarda ko‘rsatish;
- video-only va audio oqimlarini FFmpeg bilan birlashtirish;
- audio formatni MP3’ga aylantirish;
- qo‘shiq nomi bo‘yicha YouTube’dan qidirish;
- kanal videolarini sahifalab ko‘rsatish;
- playlistdan dastlabki treklar yoki to‘liq ro‘yxatni ketma-ket yuklash;
- jonli progress, bekor qilish va timeout nazorati;
- to‘g‘ridan-to‘g‘ri media URL’larini yuklash;
- Twitter/X media oqimlarini qayta ishlash.

### Musiqa funksiyalari

- audio, voice, video va video-note’dan qo‘shiqni Shazam orqali aniqlash;
- aniqlangan qo‘shiq audiosini avtomatik qidirib yuborish;
- LRCLIB va lyrics.ovh orqali qo‘shiq matnini topish;
- matnni o‘zbek, rus va ingliz tillariga tarjima qilish;
- 30 soniyalik ringtone kesish;
- audio metadata va muqova bilan MP3 tayyorlash.

### Foydalanuvchi tajribasi

- o‘zbek, rus va ingliz tillari;
- doimiy reply menyu va inline tugmalar;
- oxirgi yuklashlar tarixi;
- sevimlilar;
- haftalik, oylik va yillik trend;
- referral havolalari va oylik reyting;
- natijani do‘stga ulashish;
- guruhlarda linklarni qayta ishlash;
- ixtiyoriy inline rejim;
- profil sozlamalari va yordamchi ko‘rsatmalar.

### Anonim chat

- yosh va jins bo‘yicha profil;
- mos suhbatdosh qidirish;
- matn va mediani anonim uzatish;
- `/next`, `/stop` va shikoyat qilish;
- takroriy shikoyatlar asosida avtomatik vaqtinchalik bloklash.

### Katta fayllar: Bot API + MTProto

Telegram Bot API odatda katta lokal faylni to‘g‘ridan-to‘g‘ri yuborishda
cheklovga ega. Gozilla ixtiyoriy MTProto pool bilan boshqa yo‘lni qo‘llaydi:

```text
yt-dlp / FFmpeg
        │
        ▼
vaqtinchalik lokal fayl
        │
        ▼  MTProto user-account
private storage kanal
        │
        ▼  Bot API copy_message
foydalanuvchi
```

Har bir MTProto akkaunt uchun private storage kanal yaratiladi. User-account
faylni kanalga yuklaydi, bot esa tayyor Telegram xabarini foydalanuvchiga
ko‘chiradi. Shu usul Telegram serverida mavjud media obyektidan foydalanadi va
katta fayllarni qayta yuborishni tezlashtiradi.

> MTProto qismi ixtiyoriy. U sozlanmasa bot Bot API chegaralari doirasida
> ishlashda davom etadi.

### Tashqi bot adapterlari

`.env` orqali ma’lum platformani boshqa Telegram botiga yo‘naltirish mumkin.
Masalan, `instagram` yoki `tiktok` so‘rovi tanlangan MTProto akkaunt orqali
tashqi botga yuboriladi va natija asosiy bot foydalanuvchisiga qaytariladi.

Bu mexanizm platforma adapterlarini asosiy bot kodidan ajratish mumkinligini
ko‘rsatadi. Faqat ishonchli bot va alohida servis akkauntlardan foydalaning.

## Arxitektura

| Fayl | Vazifasi |
|---|---|
| `bot.py` | Asosiy Telegram bot, media pipeline va callback handlerlar |
| `manage.py` | MTProto akkauntlar uchun lokal CLI va `.env` validator |
| `account_store.py` | Shifrlangan MTProto session ombori va account pool tanlovi |
| `uploader.py` | Katta faylni storage kanal orqali yetkazish |
| `qr_login.py` | Telegram QR-login oqimi |
| `bot_store.py` | `.env` dagi tashqi bot va platforma bog‘lanishlari |
| `stats.py` | Tarix, trend, referral va statistika ma’lumotlari |
| `randomchat.py` / `chat_store.py` | Anonim chat va uning holati |
| `shazam_id.py` | Musiqani aniqlash adapteri |
| `ringtone.py` | FFmpeg orqali ringtone tayyorlash |
| `i18n.py` | O‘zbek, rus va inglizcha matnlar |

Asosiy og‘ir operatsiyalar event loop’ni bloklamasligi uchun threadda
ishlaydi. Yuklash va upload jarayonlari alohida semaphore, per-user limit va
timeout bilan boshqariladi. Vaqtinchalik fayllar yuborilgach tozalanadi.

## Tez boshlash

### Talablar

- Python 3.10 yoki yangi;
- FFmpeg;
- Telegram BotFather tokeni;
- ixtiyoriy MTProto uchun `API_ID` va `API_HASH`.

Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip ffmpeg
```

macOS:

```bash
brew install python ffmpeg
```

### O‘rnatish

```bash
git clone <REPOSITORY_URL> gozilla
cd gozilla

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
chmod 600 .env
```

`.env` ichida kamida quyidagilarni kiriting:

```dotenv
BOT_TOKEN=123456789:replace_with_your_token
BOT_USERNAME=@your_bot
```

Botni ishga tushiring:

```bash
python bot.py
```

Shundan so‘ng botga `/start` yuboring yoki YouTube link tashlang.

## Konfiguratsiya

### Asosiy sozlamalar

| O‘zgaruvchi | Majburiy | Tavsif |
|---|---:|---|
| `BOT_TOKEN` | ha | BotFather bergan token |
| `BOT_USERNAME` | ha | Bot username’i, `@` bilan |
| `GROUPS_ENABLED` | yo‘q | Guruhlarda linklarni qayta ishlash |
| `INLINE_ENABLED` | yo‘q | Inline qidiruv rejimi |
| `REQUIRED_CHANNEL` | yo‘q | Avtomatik trend/konkurs posti uchun kanal |
| `WEEKLY_TREND_POST` | yo‘q | Haftalik trend postini yoqish |
| `CONTEST_CHANNEL_POST` | yo‘q | Oylik reyting postini yoqish |
| `YT_COOKIE_FILE` | yo‘q | YouTube cookie fayli yo‘li |
| `YT_COOKIES_FROM_BROWSER` | yo‘q | Cookie’ni lokal brauzerdan o‘qish |
| `EXTERNAL_BOTS_JSON` | yo‘q | Tashqi bot, platforma va MTProto account ID’lari |

### Ishlash limitlari

Kod quyidagi `.env` sozlamalarini ham qo‘llab-quvvatlaydi:

```dotenv
MAX_CONCURRENT_DOWNLOADS=3
MAX_CONCURRENT_UPLOADS=3
MAX_PER_USER=2
DOWNLOAD_TIMEOUT=1800
UPLOAD_TIMEOUT=1800
YT_FRAG_CONCURRENCY=4
SOCKET_TIMEOUT=30
PLAYLIST_MAX=20
```

### Instagram holati

Repository’da Instagram session, profil qidiruvi va media adapterlari uchun
asos mavjud, ammo joriy public handler ataylab o‘chirilgan. Instagram link
kelganda bot vaqtincha xizmat ulanmaganini bildiradi. Uni yoqishdan oldin
platformaning amaldagi qoidalari, login/session oqimi va rate-limitlarini
alohida tekshiring.

Instagram uchun shaxsiy asosiy akkauntingizni ishlatmang. Platforma login va
avtomatlashtirilgan yuklashlarni istalgan vaqtda cheklashi mumkin.

## Xavfsiz terminal boshqaruvi

Bot ichida owner/admin komandalar yo‘q. Web-admin ham mavjud emas. MTProto
sozlamalari server terminalidagi `manage.py` bilan boshqariladi.

### MTProto tayyorlash

1. `my.telegram.org` orqali `API_ID` va `API_HASH` oling.
2. Session shifrlash kalitini yarating:

```bash
python manage.py keygen
```

3. Natijani `.env` ichiga yozing:

```dotenv
API_ID=123456
API_HASH=replace_with_api_hash
SESSION_KEY=replace_with_generated_fernet_key
```

### User-account qo‘shish

```bash
python manage.py accounts add
```

Terminalda QR chiqadi. Uni telefoningizdagi Telegram orqali skanerlang:

```text
Telegram → Settings → Devices → Link Desktop Device
```

2FA yoqilgan bo‘lsa, parol terminalda yashirin kiritiladi. Muvaffaqiyatli
login’dan keyin:

- session string xotirada olinadi;
- `SESSION_KEY` bilan Fernet orqali shifrlanadi;
- `accounts.db` ichiga saqlanadi;
- private storage kanal yaratiladi;
- `BOT_USERNAME` dagi bot kanalga texnik administrator qilinadi.

Akkauntlarni boshqarish:

```bash
python manage.py accounts list
python manage.py accounts disable 123456789
python manage.py accounts enable 123456789
python manage.py accounts setup-channel 123456789
python manage.py accounts remove 123456789
```

### Tashqi bot ulash

Avval `accounts list` orqali MTProto account ID’larini oling:

```bash
python manage.py accounts list
```

So‘ng `.env` ichidagi `EXTERNAL_BOTS_JSON` ni bitta qatorda yozing:

```dotenv
EXTERNAL_BOTS_JSON=[{"username":"savedinstabot","platforms":["instagram"],"accounts":[123456789],"active":true},{"username":"XTwitter_downloaderbot","platforms":["tiktok","twitter","snapchat"],"accounts":[123456789,987654321],"active":true}]
```

Har bir object maydonlari:

| Maydon | Tavsif |
|---|---|
| `username` | Tashqi bot username’i; `@` ixtiyoriy |
| `platforms` | `youtube`, `facebook`, `instagram`, `tiktok`, `twitter`, `snapchat` ro‘yxati |
| `accounts` | Shu botga yozishi mumkin bo‘lgan MTProto user ID’lari |
| `active` | `true` — ishlaydi, `false` — vaqtincha o‘chirilgan |

Bir platformaga bir nechta faol bot biriktirilsa, har bir so‘rovda ulardan biri
tasodifiy tanlanadi. Sozlamani ko‘rish va tekshirish:

```bash
python manage.py bots list
python manage.py bots validate
```

`validate` JSON sintaksisini, platformalarni va barcha `accounts` ID’lari
`accounts.db` ichida mavjudligini tekshiradi. `.env` o‘zgargach ishlayotgan
bot jarayonini qayta ishga tushiring.

## BotFather sozlamalari

Quyidagilar ixtiyoriy:

- `/setinline` — inline qidiruvni yoqish;
- `/setprivacy` → `Disable` — guruhdagi oddiy linklarni ko‘rish;
- bot komandalarini `/setcommands` orqali ro‘yxatdan o‘tkazish.

Tavsiya etiladigan komandalar:

```text
start - Botni ishga tushirish
lang - Tilni almashtirish
invite - Shaxsiy taklif havolasi
trend - Mashhur qo‘shiqlar
top - Oylik referral reytingi
chat - Anonim chat
stop - Anonim suhbatni tugatish
next - Keyingi suhbatdosh
```

## Production’da ishga tushirish

`/etc/systemd/system/gozilla-bot.service`:

```ini
[Unit]
Description=Gozilla Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=gozilla
WorkingDirectory=/opt/gozilla
ExecStart=/opt/gozilla/.venv/bin/python /opt/gozilla/bot.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gozilla-bot
sudo systemctl status gozilla-bot
journalctl -u gozilla-bot -f
```

## Xavfsizlik modeli

- secret va tokenlar kodga yozilmaydi — faqat `.env` orqali olinadi;
- `.env`, cookie, SQLite DB va session fayllari Git’dan chiqarilgan;
- MTProto session string ochiq holda diskka yozilmaydi;
- `accounts.db` va `bots.db` yaratilganda `0600` ruxsat o‘rnatiladi;
- admin endpoint, admin panel va Telegram owner handlerlari yo‘q;
- terminal QR tokeni bir martalik bo‘lib, faqat lokal terminalda ko‘rinadi;
- har bir servis uchun alohida Telegram/Instagram akkaunt ishlatish tavsiya etiladi.

Public repository’ga push qilishdan oldin:

```bash
git status --short
git diff --check
find . -maxdepth 2 -type f \
  \( -name '.env' -o -name '*.db' -o -name 'cookies.txt' -o -name '*.session' \)
```

Hech qachon quyidagilarni commit qilmang:

- `.env`;
- `accounts.db`, `bots.db`, `stats.db`, `chat.db`;
- `cookies.txt`;
- `.ig_session*`;
- Telegram session yoki QR token;
- `SESSION_KEY`.

## Cheklovlar

- YouTube va boshqa platformalar format yoki anti-bot talablarini o‘zgartirishi mumkin.
- YouTube ayrim server IP’larida cookie talab qilishi mumkin.
- FFmpeg bo‘lmasa audio konvertatsiya va stream birlashtirish ishlamaydi.
- Bot API va MTProto’ning amaldagi limitlari Telegram tomonidan belgilanadi.
- Tashqi bot adapterining barqarorligi o‘sha botga bog‘liq.
- SQLite bitta serverdagi bot uchun qulay; juda katta trafikda alohida DB
  va task queue ishlatish maqsadga muvofiq.

## Hissa qo‘shish

Issue, taklif va pull requestlar ochiq. Yaxshi contribution misollari:

- yangi media platforma adapteri;
- testlar va CI;
- Docker/Docker Compose konfiguratsiyasi;
- PostgreSQL yoki Redis backend;
- rate-limit va observability;
- yangi tarjimalar;
- Instagram adapterini xavfsiz va amaldagi API holatiga mos tiklash.

O‘zgarish yuborishdan oldin:

```bash
python -m py_compile *.py
git diff --check
```

## Huquqiy ogohlantirish

Bu loyiha ta’limiy va shaxsiy foydalanish uchun taqdim etiladi. Media yuklash,
saqlash yoki qayta tarqatishda platforma shartlari, mahalliy qonunlar va
mualliflik huquqlariga rioya qilish foydalanuvchining javobgarligidadir.

Loyiha Telegram, YouTube, Instagram yoki boshqa platformalar bilan rasmiy
bog‘lanmagan.

---

Gozilla — murakkab Telegram botni bitta serverda, admin panelsiz va xavfsiz
terminal boshqaruvi bilan qurish mumkinligini ko‘rsatadigan amaliy loyiha.
