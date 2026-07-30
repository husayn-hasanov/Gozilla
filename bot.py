"""
YouTube + Instagram yuklash Telegram boti.

- YouTube linki  -> mavjud formatlar o'qiladi, inline tugma orqali sifat tanlanadi.
- Instagram link -> reel/post/karusel media yuklab, foydalanuvchiga yuboriladi.

Obunasiz, reklamasiz. Link tashlansa — bot darhol ishlaydi.

Kerakli kutubxonalar:
    pip install python-telegram-bot yt-dlp instaloader python-dotenv
Tizimda FFmpeg ham o'rnatilgan bo'lishi shart (video+audio birlashtirish, MP3 uchun).

.env faylga yoz:
    BOT_TOKEN=botfather_tokeningiz
    IG_USERNAME=...   (ixtiyoriy — Instagram login)
    IG_PASSWORD=...   (ixtiyoriy)
"""

import asyncio
import contextlib
import html
import datetime as dt
import os
import re
import tempfile
import threading
import time
from urllib.parse import urlparse, unquote, quote, quote_plus, parse_qs

import instaloader
import requests
import yt_dlp
from dotenv import load_dotenv
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InlineQueryResultCachedAudio,
    InputMediaPhoto,
    InputMediaVideo,
    InputTextMessageContent,
    ReplyKeyboardMarkup,
)
from telegram.constants import ChatType
from telegram.ext import (
    Application,
    CommandHandler,
    InlineQueryHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)

import i18n
import ringtone
from i18n import get_lang, set_lang, t
from stats import get_stats

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
IG_USERNAME = os.getenv("IG_USERNAME")
IG_PASSWORD = os.getenv("IG_PASSWORD")
# 2FA (authenticator) maxfiy kaliti — ixtiyoriy. Berilsa, bot avtomatik qayta
# login paytida bir martalik kodni O'ZI generatsiya qiladi (pyotp orqali), hech
# kim aralashmasdan. Instagram Settings > Two-factor > Authenticator app'da
# QR ostidagi "key" (masalan: "abcd efgh ...") shu yerga yoziladi.
IG_TOTP_SECRET = os.getenv("IG_TOTP_SECRET")
# Admin/owner roli ataylab o'chirilgan. Qiymat .env orqali o'zgarmaydi.
OWNER_ID = 0
# Bot kanali: haftalik trend postlari va oylik konkurs e'lonlari shu kanalga
# yuboriladi (bot kanalda ADMIN bo'lishi kerak). Majburiy obuna YO'Q — bot
# to'liq tekin. Bo'sh qoldirsangiz kanalga post yuborilmaydi.
REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "")

# ⭐ Yulduz mukofoti: har bir taklif = +STAR_PER_REF yulduz (bot ichki balansi).
# STAR_WITHDRAW_MIN ga yetganda user yechib olish orderini qoldiradi — owner
# real Telegram Stars'ni qo'lda o'tkazib, orderni yopadi. STAR_PER_REF=0 = o'chiq.
STAR_PER_REF = int(os.getenv("STAR_PER_REF") or "1")
STAR_WITHDRAW_MIN = int(os.getenv("STAR_WITHDRAW_MIN") or "100")

# Oylik referral konkursi: sovrin matni leaderboard va e'londa ko'rsatiladi
# (bo'sh = sovrin qatori chiqmaydi). CONTEST_CHANNEL_POST=1 bo'lsa, oy yakunida
# g'oliblar REQUIRED_CHANNEL'ga avtomatik e'lon qilinishi mumkin.
CONTEST_PRIZE = os.getenv("CONTEST_PRIZE", "")
CONTEST_CHANNEL_POST = os.getenv("CONTEST_CHANNEL_POST", "0") == "1"

# Haftalik trend posti: REQUIRED_CHANNEL'ga haftada bir marta TOP-10 qo'shiq
# (har biri bot deep-linkli tugma — bosgan odam qo'shiqni PM'da oladi).
# Kanal kontent oladi, kanaldagilar botga qaytadi. 0 = o'chiq.
WEEKLY_TREND_POST = os.getenv("WEEKLY_TREND_POST", "0") == "1"
WEEKLY_TREND_DAY = int(os.getenv("WEEKLY_TREND_DAY") or "4")     # 0=Du .. 6=Yak (4=Juma)
WEEKLY_TREND_HOUR = int(os.getenv("WEEKLY_TREND_HOUR") or "18")  # mahalliy soat

# Playlist'dan bir martada yuboriladigan treklar chegarasi.
PLAYLIST_MAX = int(os.getenv("PLAYLIST_MAX") or "20")

# Inline rejim (@bot yozib qidirish) — BotFather'da /setinline yoqilgach 1 qiling.
INLINE_ENABLED = os.getenv("INLINE_ENABLED", "0") == "1"
# Guruh rejimi: guruhlarda link tashlansa yuklab beradi.
GROUPS_ENABLED = os.getenv("GROUPS_ENABLED", "1") == "1"

# Telegram bot oddiy holatda 50 MB gacha fayl yubora oladi
MAX_SIZE_MB = 50

# Har bir yuborilgan media tagiga qo'shiladigan imzo (bot + muallif).
# @username Telegram'da avtomatik bosiladigan link bo'ladi, parse_mode shart emas.
BOT_USERNAME = os.getenv("BOT_USERNAME", "@your_bot")
SIGNATURE = f"\n\n🤖 Bot: {BOT_USERNAME}"
# Telegram caption uzunligi 1024 belgi bilan cheklangan.
CAPTION_LIMIT = 1024


_MD_SPECIALS = str.maketrans({c: "\\" + c for c in "_*[`"})


def _md_escape(text):
    """Markdown (legacy) uchun xavfsiz matn — nomdagi _ * [ ` formatni buzmasin."""
    return (text or "").translate(_MD_SPECIALS)


def _with_signature(caption=None):
    """Caption oxiriga bot va muallif linkini qo'shadi.

    Caption limiti (1024 belgi)dan oshmasligi uchun, kerak bo'lsa asosiy matn
    qisqartirib, imzoga joy qoldiriladi.
    """
    base = caption or ""
    room = CAPTION_LIMIT - len(SIGNATURE)
    if len(base) > room:
        base = base[:room - 1].rstrip() + "…"
    return base + SIGNATURE


def _share_button(user_id, title=None):
    """«Do'stga ulashish» tugmasi — bot havolasini istalgan chatga yuboradi.

    Havola referral formatida (?start=ref_<user_id>): ulashgan odam keyinchalik
    referral hisobiga ham ega bo'ladi. t.me/share/url inline rejim talab qilmaydi.
    """
    lang = get_lang(user_id)
    link = f"https://t.me/{BOT_USERNAME.lstrip('@')}?start=ref_{user_id}"
    if title:
        text = t(lang, "share_text", title=title, bot=BOT_USERNAME)
    else:
        text = t(lang, "share_text_generic", bot=BOT_USERNAME)
    share_url = ("https://t.me/share/url?url=" + quote(link, safe="")
                 + "&text=" + quote(text, safe=""))
    return InlineKeyboardButton(t(lang, "btn_share"), url=share_url)

# Bir vaqtda nechta og'ir yuklash ishlashi mumkin (qolganlari navbatda kutadi).
MAX_CONCURRENT_DOWNLOADS = int(os.getenv("MAX_CONCURRENT_DOWNLOADS") or "3")
download_semaphore = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)

# Katta fayllarni kanalga yuklash uchun ALOHIDA slotlar: download sloti yuklab
# olish tugashi bilan bo'shaydi, sekin upload yangi yuklashlarni to'smaydi.
MAX_CONCURRENT_UPLOADS = int(os.getenv("MAX_CONCURRENT_UPLOADS") or "3")
upload_semaphore = asyncio.Semaphore(MAX_CONCURRENT_UPLOADS)

# Bitta foydalanuvchi bir vaqtda nechta yuklash qila olishi (qolgan userlarga
# o'rin qolishi uchun). Har userga alohida semaphore beramiz.
MAX_PER_USER = int(os.getenv("MAX_PER_USER") or "2")
_user_semaphores = {}


def _user_sem(user_id):
    """Foydalanuvchiga tegishli semaphore (birinchi marta so'ralganda yaratiladi)."""
    sem = _user_semaphores.get(user_id)
    if sem is None:
        sem = asyncio.Semaphore(MAX_PER_USER)
        _user_semaphores[user_id] = sem
    return sem


# Bitta yuklash uchun maksimal vaqt (sekund). Osilgan/cheksiz cho'zilgan yuklash
# shu vaqtdan keyin to'xtatiladi va band qilgan slotini ozod qiladi.
DOWNLOAD_TIMEOUT = int(os.getenv("DOWNLOAD_TIMEOUT") or "1800")  # 30 daqiqa

# Bitta katta-fayl uploadi (MTProto kanalga) uchun maksimal vaqt.
UPLOAD_TIMEOUT = int(os.getenv("UPLOAD_TIMEOUT") or "1800")

# yt-dlp fragmentlarni shu qadar parallel yuklaydi (HLS/DASH formatlarda —
# ko'p yuqori-sifatli YouTube oqimlari shunday — sezilarli tezlashtiradi).
YT_FRAG_CONCURRENCY = int(os.getenv("YT_FRAG_CONCURRENCY") or "4")

# Tarmoq turib qolsa yt-dlp shuncha sekunddan keyin xatolik beradi (cheksiz kutmaydi).
SOCKET_TIMEOUT = int(os.getenv("SOCKET_TIMEOUT") or "30")

# YouTube "Sign in to confirm you're not a bot" xatosini bartaraf qilish uchun cookie.
# Ikki usul (ENV orqali sozlanadi):
#   YT_COOKIE_FILE          -> Netscape formatidagi cookies.txt yo'li (serverga mos)
#   YT_COOKIES_FROM_BROWSER -> brauzerdan o'qish, masalan: "chrome" yoki "firefox:Default"
# Eslatma: brauzerdan o'qish faqat shu brauzer o'rnatilgan mashinada ishlaydi.
YT_COOKIE_FILE = os.environ.get("YT_COOKIE_FILE")
YT_COOKIES_FROM_BROWSER = os.environ.get("YT_COOKIES_FROM_BROWSER")


def _yt_cookie_opts():
    """Sozlangan cookie sozlamalarini yt-dlp opts ko'rinishida qaytaradi (bo'sh bo'lishi mumkin)."""
    opts = {}
    if YT_COOKIE_FILE:
        opts["cookiefile"] = YT_COOKIE_FILE
    if YT_COOKIES_FROM_BROWSER:
        # "chrome", "firefox:ProfileName", "chrome::Profile 1" kabi formatni parse qiladi.
        parts = YT_COOKIES_FROM_BROWSER.split(":")
        browser = parts[0] or None
        profile = parts[1] if len(parts) > 1 and parts[1] else None
        keyring = parts[2] if len(parts) > 2 and parts[2] else None
        container = parts[3] if len(parts) > 3 and parts[3] else None
        opts["cookiesfrombrowser"] = (browser, profile, keyring, container)
    return opts


def _is_yt_bot_blocked(exc):
    """YouTube'ning 'Sign in to confirm you're not a bot' xatosini aniqlaydi.

    yt-dlp bu xatolikni exception matnida qaytaradi. Shu so'zlardan birini
    topsak, True qaytaramiz — chaqiruvchi maxsus xabar ko'rsatadi.
    """
    msg = str(exc).lower()
    return ("sign in to confirm" in msg
            or "confirm you're not a bot" in msg
            or "use --cookies" in msg
            or "cookies-from-browser" in msg)


async def _notify_owner_yt_blocked(bot):
    """Admin xabarlari o'chirilgan: xato faqat foydalanuvchiga ko'rsatiladi."""
    return

# Tanlangan formatni (url + title) saqlovchi vaqtinchalik xotira.
# user_data o'rniga shu ishlatiladi — shunda BITTA user ham bir nechta linkни
# parallel yuklay oladi (har biri o'z tokeniga ega, ustma-ust yozilmaydi).
PENDING = {}  # token -> {"url": ..., "title": ...}

# Qo'shiqni aniqlash (Shazam) so'rovlari uchun manba xotirasi.
# token -> descriptor: {"type": "youtube", "url": ...} yoki
#                      {"type": "instagram", "target_id", "is_story", "story_username"}
# PENDING'dan alohida: download tugmasi bosilganda PENDING pop bo'ladi, lekin
# "qo'shiqni aniqlash" tugmasi keyin ham ishlashi kerak.
PENDING_SHAZAM = {}

# Yuklab bo'lingach ko'rsatiladigan "shu kanalning boshqa videolari" ro'yxati.
# token -> {"name": <kanal nomi>, "items": [(item_id, title), ...]}
# YouTube uchun item_id = video_id, Instagram uchun item_id = shortcode.
PENDING_CHANNEL = {}      # YouTube kanal videolari
PENDING_IG_CHANNEL = {}   # Instagram akkaunt videolari


def _remember_shazam(token, descriptor):
    """Aniqlash manbasini token bo'yicha saqlaydi (eng eskisini chiqarib turadi)."""
    if len(PENDING_SHAZAM) > 500:
        PENDING_SHAZAM.pop(next(iter(PENDING_SHAZAM)), None)
    PENDING_SHAZAM[token] = descriptor


# Qo'shiq matni (lyrics) + tarjima tugmalari uchun xotira.
# token -> {"title", "artist", "lyrics": str|None, "fetched": bool}
# lyrics birinchi yuklanishdan keyin keshlanadi; fetched=True,lyrics=None — topilmadi.
PENDING_LYRICS = {}


def _remember_lyrics(token, descriptor):
    """Qo'shiq matni so'rovini token bo'yicha saqlaydi (eng eskisini chiqarib turadi)."""
    if len(PENDING_LYRICS) > 500:
        PENDING_LYRICS.pop(next(iter(PENDING_LYRICS)), None)
    PENDING_LYRICS[token] = descriptor


# Matnli qidiruv natijalari: token -> [(video_id, title, duration, uploader), ...]
# Foydalanuvchi qo'shiq nomi yoki matn qatorini yozganda ko'rsatilgan ro'yxat.
PENDING_SEARCH = {}


def _remember_search(token, items):
    """Qidiruv natijalarini token bo'yicha saqlaydi (eng eskisini chiqarib turadi)."""
    if len(PENDING_SEARCH) > 500:
        PENDING_SEARCH.pop(next(iter(PENDING_SEARCH)), None)
    PENDING_SEARCH[token] = items

# Instagram yuklashlarni ketma-ket bajaramiz — bir paytda ko'p so'rov yuborsak
# Instagram akkauntni vaqtincha bloklab qo'yishi mumkin.
instagram_lock = asyncio.Lock()

# Instagram session faylini (cookie importi yoki login orqali) shu yerda saqlaymiz.
# ig_import_session.py shu faylni yaratadi; .env da IG_SESSION_FILE bilan o'zgartirsa bo'ladi.
IG_SESSION_FILE = os.getenv(
    "IG_SESSION_FILE", os.path.join(os.path.dirname(__file__), ".ig_session")
)
# Sessiya kim uchun ekanini (username) shu yonma-yon faylda saqlaymiz.
IG_USER_SIDECAR = IG_SESSION_FILE + ".user"
ig_logged_in = False  # ishga tushishda yangilanadi
# Faol login username — sessiya faylidan yoki .env (IG_USERNAME) dan keladi.
IG_LOGIN_USER = IG_USERNAME

# --- Linklarni aniqlovchi regexlar ---
YOUTUBE_REGEX = re.compile(r"(https?://)?(www\.)?(youtube\.com|youtu\.be)/\S+")
# Instagram: /p/, /reel/, /reels/, /tv/ ko'rinishlari va shortcode'ni ushlaydi
INSTAGRAM_REGEX = re.compile(
    r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
# Instagram stories: /stories/<username>/<media_id> — (username, media_id) ni ushlaydi.
# Stories'ni yuklash uchun login majburiy (anonim ko'ra olmaydi).
INSTAGRAM_STORY_REGEX = re.compile(
    r"instagram\.com/stories/([\w.]+)/(\d+)",
    re.IGNORECASE,
)

# Twitter (X.com) linklari
TWITTER_REGEX = re.compile(
    r"https?://(?:[\w-]+\.)*(?:twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com|fixupx\.com)/",
    re.IGNORECASE
)

# TikTok: to'liq havola ham, vm./vt. qisqartmalari ham
TIKTOK_REGEX = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)*tiktok\.com/",
    re.IGNORECASE,
)

# Facebook: facebook.com, fb.com, fb.watch (qisqa havola)
FACEBOOK_REGEX = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)*(?:facebook\.com|fb\.com|fb\.watch|fb\.me)/",
    re.IGNORECASE,
)

# Snapchat: spotlight, /p/, /add/ va boshqalar
SNAPCHAT_REGEX = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)*snapchat\.com/",
    re.IGNORECASE,
)

# Tashqi botlarga yo'naltirish va statistika uchun platforma nomlari.
# Tartib muhim: instagram tekshiruvi eng oldin (story/post regexlari aniqroq).
PLATFORMS = ("instagram", "youtube", "tiktok", "facebook", "twitter", "snapchat")


def detect_platform(text: str) -> str | None:
    """Matndagi havoladan platforma nomini aniqlaydi (topilmasa None)."""
    if INSTAGRAM_REGEX.search(text) or INSTAGRAM_STORY_REGEX.search(text):
        return "instagram"
    if YOUTUBE_REGEX.search(text):
        return "youtube"
    if TIKTOK_REGEX.search(text):
        return "tiktok"
    if FACEBOOK_REGEX.search(text):
        return "facebook"
    if TWITTER_REGEX.search(text):
        return "twitter"
    if SNAPCHAT_REGEX.search(text):
        return "snapchat"
    return None

# Matndan birinchi http(s) linkni ajratib olish (YouTube/Instagram bo'lmaganlar uchun).
URL_REGEX = re.compile(r"https?://\S+")

# To'g'ridan-to'g'ri fayl sifatida yuklanadigan kengaytmalar (yt-dlp emas, oddiy HTTP).
DIRECT_VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv"}
DIRECT_AUDIO_EXTS = {".mp3", ".m4a", ".ogg", ".oga", ".wav", ".flac", ".aac", ".opus"}
DIRECT_FILE_EXTS = DIRECT_VIDEO_EXTS | DIRECT_AUDIO_EXTS | {
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar", ".apk",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic",
}
# To'g'ridan fayl yuklashda ruxsat etilgan maksimal hajm (HEAD orqali oldindan tekshiriladi).
DIRECT_MAX_MB = 2000

# Stories'ni instaloader'ning graphql yo'li bilan emas, mobil API orqali olamiz:
# Instagram www.instagram.com graphql endpoint'larini bloklab qo'ygan (401), lekin
# i.instagram.com mobil API'si shu sessiya cookie'lari bilan ishlaydi (200).
IG_MOBILE_API = "https://i.instagram.com/api/v1"
IG_APP_ID = "936619743392459"  # Instagram web app-id (mobil API uchun shart)
# Sessiya cookie'lari BRAUZERDAN (web sessionid) olingani uchun so'rovlarni ham
# AYNAN web (desktop) User-Agent bilan yuboramiz. Avval mobil ilova UA'si
# ("Instagram ... Android") ishlatilardi — web sessionid + Android UA nomuvofiqligi
# bois Instagram sessiyani darrov bekor qilardi ("login kerak" + sessiya o'lishi).
IG_WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
IG_MOBILE_HEADERS = {"User-Agent": IG_WEB_UA, "x-ig-app-id": IG_APP_ID}


def _ig_apply_ua(loader):
    """Instaloader sessiyasining UA'sini web UA'ga moslaydi (graphql/test_login ham).

    Mobil-API so'rovlari IG_MOBILE_HEADERS bilan baribir web UA yuboradi; bu esa
    instaloader'ning ICHKI so'rovlarini ham (zaxira graphql yo'li) mos qiladi.
    """
    try:
        loader.context._session.headers["User-Agent"] = IG_WEB_UA
    except Exception:
        pass
    return loader


# --------------------------------------------------------------------------- #
# Instagram: avtomatik qayta login + 2FA/challenge (captcha) yechish
# --------------------------------------------------------------------------- #
# Cookie-sessiya vaqti-vaqti bilan eskiradi yoki Instagram uni bekor qiladi
# ("login kerak", 401). Shunda bot IG_USERNAME/IG_PASSWORD bilan AVTOMATIK qayta
# login qiladi va uzilgan yuklashni qayta urinadi. Agar 2FA (authenticator)
# yoqilgan bo'lsa va IG_TOTP_SECRET berilgan bo'lsa — bir martalik kodni bot
# o'zi generatsiya qiladi (to'liq avtomatik). Agar Instagram email/SMS kodi yoki
# captcha/"bu sizmi?" tasdig'ini so'rasa (buni dasturiy hal qilib bo'lmaydi),
# bot EGASIGA Telegram orqali xabar yuboradi; egasi kelgan kodni /ig_code <kod>
# bilan yuboradi yoki captcha'ni brauzerda tasdiqlab, sessiyani yangilaydi.

IG_RELOGIN_COOLDOWN = 300   # soniya: muvaffaqiyatsiz login'dan keyin qayta urinmaslik oralig'i
_ig_relogin_lock = threading.Lock()   # bir vaqtda faqat bitta login urinishi
_ig_relogin_at = 0.0                   # oxirgi login urinishi vaqti (monotonic; cooldown uchun)
_ig_session_mtime = 0.0                # sessiya faylining so'nggi yuklangan mtime'i
# 2FA/challenge kutayotgan loader — owner /ig_code yuborganda shu bilan yakunlanadi.
_ig_pending = None          # {"loader":..., "kind": "2fa"|"checkpoint", "info": str}
_ig_pending_lock = threading.Lock()


def _ig_totp_now():
    """IG_TOTP_SECRET dan joriy 6 xonali TOTP kodni qaytaradi. Kalit/pyotp yo'q bo'lsa None."""
    if not IG_TOTP_SECRET:
        return None
    try:
        import pyotp
    except ImportError:
        print("2FA avtomatik kodi uchun pyotp kerak:  pip install pyotp")
        return None
    try:
        secret = IG_TOTP_SECRET.replace(" ", "").upper()
        return pyotp.TOTP(secret).now()
    except Exception as e:
        print(f"TOTP kod generatsiya qilinmadi (IG_TOTP_SECRET ni tekshiring): {e}")
        return None


def _ig_set_pending(loader, kind, info):
    """Owner kodi kutilayotgan holatni saqlaydi (2FA yoki checkpoint)."""
    global _ig_pending
    with _ig_pending_lock:
        _ig_pending = {"loader": loader, "kind": kind, "info": info}


def _ig_challenge_url(msg):
    """Login xatosi matnidan checkpoint/challenge sahifasining TO'LIQ URL'ini ajratadi.

    Instaloader xatoda nisbiy yo'l beradi ("Point your browser to
    /auth_platform/?apc=..." yoki /challenge/...) — owner brauzerda ochishi
    uchun instagram.com bilan to'ldiramiz. Topilmasa None.
    """
    m = re.search(
        r"(https?://[^\s\"']+|/(?:challenge|auth_platform)[^\s\"']*)", msg or "")
    if not m:
        return None
    url = m.group(1).rstrip(".,)")
    if url.startswith("/"):
        url = "https://www.instagram.com" + url
    return url


def _ig_finalize_login(loader, username):
    """Muvaffaqiyatli login'dan keyin sessiyani saqlab, global holatni yangilaydi."""
    global ig_logged_in, IG_LOGIN_USER, _ig_pending, _ig_session_mtime
    _ig_apply_ua(loader)
    loader.save_session_to_file(IG_SESSION_FILE)
    if os.path.exists(IG_SESSION_FILE):
        _ig_session_mtime = os.path.getmtime(IG_SESSION_FILE)
    # Bot qayta ishga tushganda username'ni bilishi uchun yonma-yon saqlaymiz.
    try:
        with open(IG_USER_SIDECAR, "w", encoding="utf-8") as f:
            f.write(username)
    except OSError:
        pass
    ig_logged_in = True
    IG_LOGIN_USER = username
    with _ig_pending_lock:
        _ig_pending = None


def _ig_relogin():
    """IG_USERNAME/IG_PASSWORD (+ TOTP) bilan avtomatik qayta login (sinxron, threadda).

    Qaytaradi dict {"status": ...}:
      - "ok"          : login bo'ldi, sessiya saqlandi.
      - "2fa_needed"  : 2FA kod kerak (TOTP yo'q/xato) — owner /ig_code yuborsin.
      - "checkpoint"  : Instagram tasdiq/captcha so'radi — owner brauzerda hal qilsin.
      - "no_creds"    : IG_USERNAME/IG_PASSWORD berilmagan.
      - "cooldown"    : yaqinda urinilgan, hozircha kutamiz ("retry_in" soniya).
      - "failed"      : boshqa xato ("error" da matn).
    """
    global _ig_relogin_at
    if not (IG_USERNAME and IG_PASSWORD):
        return {"status": "no_creds"}

    # Bir vaqtda faqat bitta login; parallel so'rovlar navbat kutadi. Lock ichida
    # cooldown'ni tekshiramiz — tez-tez login IG "challenge"ini keltirib chiqaradi.
    with _ig_relogin_lock:
        if os.path.exists(IG_SESSION_FILE):
            mtime = os.path.getmtime(IG_SESSION_FILE)
            if mtime > _ig_session_mtime:
                # Sessiya boshqa jarayon (masalan, admin panel) orqali yangilangan
                loader = _ig_apply_ua(instaloader.Instaloader(quiet=True))
                try:
                    loader.load_session_from_file(IG_LOGIN_USER, IG_SESSION_FILE)
                    _ig_finalize_login(loader, IG_LOGIN_USER)
                    _ig_relogin_at = 0.0
                    return {"status": "ok"}
                except Exception:
                    pass

        now = time.monotonic()
        if _ig_relogin_at and now - _ig_relogin_at < IG_RELOGIN_COOLDOWN:
            # Yaqinda urinilgan. Agar shu orada boshqa oqim login qilib bo'lgan
            # bo'lsa — tayyor "ok". Aks holda hozircha kutamiz.
            if ig_logged_in:
                return {"status": "ok"}
            return {"status": "cooldown",
                    "retry_in": int(IG_RELOGIN_COOLDOWN - (now - _ig_relogin_at))}
        _ig_relogin_at = now

        loader = _ig_apply_ua(instaloader.Instaloader(quiet=True))
        try:
            loader.login(IG_USERNAME, IG_PASSWORD)
        except instaloader.exceptions.TwoFactorAuthRequiredException:
            # 2FA — avval TOTP bilan avtomatik urinamiz.
            code = _ig_totp_now()
            if code:
                try:
                    loader.two_factor_login(code)
                except Exception as e:
                    _ig_set_pending(loader, "2fa", str(e))
                    return {"status": "2fa_needed", "error": str(e)}
            else:
                _ig_set_pending(loader, "2fa", "authenticator kodi kerak")
                return {"status": "2fa_needed"}
        except instaloader.exceptions.BadCredentialsException as e:
            return {"status": "failed", "error": f"Parol noto'g'ri: {e}"}
        except instaloader.exceptions.LoginException as e:
            msg = str(e)
            low = msg.lower()
            if "checkpoint" in low or "challenge" in low or "captcha" in low:
                _ig_set_pending(loader, "checkpoint", msg)
                return {"status": "checkpoint", "error": msg,
                        "url": _ig_challenge_url(msg)}
            return {"status": "failed", "error": msg}
        except Exception as e:
            return {"status": "failed", "error": str(e)}

        # Login (yoki TOTP 2FA) muvaffaqiyatli.
        _ig_finalize_login(loader, IG_USERNAME)
        print(f"Instagram: '{IG_USERNAME}' avtomatik qayta login qilindi.")
        return {"status": "ok"}


def _ig_submit_code(code):
    """Owner yuborgan 2FA kodi bilan kutilayotgan login'ni yakunlaydi.

    Qaytaradi (ok: bool, message: str).
    """
    with _ig_pending_lock:
        pending = _ig_pending
    if not pending:
        return False, "Hozir kutilayotgan login yo'q. Avval /ig_login yuboring."
    if pending["kind"] != "2fa":
        return False, (
            "Bu holat kod bilan yakunlanmaydi (captcha/checkpoint).\n"
            "Brauzerda Instagram'ni oching, tasdiqlang, so'ng sessiyani yangilang:\n"
            "`python ig_import_session.py --browser firefox`"
        )
    loader = pending["loader"]
    try:
        loader.two_factor_login(code.strip())
    except Exception as e:
        return False, f"❌ Kod qabul qilinmadi: {e}\nTo'g'ri kodni qayta yuboring: /ig_code <kod>"
    _ig_finalize_login(loader, IG_USERNAME or loader.context.username)
    return True, f"✅ Login yangilandi ({IG_LOGIN_USER}). Endi linklarni qayta tashlang."


def _ig_relogin_user_text(result, lang="uz"):
    """Qayta login natijasiga qarab FOYDALANUVCHIGA ko'rsatiladigan xabar."""
    st = result.get("status")
    if st == "2fa_needed":
        return t(lang, "ig_2fa_wait")
    if st == "checkpoint":
        return t(lang, "ig_checkpoint_wait")
    if st == "cooldown":
        return t(lang, "ig_cooldown", sec=result.get("retry_in", 60))
    if st == "no_creds":
        return t(lang, "ig_login_needed")
    # failed va boshqalar
    return t(lang, "ig_relogin_failed")


def _ig_relogin_owner_text(result):
    """Owner'ga yuboriladigan XABAR (kerak bo'lsa). Xabar shart bo'lmasa None."""
    st = result.get("status")
    if st == "2fa_needed":
        return ("🔐 *Instagram 2FA kod so'radi.*\n"
                "Authenticator/SMS'dan kelgan kodni yuboring:\n"
                "`/ig_code 123456`\n\n"
                "(2FA'ni to'liq avtomatlashtirish uchun .env ga `IG_TOTP_SECRET` yozing.)")
    if st == "checkpoint":
        url = result.get("url") or _ig_challenge_url(result.get("error", ""))
        if url:
            steps = (f"1️⃣ [Checkpoint sahifasini ochish]({url})\n"
                     f"   ({IG_USERNAME} bilan kirgan brauzerda oching va "
                     "captcha/\"bu sizmi?\"ni tasdiqlang)\n"
                     "2️⃣ Tasdiqlagach botga `/ig_login` yuboring — qayta kiradi.")
        else:
            info = result.get("error", "")
            steps = ("Brauzerda Instagram'ni oching, \"bu sizmi?\"/captcha'ni "
                     "tasdiqlang, so'ng sessiyani yangilang:\n"
                     "`python ig_import_session.py --browser firefox`\n\n"
                     f"`{info[:300]}`")
        return ("🔐 *Instagram xavfsizlik tasdig'i (captcha/checkpoint).*\n"
                f"{steps}\n\n"
                "💡 Doimiy avto-login uchun: akkauntda authenticator 2FA yoqib, "
                ".env ga `IG_TOTP_SECRET` yozing — Instagram checkpoint o'rniga "
                "2FA kod so'raydi va bot uni o'zi kiritadi.")
    if st == "failed":
        return ("⚠️ *Instagram avtomatik login muvaffaqiyatsiz.*\n"
                f"`{str(result.get('error', ''))[:300]}`")
    return None


async def _ig_notify_owner(context, result):
    """Owner aralashuvi kerak bo'lsa, unga Telegram orqali xabar yuboradi."""
    text = _ig_relogin_owner_text(result)
    if not text or not OWNER_ID:
        return
    try:
        await context.bot.send_message(OWNER_ID, text, parse_mode="Markdown")
    except Exception:
        pass


class _IGAuthPending(Exception):
    """Avtomatik login yakunlanmadi; `.user_msg` — foydalanuvchiga ko'rsatiladigan matn."""

    def __init__(self, user_msg):
        super().__init__(user_msg)
        self.user_msg = user_msg


async def _ig_download_or_relogin(context, target_id, tmp, is_story,
                                  story_username, lang="uz"):
    """Sessiya hovuzidan ishlaydigan Instagram akkauntini topib yuklaydi."""
    from ig_store import get_ig_store
    store = get_ig_store()
    
    max_attempts = 10
    
    for _ in range(max_attempts):
        loader, username = await asyncio.to_thread(store.get_working_loader)
        
        if loader is None:
            if is_story:
                raise _IGAuthPending(t(lang, "ig_session_broken"))
            # Anonim yuklash urinamiz
            try:
                return await asyncio.to_thread(
                    _ig_download, target_id, tmp, is_story, story_username, None)
            except (instaloader.exceptions.LoginRequiredException, requests.exceptions.HTTPError, instaloader.exceptions.ConnectionException):
                raise _IGAuthPending(t(lang, "ig_session_broken"))
                
        try:
            return await asyncio.to_thread(
                _ig_download, target_id, tmp, is_story, story_username, loader)
        except instaloader.exceptions.LoginRequiredException:
            await asyncio.to_thread(store.mark_cooldown, username, 30)
            continue
        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code in (400, 401, 403):
                await asyncio.to_thread(store.mark_cooldown, username, 30)
                continue
            raise
        except instaloader.exceptions.ConnectionException as e:
            if "401" in str(e) or "400" in str(e):
                await asyncio.to_thread(store.mark_cooldown, username, 30)
                continue
            raise
            
    raise _IGAuthPending(t(lang, "ig_session_broken"))


def human_size(num_bytes):
    """Baytni MB/KB ko'rinishida chiqaradi."""
    if not num_bytes:
        return "?"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1:
        return f"{mb:.1f}MB"
    return f"{num_bytes / 1024:.1f}KB"


# --------------------------------------------------------------------------- #
# Statistika yozish
# --------------------------------------------------------------------------- #

def _stats_touch(user):
    """Foydalanuvchini statistikaga yozadi (yangi yoki mavjud)."""
    s = get_stats()
    if s:
        try:
            s.touch_user(user.id, user.username or "", user.full_name or "")
        except Exception:
            pass


def _stats_request(user_id, kind, url=None):
    """Bitta yuklash so'rovini yozadi (kind: 'youtube' | 'instagram' | ...).

    url — foydalanuvchi yuborgan link (admin panelda ko'rsatiladi);
    'search' uchun qidiruv matni yoziladi.
    """
    s = get_stats()
    if s:
        try:
            s.log_request(user_id, kind, (url or None) and str(url)[:500])
        except Exception:
            pass


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner uchun statistika: userlar va so'rovlar (bugun/hafta/oy)."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    s = get_stats()
    if not s:
        await update.message.reply_text("Statistika bazasi mavjud emas.")
        return
    d = s.summary()
    kinds = d.get("by_kind", {})
    yt = kinds.get("youtube", 0)
    ig = kinds.get("instagram", 0)
    shz = kinds.get("shazam", 0)
    text = (
        "📊 *Statistika*\n\n"
        f"👥 Jami userlar: *{d['total_users']}*\n"
        f"➕ Yangi user — bugun: *{d['new_today']}*  |  "
        f"hafta: *{d['new_week']}*  |  oy: *{d['new_month']}*\n\n"
        f"📥 Jami so'rovlar: *{d['total_requests']}*\n"
        f"📥 So'rov — bugun: *{d['req_today']}*  |  "
        f"hafta: *{d['req_week']}*  |  oy: *{d['req_month']}*\n\n"
        f"▶️ YouTube: *{yt}*   📸 Instagram: *{ig}*   🎵 Shazam: *{shz}*"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


# --------------------------------------------------------------------------- #
# Guruh: /inform_all — reply qilingan xabarga barcha ma'lum a'zolarni belgilash
# --------------------------------------------------------------------------- #

# Telegram xabar matni limiti 4096 belgi — mention'lar shu chegaragacha
# bitta xabarga jamlanadi, oshsa keyingi xabarga o'tiladi.
INFORM_TEXT_LIMIT = 4000
# Bir chaqiruvda jami mention chegarasi — juda katta guruhlarda
# flood-ban bo'lmasligi uchun.
INFORM_MAX = 500
# To'liq ro'yxat MTProto orqali bir olingach shuncha vaqt keshdan ishlaymiz —
# har /inform_all da user-akkauntni guruhga qayta qo'shib yurmaslik uchun
# (oradagi kirdi-chiqdilarni track_group_members o'zi kuzatib boradi).
INFORM_SYNC_TTL = dt.timedelta(days=7)


async def track_group_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Guruhdagi har bir xabardan a'zolarni ro'yxatga oladi (/inform_all uchun).

    Bot API guruh a'zolari ro'yxatini bermaydi — shuning uchun bot ko'rgan
    yozuvchilar, qo'shilgan/chiqqanlar bazada yig'ib boriladi. Bot barcha
    xabarlarni ko'rishi uchun privacy o'chirilgan yoki bot admin bo'lishi kerak.
    """
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat or chat.type == ChatType.PRIVATE:
        return
    s = get_stats()
    if not s:
        return
    try:
        u = update.effective_user
        if u and not u.is_bot:
            s.touch_group_member(chat.id, u.id, u.full_name or "")
        for nu in (msg.new_chat_members or []):
            if not nu.is_bot:
                s.touch_group_member(chat.id, nu.id, nu.full_name or "")
        if msg.left_chat_member:
            s.drop_group_member(chat.id, msg.left_chat_member.id)
    except Exception:
        pass


async def inform_all_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reply qilingan xabarga guruhning barcha ma'lum a'zolarini belgilab chiqadi.

    Faqat guruh adminlari (yoki bot owner) ishlatadi. A'zolar: get_chat_administrators
    + bot ilgari guruhda ko'rgan yozuvchilar (group_members jadvali).
    """
    msg = update.message
    if not msg:
        return
    lang = get_lang(update.effective_user.id)
    if update.effective_chat.type == ChatType.PRIVATE:
        await msg.reply_text(t(lang, "inform_only_group"))
        return
    target = msg.reply_to_message
    if not target:
        await msg.reply_text(t(lang, "inform_need_reply"))
        return

    chat_id = update.effective_chat.id
    try:
        admins = await context.bot.get_chat_administrators(chat_id)
    except Exception:
        admins = []
    admin_ids = {a.user.id for a in admins}
    caller = update.effective_user.id
    if admin_ids and caller not in admin_ids and caller != OWNER_ID:
        await msg.reply_text(t(lang, "inform_admins_only"))
        return

    # 1) TO'LIQ ro'yxat — user-akkaunt (MTProto) orqali: Bot API a'zolarni
    #    bermaydi, akkaunt esa butun ro'yxatni o'qiy oladi.
    s = get_stats()
    fetched = []
    store = _get_store()
    # Yaqinda to'liq sinxron bo'lgan bo'lsa, akkauntni bezovta qilmaymiz —
    # keshdagi ro'yxat yetarli (kirdi-chiqdilar baribir kuzatilib boriladi).
    synced_fresh = False
    if s:
        try:
            ts = s.group_synced_at(chat_id)
            synced_fresh = bool(ts and dt.datetime.now() - ts < INFORM_SYNC_TTL)
        except Exception:
            synced_fresh = False
    if store and not synced_fresh:
        try:
            from uploader import list_group_members
            chat = update.effective_chat
            invite = None
            if not chat.username:
                # Private guruh — akkaunt kirishi uchun bir martalik havola
                # (bot admin bo'lsa ishlaydi; bo'lmasa fallback'ka tushamiz).
                try:
                    link = await context.bot.create_chat_invite_link(
                        chat_id, member_limit=1)
                    invite = link.invite_link
                except Exception:
                    invite = None
            fetched, _err = await list_group_members(
                store, chat_id, username=chat.username, invite_link=invite)
            if invite:
                # Havola ishini qildi — guruhda chiqindi bo'lib qolmasin.
                try:
                    await context.bot.revoke_chat_invite_link(chat_id, invite)
                except Exception:
                    pass
        except Exception:
            fetched = []
    if fetched and s:
        # Keshga yozamiz — keyingi safar akkauntsiz ham ro'yxat tayyor bo'ladi.
        try:
            for uid, name in fetched:
                s.touch_group_member(chat_id, uid, name)
            s.mark_group_synced(chat_id)
        except Exception:
            pass

    members = {}
    if fetched:
        members = {uid: name for uid, name in fetched}
    else:
        # 2) Fallback: adminlar + bot guruhda ko'rgan yozuvchilar.
        for a in admins:
            if not a.user.is_bot:
                members[a.user.id] = a.user.full_name or ""
        if s:
            try:
                for uid, name in s.group_member_list(chat_id):
                    members.setdefault(uid, name or "")
            except Exception:
                pass
    # Chaqirgan odamning o'zini belgilash shart emas.
    members.pop(caller, None)
    # Xizmat (MTProto) akkauntlari ro'yxatga tushib qolmasin — kesh eski
    # kirishlardan ularni eslab qolgan bo'lishi mumkin. Lekin akkaunt guruhda
    # admin/owner bo'lsa — u haqiqiy a'zo, ro'yxatda qoladi.
    if store:
        try:
            for acc in store.list():
                uid = acc["user_id"]
                if uid in admin_ids:
                    continue
                if members.pop(uid, None) is not None and s:
                    s.drop_group_member(chat_id, uid)
        except Exception:
            pass
    if not members:
        await msg.reply_text(t(lang, "inform_nobody"))
        return

    # Juda katta guruhda cheksiz mention-sel bo'lmasin (flood/ban xavfi).
    items = list(members.items())[:INFORM_MAX]
    # Hammasini bitta xabarga jamlaymiz; 4096 belgilik limitdan (ko'rinadigan
    # matn bo'yicha) oshsagina keyingi xabarga o'tiladi.
    batches, cur, cur_len = [], [], 0
    for uid, name in items:
        label = name or "👤 user"
        if cur and cur_len + 1 + len(label) > INFORM_TEXT_LIMIT:
            batches.append(cur)
            cur, cur_len = [], 0
        cur.append((uid, label))
        cur_len += len(label) + (1 if cur_len else 0)
    if cur:
        batches.append(cur)
    for i, batch in enumerate(batches):
        text = " ".join(
            f'<a href="tg://user?id={uid}">{html.escape(label)}</a>'
            for uid, label in batch
        )
        try:
            await target.reply_text(text, parse_mode="HTML")
        except Exception:
            break
        if i + 1 < len(batches):
            await asyncio.sleep(1.1)  # flood-limitga tushmaslik uchun


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner uchun barcha buyruqlar ro'yxati."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    text = (
        "🛠 *Admin buyruqlari*\n\n"
        "📊 *Umumiy*\n"
        "/start — botni ishga tushirish va salomlashish\n"
        "/help — shu buyruqlar ro'yxati\n"
        "/stats — userlar va so'rovlar statistikasi (bugun/hafta/oy)\n"
        "/users — foydalanuvchilar ro'yxati (10 tadan, profil havolasi bilan)\n\n"
        "📸 *Instagram login*\n"
        "/ig\\_status — login holati (sessiya, avto-login, 2FA)\n"
        "/ig\\_login — qo'lda qayta login qilish\n"
        "/ig\\_code `<kod>` — 2FA/tasdiq kodini yuborish (bot so'raganda)\n\n"
        "👤 *User-account (MTProto) boshqaruvi*\n"
        "/addaccount — QR-login orqali yangi akkaunt qo'shish (50 MB+ uchun)\n"
        "/accounts — qo'shilgan akkauntlar ro'yxati va holati\n"
        "/delaccount `<user_id>` — akkauntni o'chirish\n"
        "/setupchannel `<user_id>` — akkaunt uchun maxfiy kanal yaratish\n"
        "/cancel — joriy amalni (masalan /addaccount) bekor qilish\n"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


# --------------------------------------------------------------------------- #
# Owner: Instagram login boshqaruvi (/ig_status, /ig_login, /ig_code)
# --------------------------------------------------------------------------- #

async def ig_status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner: Instagram login holatini ko'rsatadi."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    with _ig_pending_lock:
        pending = _ig_pending
    lines = ["📸 *Instagram holati*"]
    lines.append(f"Login: {'✅ bor (`' + str(IG_LOGIN_USER) + '`)' if ig_logged_in else '❌ yo‘q'}")
    lines.append(f"Parol bilan avto-login: {'✅' if (IG_USERNAME and IG_PASSWORD) else '❌ (.env: IG_USERNAME/IG_PASSWORD)'}")
    # TOTP'ni jonli tekshiramiz: kalit to'g'ri formatdami (kod chiqadimi)?
    if not IG_TOTP_SECRET:
        lines.append("2FA avto-kod (TOTP): ❌ (.env: IG_TOTP_SECRET)")
    else:
        code = _ig_totp_now()
        if code:
            lines.append(f"2FA avto-kod (TOTP): ✅ ishlayapti (hozir: `{code}`)")
        else:
            lines.append("2FA avto-kod (TOTP): ⚠️ IG_TOTP_SECRET yaroqsiz "
                         "(base32 kalit bo'lishi kerak yoki pyotp o'rnatilmagan)")
    if pending:
        lines.append(f"⏳ Kutilmoqda: *{pending['kind']}* — /ig_code <kod> yuboring"
                     if pending["kind"] == "2fa"
                     else "⏳ Kutilmoqda: *checkpoint/captcha* — brauzerda hal qiling")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def ig_login_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner: Instagram'ga qo'lda qayta login qildiradi (cooldown'ni ham ko'rsatadi)."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    if not (IG_USERNAME and IG_PASSWORD):
        await update.message.reply_text(
            "❌ .env da IG_USERNAME/IG_PASSWORD yo'q — avtomatik login imkonsiz.\n"
            "Yoki sessiya yarating: `python ig_import_session.py --browser firefox`",
            parse_mode="Markdown")
        return
    msg = await update.message.reply_text("⏳ Instagram'ga login qilinmoqda...")
    result = await asyncio.to_thread(_ig_relogin)
    st = result.get("status")
    if st == "ok":
        await msg.edit_text(f"✅ Login muvaffaqiyatli ({IG_LOGIN_USER}).")
    elif st == "2fa_needed":
        await msg.edit_text("🔐 2FA kod kerak. Kodni yuboring: `/ig_code 123456`",
                            parse_mode="Markdown")
    elif st == "cooldown":
        await msg.edit_text(f"⏳ Yaqinda urinildi. ~{result.get('retry_in', 60)} soniyadan keyin qayta urinib ko'ring.")
    else:
        owner_text = _ig_relogin_owner_text(result) or f"⚠️ Login bo'lmadi: {result.get('error', st)}"
        await msg.edit_text(owner_text, parse_mode="Markdown")


async def ig_code_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner: kutilayotgan 2FA login'ni kod bilan yakunlaydi — `/ig_code 123456`."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await update.message.reply_text("Foydalanish: `/ig_code 123456`", parse_mode="Markdown")
        return
    ok, text = await asyncio.to_thread(_ig_submit_code, parts[1])
    await update.message.reply_text(text, parse_mode="Markdown")


# --------------------------------------------------------------------------- #
# Owner: foydalanuvchilar ro'yxati (10 tadan, sahifalash + profil havolasi)
# --------------------------------------------------------------------------- #

USERS_PAGE_SIZE = 10


def _fmt_dt(s):
    """ISO sanadan faqat 'YYYY-MM-DD HH:MM' qismini oladi (bo'lmasa '?')."""
    if not s:
        return "?"
    return s.replace("T", " ")[:16]


def _build_users_page(s, page):
    """(matn, klaviatura) qaytaradi: 10 ta user + har biriga tugma + navigatsiya."""
    total = s.count_users()
    pages = max(1, (total + USERS_PAGE_SIZE - 1) // USERS_PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    rows = s.list_users(limit=USERS_PAGE_SIZE, offset=page * USERS_PAGE_SIZE)

    lines = [f"👥 Foydalanuvchilar — jami {total} ta",
             f"Sahifa {page + 1}/{pages}  (oxirgi faollik bo'yicha)", ""]
    buttons = []
    for idx, (uid, username, name, first_seen, last_seen) in enumerate(
            rows, start=page * USERS_PAGE_SIZE + 1):
        disp = (name or username or str(uid)).strip()
        handle = f"@{username}" if username else f"id{uid}"
        lines.append(f"{idx}. {disp} · {handle} · faol: {_fmt_dt(last_seen)}")
        # Tugma yorlig'i (Markdown parslanmaydi — xavfsiz).
        label = disp if len(disp) <= 28 else disp[:27] + "…"
        if username:
            label += f" · @{username}"
        buttons.append([InlineKeyboardButton(
            f"👤 {label}", callback_data=f"usr|{uid}")])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Avvalgi", callback_data=f"uspg|{page - 1}"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton("Keyingi ➡️", callback_data=f"uspg|{page + 1}"))
    if nav:
        buttons.append(nav)

    return "\n".join(lines), InlineKeyboardMarkup(buttons)


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Owner: foydalanuvchilar ro'yxatini 10 tadan ko'rsatadi."""
    if not OWNER_ID or update.effective_user.id != OWNER_ID:
        return
    s = get_stats()
    if not s:
        await update.message.reply_text("Statistika bazasi mavjud emas.")
        return
    if s.count_users() == 0:
        await update.message.reply_text("Hozircha foydalanuvchilar yo'q.")
        return
    text, kb = _build_users_page(s, 0)
    await update.message.reply_text(text, reply_markup=kb,
                                    disable_web_page_preview=True)


async def handle_users_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«⬅️/➡️» tugmasi: foydalanuvchilar ro'yxatining boshqa sahifasi ("uspg|<page>")."""
    query = update.callback_query
    await query.answer()
    if not OWNER_ID or query.from_user.id != OWNER_ID:
        return
    s = get_stats()
    if not s:
        return
    page = int(query.data.split("|")[1])
    text, kb = _build_users_page(s, page)
    try:
        await query.edit_message_text(text, reply_markup=kb,
                                      disable_web_page_preview=True)
    except Exception:
        pass  # "message is not modified" va h.k. — jim o'tamiz


async def handle_user_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Foydalanuvchi tugmasi ("usr|<user_id>"): profilini ochish havolasini beradi."""
    query = update.callback_query
    await query.answer()
    if not OWNER_ID or query.from_user.id != OWNER_ID:
        return
    s = get_stats()
    uid = int(query.data.split("|")[1])
    row = s.get_user(uid) if s else None
    if not row:
        await query.message.reply_text("Foydalanuvchi topilmadi.")
        return

    _, username, name, first_seen, last_seen = row
    disp = (name or username or str(uid)).strip()
    details = (
        f"👤 {disp}\n"
        f"🆔 {uid}\n"
        + (f"🔗 @{username}\n" if username else "")
        + f"🕐 Birinchi: {_fmt_dt(first_seen)}\n"
        + f"🕐 Oxirgi: {_fmt_dt(last_seen)}"
    )
    # Profilni ochish tugmasi: username bo'lsa t.me, bo'lmasa tg://user?id=.
    profile_url = f"https://t.me/{username}" if username else f"tg://user?id={uid}"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        "👤 Profilni ochish", url=profile_url)]])
    try:
        await query.message.reply_text(details, reply_markup=kb,
                                       disable_web_page_preview=True)
    except Exception:
        # tg://user?id= tugmasini eski/mos kelmaydigan klient rad etsa — matn-mention
        # havolasi bilan zaxira (profilni baribir ochadi).
        await query.message.reply_text(
            details + f"\n\n[👤 Profilni ochish](tg://user?id={uid})",
            parse_mode="Markdown", disable_web_page_preview=True)


def _menu_keyboard(lang):
    """Doimiy pastki menyu (faqat private chatlarda yuboriladi)."""
    return ReplyKeyboardMarkup(
        i18n.menu_labels(lang), resize_keyboard=True, is_persistent=True)


def _ref_link(user_id):
    return f"https://t.me/{BOT_USERNAME.lstrip('@')}?start=ref_{user_id}"


async def _send_lang_prompt(message):
    """Til tanlash klaviaturasi (yangi userga yoki 🌐 tugmasida)."""
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🇺🇿 O'zbekcha", callback_data="lang|uz"),
        InlineKeyboardButton("🇷🇺 Русский", callback_data="lang|ru"),
        InlineKeyboardButton("🇬🇧 English", callback_data="lang|en"),
    ]])
    await message.reply_text(t("uz", "lang_prompt"), reply_markup=kb)


async def _send_welcome(message, user_id):
    lang = get_lang(user_id)
    await message.reply_text(
        t(lang, "welcome"), parse_mode="Markdown",
        reply_markup=_menu_keyboard(lang),
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    # Guruhda qisqa javob — ReplyKeyboard yubormaymiz (guruhga xalaqit beradi).
    if update.effective_chat.type != ChatType.PRIVATE:
        await update.message.reply_text(
            t(get_lang(user.id), "group_hint", bot=BOT_USERNAME))
        return

    # /start anonim suhbat filtridan o'tib ketadi (matn "/" bilan boshlanadi)
    # va asosiy menyuni tiklaydi — sessiya ochiq qolsa UI holati buziladi.
    # Shuning uchun avval suhbatni yopamiz (suhbatdoshga xabar bilan).
    try:
        from chat_store import is_chatting
        if is_chatting(user.id):
            from randomchat import _stop_chat
            await _stop_chat(context, user.id, get_lang(user.id))
    except Exception:
        pass

    s = get_stats()
    # MUHIM: yangilikni _stats_touch'dan OLDIN aniqlaymiz — aks holda har bir
    # user "eski" bo'lib qoladi va referral hech qachon hisoblanmaydi.
    was_new = bool(s) and not s.is_known(user.id)
    _stats_touch(user)

    arg = (context.args[0] if context.args else "").strip()

    # Referral deep-link: t.me/bot?start=ref_<taklif qiluvchi ID>.
    # was_new SHART EMAS: avval /start bosib ketgan, lekin botdan hali
    # foydalanmagan do'st ham sanaladi — qolgan shartlar add_referral ichida.
    if arg.startswith("ref_") and s:
        try:
            referrer_id = int(arg[4:])
        except ValueError:
            referrer_id = 0
        if referrer_id and s.add_referral(user.id, referrer_id):
            # ⭐ mukofot xabardan OLDIN yoziladi — referrer botni bloklagan
            # bo'lsa ham kredit yo'qolmaydi. ref_id=yangi user — takror kredit
            # DB darajasida (UNIQUE) imkonsiz.
            if STAR_PER_REF:
                s.add_star_tx(referrer_id, STAR_PER_REF, "ref", user.id)
            try:
                await context.bot.send_message(
                    referrer_id,
                    t(get_lang(referrer_id), "ref_new",
                      n=s.ref_count(referrer_id),
                      stars=s.star_balance(referrer_id)),
                )
            except Exception:
                pass  # referrer botni bloklagan bo'lishi mumkin

    # Inline natijadan kelgan yuklash deep-linki: ?start=dl_<youtube video id>
    if arg.startswith("dl_"):
        await _start_deeplink_download(update, context, arg[3:])
        return

    # Kanaldagi haftalik trend postidan: ?start=tr_<dl_id> — qo'shiqni yuborish.
    if arg.startswith("tr_"):
        try:
            dl_id = int(arg[3:])
        except ValueError:
            dl_id = 0
        lang = get_lang(user.id)
        if not dl_id or not await _send_trend_item(
                context, update.message, user.id, lang, dl_id,
                audio_only=True):
            # Post eskirgan — trend bo'limini ochamiz.
            await _send_trend_periods(update.message, lang)
        return

    # ?start=trend — to'g'ridan-to'g'ri trend bo'limi.
    if arg == "trend":
        await _send_trend_periods(update.message, get_lang(user.id))
        return

    if was_new:
        # Yangi user avval tilini tanlaydi; welcome tanlovdan keyin keladi.
        await _send_lang_prompt(update.message)
        return

    await _send_welcome(update.message, user.id)


async def handle_lang_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Til tanlash tugmasi: lang|uz, lang|ru yoki lang|en."""
    query = update.callback_query
    lang = query.data.split("|", 1)[1]
    set_lang(query.from_user.id, lang)
    await query.answer()
    try:
        await query.edit_message_text(t(lang, "lang_set"))
    except Exception:
        pass
    # Yangi til bilan welcome + menyu (klaviatura yorliqlari yangilansin).
    await _send_welcome(query.message, query.from_user.id)


async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _send_lang_prompt(update.message)


async def invite_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Shaxsiy taklif havolasi + referral holati."""
    user = update.effective_user
    _stats_touch(user)
    lang = get_lang(user.id)
    s = get_stats()
    count = s.ref_count(user.id) if s else 0
    bal = s.star_balance(user.id) if s else 0
    stars_text = "\n\n" + t(lang, "invite_stars", stars=bal)
    rows = [[_share_button(user.id)]]
    rows.append([InlineKeyboardButton(t(lang, "btn_top"),
                                      callback_data="top|m")])
    kb = InlineKeyboardMarkup(rows)
    # Markdown'da havoladagi pastki chiziqlar kursiv boshlab yubormasin
    # (aks holda Telegram "can't parse entities" bilan xabarni rad etadi).
    await update.message.reply_text(
        t(lang, "invite_text", link=_ref_link(user.id).replace("_", "\\_"),
          count=count)
        + stars_text,
        parse_mode="Markdown", reply_markup=kb,
        disable_web_page_preview=True,
    )


# --------------------------------------------------------------------------- #
# ⭐ Yulduzlarni yechib olish (withdraw) orderlari
# --------------------------------------------------------------------------- #


async def _try_auto_payout(context, user, order_id, amount):
    """Orderni user-akkauntdan Telegram gift yuborib AVTOMATIK yopishga urinadi.

    Akkauntlardagi ⭐ balanslarini owner admin panelda kiritib qo'yadi
    (accounts.stars_balance). Balansi yetarli akkaunt topilsa, userga gift(lar)
    yuboriladi, order 'paid' bo'ladi va userga giftni Stars'ga aylantirish
    yo'riqnomasi ketadi. Aks holda False — eski qo'lda-to'lash oqimi ishlaydi.
    """
    store = _get_store()
    s = get_stats()
    if not store or not s:
        return False
    try:
        from uploader import send_stars_gift
    except Exception:
        return False
    try:
        sent, conv, acc_id, err = await send_stars_gift(
            store, user.id, user.username, amount,
            text=f"Gozilla — order #{order_id} 🎁")
    except Exception as e:
        sent, conv, acc_id, err = 0, 0, None, str(e)
    if not sent:
        return False

    # Gift ketdi — order yopiladi; nominalga sig'magan qoldiq balansga qaytadi.
    s.set_star_order_status(order_id, "paid")
    leftover = amount - sent
    if leftover > 0:
        s.add_star_tx(user.id, leftover, "order_change", order_id)

    lang = get_lang(user.id)
    text = t(lang, "wd_gift_sent", id=order_id, sent=sent, conv=conv)
    if leftover > 0:
        text += t(lang, "wd_gift_leftover", n=leftover)
    try:
        await context.bot.send_message(user.id, text)
    except Exception:
        pass

    if OWNER_ID:
        note = (f"⭐ Order #{order_id} AVTOMATIK to'landi\n\n"
                f"👤 {_display_name(user.username, user.full_name, user.id)}"
                f" · tg://user?id={user.id}\n"
                f"🎁 Yuborildi: {sent} ⭐ (akkaunt: {acc_id})\n"
                f"💫 Qoldiq balansga qaytdi: {leftover} ⭐")
        if err:
            note += f"\n⚠️ Qisman xato: {err}"
        try:
            await context.bot.send_message(OWNER_ID, note)
        except Exception:
            pass
    return True


async def _notify_owner_new_order(context, user, order_id, amount):
    """Ownerga yangi order haqida DM + To'landi/Rad etish tugmalari.

    OWNER_ID yo'q bo'lsa yoki DM ketmasa — jim o'tadi (order baribir
    web-admindagi /orders sahifasida ko'rinadi)."""
    if not OWNER_ID:
        return
    uname = f"@{user.username}" if user.username else "—"
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ To'landi",
                             callback_data=f"wdadm|{order_id}|ok"),
        InlineKeyboardButton("❌ Rad etish",
                             callback_data=f"wdadm|{order_id}|no"),
    ]])
    try:
        await context.bot.send_message(
            OWNER_ID,
            f"⭐ Yangi yechib olish orderi #{order_id}\n\n"
            f"👤 {_display_name(user.username, user.full_name, user.id)}\n"
            f"🔗 {uname} · tg://user?id={user.id}\n"
            f"💫 Miqdor: {amount} ⭐\n\n"
            "Yulduzlarni qo'lda o'tkazib, «To'landi»ni bosing.",
            reply_markup=kb,
        )
    except Exception:
        pass


async def handle_withdraw_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Yechib olish tugmalari: wd|ask (tasdiq so'rash), wd|yes, wd|no."""
    query = update.callback_query
    user = query.from_user
    lang = get_lang(user.id)
    s = get_stats()
    if not s:
        await query.answer()
        return
    action = query.data.split("|", 1)[1]

    if action == "no":
        await query.answer()
        try:
            await query.edit_message_text(t(lang, "wd_cancelled"))
        except Exception:
            pass
        return

    if action == "ask":
        # Tugma eskirgan bo'lishi mumkin — holatni qayta tekshiramiz.
        if s.pending_star_order(user.id):
            await query.answer(t(lang, "wd_pending"), show_alert=True)
            return
        bal = s.star_balance(user.id)
        if bal < STAR_WITHDRAW_MIN:
            await query.answer(t(lang, "wd_low", min=STAR_WITHDRAW_MIN),
                               show_alert=True)
            return
        await query.answer()
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton(t(lang, "btn_wd_yes"), callback_data="wd|yes"),
            InlineKeyboardButton(t(lang, "btn_wd_no"), callback_data="wd|no"),
        ]])
        await query.message.reply_text(t(lang, "wd_confirm", amount=bal),
                                       reply_markup=kb)
        return

    # action == "yes" — orderni yaratamiz (balans shu tranzaksiyada ushlanadi).
    order_id, amount = s.create_star_order(user.id, STAR_WITHDRAW_MIN)
    await query.answer()
    if order_id is None:
        text = (t(lang, "wd_pending") if amount == "pending"
                else t(lang, "wd_low", min=STAR_WITHDRAW_MIN))
        try:
            await query.edit_message_text(text)
        except Exception:
            pass
        return
    try:
        await query.edit_message_text(
            t(lang, "wd_created", id=order_id, amount=amount))
    except Exception:
        pass
    # Avval avtomatik to'lov (akkauntdan gift); bo'lmasa — ownerga qo'lda.
    if not await _try_auto_payout(context, user, order_id, amount):
        await _notify_owner_new_order(context, user, order_id, amount)


async def handle_withdraw_admin_cb(update: Update,
                                   context: ContextTypes.DEFAULT_TYPE):
    """Owner tugmalari: wdadm|<order_id>|ok (to'landi) yoki |no (rad etish)."""
    query = update.callback_query
    if not OWNER_ID or query.from_user.id != OWNER_ID:
        await query.answer()
        return
    _, order_id, action = query.data.split("|")
    order_id = int(order_id)
    s = get_stats()
    status = "paid" if action == "ok" else "rejected"
    # Faqat 'pending'dan o'tkazadi — web-admin allaqachon hal qilgan bo'lsa
    # False qaytadi va hech narsa o'zgarmaydi (refund ham takrorlanmaydi).
    if not s or not s.set_star_order_status(order_id, status):
        await query.answer("Allaqachon hal qilingan", show_alert=True)
        return
    await query.answer()
    suffix = ("\n\n✅ To'landi" if status == "paid"
              else "\n\n❌ Rad etildi (yulduzlar qaytarildi)")
    try:
        await query.edit_message_text((query.message.text or "") + suffix)
    except Exception:
        pass
    order = s.get_star_order(order_id)
    if order:
        uid, amount = order[1], order[2]
        key = "wd_paid_user" if status == "paid" else "wd_rejected_user"
        try:
            await context.bot.send_message(
                uid, t(get_lang(uid), key, id=order_id, amount=amount))
        except Exception:
            pass  # user botni bloklagan bo'lishi mumkin


# --------------------------------------------------------------------------- #
# 🏆 Oylik referral reytingi va konkurs
# --------------------------------------------------------------------------- #

_RANK_MEDALS = ("🥇", "🥈", "🥉")
_CONTEST_KEY = "contest_announced_month"  # settings'da: oxirgi e'lon qilingan oy


def _month_start_iso(now=None):
    now = now or dt.datetime.now()
    return now.replace(day=1, hour=0, minute=0, second=0,
                       microsecond=0).isoformat()


def _display_name(username, name, user_id):
    """Reytingda ko'rsatiladigan nom: ism, bo'lmasa @username, bo'lmasa ID."""
    if name and name.strip():
        return name.strip()[:25]
    if username:
        return "@" + username
    return f"ID{user_id}"


async def _send_leaderboard(message, user_id, lang):
    """Joriy oy bo'yicha taklif reytingi (TOP-10) + userning o'z o'rni."""
    s = get_stats()
    if not s:
        return
    start = _month_start_iso()
    rows = await asyncio.to_thread(s.monthly_referrers, start, None, 10)
    month = i18n.month_name(lang, dt.date.today().month)

    if not rows:
        await message.reply_text(t(lang, "top_empty"))
        return

    lines = [t(lang, "top_title", month=month), ""]
    for pos, (uid, username, name, n) in enumerate(rows):
        rank = _RANK_MEDALS[pos] if pos < 3 else f"{pos + 1}."
        marker = " ⬅️" if uid == user_id else ""
        lines.append(
            f"{rank} {_display_name(username, name, uid)} — 👥 {n}{marker}")

    my_rank, my_n = await asyncio.to_thread(s.monthly_rank, user_id, start)
    if my_rank:
        lines.append(t(lang, "top_you", rank=my_rank, n=my_n))
    else:
        lines.append(t(lang, "top_you_none"))
    if CONTEST_PRIZE:
        lines.append(t(lang, "top_prize", prize=CONTEST_PRIZE))

    kb = InlineKeyboardMarkup([[_share_button(user_id)]])
    await message.reply_text("\n".join(lines), reply_markup=kb)


async def top_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _stats_touch(update.effective_user)
    await _send_leaderboard(update.message, update.effective_user.id,
                            get_lang(update.effective_user.id))


async def handle_top_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«🏆 Oylik reyting» tugmasi (invite xabari ostida)."""
    query = update.callback_query
    await query.answer()
    await _send_leaderboard(query.message, query.from_user.id,
                            get_lang(query.from_user.id))


def _contest_text(rows, month, limit, with_cta):
    """Konkurs yakuni e'loni (uz — kanal/owner auditoriyasi uchun)."""
    lines = [f"🏆 {month} oyi referral konkursi yakunlandi!", ""]
    for pos, (uid, username, name, n) in enumerate(rows[:limit]):
        rank = _RANK_MEDALS[pos] if pos < 3 else f"{pos + 1}."
        lines.append(f"{rank} {_display_name(username, name, uid)} — 👥 {n}")
    if CONTEST_PRIZE:
        lines.append(f"\n🎁 Sovrin: {CONTEST_PRIZE}")
    if with_cta:
        lines.append(f"\nSen ham qatnash: {BOT_USERNAME} botida "
                     "«👥 Do'st taklif qilish» 🚀")
    return "\n".join(lines)


async def _contest_check(bot):
    """Oy almashganini tekshiradi; almashgan bo'lsa o'tgan oy g'oliblarini e'lon qiladi.

    Marker (settings jadvalida) tufayli bot qayta ishga tushsa ham e'lon
    takrorlanmaydi. Birinchi ishga tushishda e'lonsiz belgilanadi — konkurs
    keyingi to'liq oydan boshlanadi.
    """
    s = get_stats()
    if not s:
        return
    now = dt.datetime.now()
    cur_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev_last_day = cur_start - dt.timedelta(days=1)
    prev_month_str = prev_last_day.strftime("%Y-%m")

    marker = await asyncio.to_thread(s.get_setting, _CONTEST_KEY)
    if marker is None:
        await asyncio.to_thread(s.set_setting, _CONTEST_KEY, prev_month_str)
        return
    if marker >= prev_month_str:
        return  # bu oy allaqachon e'lon qilingan

    prev_start = prev_last_day.replace(day=1, hour=0, minute=0, second=0,
                                       microsecond=0)
    rows = await asyncio.to_thread(
        s.monthly_referrers, prev_start.isoformat(), cur_start.isoformat(), 10)
    await asyncio.to_thread(s.set_setting, _CONTEST_KEY, prev_month_str)
    if not rows:
        return  # o'tgan oy taklif bo'lmagan — e'lon shart emas

    month = i18n.month_name("uz", prev_start.month)
    if OWNER_ID:
        try:
            await bot.send_message(
                OWNER_ID,
                _contest_text(rows, month, limit=10, with_cta=False)
                + "\n\n(G'oliblarga sovrinni qo'lda topshiring 🙂)")
        except Exception:
            pass
    if CONTEST_CHANNEL_POST and REQUIRED_CHANNEL:
        try:
            await bot.send_message(
                REQUIRED_CHANNEL,
                _contest_text(rows, month, limit=3, with_cta=True))
        except Exception as e:
            print(f"Konkurs e'lonini kanalga yuborib bo'lmadi: {e}")


_WEEKLY_KEY = "weekly_trend_posted"  # settings'da: oxirgi post qilingan ISO hafta


async def _weekly_trend_check(bot):
    """Belgilangan kun/soatdan keyin haftada BIR marta kanalga TOP-10 post qiladi.

    Har bir qo'shiq — deep-linkli tugma (?start=tr_<dl_id>): bosgan odam bot
    PM'ida qo'shiqni bir zumda oladi. 3 tadan kam qo'shiq bo'lsa post
    qilinmaydi (marker ham qo'yilmaydi — kun davomida qayta uriniladi).
    """
    if not (WEEKLY_TREND_POST and REQUIRED_CHANNEL):
        return
    now = dt.datetime.now()
    if now.weekday() != WEEKLY_TREND_DAY or now.hour < WEEKLY_TREND_HOUR:
        return
    s = get_stats()
    if not s:
        return
    week = now.strftime("%G-W%V")
    if await asyncio.to_thread(s.get_setting, _WEEKLY_KEY) == week:
        return  # bu hafta allaqachon post qilingan

    rows = await asyncio.to_thread(s.trending_audio, 7, 10)
    if len(rows) < 3:
        return

    bot_user = BOT_USERNAME.lstrip("@")
    buttons = []
    for pos, (dl_id, title, _fid, n) in enumerate(rows):
        rank = _RANK_MEDALS[pos] if pos < 3 else f"{pos + 1}."
        label = f"{rank} {(title or '—')[:35]}"
        if n >= 2:
            label += f" · 🔥{n}"
        buttons.append([InlineKeyboardButton(
            label, url=f"https://t.me/{bot_user}?start=tr_{dl_id}")])

    text = ("🔥 Haftaning eng ko'p yuklangan qo'shiqlari\n\n"
            "Qo'shiq nomini bosing — bot bir zumda yuboradi 🎧")
    try:
        await bot.send_message(REQUIRED_CHANNEL, text,
                               reply_markup=InlineKeyboardMarkup(buttons))
    except Exception as e:
        print(f"Haftalik trend postini yuborib bo'lmadi: {e}")
        return  # marker qo'yilmaydi — keyingi soatda qayta uriniladi
    await asyncio.to_thread(s.set_setting, _WEEKLY_KEY, week)
    print(f"Haftalik trend posti kanalga yuborildi ({week}).")


async def background_scheduler(bot):
    """Soatlik fon rejalashtiruvchisi: oylik konkurs + haftalik trend posti."""
    while True:
        try:
            await _contest_check(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Konkurs tekshiruvida xato: {e}")
        try:
            await _weekly_trend_check(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"Haftalik trend tekshiruvida xato: {e}")
        await asyncio.sleep(3600)


async def _start_deeplink_download(update, context, vid):
    """Inline natijadagi «botda yuklash» deep-linki: ?start=dl_<video id>.

    Token — YouTube video ID'ning o'zi (stateless: bot qayta ishga tushsa ham
    ishlayveradi). Semaforlar oddiy qidiruv oqimidagidek qo'llanadi.
    """
    user_id = update.effective_user.id
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,20}", vid):
        await _send_welcome(update.message, user_id)
        return

    # Nomini aniqlab olamiz (yuklamasdan) — status va ID3 uchun.
    url = f"https://www.youtube.com/watch?v={vid}"

    def _probe():
        ydl_opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
                    "socket_timeout": SOCKET_TIMEOUT, **_yt_cookie_opts()}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=False)

    try:
        info = await asyncio.to_thread(_probe)
        title = info.get("title") or vid
        uploader = info.get("channel") or info.get("uploader") or ""
    except Exception:
        title, uploader = vid, ""

    _stats_request(user_id, "search", url)
    await _download_and_send_song(context, update.message, user_id,
                                  vid, title, uploader)


async def handle_inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline rejim: @bot <qo'shiq nomi> — istalgan chatda qidirish.

    Keshdagi (oldin yuklangan) audiolar file_id bilan DARHOL yuboriladi;
    qolganlari «botda yuklash» deep-linkli matn ko'rinishida chiqadi
    (inline javob ichida fayl yuklab bo'lmaydi).
    """
    q = (update.inline_query.query or "").strip()
    if len(q) < 3:
        await update.inline_query.answer([], cache_time=10)
        return

    results, seen_titles = [], set()

    s = get_stats()
    if s:
        try:
            cached = await asyncio.to_thread(s.find_cached_audio, q, 5)
        except Exception:
            cached = []
        for row_id, title, file_id in cached:
            results.append(InlineQueryResultCachedAudio(
                id=f"c{row_id}", audio_file_id=file_id,
                caption=_with_signature(f"🎵 {title}"),
            ))
            seen_titles.add((title or "").lower())

    try:
        found = await asyncio.to_thread(_search_songs, q, 5)
    except Exception:
        found = []
    bot_user = BOT_USERNAME.lstrip("@")
    for vid, title, dur, uploader in found:
        if (title or "").lower() in seen_titles:
            continue
        desc = " · ".join(x for x in (uploader, _fmt_duration(dur)) if x)
        results.append(InlineQueryResultArticle(
            id=vid, title=f"🎵 {title}", description=desc,
            input_message_content=InputTextMessageContent(
                f"🎵 {title}\n"
                f"⬇️ Yuklash / Download: https://t.me/{bot_user}?start=dl_{vid}"
            ),
        ))

    await update.inline_query.answer(results[:20], cache_time=300,
                                     is_personal=False)


# --------------------------------------------------------------------------- #
# Tarix / Sevimlilar (yuborilgan medianing file_id keshi)
# --------------------------------------------------------------------------- #

# Tarix ro'yxatidagi yozuv oldiga qo'yiladigan belgi (so'rov turi bo'yicha).
_KIND_ICON = {"youtube": "▶️", "instagram": "📸", "tiktok": "🎶",
              "facebook": "📘", "twitter": "🐦", "snapchat": "👻",
              "shazam": "🎵", "search": "🎵", "trend": "🔥",
              "file": "📁", "other": "🌐"}


def _record_download(user_id, kind, title, sent_msg, video_id=None, height=None):
    """Yuborilgan medianing file_id sini tarixga yozadi; dl_id yoki None.

    file_id bilan qayta yuborish bir zumda bo'ladi — tarix/sevimlilar/inline
    shu keshdan ishlaydi. video_id + height berilsa, file_id global
    video_cache'ga ham yoziladi (keyingi har qanday user uchun).
    """
    if sent_msg is None:
        return None
    if sent_msg.audio:
        media, ftype = sent_msg.audio, "audio"
    elif sent_msg.video:
        media, ftype = sent_msg.video, "video"
    elif sent_msg.document:
        media, ftype = sent_msg.document, "document"
    else:
        return None
    s = get_stats()
    if not s:
        return None
    try:
        dl_id = s.add_download(user_id, kind, (title or "")[:200],
                               media.file_id, ftype)
    except Exception:
        return None
    if video_id is not None and height is not None:
        try:
            s.cache_put_video(video_id, height, ftype, file_id=media.file_id,
                              title=(title or "")[:200])
        except Exception:
            pass
    return dl_id


def _fav_button(dl_id):
    return InlineKeyboardButton("⭐", callback_data=f"fav|{dl_id}")


def _ring_button(dl_id, lang="uz"):
    return InlineKeyboardButton(t(lang, "btn_ring"), callback_data=f"ring|{dl_id}")


def _profile_button(lang="uz"):
    """«Profilga joylash» tugmasi — bosilganda qanday qo'shishni ko'rsatadi.

    Bot API foydalanuvchi profilini o'zgartira olmaydi (bunday metod yo'q),
    shuning uchun tugma Telegram'ning o'z «Profilga qo'shish» yo'lini
    alert-popup bilan tushuntiradi.
    """
    return InlineKeyboardButton(t(lang, "btn_profile"), callback_data="profhow")


async def handle_profile_howto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """👤 tugmasi: musiqani profilga qo'shish bo'yicha ko'rsatma (profhow)."""
    query = update.callback_query
    lang = get_lang(query.from_user.id)
    await query.answer(t(lang, "profile_howto"), show_alert=True)


async def handle_ring_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """✂️ tugmasi: qaysi qismdan kesishni so'raydi (ring|<dl_id>)."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    dl_id = int(query.data.split("|")[1])
    s = get_stats()
    # Faqat audio yozuvlar (get_download_any video/fayllarni bermaydi).
    row = await asyncio.to_thread(s.get_download_any, dl_id) if s else None
    if not row:
        await query.answer(t(lang, "file_expired"), show_alert=True)
        return
    await query.answer()
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(t(lang, "ring_b"), callback_data=f"rng|{dl_id}|b"),
        InlineKeyboardButton(t(lang, "ring_m"), callback_data=f"rng|{dl_id}|m"),
        InlineKeyboardButton(t(lang, "ring_e"), callback_data=f"rng|{dl_id}|e"),
    ]])
    await query.message.reply_text(
        t(lang, "ring_choose", sec=ringtone.RING_SECONDS), reply_markup=kb)


async def handle_ring_cut(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tanlangan qismdan ringtone kesib yuboradi (rng|<dl_id>|<b|m|e>)."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    _, dl_id, part = query.data.split("|")
    s = get_stats()
    row = await asyncio.to_thread(s.get_download_any, int(dl_id)) if s else None
    if not row:
        await query.answer(t(lang, "file_expired"), show_alert=True)
        return
    await query.answer()
    (_id, _kind, title, file_id, _ftype, _fav,
     ch_id, ch_msg_id, acc_id) = row

    status = await query.message.reply_text(t(lang, "ring_cutting"))
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "src.mp3")
        dst = os.path.join(tmp, "ringtone.mp3")

        # Manbani olish — uch pog'ona:
        # 1) Bot API (file_id, <=20 MB), 2) MTProto akkaunt kanaldan
        #    (2 GB / Premium 4 GB), 3) nomi bo'yicha YouTube'dan qayta yuklash.
        got = False
        if file_id:
            try:
                tg_file = await context.bot.get_file(file_id)
                await tg_file.download_to_drive(src)
                got = True
            except Exception:
                pass  # katta fayl yoki eskirgan — keyingi pog'onaga
        if not got and ch_id and ch_msg_id and acc_id:
            store = _get_store()
            if store is not None:
                from uploader import download_channel_file
                ok_dl, _err = await download_channel_file(
                    store, acc_id, ch_id, ch_msg_id, src)
                got = ok_dl and os.path.exists(src)
        if not got and title:
            try:
                path = await asyncio.wait_for(
                    asyncio.to_thread(_download_song_audio, title, tmp),
                    timeout=DOWNLOAD_TIMEOUT,
                )
                if path and os.path.exists(path):
                    src = path
                    got = True
            except Exception:
                pass
        if not got:
            await status.edit_text(t(lang, "ring_fail"))
            return

        duration = await ringtone.probe_duration(src)
        if not duration or duration < 10:
            await status.edit_text(t(lang, "ring_short"))
            return

        start = ringtone.pick_start(duration, part)
        if not await ringtone.cut(src, dst, start):
            await status.edit_text(t(lang, "ring_fail"))
            return

        try:
            with open(dst, "rb") as f:
                await status.reply_audio(
                    audio=f, title=f"{title} — Ringtone",
                    caption=_with_signature(f"✂️ {title} — ringtone"),
                    reply_markup=InlineKeyboardMarkup(
                        [[_share_button(user_id, title)]]),
                    read_timeout=120, write_timeout=120,
                )
            await status.delete()
        except Exception:
            await status.edit_text(t(lang, "ring_fail"))


async def _send_downloads_list(message, user_id, lang, fav_only):
    """🕘 Tarix yoki ⭐ Sevimlilar ro'yxatini inline tugmalar bilan yuboradi."""
    s = get_stats()
    rows = []
    if s:
        rows = s.favorites(user_id) if fav_only else s.recent_downloads(user_id)
    if not rows:
        await message.reply_text(
            t(lang, "favs_empty" if fav_only else "history_empty"))
        return
    buttons = []
    for dl_id, kind, title, _fid, _ftype, fav in rows:
        star = "⭐ " if (fav and not fav_only) else ""
        icon = _KIND_ICON.get(kind, "📄")
        buttons.append([InlineKeyboardButton(
            f"{star}{icon} {(title or '—')[:40]}",
            callback_data=f"hist|{dl_id}")])
    await message.reply_text(
        t(lang, "favs_title" if fav_only else "history_title"),
        reply_markup=InlineKeyboardMarkup(buttons))


async def handle_history_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tarix/sevimlilar ro'yxatidan tanlangan mediani file_id bilan qayta yuboradi."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    dl_id = int(query.data.split("|")[1])
    s = get_stats()
    row = s.get_download(dl_id, user_id) if s else None
    if not row:
        await query.answer(t(lang, "file_expired"), show_alert=True)
        return
    await query.answer()
    (_id, kind, title, file_id, ftype, fav,
     ch_id, ch_msg_id, _acc_id) = row
    if ftype == "audio":
        kb = InlineKeyboardMarkup([
            [_fav_button(dl_id), _ring_button(dl_id, lang)],
            [_profile_button(lang)],
            [_share_button(user_id, title)],
        ])
    else:
        kb = InlineKeyboardMarkup([[_fav_button(dl_id),
                                    _share_button(user_id, title)]])
    try:
        if not file_id and ch_id and ch_msg_id:
            # Katta fayl (50 MB+): kanaldan nusxa — hajm cheklovisiz, bir zumda.
            await context.bot.copy_message(
                chat_id=query.message.chat_id, from_chat_id=ch_id,
                message_id=ch_msg_id, reply_markup=kb)
        elif ftype == "audio":
            await query.message.reply_audio(
                file_id, caption=_with_signature(f"🎵 {title}"), reply_markup=kb)
        elif ftype == "video":
            await query.message.reply_video(
                file_id, caption=_with_signature(f"🎬 {title}"), reply_markup=kb)
        else:
            await query.message.reply_document(
                file_id, caption=_with_signature(f"📁 {title}"), reply_markup=kb)
    except Exception:
        # file_id/kanal xabari eskirgan — yozuvni tozalaymiz.
        if s:
            s.delete_download(dl_id)
        await query.message.reply_text(t(lang, "file_expired"))


async def handle_fav_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """⭐ tugmasi: sevimlilarga qo'shish / olib tashlash."""
    query = update.callback_query
    lang = get_lang(query.from_user.id)
    dl_id = int(query.data.split("|")[1])
    s = get_stats()
    state = s.toggle_fav(dl_id, query.from_user.id) if s else None
    if state is None:
        await query.answer(t(lang, "file_expired"), show_alert=True)
    else:
        await query.answer(t(lang, "fav_added" if state else "fav_removed"))


# --------------------------------------------------------------------------- #
# 📃 Playlist — YouTube playlist'ni MP3'lar to'plami qilib yuborish
# --------------------------------------------------------------------------- #

PL_PENDING = {}   # token -> {"url", "title", "entries": [(vid, title), ...]}
PL_STOP = set()   # to'xtatish so'ralgan tokenlar


def _playlist_id(url):
    """URL'dagi playlist ID (list= parametri) yoki None."""
    try:
        q = parse_qs(urlparse(url).query)
        return (q.get("list") or [None])[0]
    except Exception:
        return None


def _url_video_id(url):
    """watch?v=... dagi video ID yoki None (playlist/video tanlovi uchun)."""
    try:
        q = parse_qs(urlparse(url).query)
        return (q.get("v") or [None])[0]
    except Exception:
        return None


def _fetch_playlist(url, limit):
    """Playlist treklarini YUKLAMASDAN o'qiydi: (playlist_title, [(vid, title)])."""
    ydl_opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
                "socket_timeout": SOCKET_TIMEOUT,
                "playlist_items": f"1:{limit}", **_yt_cookie_opts()}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = []
    for e in info.get("entries") or []:
        if e and e.get("id"):
            entries.append((e["id"], e.get("title") or e["id"]))
    return info.get("title") or "Playlist", entries


def _pl_remember(token, data):
    if len(PL_PENDING) > 200:
        PL_PENDING.pop(next(iter(PL_PENDING)), None)
    PL_PENDING[token] = data


async def _offer_playlist(message, chat_id, url, lang):
    """Playlistni o'qib, nechta trek yuborishni so'raydi."""
    status = await message.reply_text(t(lang, "pl_reading"))
    try:
        title, entries = await asyncio.to_thread(
            _fetch_playlist, url, PLAYLIST_MAX)
    except Exception:
        entries = []
        title = ""
    if not entries:
        await status.edit_text(t(lang, "pl_empty"))
        return
    token = f"{chat_id}:{status.message_id}:pl"
    _pl_remember(token, {"title": title, "entries": entries})
    n = len(entries)
    rows = []
    if n > 10:
        rows.append([InlineKeyboardButton(
            t(lang, "pl_btn_10"), callback_data=f"pls|{token}|10")])
    rows.append([InlineKeyboardButton(
        t(lang, "pl_btn_all", n=n), callback_data=f"pls|{token}|0")])
    rows.append([InlineKeyboardButton(
        t(lang, "pl_btn_cancel"), callback_data=f"plx|{token}")])
    await status.edit_text(
        t(lang, "pl_found", title=title[:80], n=n),
        parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(rows))


async def handle_pl_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Aralash havolada «Faqat shu video» tanlandi: plv|<token>."""
    query = update.callback_query
    await query.answer()
    data = PL_PENDING.pop(query.data.split("|", 1)[1], None)
    if not data or not data.get("url"):
        await query.edit_message_text(
            t(get_lang(query.from_user.id), "pl_expired"))
        return
    await query.message.delete()
    await _present_youtube_formats(query.message, query.message.chat_id,
                                   data["url"], get_lang(query.from_user.id))


async def handle_pl_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Aralash havolada «Butun playlist» tanlandi: plp|<token>."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)
    data = PL_PENDING.pop(query.data.split("|", 1)[1], None)
    if not data or not data.get("url"):
        await query.edit_message_text(t(lang, "pl_expired"))
        return
    with contextlib.suppress(Exception):
        await query.message.delete()
    await _offer_playlist(query.message, query.message.chat_id,
                          data["url"], lang)


async def handle_pl_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    PL_PENDING.pop(query.data.split("|", 1)[1], None)
    await query.edit_message_text(
        t(get_lang(query.from_user.id), "pl_cancelled"))


async def handle_pl_stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Yuborish jarayonidagi ⏹ tugmasi: plstop|<token>."""
    query = update.callback_query
    PL_STOP.add(query.data.split("|", 1)[1])
    await query.answer("⏹")


async def handle_pl_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Trek soni tanlandi: pls|<token>|<n> (0 = hammasi)."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    await query.answer()
    _, token, count = query.data.split("|")
    data = PL_PENDING.pop(token, None)
    if not data:
        await query.edit_message_text(t(lang, "pl_expired"))
        return
    entries = data["entries"]
    if count != "0":
        entries = entries[:int(count)]
    await _run_playlist(context, query.message, query.message.chat_id,
                        user_id, lang, token, entries)


async def _run_playlist(context, status, chat_id, user_id, lang, token, entries):
    """Treklarni ketma-ket MP3 qilib yuboradi (progress + ⏹ to'xtatish bilan).

    Userning shaxsiy sloti butun playlist davomida band bo'ladi (bitta user
    parallel ikkita playlist yubormaydi); global slot esa har trekda olinadi —
    boshqa foydalanuvchilar navbatda qolmaydi.
    """
    total = len(entries)
    ok = fails = 0
    stop_kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        t(lang, "pl_btn_stop"), callback_data=f"plstop|{token}")]])

    user_sem = _user_sem(user_id)
    async with user_sem:
        for i, (vid, title) in enumerate(entries, 1):
            if token in PL_STOP:
                PL_STOP.discard(token)
                with contextlib.suppress(Exception):
                    await status.edit_text(t(lang, "pl_stopped", ok=ok))
                return
            with contextlib.suppress(Exception):
                await status.edit_text(
                    t(lang, "pl_progress", i=i, n=total, title=title[:50]),
                    reply_markup=stop_kb)

            url = f"https://www.youtube.com/watch?v={vid}"
            async with download_semaphore:
                with tempfile.TemporaryDirectory() as tmp:
                    try:
                        path = await asyncio.wait_for(
                            asyncio.to_thread(_download_song_audio, title,
                                              tmp, url),
                            timeout=DOWNLOAD_TIMEOUT,
                        )
                    except Exception:
                        path = None
                    if not path or not os.path.exists(path):
                        fails += 1
                        continue

                    caption = _with_signature(f"🎵 {title}")
                    size_mb = os.path.getsize(path) / (1024 * 1024)
                    try:
                        if size_mb <= MAX_SIZE_MB:
                            with open(path, "rb") as f:
                                sent = await context.bot.send_audio(
                                    chat_id, f, title=title, caption=caption,
                                    read_timeout=120, write_timeout=120)
                            _record_download(user_id, "youtube", title, sent)
                            ok += 1
                        else:
                            big_ok, _bd = await _deliver_big(
                                context, status, chat_id, path, title,
                                media_type="audio", caption=caption,
                                record_kind="youtube", lang=lang)
                            ok += 1 if big_ok else 0
                            fails += 0 if big_ok else 1
                    except Exception:
                        fails += 1
            # Telegram tezlik chegarasiga tushmaslik uchun treklar orasida pauza.
            await asyncio.sleep(1.0)

    PL_STOP.discard(token)
    failed_sfx = t(lang, "pl_failed_suffix", n=fails) if fails else ""
    with contextlib.suppress(Exception):
        await status.edit_text(t(lang, "pl_done", ok=ok, failed=failed_sfx))


# --------------------------------------------------------------------------- #
# 🔥 Trend — tizim bo'ylab eng ko'p so'ralgan so'rovlar, 5 ta davr kesimida
#
# Trend faqat qo'shiq emas: YouTube video, Instagram, Shazam — bot orqali
# so'ralgan HAR QANDAY media bitta reytingda qatnashadi (userning o'zi
# yuborgan fayllari — kind='file' — bundan mustasno, ular shaxsiy).
# --------------------------------------------------------------------------- #

_TREND_PERIODS = ("d", "w", "m", "y", "a")  # bugun / hafta / oy / yil / all time
_TREND_LIMIT = 10

# Ro'yxat tugmalari dl_id o'rniga token+indeks bilan ishlaydi (qidiruv
# natijalaridagi "ss|" kabi): shunda hech kim callback'ga tasodifiy id yozib
# boshqa userning yozuviga yeta olmaydi.
PENDING_TREND = {}


def _remember_trend(token, items):
    """token -> [(dl_id, title, n), ...]. Xotira cheklangan (FIFO)."""
    if len(PENDING_TREND) > 500:
        PENDING_TREND.pop(next(iter(PENDING_TREND)), None)
    PENDING_TREND[token] = items


def _trend_since(period):
    """Davr boshlanish sanasi (ISO) yoki None — All Time."""
    now = dt.datetime.now()
    if period == "d":  # "Bugungi" — kecha yarim tundan buyon
        return now.replace(hour=0, minute=0, second=0,
                           microsecond=0).isoformat()
    days = {"w": 7, "m": 30, "y": 365}.get(period)
    return (now - dt.timedelta(days=days)).isoformat() if days else None


def _trend_periods_kb(lang):
    """5 qatorli davr tanlash klaviaturasi."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t(lang, f"trend_p_{p}"),
                               callback_data=f"trp|{p}")]
         for p in _TREND_PERIODS])


async def _send_trend_periods(message, lang):
    """🔥 Trend bo'limining kirish ekrani — davrni tanlash."""
    await message.reply_text(t(lang, "trend_pick"),
                             reply_markup=_trend_periods_kb(lang),
                             parse_mode="Markdown")


async def trend_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _stats_touch(update.effective_user)
    await _send_trend_periods(update.message,
                              get_lang(update.effective_user.id))


async def _trend_list_view(chat_id, msg_id, lang, period):
    """Tanlangan davr uchun (matn, klaviatura) juftligini tayyorlaydi."""
    s = get_stats()
    rows = []
    if s:
        rows = await asyncio.to_thread(
            s.trending_requests, _trend_since(period), _TREND_LIMIT)
    back = [InlineKeyboardButton(t(lang, "trend_back"), callback_data="trp|")]
    if not rows:
        return t(lang, "trend_p_empty"), InlineKeyboardMarkup([back])

    token = f"{chat_id}:{msg_id}:{period}"
    items, buttons = [], []
    for pos, (dl_id, title, kind, n) in enumerate(rows):
        items.append((dl_id, title, n))
        rank = _RANK_MEDALS[pos] if pos < 3 else f"{pos + 1}."
        icon = _KIND_ICON.get(kind, "🎵")
        label = f"{rank} {icon} {(title or '—')[:35]}"
        if n >= 2:
            label += f" · 🔥{n}"
        buttons.append([InlineKeyboardButton(
            label, callback_data=f"trd|{token}|{pos}")])
    _remember_trend(token, items)
    buttons.append(back)
    return t(lang, f"trend_t_{period}"), InlineKeyboardMarkup(buttons)


async def handle_trend_period(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Davr tugmasi: "trp|<davr>". Bo'sh davr ("trp|") — orqaga qaytish."""
    query = update.callback_query
    lang = get_lang(query.from_user.id)
    await query.answer()
    period = query.data.split("|", 1)[1]
    if period not in _TREND_PERIODS:
        with contextlib.suppress(Exception):
            await query.edit_message_text(t(lang, "trend_pick"),
                                          reply_markup=_trend_periods_kb(lang),
                                          parse_mode="Markdown")
        return
    text, kb = await _trend_list_view(query.message.chat_id,
                                      query.message.message_id, lang, period)
    with contextlib.suppress(Exception):
        await query.edit_message_text(text, reply_markup=kb)


async def handle_trend_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ro'yxat tugmasi: "trd|<token>|<idx>" — matnni chiqaradi va faylni yuboradi."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    _, token, idx = query.data.split("|", 2)
    items = PENDING_TREND.get(token)
    if not items or not idx.isdigit() or int(idx) >= len(items):
        await query.answer(t(lang, "trend_gone"), show_alert=True)
        return
    await query.answer()
    dl_id, title, n = items[int(idx)]
    # Avval so'rovning MATNI, keyin natijaning o'zi.
    with contextlib.suppress(Exception):
        await query.message.reply_text(
            t(lang, "trend_item", title=_md_escape(title or "—"), n=n),
            parse_mode="Markdown")
    if not await _send_trend_item(context, query.message, user_id, lang, dl_id):
        await query.message.reply_text(t(lang, "file_expired"))


async def _send_trend_item(context, message, user_id, lang, dl_id,
                           audio_only=False) -> bool:
    """Trenddagi natijani yuboradi (ro'yxat tugmasi ham, deep-link ham).

    Avval umumiy keshdagi file_id bilan (bir zumda); u eskirgan bo'lsa,
    audio uchun — nomi bo'yicha YouTube'dan yangidan yuklab beradi. Yozuv
    bazada topilmasa (eski post havolasi) — False.

    `audio_only=True` — kanaldagi haftalik qo'shiq posti uchun (u faqat
    musiqa haqida). Userning tarixiga kind='trend' bilan yoziladi: ⭐/✂️
    ishlayveradi, lekin trend reytingiga qo'shilmaydi — aks holda TOP'dagi
    yozuv har bosilganda o'z reytingini o'zi ko'tarib qotib qolardi.
    """
    s = get_stats()
    if not s:
        return False
    fetch = s.get_download_any if audio_only else s.get_download_public
    row = await asyncio.to_thread(fetch, dl_id)
    if not row:
        return False
    (_id, _kind, title, file_id, ftype, _fav,
     ch_id, ch_msg_id, acc_id) = row
    ftype = ftype or "audio"
    _stats_request(user_id, "trend", title)
    try:
        if not file_id and ch_id and ch_msg_id:
            # Katta fayl: kanaldan nusxa (hajm cheklovisiz) + o'z tarixiga
            # kanal manzili bilan yoziladi.
            my_dl_id = None
            with contextlib.suppress(Exception):
                my_dl_id = await asyncio.to_thread(
                    s.add_download_big, user_id, "trend",
                    (title or "")[:200], ftype, ch_id, ch_msg_id, acc_id)
            await context.bot.copy_message(
                chat_id=message.chat_id, from_chat_id=ch_id,
                message_id=ch_msg_id,
                reply_markup=_cached_kb(my_dl_id, user_id, title, ftype))
            return True
        if not file_id:
            return False
        if ftype == "video":
            sent = await message.reply_video(
                file_id, caption=_with_signature(f"🎬 {title}"))
        elif ftype == "document":
            sent = await message.reply_document(
                file_id, caption=_with_signature(f"📁 {title}"))
        else:
            sent = await message.reply_audio(
                file_id, caption=_with_signature(f"🎵 {title}"))
        # Userning o'z tarixiga ham yozamiz — ⭐/✂️ o'sha yozuvga ishlaydi.
        my_dl_id = _record_download(user_id, "trend", title, sent)
        with contextlib.suppress(Exception):
            await sent.edit_reply_markup(
                _cached_kb(my_dl_id, user_id, title, ftype))
    except Exception:
        # Keshdagi file_id eskirgan. Audio bo'lsa — nomi bo'yicha yangidan
        # yuklaymiz; video/hujjat uchun manba noma'lum, xabar bilan cheklanamiz.
        if ftype != "audio":
            await message.reply_text(t(lang, "file_expired"))
            return True
        await message.reply_text(t(lang, "trend_dl"))
        try:
            found = await asyncio.to_thread(_search_songs, title, 1)
        except Exception:
            found = []
        if not found:
            await message.reply_text(t(lang, "file_expired"))
            return True
        vid, found_title, _dur, uploader = found[0]
        await _download_and_send_song(context, message, user_id,
                                      vid, found_title or title, uploader,
                                      record_kind="trend")
    return True


async def handle_trend_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Eski trend ro'yxati tugmasi: "trend|<dl_id>".

    Yangi ro'yxat "trd|" ishlatadi; bu handler faqat userlar chatidagi eski
    xabarlar (va kanaldagi post) tugmalari ishlashda davom etishi uchun.
    """
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    await query.answer()
    dl_id = int(query.data.split("|")[1])
    if not await _send_trend_item(context, query.message, user_id, lang, dl_id,
                                  audio_only=True):
        await query.message.reply_text(t(lang, "file_expired"))


async def handle_menu_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Pastki (reply) menyu tugmalari — aniq moslik bilan ushlanadi.

    Obuna darvozasidan OLDIN ishlaydi: gate'langan user ham do'st taklif
    qilishi (ozodlik yo'li) va tilini almashtira olishi kerak.
    """
    user = update.effective_user
    _stats_touch(user)
    lang = get_lang(user.id)
    action = i18n.MENU_ACTIONS.get((update.message.text or "").strip())
    if action == "search":
        context.user_data.pop("video_search", None)
        context.user_data.pop("ig_search", None)
        await update.message.reply_text(t(lang, "search_hint"))
    elif action == "vsearch":
        # Keyingi matnli xabar qo'shiq emas, VIDEO qidiruvi sifatida qabul
        # qilinadi (handle_link'da bayroq o'qiladi).
        context.user_data["video_search"] = True
        context.user_data.pop("ig_search", None)
        await update.message.reply_text(t(lang, "vsearch_hint"))
    elif action == "insta":
        # Keyingi matnli xabar Instagram profil qidiruvi bo'ladi.
        context.user_data["ig_search"] = True
        context.user_data.pop("video_search", None)
        await update.message.reply_text(t(lang, "ig_prompt"))
    elif action == "trend":
        await _send_trend_periods(update.message, lang)
    elif action == "history":
        await _send_downloads_list(update.message, user.id, lang, fav_only=False)
    elif action == "favs":
        await _send_downloads_list(update.message, user.id, lang, fav_only=True)
    elif action == "invite":
        await invite_cmd(update, context)
    elif action == "help":
        # Markdown'da username'dagi pastki chiziqlar kursivga aylanmasin.
        await update.message.reply_text(
            t(lang, "help", bot=BOT_USERNAME.replace("_", "\\_")),
            parse_mode="Markdown")
    elif action == "lang":
        await _send_lang_prompt(update.message)
    elif action == "chat":
        from randomchat import chat_entry
        await chat_entry(update, context)
    elif action == "taklif":
        context.user_data["suggest_mode"] = True
        context.user_data.pop("video_search", None)
        context.user_data.pop("ig_search", None)
        await update.message.reply_text(t(lang, "sug_prompt"))


# --------------------------------------------------------------------------- #
# Router — qaysi oqimga yo'naltirishni hal qiladi
# --------------------------------------------------------------------------- #

def _first_url(text):
    """Matndan birinchi http(s) linkni qaytaradi (oxiridagi tinish belgilarsiz)."""
    m = URL_REGEX.search(text or "")
    return m.group(0).rstrip(').,>"\'') if m else None


def _url_ext(url):
    """URL yo'lidan fayl kengaytmasini (kichik harf) qaytaradi, masalan '.mp4'."""
    return os.path.splitext(unquote(urlparse(url).path))[1].lower()


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kelgan matnni tekshirib, YouTube/Instagram/yt-dlp/to'g'ridan-fayl oqimiga yo'naltiradi."""
    text = (update.message.text or "").strip()
    is_private = update.effective_chat.type == ChatType.PRIVATE

    if not is_private:
        # Guruhda faqat LINK bo'lsa ishlaymiz — oddiy suhbat matnlariga qo'shiq
        # qidiruvi/hint bilan aralashish shovqin bo'ladi.
        if not GROUPS_ENABLED or not _first_url(text):
            return

    # Har bir murojaatda foydalanuvchini statistikaga yozamiz.
    _stats_touch(update.effective_user)

    # «🎬 Video topish» / «📸 Instagram» rejimlari: bayroq bir martalik —
    # link kelsa ham o'chadi.
    want_video = bool(context.user_data.pop("video_search", False))
    want_ig = bool(context.user_data.pop("ig_search", False))
    want_suggestion = bool(context.user_data.pop("suggest_mode", False))

    if want_suggestion and text and not text.startswith("/"):
        from suggestions_store import SuggestionStore
        store = SuggestionStore()
        sid = store.add(update.effective_user.id, update.effective_user.username, text)
        await update.message.reply_text(
            t(get_lang(update.effective_user.id), "sug_thanks"))
        if OWNER_ID:
            try:
                await context.bot.send_message(
                    OWNER_ID, 
                    f"💡 Yangi taklif (#{sid}):\nKimdan: @{update.effective_user.username} ({update.effective_user.id})\nMatn: {text}"
                )
            except Exception:
                pass
        return

    url = _first_url(text) or text
    platform = detect_platform(text)

    if platform:
        from bot_store import BotStore
        bstore = BotStore()
        bots = bstore.get_for_platform(platform)
        if bots:
            import random
            bot_info = random.choice(bots)
            if bot_info["allowed_users"]:
                _stats_request(update.effective_user.id, platform, url)
                await _run_external_bot(
                    update.effective_message, update.effective_chat.id, text, context,
                    platform, bot_info["username"], bot_info["allowed_users"]
                )
                return

    if platform == "instagram":
        _stats_request(update.effective_user.id, "instagram", url)
        await handle_instagram(update, context, text)
    elif platform == "youtube":
        _stats_request(update.effective_user.id, "youtube", url)
        pl_id = _playlist_id(url)
        if pl_id and is_private:
            lang = get_lang(update.effective_user.id)
            if _url_video_id(url):
                # Aralash havola (video + playlist) — foydalanuvchi tanlasin.
                token = f"{update.effective_chat.id}:{update.message.message_id}:plq"
                _pl_remember(token, {"url": url})
                kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton(t(lang, "pl_btn_video"),
                                          callback_data=f"plv|{token}")],
                    [InlineKeyboardButton(t(lang, "pl_btn_list"),
                                          callback_data=f"plp|{token}")],
                ])
                await update.message.reply_text(t(lang, "pl_choice"),
                                                reply_markup=kb)
            else:
                await _offer_playlist(update.message,
                                      update.effective_chat.id, url, lang)
        elif pl_id and not _url_video_id(url):
            return  # guruhda sof playlist havolasi — jim (spam bo'lmasin)
        else:
            # Oddiy video (playlist bo'lsa ham noplaylist rejimida bittasi).
            await handle_youtube(update, context, text)
    elif platform == "twitter":
        url = _first_url(text) or text
        _stats_request(update.effective_user.id, "twitter", url)
        await handle_twitter(update, context, url)
    elif platform in ("tiktok", "facebook", "snapchat"):
        # yt-dlp generic ekstraktori bu saytlarni qo'llab-quvvatlaydi —
        # statistikaga esa o'z platformasi nomi bilan yozamiz.
        url = _first_url(text) or text
        _stats_request(update.effective_user.id, platform, url)
        await handle_youtube(update, context, url)
    else:
        url = _first_url(text)
        if not url:
            if len(text) < 3:
                await update.message.reply_text(
                    t(get_lang(update.effective_user.id), "no_link_hint"))
                return
            if want_ig:
                # «📸 Instagram» rejimida — profil qidiramiz.
                _stats_request(update.effective_user.id, "instagram", text)
                await handle_ig_user_search(update, context, text)
                return
            if want_video:
                # «🎬 Video topish» rejimida — YouTube'dan video qidiramiz.
                _stats_request(update.effective_user.id, "search", text)
                await handle_video_search(update, context, text)
                return
            # Link emas — matnni qo'shiq qidiruvi deb qabul qilamiz
            # (nom yoki lyrics'dan 1-2 qator; YouTube matn bo'yicha ham topadi).
            _stats_request(update.effective_user.id, "search", text)
            await handle_song_search(update, context, text)
        elif _url_ext(url) in DIRECT_FILE_EXTS:
            # To'g'ridan-to'g'ri fayl linki — oddiy HTTP yuklash.
            _stats_request(update.effective_user.id, "file", url)
            await handle_direct_file(update, context, url)
        elif _ig_profile_username(url) and is_private:
            # Instagram PROFIL havolasi — akkaunt videolari ro'yxatini ochamiz.
            ig_user = _ig_profile_username(url)
            lang = get_lang(update.effective_user.id)
            _stats_request(update.effective_user.id, "instagram", url)
            status = await update.message.reply_text(
                t(lang, "ig_reading", username=ig_user))
            await _show_ig_profile_videos(
                status, update.effective_chat.id, ig_user, lang)
        else:
            # Boshqa har qanday sayt — yt-dlp generic ekstraktori bilan urinamiz
            # (TikTok, Facebook, Vimeo, SoundCloud va 1800+ sayt).
            _stats_request(update.effective_user.id, "other", url)
            await handle_youtube(update, context, url)


# --------------------------------------------------------------------------- #
# Twitter (X) Oqimi
# --------------------------------------------------------------------------- #

async def handle_twitter(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    lang = get_lang(user_id)
    status = await update.message.reply_text(t(lang, "yt_downloading"))
    
    async with youtube_dl_lock:
        with tempfile.TemporaryDirectory() as tmp_dir:
            file_path = os.path.join(tmp_dir, "%(id)s.%(ext)s")
            ydl_opts = {
                'format': 'bestvideo+bestaudio/best',
                'outtmpl': file_path,
                'merge_output_format': 'mp4',
                'quiet': True,
                'no_warnings': True,
                'http_headers': {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                    'Accept': '*/*',
                    'Connection': 'keep-alive',
                }
            }
            try:
                def _dl():
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(url, download=True)
                        ext = info.get('ext', 'mp4')
                        if ext == 'unknown_video':
                            ext = 'mp4'
                        title = info.get("title", "X Video")
                        video_id = info.get("id", "video")
                        dl_path = os.path.join(tmp_dir, f"{video_id}.{ext}")
                        
                        if not os.path.exists(dl_path):
                            files = [os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir) if os.path.isfile(os.path.join(tmp_dir, f))]
                            if files:
                                dl_path = files[0]
                        return dl_path, title

                result_path, title = await asyncio.to_thread(_dl)
                if result_path and os.path.exists(result_path):
                    await status.edit_text(t(lang, "yt_uploading"))
                    
                    s = get_stats()
                    # «Qo'shiqni aniqlash» tugmasi uchun manbani eslab qolamiz.
                    # Token status xabari id'siga bog'lanadi (u o'chirilgach ham
                    # kalit sifatida yaroqli — PENDING_SHAZAM oddiy lug'at).
                    shz_token = f"{chat_id}:{status.message_id}"
                    _remember_shazam(shz_token, {"type": "generic", "url": url})
                    kb = InlineKeyboardMarkup([
                        [_fav_button(None)],
                        [InlineKeyboardButton(t(lang, "btn_recognize"),
                                              callback_data=f"shz|{shz_token}")],
                    ])
                    msg = await update.message.reply_video(
                        result_path,
                        caption=_with_signature(f"🎬 {title}"),
                        supports_streaming=True,
                        reply_markup=kb
                    )
                    
                    if s:
                        s.add_download(user_id, "twitter", title[:200], msg.video.file_id, "video")
                        
                    await status.delete()
                else:
                    await status.edit_text(t(lang, "ig_no_media"))
            except Exception as e:
                if _is_yt_bot_blocked(e):
                    await status.edit_text(t(lang, "yt_bot_blocked"))
                    await _notify_owner_yt_blocked(context.bot)
                else:
                    await status.edit_text(t(lang, "err_generic", e=e))


# --------------------------------------------------------------------------- #
# YouTube oqimi
# --------------------------------------------------------------------------- #

def _probe_formats(url):
    """yt-dlp bilan formatlarni o'qiydi (sinxron — alohida threadda chaqiriladi)."""
    ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
                **_yt_cookie_opts()}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False)


def _probe_channel_videos(channel_url, exclude_id, cap=60):
    """Kanal `/videos` tabini tez o'qiydi (extract_flat — har bir videoga kirmaydi).

    (video_id, title) ro'yxatini qaytaradi; joriy videoni (exclude_id) chiqarib tashlaydi.
    Sinxron — alohida threadda chaqiriladi.
    """
    ydl_opts = {"quiet": True, "no_warnings": True,
                "extract_flat": True, "playlistend": cap,
                **_yt_cookie_opts()}
    target = channel_url.rstrip("/") + "/videos"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target, download=False)
    out = []
    for e in info.get("entries") or []:
        vid = e.get("id")
        if not vid or vid == exclude_id:
            continue
        out.append((vid, e.get("title") or vid))
    return out


SONG_SEARCH_COUNT = 8


def _search_songs(query, count=None):
    """ytsearch flat qidiruv — audio yuklamasdan nomzodlar ro'yxati (sinxron, threadda).

    (video_id, title, duration, uploader) ro'yxatini qaytaradi.
    """
    ydl_opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
                "socket_timeout": SOCKET_TIMEOUT, **_yt_cookie_opts()}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(
            f"ytsearch{count or SONG_SEARCH_COUNT}:{query}", download=False)
    out = []
    for e in info.get("entries") or []:
        if not e or not e.get("id"):
            continue
        out.append((e["id"], e.get("title") or e["id"],
                    e.get("duration"), e.get("channel") or e.get("uploader") or ""))
    return out


def _fmt_duration(sec):
    """Sekundni "M:SS" ko'rinishiga keltiradi (None/0 bo'lsa bo'sh satr)."""
    if not sec:
        return ""
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


async def handle_youtube(update: Update, context: ContextTypes.DEFAULT_TYPE, url):
    """Link kelganda: formatlarni o'qib, inline tugma qilib chiqaradi."""
    await _present_youtube_formats(update.message, update.effective_chat.id, url,
                                   get_lang(update.effective_user.id))


async def _present_youtube_formats(message, chat_id, url, lang="uz"):
    """Berilgan URL uchun formatlarni o'qib, "Sifatni tanla" tugmalarini chiqaradi.

    `message` — javob beriladigan xabar (reply_text), `chat_id` — token uchun.
    Ham yangi link, ham kanal ro'yxatidagi videodan chaqiriladi.
    """
    status = await message.reply_text(t(lang, "yt_reading_formats"))

    try:
        # Sinxron yt-dlp chaqiruvini threadga chiqaramiz — event loop bloklanmaydi.
        info = await asyncio.to_thread(_probe_formats, url)

        formats = info.get("formats", [])

        # Eng yaxshi audio hajmini topamiz (video-only formatlarga qo'shish uchun)
        audio_size = max(
            (
                (f.get("filesize") or f.get("filesize_approx") or 0)
                for f in formats
                if f.get("acodec") != "none" and f.get("vcodec") == "none"
            ),
            default=0,
        )

        # Har bir balandlik (height) uchun bitta format tanlaymiz
        by_height = {}
        for f in formats:
            if f.get("vcodec") == "none" or not f.get("height"):
                continue
            h = f["height"]
            size = f.get("filesize") or f.get("filesize_approx")
            has_audio = f.get("acodec") != "none"
            # mp4 ni va hajmi ma'lum bo'lganini ustun qo'yamiz
            prev = by_height.get(h)
            score = (1 if size else 0) + (1 if f.get("ext") == "mp4" else 0)
            if prev is None or score > prev["score"]:
                by_height[h] = {
                    "format_id": f["format_id"],
                    "size": size,
                    "has_audio": has_audio,
                    "score": score,
                }

        # Bu so'rov uchun unikal token — shu xabarga bog'langan. callback_data'ga
        # url sig'maydi (64 bayt limit), shuning uchun url/title'ni PENDING'da
        # token bo'yicha saqlaymiz.
        token = f"{chat_id}:{status.message_id}"
        if len(PENDING) > 500:  # cheksiz o'smasligi uchun eng eskisini chiqaramiz
            PENDING.pop(next(iter(PENDING)), None)
        PENDING[token] = {"url": url, "title": info.get("title", "video"),
                          "video_id": info.get("id")}
        # Qo'shiqni aniqlash uchun ham shu URL'ni eslab qolamiz (alohida xotira:
        # PENDING download tanlovida pop qilinadi, bu esa qoladi).
        _remember_shazam(token, {"type": "youtube", "url": url})

        # Tugmalarni tuzamiz (pastdan yuqoriga sifat bo'yicha)
        buttons = []

        for h in sorted(by_height.keys()):
            item = by_height[h]
            # Video-only bo'lsa audio hajmini qo'shib taxminlaymiz
            est = item["size"]
            if est and not item["has_audio"]:
                est = est + audio_size
            label = f"🎬 {h}p - {human_size(est)}"
            # height kesh kaliti uchun kerak; token oxirida qoladi (split[-1]).
            cb = f"v|{item['format_id']}|{int(item['has_audio'])}|{h}|{token}"
            buttons.append([InlineKeyboardButton(label, callback_data=cb)])

        # Audio tugmasi
        if audio_size:
            buttons.append(
                [InlineKeyboardButton(
                    f"🔊 Audio (MP3) - {human_size(audio_size)}",
                    callback_data=f"a|{token}",
                )]
            )

        # Qo'shiqni aniqlash (Shazam) tugmasi — videodagi musiqani topadi.
        buttons.append(
            [InlineKeyboardButton(
                t(lang, "btn_recognize"),
                callback_data=f"shz|{token}",
            )]
        )

        if not buttons:
            await status.edit_text(t(lang, "yt_no_formats"))
            return

        await status.edit_text(
            t(lang, "yt_pick_quality", title=info.get("title", "video")),
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode="Markdown",
        )

    except Exception as e:
        if _is_yt_bot_blocked(e):
            await status.edit_text(t(lang, "yt_bot_blocked"))
            await _notify_owner_yt_blocked(message.get_bot())
        else:
            await status.edit_text(t(lang, "err_generic", e=e))


def _audio_ydl_opts(outtmpl):
    """MP3 yuklash uchun yagona yt-dlp sozlamasi (teg + muqova bilan).

    Postprocessorlar tartibi muhim:
    1) muqovani jpg'ga o'tkazish (YouTube webp beradi, MP3 ichiga webp kirmaydi),
    2) audio -> MP3 192k, 3) ID3 teglar (nom, ijrochi), 4) muqovani MP3 ichiga
    o'rnatish. Natijada pleyerlarда qo'shiq rasmi va nomi chiroyli ko'rinadi.
    """
    return {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": SOCKET_TIMEOUT,
        # Fragmentli (HLS/DASH) oqimlarni parallel tortish.
        "concurrent_fragment_downloads": YT_FRAG_CONCURRENCY,
        "writethumbnail": True,
        **_yt_cookie_opts(),
        "postprocessors": [
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
            {"key": "FFmpegExtractAudio",
             "preferredcodec": "mp3", "preferredquality": "192"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail", "already_have_thumbnail": False},
        ],
    }


def _run_download(ydl_opts, url):
    """Sinxron yt-dlp yuklashini bajaradi (alohida threadda chaqiriladi)."""
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=True)


def _resolve_filepath(info, ydl_opts, tmp_dir, is_audio):
    """Yuklangan haqiqiy fayl yo'lini ishonchli tarzda aniqlaydi."""
    requested = info.get("requested_downloads")
    if requested:
        candidate = requested[0].get("filepath")
        if candidate and os.path.exists(candidate):
            return candidate

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        base = ydl.prepare_filename(info)
    if is_audio:
        mp3 = os.path.splitext(base)[0] + ".mp3"
        if os.path.exists(mp3):
            return mp3
    if os.path.exists(base):
        return base

    files = [os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir)]
    # writethumbnail qoldirgan rasm fayllari media deb olinmasin.
    files = [f for f in files if os.path.isfile(f)
             and os.path.splitext(f)[1].lower()
             not in (".jpg", ".jpeg", ".png", ".webp")]
    return files[0] if files else None


async def handle_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Foydalanuvchi tugmani bosganda: tanlangan YouTube formatini yuklaydi."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)

    data = query.data
    # callback_data oxirgi bo'lagi — token (job kaliti).
    token = data.split("|")[-1]
    job = PENDING.pop(token, None)
    if not job:
        await query.edit_message_text(t(lang, "req_expired"))
        return
    url = job["url"]
    title = job["title"]

    # Global kesh: shu video+sifat avval yuklangan bo'lsa — yuklab olmasdan,
    # slot ham olmasdan bir zumda yuboramiz (kichik: file_id, katta: kanaldan).
    video_id = job.get("video_id")
    if video_id:
        parts = data.split("|")
        req_height = 0 if parts[0] == "a" else (
            int(parts[3]) if len(parts) >= 5 and parts[3].isdigit() else 0)
        s = get_stats()
        cached = (await asyncio.to_thread(s.cache_get_video, video_id,
                                          req_height) if s else None)
        if cached and await _serve_cached_video(query, context, cached, title,
                                                video_id, req_height):
            return

    # Per-user slot butun oqimni o'raydi (bitta user hamma resursni egallamasin);
    # global download sloti esa _yt_download_and_send ichida FAQAT yuklab olish
    # davrida ushlanadi — sekin upload boshqa yuklashlarni to'smaydi.
    user_sem = _user_sem(query.from_user.id)
    if user_sem.locked():
        await query.edit_message_text(
            t(lang, "queue_user", n=MAX_PER_USER))
    elif download_semaphore.locked():
        await query.edit_message_text(t(lang, "queue_global"))

    async with user_sem:
        await _yt_download_and_send(query, context, url, title, data)


def _cached_kb(dl_id, user_id, title, ftype):
    """Keshdan yuborilgan fayl ostidagi tugmalar (tarixdagi bilan bir xil)."""
    lang = get_lang(user_id)
    share = _share_button(user_id, title)
    if not dl_id:
        return InlineKeyboardMarkup([[share]])
    if ftype == "audio":
        return InlineKeyboardMarkup(
            [[_fav_button(dl_id), _ring_button(dl_id, lang)],
             [_profile_button(lang)], [share]])
    return InlineKeyboardMarkup([[_fav_button(dl_id), share]])


async def _serve_cached_video(query, context, cached, title,
                              video_id, height) -> bool:
    """Global keshdagi videoni yuboradi. Muvaffaqiyatda True.

    Kichik fayl -> file_id bilan reply; katta fayl -> kanaldan copy_message.
    Yuborilgach userning tarixiga ham yoziladi (fav/ringtone ishlashi uchun).
    Xatoda (kanal xabari yoki file_id eskirgan) kesh yozuvi o'chiriladi va
    False qaytadi — chaqiruvchi oddiy yuklab olish yo'liga o'tadi.
    """
    ftype, file_id, ch_id, ch_msg_id, acc_id, _c_title = cached
    s = get_stats()
    user_id = query.from_user.id
    dl_id = None
    try:
        if file_id:
            dl_id = (s.add_download(user_id, "youtube", (title or "")[:200],
                                    file_id, ftype) if s else None)
            kb = _cached_kb(dl_id, user_id, title, ftype)
            if ftype == "audio":
                await query.message.reply_audio(
                    file_id, caption=_with_signature(f"🎵 {title}"),
                    reply_markup=kb)
            else:
                await query.message.reply_video(
                    file_id, caption=_with_signature(f"🎬 {title}"),
                    reply_markup=kb)
        elif ch_id and ch_msg_id:
            dl_id = (s.add_download_big(user_id, "youtube",
                                        (title or "")[:200], ftype,
                                        ch_id, ch_msg_id, acc_id) if s else None)
            kb = _cached_kb(dl_id, user_id, title, ftype)
            # Kanaldagi nusxada caption/imzo allaqachon bor — copy saqlaydi.
            await context.bot.copy_message(
                chat_id=query.message.chat_id, from_chat_id=ch_id,
                message_id=ch_msg_id, reply_markup=kb)
        else:
            return False
        try:
            await query.edit_message_text(
                t(get_lang(user_id), "served_from_cache"))
        except Exception:
            pass
        return True
    except Exception:
        # Kanal xabari o'chirilgan / file_id eskirgan / kanal yo'q — keshni
        # tozalab, odatiy yuklab olishga qaytamiz.
        if s:
            try:
                s.cache_drop_video(video_id, height)
                if dl_id:
                    s.delete_download(dl_id)
            except Exception:
                pass
        return False


# Katta fayllar (50 MB+) uchun user-account pool'i. Kechiktirilgan import —
# pyrogram/cryptography o'rnatilmagan bo'lsa, oddiy (50 MB) oqim ishlayveradi.
_account_store = None
_store_unavailable = False


def _get_store():
    global _account_store, _store_unavailable
    if _account_store is None and not _store_unavailable:
        try:
            from account_store import AccountStore
            _account_store = AccountStore()
        except Exception as e:
            print(f"Account store mavjud emas: {e}")
            _store_unavailable = True
    return _account_store


async def _deliver_big(context, status_msg, chat_id, filepath, title, media_type,
                       caption=None, record_kind=None, record_title=None,
                       video_id=None, cache_height=None, video_meta=None,
                       file_name=None, lang="uz"):
    """50 MB+ faylni user-account orqali kanalga yuklab, botdan userga forward qiladi.

    status_msg: holat/progress ko'rsatiladigan xabar (edit_text bilan yangilanadi).
    caption: tayyor caption (berilmasa "🎬 <title>" ishlatiladi).
    record_kind berilsa, yetkazilgan fayl tarixga (downloads) kanal-manzili
    bilan yoziladi — keyin tarix/trend copy_message, ringtone esa MTProto
    orqali oladi.
    video_id + cache_height berilsa, kanal-manzil global video_cache'ga ham
    yoziladi — keyingi HAR QANDAY user shu videoni bir zumda oladi.
    video_meta: {"duration","width","height"} — Telegram pleyeri uchun.
    Qaytaradi: (ok: bool, dl_id: int | None).
    """
    final_caption = _with_signature(caption if caption is not None else f"🎬 {title}")
    store = _get_store()
    size = os.path.getsize(filepath)
    size_mb = size / (1024 * 1024)

    if store is None or store.pick(size) is None:
        await status_msg.edit_text(
            t(lang, "big_no_account", mb=f"{size_mb:.1f}"))
        return False, None

    from uploader import deliver_large_file
    from progress import Progress

    async def on_status(text):
        try:
            await status_msg.edit_text(text)
        except Exception:
            pass

    # Kanalga yuklash foizini jonli ko'rsatamiz. Pyrogram progress'ni ANIQ
    # coroutine-funksiya deb tanishi uchun instance'ni async wrapper'ga o'raymiz.
    prog = Progress(status_msg.edit_text, prefix=t(lang, "big_upload_pfx"))

    async def _prog_cb(current, total):
        await prog(current, total)

    await status_msg.edit_text(t(lang, "big_preparing", mb=f"{size_mb:.1f}"))
    # Upload'ning o'z sloti bor (download slotidan alohida) — sekin kanal-upload
    # yangi yuklab olishlarni to'sib qo'ymaydi; timeout osilib qolishdan saqlaydi.
    try:
        async with upload_semaphore:
            ok, err, info = await asyncio.wait_for(
                deliver_large_file(
                    store, filepath, chat_id, context.bot,
                    caption=final_caption, media_type=media_type,
                    on_status=on_status, progress=_prog_cb,
                    file_name=file_name, video_meta=video_meta,
                    uploading_text=t(lang, "big_via_account"),
                ),
                timeout=UPLOAD_TIMEOUT,
            )
    except asyncio.TimeoutError:
        await status_msg.edit_text(t(lang, "big_upload_timeout"))
        return False, None
    if not ok:
        await status_msg.edit_text(t(lang, "big_failed", err=err))
        return False, None

    dl_id = None
    if record_kind and info:
        s = get_stats()
        if s:
            ftype = media_type if media_type in ("audio", "video") else "document"
            try:
                dl_id = s.add_download_big(
                    chat_id, record_kind, (record_title or title or "")[:200],
                    ftype, info["channel_id"], info["message_id"],
                    info["account_id"],
                )
            except Exception:
                pass
            if video_id is not None and cache_height is not None:
                try:
                    s.cache_put_video(
                        video_id, cache_height, ftype,
                        channel_id=info["channel_id"],
                        channel_msg_id=info["message_id"],
                        account_id=info["account_id"],
                        title=(record_title or title or "")[:200],
                    )
                except Exception:
                    pass
    return True, dl_id


async def _yt_download_and_send(query, context, url, title, data):
    """Tanlangan formatni vaqtinchalik papkaga yuklab, foydalanuvchiga yuboradi."""
    lang = get_lang(query.from_user.id)
    await query.edit_message_text(t(lang, "downloading"))

    with tempfile.TemporaryDirectory() as tmp:
        outtmpl = os.path.join(tmp, "%(title)s.%(ext)s")

        parts = data.split("|")
        if parts[0] == "a":  # audio: "a|<token>"
            ydl_opts = _audio_ydl_opts(outtmpl)
            is_audio = True
            req_height = 0  # kesh kalitida 0 = audio
        else:  # video: "v|<format_id>|<has_audio>|<height>|<token>"
            fmt_id, has_audio = parts[1], parts[2]
            req_height = (int(parts[3])
                          if len(parts) >= 5 and parts[3].isdigit() else 0)
            fmt = fmt_id if has_audio == "1" else f"{fmt_id}+bestaudio/best"
            ydl_opts = {
                "format": fmt,
                "outtmpl": outtmpl,
                "merge_output_format": "mp4",
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "socket_timeout": SOCKET_TIMEOUT,
                # Fragmentli (HLS/DASH) formatlarni parallel tortish.
                "concurrent_fragment_downloads": YT_FRAG_CONCURRENCY,
                "http_chunk_size": 10 * 1024 * 1024,
                **_yt_cookie_opts(),
            }
            is_audio = False

        # Yuklab olish foizini ko'rsatish uchun: yt-dlp hook holatni yozadi,
        # alohida poller esa xabarni yangilab turadi (hook boshqa threadda ishlaydi).
        dl_state = {"d": 0, "t": 0, "done": False}

        def _dl_hook(d):
            if d.get("status") == "downloading":
                dl_state["d"] = d.get("downloaded_bytes") or 0
                dl_state["t"] = (d.get("total_bytes")
                                 or d.get("total_bytes_estimate") or 0)
            elif d.get("status") == "finished":
                dl_state["done"] = True

        ydl_opts["progress_hooks"] = [_dl_hook]

        from progress import Progress
        dl_prog = Progress(query.edit_message_text,
                           prefix=t(lang, "downloading_pfx"))

        async def _dl_poll():
            while not dl_state["done"]:
                if dl_state["t"]:
                    await dl_prog(dl_state["d"], dl_state["t"])
                await asyncio.sleep(2)

        try:
            # Timeout: osilgan yuklash DOWNLOAD_TIMEOUT dan keyin to'xtatiladi va
            # band qilgan slotini ozod qiladi (boshqa userlar bloklanib qolmaydi).
            # Global download sloti FAQAT shu yerda (yuklab olish + ffmpeg merge
            # davri) ushlanadi — keyingi yuborish/upload bosqichlari slotni band
            # qilmaydi.
            poll_task = asyncio.create_task(_dl_poll())
            try:
                async with download_semaphore:
                    info = await asyncio.wait_for(
                        asyncio.to_thread(_run_download, ydl_opts, url),
                        timeout=DOWNLOAD_TIMEOUT,
                    )
            finally:
                dl_state["done"] = True
                poll_task.cancel()
            filepath = _resolve_filepath(info, ydl_opts, tmp, is_audio)

            if not filepath or not os.path.exists(filepath):
                await query.edit_message_text(t(lang, "dl_failed"))
                return

            size_mb = os.path.getsize(filepath) / (1024 * 1024)

            if size_mb <= MAX_SIZE_MB:
                # 50 MB gacha — to'g'ridan-to'g'ri bot orqali (tez).
                await query.edit_message_text(t(lang, "sending"))
                share_btn = _share_button(query.from_user.id, title)
                with open(filepath, "rb") as f:
                    if is_audio:
                        sent = await query.message.reply_audio(
                            audio=f, title=title,
                            performer=(info.get("artist")
                                       or info.get("uploader") or None),
                            duration=info.get("duration"),
                            caption=_with_signature(f"🎵 {title}"),
                            reply_markup=InlineKeyboardMarkup([[share_btn]]),
                            read_timeout=120, write_timeout=120,
                        )
                    else:
                        sent = await query.message.reply_video(
                            video=f, caption=_with_signature(f"🎬 {title}"),
                            supports_streaming=True,
                            reply_markup=InlineKeyboardMarkup([[share_btn]]),
                            read_timeout=120, write_timeout=120,
                        )
                # Tarixga yozib, tugmalarga ⭐ (va audio uchun ✂️) qo'shamiz.
                dl_id = _record_download(query.from_user.id, "youtube",
                                         title, sent,
                                         video_id=info.get("id"),
                                         height=req_height)
                if dl_id:
                    if is_audio:
                        kb = [[_fav_button(dl_id), _ring_button(dl_id, lang)],
                              [_profile_button(lang)], [share_btn]]
                    else:
                        kb = [[_fav_button(dl_id), share_btn]]
                    try:
                        await sent.edit_reply_markup(InlineKeyboardMarkup(kb))
                    except Exception:
                        pass
                await _show_channel_videos(query, info)
            else:
                # 50 MB dan katta — user-account orqali kanalga yuklab, forward qilamiz.
                ok, _big_dl = await _deliver_big(
                    context, query.message, query.message.chat_id, filepath, title,
                    media_type="audio" if is_audio else "video",
                    record_kind="youtube",
                    video_id=info.get("id"), cache_height=req_height,
                    video_meta={"duration": info.get("duration"),
                                "width": info.get("width"),
                                "height": info.get("height")},
                    file_name=os.path.basename(filepath),
                    lang=lang,
                )
                if ok:
                    await _show_channel_videos(query, info)

            # Userga yuborilgach faylni DARHOL o'chiramiz.
            _safe_remove(filepath)

        except asyncio.TimeoutError:
            await query.edit_message_text(t(lang, "dl_timeout_quality"))
        except Exception as e:
            if _is_yt_bot_blocked(e):
                await query.edit_message_text(t(lang, "yt_bot_blocked"))
                await _notify_owner_yt_blocked(context.bot)
            else:
                await query.edit_message_text(t(lang, "err_generic", e=e))
        finally:
            _cleanup_dir(tmp)
    # tmp papkaning o'zi ham shu yerda (with bloki tugashi bilan) o'chiriladi.


# --------------------------------------------------------------------------- #
# To'g'ridan-to'g'ri fayl linklari (yt-dlp emas — oddiy HTTP yuklash)
# --------------------------------------------------------------------------- #

def _http_probe(url):
    """Fayl hajmi, nomi va turini aniqlaydi (HEAD; bo'lmasa kichik Range GET).

    Sinxron — alohida threadda chaqiriladi. Qaytaradi: {"size", "filename", "ctype"}.
    """
    ua = {"User-Agent": IG_WEB_UA}
    r = requests.head(url, headers=ua, allow_redirects=True, timeout=30)
    if r.status_code >= 400 or "content-length" not in r.headers:
        # Ba'zi serverlar HEAD'ni qo'llamaydi — bitta baytlik Range GET bilan tekshiramiz.
        r = requests.get(url, headers={**ua, "Range": "bytes=0-0"}, stream=True, timeout=30)
        r.close()
    size = int(r.headers.get("content-length") or 0)
    cr = r.headers.get("content-range")  # "bytes 0-0/123456" -> to'liq hajm
    if cr and "/" in cr:
        try:
            size = int(cr.rsplit("/", 1)[-1])
        except ValueError:
            pass
    filename = None
    cd = r.headers.get("content-disposition") or ""
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
    if m:
        filename = unquote(m.group(1))
    return {"size": size, "filename": filename, "ctype": r.headers.get("content-type", "")}


def _http_download(url, dest, prog, loop):
    """Faylni oqim bilan yuklab `dest`ga yozadi; progressni event-loop'ga uzatadi.

    Sinxron — alohida threadda chaqiriladi. `prog` — Progress instance, `loop` —
    asosiy event loop (threaddan coroutine'ni xavfsiz rejalashtirish uchun).
    """
    with requests.get(url, headers={"User-Agent": IG_WEB_UA}, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        done = last = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(256 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                # Har ~2 MB da progressni yangilaymiz (Progress o'zi ham throttle qiladi).
                if total and done - last >= 2 * 1024 * 1024:
                    last = done
                    asyncio.run_coroutine_threadsafe(prog(done, total), loop)


async def handle_direct_file(update: Update, context: ContextTypes.DEFAULT_TYPE, url):
    """To'g'ridan-to'g'ri fayl linkini yuklab, foydalanuvchiga yuboradi."""
    lang = get_lang(update.effective_user.id)
    status = await update.message.reply_text(t(lang, "file_checking"))
    try:
        info = await asyncio.to_thread(_http_probe, url)
    except Exception as e:
        await status.edit_text(t(lang, "file_open_failed", e=e))
        return

    size_mb = (info["size"] or 0) / (1024 * 1024)
    if info["size"] and size_mb > DIRECT_MAX_MB:
        await status.edit_text(
            t(lang, "file_too_big", mb=f"{size_mb:.0f}", max=DIRECT_MAX_MB))
        return

    fname = info["filename"] or os.path.basename(urlparse(url).path) or "file"
    fname = unquote(fname).strip().replace("/", "_") or "file"

    user_sem = _user_sem(update.effective_user.id)
    if user_sem.locked():
        await status.edit_text(t(lang, "queue_user", n=MAX_PER_USER))
    elif download_semaphore.locked():
        await status.edit_text(t(lang, "queue_global"))

    async with user_sem:
        async with download_semaphore:
            await _direct_download_and_send(
                context, status, update.effective_chat.id, url, fname, lang)


async def _direct_download_and_send(context, status, chat_id, url, fname,
                                    lang="uz"):
    """Faylni vaqtinchalik papkaga yuklab, hajmiga qarab bot yoki pool orqali yuboradi."""
    await status.edit_text(t(lang, "downloading"))
    ext = os.path.splitext(fname)[1].lower()
    if ext in DIRECT_VIDEO_EXTS:
        media_type = "video"
    elif ext in DIRECT_AUDIO_EXTS:
        media_type = "audio"
    else:
        media_type = "document"

    with tempfile.TemporaryDirectory() as tmp:
        dest = os.path.join(tmp, fname)
        from progress import Progress
        prog = Progress(status.edit_text, prefix=t(lang, "downloading_pfx"))
        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(
                asyncio.to_thread(_http_download, url, dest, prog, loop),
                timeout=DOWNLOAD_TIMEOUT,
            )
        except asyncio.TimeoutError:
            await status.edit_text(t(lang, "dl_timeout"))
            return
        except Exception as e:
            await status.edit_text(t(lang, "dl_failed_e", e=e))
            return

        if not os.path.exists(dest) or os.path.getsize(dest) == 0:
            await status.edit_text(t(lang, "dl_failed"))
            return

        size_mb = os.path.getsize(dest) / (1024 * 1024)
        caption = _with_signature(f"📁 {fname}")

        if size_mb <= MAX_SIZE_MB:
            # 50 MB gacha — to'g'ridan-to'g'ri bot orqali.
            await status.edit_text(t(lang, "sending"))
            with open(dest, "rb") as f:
                if media_type == "video":
                    sent = await context.bot.send_video(
                        chat_id, video=f, caption=caption, supports_streaming=True,
                        read_timeout=120, write_timeout=120)
                elif media_type == "audio":
                    sent = await context.bot.send_audio(
                        chat_id, audio=f, caption=caption,
                        read_timeout=120, write_timeout=120)
                else:
                    sent = await context.bot.send_document(
                        chat_id, document=f, filename=fname, caption=caption,
                        read_timeout=120, write_timeout=120)
            # Private chatda chat_id == user_id (tarix shaxsiy bo'lib qoladi).
            _record_download(chat_id, "file", fname, sent)
            await status.delete()
        else:
            # 50 MB+ — user-account pool'i orqali kanalga yuklab, forward qilamiz.
            ok, _big_dl = await _deliver_big(
                context, status, chat_id, dest, fname,
                media_type=media_type, caption=caption,
                record_kind="file", lang=lang)
            if ok:
                try:
                    await status.delete()
                except Exception:
                    pass
        _safe_remove(dest)


# --------------------------------------------------------------------------- #
# Kanalning boshqa videolari ro'yxati (yuklab bo'lingach ko'rsatiladi)
# --------------------------------------------------------------------------- #

CHANNEL_PAGE_SIZE = 10


def _build_list_page(data, token, page, pick_prefix, page_prefix, lang="uz"):
    """Ro'yxatni 10 tadan sahifalab, (matn, klaviatura) qaytaradi (YouTube/Instagram umumiy).

    data: {"name": <kanal nomi>, "items": [(item_id, title), ...]}.
    pick_prefix: video tanlash callback prefiksi ("yt"/"ig").
    page_prefix: sahifa almashtirish callback prefiksi ("ytpg"/"igpg").
    """
    items, name = data["items"], data["name"]
    total = (len(items) + CHANNEL_PAGE_SIZE - 1) // CHANNEL_PAGE_SIZE
    page = max(0, min(page, total - 1))
    chunk = items[page * CHANNEL_PAGE_SIZE:(page + 1) * CHANNEL_PAGE_SIZE]

    buttons = []
    for item_id, title in chunk:
        label = title if len(title) <= 40 else title[:39] + "…"
        buttons.append([InlineKeyboardButton(
            f"🎬 {label}", callback_data=f"{pick_prefix}|{item_id}")])

    # Navigatsiya: 1-sahifada faqat «Keyingi», oxirgi sahifada faqat «Avvalgi».
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(
            t(lang, "btn_prev"), callback_data=f"{page_prefix}|{token}|{page - 1}"))
    if page < total - 1:
        nav.append(InlineKeyboardButton(
            t(lang, "btn_next"), callback_data=f"{page_prefix}|{token}|{page + 1}"))
    if nav:
        buttons.append(nav)

    text = t(lang, "channel_more", name=name, page=page + 1, total=total)
    return text, InlineKeyboardMarkup(buttons)


async def _show_channel_videos(query, info):
    """Yuklab bo'lingach status xabarni o'chirmasdan kanal videolari ro'yxatiga aylantiradi."""
    lang = get_lang(query.from_user.id)
    channel_url = info.get("channel_url") or info.get("uploader_url")
    name = info.get("channel") or info.get("uploader") or "Kanal"

    videos = []
    if channel_url:
        try:
            await query.edit_message_text(t(lang, "sent_reading_channel"))
            videos = await asyncio.to_thread(
                _probe_channel_videos, channel_url, info.get("id"))
        except Exception:
            videos = []

    if not videos:
        # Kanal yoki boshqa video topilmasa — eski xulq: xabarni o'chiramiz.
        await query.delete_message()
        return

    token = f"{query.message.chat_id}:{query.message.message_id}:ch"
    if len(PENDING_CHANNEL) > 500:  # cheksiz o'smasligi uchun eng eskisini chiqaramiz
        PENDING_CHANNEL.pop(next(iter(PENDING_CHANNEL)), None)
    PENDING_CHANNEL[token] = {"name": name, "items": videos}

    text, markup = _build_list_page(PENDING_CHANNEL[token], token, 0,
                                    "yt", "ytpg", lang)
    await query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")


async def handle_channel_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kanal ro'yxati sahifasini almashtiradi: callback "ytpg|<token>|<page>"."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)
    _, token, page = query.data.split("|")
    if token not in PENDING_CHANNEL:
        await query.edit_message_text(t(lang, "list_expired"))
        return
    text, markup = _build_list_page(PENDING_CHANNEL[token], token, int(page),
                                    "yt", "ytpg", lang)
    await query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")


async def handle_channel_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ro'yxatdan video tanlanganda: callback "yt|<video_id>" — sifat tanlash oqimini qaytadan ishga tushiradi."""
    query = update.callback_query
    await query.answer()
    video_id = query.data.split("|")[1]
    url = f"https://www.youtube.com/watch?v={video_id}"
    await _present_youtube_formats(query.message, query.message.chat_id, url,
                                   get_lang(query.from_user.id))


def _ig_session():
    """Login bo'lsa sessiya cookie'li requests.Session qaytaradi (web_profile_info uchun)."""
    loader = _ig_apply_ua(instaloader.Instaloader(quiet=True))
    if ig_logged_in and IG_LOGIN_USER:
        try:
            loader.load_session_from_file(IG_LOGIN_USER, IG_SESSION_FILE)
            _ig_apply_ua(loader)  # load_session UA'ni qayta o'rnatishi mumkin
        except Exception:
            pass
    return loader.context._session


def _ig_profile_media(username, exclude_shortcode, cap=24):
    """Akkauntning so'nggi VIDEO postlarini web_profile_info orqali o'qiydi (sinxron).

    Qaytaradi: (display_name, [(shortcode, title), ...]); joriy postni chiqarib tashlaydi.
    """
    session = _ig_session()
    r = session.get(
        f"{IG_MOBILE_API}/users/web_profile_info/?username={username}",
        headers=IG_MOBILE_HEADERS, timeout=30,
    )
    r.raise_for_status()
    user = r.json()["data"]["user"]
    name = user.get("full_name") or user.get("username") or username
    edges = (user.get("edge_owner_to_timeline_media") or {}).get("edges") or []
    out = []
    for e in edges[:cap]:
        node = e.get("node") or {}
        sc = node.get("shortcode")
        # Faqat videolar (reel/video); joriy postni chiqarib tashlaymiz.
        if not sc or sc == exclude_shortcode or not node.get("is_video"):
            continue
        cap_edges = (node.get("edge_media_to_caption") or {}).get("edges") or []
        text = cap_edges[0]["node"]["text"] if cap_edges else ""
        first = text.strip().split("\n")[0] if text.strip() else ""
        out.append((sc, first or "Video"))
    return name, out


# instagram.com/<bular>/ — profil EMAS, xizmat yo'llari.
_IG_NON_PROFILE_PATHS = {"p", "reel", "reels", "tv", "stories", "explore",
                         "accounts", "direct", "about", "developer", "legal"}


def _ig_profile_username(url):
    """instagram.com/<username> ko'rinishidagi PROFIL havolasidan username.

    Post/reel/stories va boshqa xizmat yo'llari None qaytaradi.
    """
    try:
        p = urlparse(url)
        if "instagram.com" not in (p.netloc or ""):
            return None
        parts = [x for x in (p.path or "").split("/") if x]
        if len(parts) != 1:
            return None
        u = parts[0]
        if (u.lower() in _IG_NON_PROFILE_PATHS
                or not re.fullmatch(r"[A-Za-z0-9._]{2,30}", u)):
            return None
        return u
    except Exception:
        return None


def _ig_search_users(query, cap=6):
    """Instagram'da foydalanuvchi qidiradi (sinxron — threadda).

    Uch pog'ona: 1) mobil v1 users/search, 2) web topsearch, 3) matn aynan
    username bo'lsa — web_profile_info bilan to'g'ridan-to'g'ri tekshirish
    (qidiruv endpointlari sessiyaga qarab yopiq bo'lishi mumkin, profil
    endpointi esa botning boshqa IG funksiyalari bilan bir xil ishlaydi).

    Qaytaradi: [(username, full_name, is_private, is_verified), ...].
    """
    q = query.strip().lstrip("@")
    session = _ig_session()

    def _parse_users(users):
        out = []
        for item in (users or [])[:cap]:
            u = item.get("user", item) if isinstance(item, dict) else {}
            username = u.get("username")
            if not username:
                continue
            out.append((username, u.get("full_name") or username,
                        bool(u.get("is_private")), bool(u.get("is_verified"))))
        return out

    # 1) Mobil API qidiruvi.
    try:
        r = session.get(
            f"{IG_MOBILE_API}/users/search/?q={quote(q)}",
            headers=IG_MOBILE_HEADERS, timeout=30, allow_redirects=False,
        )
        if r.status_code == 200:
            found = _parse_users(r.json().get("users"))
            if found:
                return found
    except Exception:
        pass

    # 2) Web topsearch qidiruvi.
    try:
        r = session.get(
            "https://www.instagram.com/web/search/topsearch/"
            f"?context=blended&query={quote(q)}",
            headers=IG_MOBILE_HEADERS, timeout=30, allow_redirects=False,
        )
        if r.status_code == 200:
            found = _parse_users(r.json().get("users"))
            if found:
                return found
    except Exception:
        pass

    # 3) Matn username ko'rinishida bo'lsa — profilni to'g'ridan-to'g'ri olamiz.
    if re.fullmatch(r"[A-Za-z0-9._]{2,30}", q):
        try:
            r = session.get(
                f"{IG_MOBILE_API}/users/web_profile_info/?username={quote(q)}",
                headers=IG_MOBILE_HEADERS, timeout=30, allow_redirects=False,
            )
            if r.status_code == 200:
                u = (r.json().get("data") or {}).get("user") or {}
                if u.get("username"):
                    return [(u["username"], u.get("full_name") or u["username"],
                             bool(u.get("is_private")),
                             bool(u.get("is_verified")))]
        except Exception:
            pass
    return []


async def _show_ig_profile_videos(status, chat_id, username, lang):
    """Berilgan IG profil videolari ro'yxatini ko'rsatadi (📸 Instagram bo'limi).

    Mavjud ig|/igpg| tugma-infrastrukturasidan foydalanadi — tanlangan video
    odatdagi Instagram oqimi bilan yuklanadi.
    """
    username = username.strip().lstrip("@")
    with contextlib.suppress(Exception):
        await status.edit_text(t(lang, "ig_reading", username=username))
    try:
        name, items = await asyncio.to_thread(
            _ig_profile_media, username, None)
    except Exception:
        items = []
        name = username
    if not items:
        await status.edit_text(t(lang, "ig_no_videos", username=username))
        return
    token = f"{chat_id}:{status.message_id}:igch"
    if len(PENDING_IG_CHANNEL) > 500:
        PENDING_IG_CHANNEL.pop(next(iter(PENDING_IG_CHANNEL)), None)
    PENDING_IG_CHANNEL[token] = {"name": name, "items": items}
    text, markup = _build_list_page(
        PENDING_IG_CHANNEL[token], token, 0, "ig", "igpg", lang)
    await status.edit_text(text, reply_markup=markup, parse_mode="Markdown")


async def handle_ig_user_search(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                text):
    """«📸 Instagram» rejimi: yozilgan matn bo'yicha profil qidiradi."""
    lang = get_lang(update.effective_user.id)
    status = await update.message.reply_text(t(lang, "ig_searching"))
    try:
        users = await asyncio.to_thread(_ig_search_users, text)
    except Exception:
        users = []
    if not users:
        await status.edit_text(t(lang, "ig_none"))
        return
    buttons = []
    for username, full_name, is_private, is_verified in users:
        label = f"👤 {full_name[:28]}"
        if is_verified:
            label += " ✅"
        label += f" (@{username})"
        if is_private:
            label += " 🔒"
        buttons.append([InlineKeyboardButton(
            label[:60], callback_data=f"igu|{username}")])
    await status.edit_text(t(lang, "ig_results"),
                           reply_markup=InlineKeyboardMarkup(buttons))


async def handle_ig_user_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Qidiruvdan profil tanlandi: igu|<username> — videolar ro'yxati."""
    query = update.callback_query
    await query.answer()
    username = query.data.split("|", 1)[1]
    await _show_ig_profile_videos(
        query.message, query.message.chat_id, username,
        get_lang(query.from_user.id))


async def _show_ig_channel(status, chat_id, owner, exclude_shortcode, note="",
                           lang="uz"):
    """IG media yuborilgach status xabarni akkauntning boshqa videolari ro'yxatiga aylantiradi.

    Owner topilmasa yoki boshqa video bo'lmasa — oddiy "✅ Tayyor!" + note.
    """
    name, items = owner or "Akkaunt", []
    if owner:
        try:
            await status.edit_text(t(lang, "sent_reading_account"))
            name, items = await asyncio.to_thread(
                _ig_profile_media, owner, exclude_shortcode)
        except Exception:
            items = []

    if not items:
        await status.edit_text(t(lang, "done") + note)
        return

    token = f"{chat_id}:{status.message_id}:igch"
    if len(PENDING_IG_CHANNEL) > 500:  # cheksiz o'smasligi uchun eng eskisini chiqaramiz
        PENDING_IG_CHANNEL.pop(next(iter(PENDING_IG_CHANNEL)), None)
    PENDING_IG_CHANNEL[token] = {"name": name, "items": items}

    text, markup = _build_list_page(PENDING_IG_CHANNEL[token], token, 0,
                                    "ig", "igpg", lang)
    await status.edit_text(text, reply_markup=markup, parse_mode="Markdown")


async def handle_ig_channel_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Instagram ro'yxati sahifasini almashtiradi: callback "igpg|<token>|<page>"."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)
    _, token, page = query.data.split("|")
    if token not in PENDING_IG_CHANNEL:
        await query.edit_message_text(t(lang, "list_expired"))
        return
    text, markup = _build_list_page(
        PENDING_IG_CHANNEL[token], token, int(page), "ig", "igpg", lang)
    await query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")


async def handle_ig_channel_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ro'yxatdan video tanlanganda: callback "ig|<shortcode>" — to'g'ridan-to'g'ri yuklaydi."""
    query = update.callback_query
    await query.answer()
    shortcode = query.data.split("|")[1]
    url = f"https://www.instagram.com/reel/{shortcode}/"
    await _run_instagram(query.message, query.message.chat_id, url, context)


# --------------------------------------------------------------------------- #
# Instagram oqimi
# --------------------------------------------------------------------------- #

def _ig_download_story(session, username, media_id, tmp_dir):
    """Story'ni mobil API orqali yuklaydi. Topilgan media fayl(lar) yo'lini qaytaradi.

    instaloader'ning graphql yo'li o'lik (401) bo'lgani uchun, login sessiyasining
    cookie'lari bilan to'g'ridan-to'g'ri i.instagram.com mobil API'siga murojaat
    qilamiz: username -> userid -> reels_media -> kerakli media_id'li item.
    """
    H = IG_MOBILE_HEADERS

    # 1) username -> userid
    r = session.get(
        f"{IG_MOBILE_API}/users/web_profile_info/?username={username}",
        headers=H, timeout=30, allow_redirects=False,
    )
    if r.is_redirect or r.status_code in (400, 401, 403):
        raise instaloader.exceptions.LoginRequiredException("login required")
    r.raise_for_status()
    uid = r.json()["data"]["user"]["id"]

    # 2) Foydalanuvchining aktiv stories'i (reels_media).
    r2 = session.get(
        f"{IG_MOBILE_API}/feed/reels_media/?reel_ids={uid}",
        headers=H, timeout=30, allow_redirects=False,
    )
    if r2.is_redirect or r2.status_code in (400, 401, 403):
        raise instaloader.exceptions.LoginRequiredException("login required")
    r2.raise_for_status()
    reels = r2.json().get("reels") or r2.json().get("reels_media") or {}
    node = reels.get(str(uid)) if isinstance(reels, dict) else None
    if node is None and isinstance(reels, dict):
        node = next(iter(reels.values()), None)
    items = (node or {}).get("items", [])

    # 3) Kerakli media_id'li story item'ni topamiz.
    item = next((it for it in items if int(it.get("pk", 0)) == media_id), None)
    if item is None:
        # Story 24 soatdan oshgan, o'chirilgan yoki ko'rinmaydi (private).
        raise FileNotFoundError("story_not_found")

    # 4) Media URL'ini olamiz (video bo'lsa video, aks holda eng katta rasm).
    if item.get("media_type") == 2 and item.get("video_versions"):
        url = item["video_versions"][0]["url"]
        ext = ".mp4"
    else:
        url = item["image_versions2"]["candidates"][0]["url"]
        ext = ".jpg"

    # 5) Faylga yuklab olamiz (CDN'dan toza so'rov bilan — pastdagi izohga qarang).
    dest = os.path.join(tmp_dir, f"story_{media_id}{ext}")
    _ig_fetch_media(url, dest)
    return [dest]


def _shortcode_to_mediaid(shortcode):
    """Instagram shortcode'ini media_id (pk) ga aylantiradi (base64 sxemasi)."""
    alphabet = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                "abcdefghijklmnopqrstuvwxyz0123456789-_")
    media_id = 0
    for ch in shortcode:
        media_id = media_id * 64 + alphabet.index(ch)
    return media_id


def _ig_fetch_media(url, dest):
    """CDN'dan media baytlarini TOZA so'rov bilan yuklab faylga yozadi.

    DIQQAT: imzolangan CDN URL'iga (oh/oe) login sessiya cookie'lari yoki
    x-ig-app-id header'ini yuborish 404 beradi — shuning uchun bu yerda sessiya
    EMAS, oddiy requests + faqat User-Agent ishlatamiz (URL o'zi yetarli imzo).
    """
    with requests.get(url, headers={"User-Agent": IG_WEB_UA},
                      stream=True, timeout=120) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(64 * 1024):
                if chunk:
                    f.write(chunk)


def _ig_collect_media(item):
    """Mobil API media item'idan (url, ext) ro'yxatini chiqaradi (karusel ham)."""
    out = []
    carousel = item.get("carousel_media")
    nodes = carousel if carousel else [item]
    for node in nodes:
        if node.get("media_type") == 2 and node.get("video_versions"):
            out.append((node["video_versions"][0]["url"], ".mp4"))
        else:
            cands = (node.get("image_versions2") or {}).get("candidates") or []
            if cands:
                out.append((cands[0]["url"], ".jpg"))
    return out


def _ig_download_post_mobile(session, shortcode, tmp_dir):
    """Post/reel/karusel'ni mobil API orqali yuklaydi (graphql o'lik bo'lgani uchun).

    Sessiya cookie'lari (login bo'lsa) bilan i.instagram.com'ga murojaat qilamiz.
    Qaytaradi: (media_fayllar_ro'yxati, caption_matni, owner_username).
    """
    media_id = _shortcode_to_mediaid(shortcode)
    r = session.get(
        f"{IG_MOBILE_API}/media/{media_id}/info/",
        headers=IG_MOBILE_HEADERS, timeout=30, allow_redirects=False,
    )
    # 3xx = login sahifasiga yo'naltirildi (sessiya yo'q/eskirgan). Avval bu
    # cheksiz redirect bo'lib "Exceeded 30 redirects" cryptik xatosini berardi.
    if r.is_redirect or r.status_code in (400, 401, 403):
        raise instaloader.exceptions.LoginRequiredException("login required")
    r.raise_for_status()

    items = r.json().get("items") or []
    if not items:
        raise FileNotFoundError("post_not_found")
    item = items[0]

    caption_node = item.get("caption")
    caption = caption_node.get("text", "") if isinstance(caption_node, dict) else ""
    owner = (item.get("user") or {}).get("username") or ""

    media_files = []
    for i, (url, ext) in enumerate(_ig_collect_media(item)):
        dest = os.path.join(tmp_dir, f"ig_{shortcode}_{i}{ext}")
        _ig_fetch_media(url, dest)
        media_files.append(dest)
    return media_files, caption, owner


def _ig_download(target_id, tmp_dir, is_story=False, story_username=None, loader=None):
    """instaloader bilan post yoki story'ni vaqtinchalik papkaga yuklaydi (sinxron).

    target_id: post uchun shortcode (str), story uchun media_id (str/int).
    is_story=True bo'lsa, story item sifatida yuklanadi (login majburiy).
    story_username: story egasi (media_id'ni shu user'ning aktiv stories'idan topamiz).

    Qaytaradi: (media_fayllar_ro'yxati, caption_matni, owner_username)
    """
    if loader is None:
        loader = instaloader.Instaloader(
            dirname_pattern=tmp_dir,          # barcha fayllar to'g'ridan-to'g'ri shu papkaga
            quiet=True,
            download_video_thumbnails=False,  # video uchun alohida rasm kerak emas
            download_geotags=False,
            download_comments=False,          # komment yuklanmasin
            save_metadata=False,              # metadata .json yuklanmasin
            post_metadata_txt_pattern="",     # .txt caption fayli yaratilmasin
            compress_json=False,
        )
        _ig_apply_ua(loader)
    else:
        loader.dirname_pattern = tmp_dir

    if is_story:
        # Story'ni mobil API orqali olamiz (instaloader'ning graphql yo'li o'lik).
        # Sessiya cookie'larini instaloader'dan olamiz, so'rovlarni o'zimiz yuboramiz.
        media_files = _ig_download_story(
            loader.context._session, story_username, int(target_id), tmp_dir
        )
        return media_files, "", story_username or ""

    # Post/reel/karusel: avval mobil API (i.instagram.com). Instaloader'ning
    # graphql yo'lini Instagram bloklab qo'ygan — u "'NoneType' object is not
    # subscriptable" xatosini beradi. Mobil API esa stories kabi ishlaydi.
    try:
        return _ig_download_post_mobile(loader.context._session, target_id, tmp_dir)
    except (FileNotFoundError, instaloader.exceptions.LoginRequiredException):
        raise  # bu xatolar foydalanuvchiga tushunarli xabar bilan ko'rsatiladi
    except Exception as mobile_err:
        # Zaxira yo'l: instaloader (graphql) — Instagram uni asosan bloklagan
        # ("'NoneType' object is not subscriptable" beradi), lekin ba'zan ishlaydi.
        # Graphql ham yiqilsa — graphql'ning chalg'ituvchi NoneType xatosini emas,
        # mobil API'ning ASL xatosini ko'tarib chiqamiz (haqiqiy sababni ko'rsatadi).
        try:
            post = instaloader.Post.from_shortcode(loader.context, target_id)
            loader.download_post(post, target=tmp_dir)
            caption = post.caption or ""
            media_files = []
            for name in sorted(os.listdir(tmp_dir)):
                if name.lower().endswith((".jpg", ".jpeg", ".png", ".mp4")):
                    media_files.append(os.path.join(tmp_dir, name))
            return media_files, caption, (post.owner_username or "")
        except Exception:
            raise mobile_err


async def handle_instagram(update: Update, context: ContextTypes.DEFAULT_TYPE, text):
    """Instagram linkidan media yuklab, foydalanuvchiga yuboradi."""
    await update.effective_message.reply_text("Kechirasiz, Instagram'dan yuklab olish xizmati vaqtincha ishlamayapti (bot ulanmagan).")


async def _run_external_bot(message, chat_id, text, context, platform, target_bot, allowed_users):
    """3-tomon bot orqali media yuklab yuboradi."""
    lang = get_lang(chat_id)
    status = await message.reply_text(t(lang, "ig_downloading"))
    
    from uploader import POOL
    from account_store import AccountStore
    store = AccountStore()
    
    import datetime as dt
    now = dt.datetime.utcnow().isoformat()
    active_users = []
    with store._conn() as c:
        rows = c.execute("SELECT user_id, flood_until, channel_id FROM accounts WHERE active=1 AND channel_id IS NOT NULL").fetchall()
        
    for uid, flood_until, channel_id in rows:
        if uid in allowed_users:
            if not flood_until or flood_until <= now:
                active_users.append((uid, channel_id))
                
    if not active_users:
        await status.edit_text("Uchinchi tomon xizmatlariga ulanish uchun tayyor Telegram akkaunt yo'q.")
        return
        
    import random
    uid, channel_id = random.choice(active_users)
    
    session = store.get_session(uid)
    if not session:
        await status.edit_text("Tanlangan akkauntda sessiya yo'q.")
        return
        
    app = await POOL.get(uid, session, channel_id)
    if not app or not app.is_connected:
        await status.edit_text("Uchinchi tomon xizmatiga ulanib bo'lmadi.")
        return
        
    try:
        sent_msg = await app.send_message(target_bot, text)
    except Exception as e:
        await status.edit_text(f"Xizmatga so'rov yuborishda xatolik: {e}")
        return
        
    found_messages = []
    media_group_id = None
    
    for _ in range(30):
        await asyncio.sleep(2)
        try:
            async for reply in app.get_chat_history(target_bot, limit=10):
                if reply.id > sent_msg.id:
                    if reply.video or reply.photo or reply.document or reply.audio or reply.animation:
                        if reply.media_group_id:
                            media_group_id = reply.media_group_id
                        else:
                            found_messages = [reply.id]
                        break
            if media_group_id or found_messages:
                break
        except Exception:
            pass

    if media_group_id:
        try:
            async for m in app.get_chat_history(target_bot, limit=20):
                if m.media_group_id == media_group_id and m.id > sent_msg.id:
                    if m.id not in found_messages:
                        found_messages.append(m.id)
        except Exception:
            pass
        found_messages.sort()

    if not found_messages:
        await status.edit_text(t(lang, "ig_no_media"))
        return

    await status.edit_text("Fayl(lar) tayyorlanmoqda...")
    
    try:
        plat_title = platform.capitalize() if platform else "Media"
        caption = _with_signature(f"🎬 {plat_title}")
        msgs = await app.get_messages(target_bot, found_messages)
        
        # Pyrogram InputMedia yordamida kanalga yangi caption bilan jo'natamiz
        if len(found_messages) > 1:
            from pyrogram.types import InputMediaVideo, InputMediaPhoto, InputMediaDocument
            media_group = []
            for i, m in enumerate(msgs):
                cap = caption if i == 0 else ""
                if m.video: media_group.append(InputMediaVideo(m.video.file_id, caption=cap))
                elif m.photo: media_group.append(InputMediaPhoto(m.photo.file_id, caption=cap))
                elif m.document: media_group.append(InputMediaDocument(m.document.file_id, caption=cap))
            
            sent_msgs = await app.send_media_group(channel_id, media_group)
            msg_ids = [m.id for m in sent_msgs]
            await status.delete()
            await context.bot.copy_messages(chat_id=chat_id, from_chat_id=channel_id, message_ids=msg_ids)
            
            s = get_stats()
            if s and sent_msgs:
                vid = sent_msgs[0].video.file_id if sent_msgs[0].video else None
                if vid: s.add_download(message.from_user.id if message.from_user else chat_id, platform, f"{plat_title} media", vid, "video")
        else:
            m = msgs[0]
            if m.video: sent = await app.send_video(channel_id, m.video.file_id, caption=caption)
            elif m.photo: sent = await app.send_photo(channel_id, m.photo.file_id, caption=caption)
            elif m.document: sent = await app.send_document(channel_id, m.document.file_id, caption=caption)
            elif m.audio: sent = await app.send_audio(channel_id, m.audio.file_id, caption=caption)
            elif m.animation: sent = await app.send_animation(channel_id, m.animation.file_id, caption=caption)
            else: sent = await app.forward_messages(channel_id, target_bot, [m.id])
            
            sent_id = sent.id if not isinstance(sent, list) else sent[0].id
            await status.delete()
            kb = InlineKeyboardMarkup([[_fav_button(None)]])
            copied = await context.bot.copy_message(chat_id=chat_id, from_chat_id=channel_id, message_id=sent_id, reply_markup=kb)
            
            s = get_stats()
            if s and copied:
                vid = copied.video.file_id if copied.video else (copied.photo[-1].file_id if copied.photo else None)
                if vid: s.add_download(message.from_user.id if message.from_user else chat_id, platform, f"{plat_title} media", vid, "video")
                
    except Exception as e:
        await status.edit_text(t(lang, "err_generic", e=e))


async def _ig_send(message, files, caption):
    """Bitta yoki bir nechta media'ni mosini tanlab yuboradi."""
    msg = message
    caption = _with_signature(caption)

    def is_video(path):
        return path.lower().endswith(".mp4")

    # Bitta media — to'g'ridan-to'g'ri photo yoki video.
    if len(files) == 1:
        path = files[0]
        with open(path, "rb") as f:
            if is_video(path):
                sent = await msg.reply_video(
                    video=f, caption=caption, supports_streaming=True,
                    read_timeout=120, write_timeout=120,
                )
                uid = msg.from_user.id if msg.from_user else msg.chat_id
                _record_download(uid, "instagram", (caption or "")[:60]
                                 or "Instagram video", sent)
            else:
                await msg.reply_photo(
                    photo=f, caption=caption,
                    read_timeout=120, write_timeout=120,
                )
        return

    # Karusel — media_group bilan (Telegram limiti 10 ta).
    open_files = []
    try:
        media_group = []
        for i, path in enumerate(files[:10]):
            fh = open(path, "rb")
            open_files.append(fh)
            # Caption faqat birinchi elementga qo'yiladi.
            cap = caption if i == 0 else None
            if is_video(path):
                media_group.append(InputMediaVideo(media=fh, caption=cap))
            else:
                media_group.append(InputMediaPhoto(media=fh, caption=cap))

        await msg.reply_media_group(
            media=media_group, read_timeout=120, write_timeout=120,
        )
    finally:
        for fh in open_files:
            fh.close()


# --------------------------------------------------------------------------- #
# Qo'shiqni aniqlash (Shazam)
# --------------------------------------------------------------------------- #

# Telegram bot getFile orqali faqat 20 MB gacha fayl yuklab ola oladi.
# Aniqlash uchun butun fayl emas, qisqa parcha kifoya — shuning uchun limit muammo emas.
RECOGNIZE_MAX_MB = 20


def _format_song(song, lang="uz"):
    """Topilgan qo'shiqni chiroyli matnga aylantiradi (Markdown)."""
    title = song.get("title") or t(lang, "unknown")
    text = f"🎵 *{title}*"
    if song.get("artist"):
        text += f"\n👤 {song['artist']}"
    if song.get("url"):
        text += f"\n🔗 [{t(lang, 'shz_view')}]({song['url']})"
    return text


async def _safe_recognize(path, lang="uz"):
    """Faylni aniqlaydi; (song, error_text) qaytaradi. Biri None bo'ladi."""
    try:
        from shazam_id import recognize_path
    except Exception:
        return None, t(lang, "shz_module_missing")
    try:
        return await recognize_path(path), None
    except Exception as e:
        return None, t(lang, "shz_error", e=e)


async def _show_song_info(status, song, lang="uz"):
    """Qo'shiq nomi + Shazam linkini status xabariga yozadi (zaxira ko'rinish)."""
    try:
        await status.edit_text(
            _format_song(song, lang),
            parse_mode="Markdown",
            disable_web_page_preview=False,
        )
    except Exception:
        # Nom/ijrochida Markdown belgilari bo'lsa — oddiy matn bilan zaxira.
        plain = f"🎵 {song.get('title') or t(lang, 'unknown')}"
        if song.get("artist"):
            plain += f"\n👤 {song['artist']}"
        if song.get("url"):
            plain += f"\n🔗 {song['url']}"
        await status.edit_text(plain)


def _download_song_audio(query, tmp, url=None):
    """YouTube'dan qo'shiqni qidirib, audiosini MP3 qilib yuklaydi.

    `query` — "ijrochi nomi qo'shiq nomi". ytsearch1 birinchi natijani oladi.
    `url` berilsa, qidirmasdan to'g'ridan-to'g'ri shu videoni yuklaydi.
    Fayl yo'lini qaytaradi (topilmasa None).
    """
    outtmpl = os.path.join(tmp, "song.%(ext)s")
    ydl_opts = _audio_ydl_opts(outtmpl)
    info = _run_download(ydl_opts, url or f"ytsearch1:{query}")
    # ytsearch playlist qaytaradi — birinchi entry'ni olamiz.
    if info.get("entries"):
        entries = [e for e in info["entries"] if e]
        if not entries:
            return None
        info = entries[0]
    return _resolve_filepath(info, ydl_opts, tmp, is_audio=True)


# --------------------------------------------------------------------------- #
# Qo'shiq matni (lyrics) + tarjima — bepul, API kalitsiz
# --------------------------------------------------------------------------- #

LYRICS_TIMEOUT = 12       # bitta matn-API so'rovi uchun
TRANSLATE_TIMEOUT = 12    # bitta tarjima bo'lagi uchun
_TR_CHUNK = 1500          # tarjima so'rovidagi maksimal belgi (URL chegarasidan past)
TG_TEXT_LIMIT = 3900      # bitta Telegram xabaridagi maksimal belgi (4096 dan zaxira bilan)

# Bir belgili til kodi (callback ixcham bo'lishi uchun) -> Google til kodi / nom.
_TR_LANG = {"u": "uz", "r": "ru", "e": "en"}
_TR_FLAG = {"u": "🇺🇿", "r": "🇷🇺", "e": "🇬🇧"}
_TR_WORD = {"u": "tarjima o'zbekcha", "r": "перевод", "e": "translation english"}


def _fetch_lyrics(artist, title):
    """Qo'shiqning original matnini qaytaradi (str) yoki topilmasa None.

    Tarmoqqa bog'liq — alohida threadda chaqiriladi. Manbalar (bepul, kalitsiz):
    1) lrclib.net (asosiy, yaxshi qamrov), 2) lyrics.ovh (zaxira, artist majburiy).
    """
    title = (title or "").strip()
    artist = (artist or "").strip()
    if not title:
        return None
    headers = {"User-Agent": "gozilla-telegram-bot/1.0 (+https://t.me/)"}

    # 1) lrclib.net — query parametrlari (path-escaping muammosi yo'q).
    try:
        r = requests.get(
            "https://lrclib.net/api/get",
            params={"artist_name": artist, "track_name": title},
            headers=headers, timeout=LYRICS_TIMEOUT,
        )
        if r.status_code == 200:
            plain = (r.json().get("plainLyrics") or "").strip()
            if plain:
                return plain
    except Exception:
        pass

    # 2) lyrics.ovh — artist/title path ichida, URL-encode qilinadi.
    if artist:
        try:
            r = requests.get(
                f"https://api.lyrics.ovh/v1/{quote(artist)}/{quote(title)}",
                headers=headers, timeout=LYRICS_TIMEOUT,
            )
            if r.status_code == 200:
                lyr = (r.json().get("lyrics") or "").strip()
                if lyr:
                    return lyr
        except Exception:
            pass

    return None


def _translate_chunk(text, target_lang):
    """Bitta bo'lakni Google'ning bepul endpoint'i orqali tarjima qiladi."""
    r = requests.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": target_lang,
                "dt": "t", "q": text},
        timeout=TRANSLATE_TIMEOUT,
    )
    r.raise_for_status()
    segments = r.json()[0] or []
    return "".join(seg[0] for seg in segments if seg and seg[0])


def _translate_text(text, target_lang):
    """Uzun matnni `\\n` bo'yicha _TR_CHUNK lik bo'laklarga bo'lib tarjima qiladi.

    Tarmoqqa bog'liq — alohida threadda chaqiriladi. Xatoda istisno ko'taradi.
    """
    if not text:
        return text
    chunks, buf = [], ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > _TR_CHUNK and buf:
            chunks.append(buf)
            buf = ""
        buf += line + "\n"
    if buf:
        chunks.append(buf)
    return "".join(_translate_chunk(c, target_lang) for c in chunks)


def _split_text(text, limit=TG_TEXT_LIMIT):
    """Matnni qator chegaralarida `limit` belgidan oshmaydigan bo'laklarga bo'ladi."""
    parts, buf = [], ""
    for line in text.split("\n"):
        # Juda uzun bitta qatorni qattiq bo'lamiz.
        while len(line) > limit:
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(buf) + len(line) + 1 > limit and buf:
            parts.append(buf)
            buf = ""
        buf += line + "\n"
    if buf:
        parts.append(buf)
    return parts or [""]


async def _send_long_text(message, text, header, reply_markup):
    """header + matnni bir yoki bir nechta oddiy xabar qilib yuboradi.

    Tugmalar (reply_markup) faqat OXIRGI xabarga qo'yiladi. parse_mode=None —
    matn ichidagi Markdown belgilari (*_[`) xabarni buzmasligi uchun.
    """
    parts = _split_text(text)
    full = ([header] + parts) if header else parts
    last = len(full) - 1
    for i, part in enumerate(full):
        await message.reply_text(
            part,
            reply_markup=reply_markup if i == last else None,
            disable_web_page_preview=True,
        )


def _google_lyrics_url(artist, title, word=""):
    """Qo'shiq matnini Google'da qidirish uchun URL."""
    q = " ".join(x for x in [artist, title, "lyrics", word] if x).strip()
    return "https://www.google.com/search?q=" + quote_plus(q)


def _translate_keyboard(token):
    """🇺🇿 / 🇷🇺 / 🇬🇧 tarjima tugmalari qatori."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🇺🇿", callback_data=f"tr|u|{token}"),
        InlineKeyboardButton("🇷🇺", callback_data=f"tr|r|{token}"),
        InlineKeyboardButton("🇬🇧", callback_data=f"tr|e|{token}"),
    ]])


async def _deliver_recognition(status, song, err, tmp, context, lang="uz"):
    """Aniqlangan qo'shiqni topib, audiosini yuklab foydalanuvchiga yuboradi."""
    if err:
        await status.edit_text(err, parse_mode="Markdown")
        return
    if not song:
        await status.edit_text(t(lang, "shz_not_found"))
        return

    title = song.get("title") or t(lang, "unknown")
    artist = song.get("artist") or ""
    query = (f"{artist} {title}").strip()
    label = f"{artist} — {title}" if artist else title

    await status.edit_text(t(lang, "shz_downloading", label=label))

    # Qo'shiqni YouTube'dan qidirib audiosini yuklaymiz.
    try:
        path = await asyncio.wait_for(
            asyncio.to_thread(_download_song_audio, query, tmp),
            timeout=DOWNLOAD_TIMEOUT,
        )
    except Exception:
        path = None

    if not path or not os.path.exists(path):
        # Yuklab bo'lmadi — hech bo'lmasa nomi va Shazam linkini ko'rsatamiz.
        await _show_song_info(status, song, lang)
        return

    caption = f"🎵 {title}"
    if artist:
        caption += f"\n👤 {artist}"
    caption = _with_signature(caption)

    # Qo'shiq matni tugmasi uchun: title/artist'ni token bo'yicha eslab qolamiz.
    lyr_token = f"{status.chat_id}:{status.message_id}"
    _remember_lyrics(lyr_token, {"title": title, "artist": artist,
                                 "lyrics": None, "fetched": False})
    lyr_row = [InlineKeyboardButton(t(lang, "btn_lyrics"),
                                    callback_data=f"lrc|{lyr_token}")]
    share_row = [_share_button(status.chat_id, title)]
    lyr_kb = InlineKeyboardMarkup([lyr_row, share_row])

    size_mb = os.path.getsize(path) / (1024 * 1024)
    try:
        if size_mb <= MAX_SIZE_MB:
            await status.edit_text(t(lang, "sending"))
            with open(path, "rb") as f:
                sent = await status.reply_audio(
                    audio=f, title=title, performer=artist or None,
                    caption=caption, read_timeout=120, write_timeout=120,
                )
            dl_id = _record_download(status.chat_id, "shazam", label, sent)
            if dl_id:
                lyr_kb = InlineKeyboardMarkup(
                    [lyr_row, [_fav_button(dl_id), _ring_button(dl_id, lang)],
                     [_profile_button(lang)], share_row])
            await status.edit_text(f"✅ {label}", reply_markup=lyr_kb)
        else:
            # Uzun trek 50 MB dan oshsa — user-account orqali yuboramiz.
            ok, big_dl = await _deliver_big(
                context, status, status.chat_id, path, title,
                media_type="audio", caption=caption,
                record_kind="shazam", record_title=label, lang=lang,
            )
            if ok:
                if big_dl:
                    lyr_kb = InlineKeyboardMarkup(
                        [lyr_row,
                         [_fav_button(big_dl), _ring_button(big_dl, lang)],
                         [_profile_button(lang)], share_row])
                await status.edit_text(f"✅ {label}", reply_markup=lyr_kb)
    except Exception:
        # Yuborishda xato bo'lsa — kamida nomi va linki qolsin.
        await _show_song_info(status, song, lang)
    finally:
        _safe_remove(path)


# --------------------------------------------------------------------------- #
# Matnli qo'shiq qidiruvi — nom yoki lyrics'dan 1-2 qator yozilsa ham topadi
# --------------------------------------------------------------------------- #

async def handle_song_search(update: Update, context: ContextTypes.DEFAULT_TYPE, text):
    """Oddiy matnni qo'shiq qidiruvi sifatida qabul qilib, nomzodlar ro'yxatini chiqaradi."""
    lang = get_lang(update.effective_user.id)
    # Lyrics'dagi yangi qatorlarni bo'sh joyga aylantirib, uzunlikni cheklaymiz.
    query_text = re.sub(r"\s+", " ", text).strip()[:100]

    status = await update.message.reply_text(t(lang, "search_searching"))
    try:
        items = await asyncio.to_thread(_search_songs, query_text)
    except Exception as e:
        if _is_yt_bot_blocked(e):
            await status.edit_text(t(lang, "yt_bot_blocked"))
            await _notify_owner_yt_blocked(context.bot)
        else:
            await status.edit_text(t(lang, "search_error", e=e))
        return

    if not items:
        await status.edit_text(t(lang, "search_none"))
        return

    token = f"{update.effective_chat.id}:{status.message_id}"
    _remember_search(token, items)

    buttons = []
    for idx, (vid, title, dur, uploader) in enumerate(items):
        label = title if len(title) <= 40 else title[:39] + "…"
        d = _fmt_duration(dur)
        if d:
            label = f"{label} · {d}"
        buttons.append([InlineKeyboardButton(
            f"🎵 {label}", callback_data=f"ss|{token}|{idx}")])

    await status.edit_text(
        t(lang, "search_results"),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def handle_search_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Qidiruv ro'yxatidan qo'shiq tanlanganda: callback "ss|<token>|<idx>"."""
    query = update.callback_query
    _, token, idx = query.data.split("|")
    items = PENDING_SEARCH.get(token)
    idx = int(idx)
    if not items or not (0 <= idx < len(items)):
        await query.answer(t(get_lang(query.from_user.id), "search_expired"),
                           show_alert=True)
        return
    await query.answer()

    vid, title, dur, uploader = items[idx]
    await _download_and_send_song(context, query.message, query.from_user.id,
                                  vid, title, uploader)


async def handle_video_search(update: Update, context: ContextTypes.DEFAULT_TYPE,
                              text):
    """«🎬 Video topish» rejimi: matn bo'yicha YouTube'dan video nomzodlarini chiqaradi."""
    lang = get_lang(update.effective_user.id)
    query_text = re.sub(r"\s+", " ", text).strip()[:100]

    status = await update.message.reply_text(t(lang, "vsearch_searching"))
    try:
        items = await asyncio.to_thread(_search_songs, query_text)
    except Exception as e:
        if _is_yt_bot_blocked(e):
            await status.edit_text(t(lang, "yt_bot_blocked"))
            await _notify_owner_yt_blocked(context.bot)
        else:
            await status.edit_text(t(lang, "search_error", e=e))
        return

    if not items:
        await status.edit_text(t(lang, "vsearch_none"))
        return

    token = f"{update.effective_chat.id}:{status.message_id}"
    _remember_search(token, items)

    buttons = []
    for idx, (vid, title, dur, uploader) in enumerate(items):
        label = title if len(title) <= 40 else title[:39] + "…"
        d = _fmt_duration(dur)
        if d:
            label = f"{label} · {d}"
        buttons.append([InlineKeyboardButton(
            f"🎬 {label}", callback_data=f"sv|{token}|{idx}")])

    await status.edit_text(
        t(lang, "vsearch_results"),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def handle_video_search_pick(update: Update,
                                   context: ContextTypes.DEFAULT_TYPE):
    """Video qidiruvidan tanlov: callback "sv|<token>|<idx>" — sifat menyusi chiqadi."""
    query = update.callback_query
    _, token, idx = query.data.split("|")
    items = PENDING_SEARCH.get(token)
    idx = int(idx)
    if not items or not (0 <= idx < len(items)):
        await query.answer(t(get_lang(query.from_user.id), "search_expired"),
                           show_alert=True)
        return
    await query.answer()

    vid, title, dur, uploader = items[idx]
    url = f"https://www.youtube.com/watch?v={vid}"
    _stats_request(query.from_user.id, "youtube", url)
    await _present_youtube_formats(query.message, query.message.chat_id, url,
                                   get_lang(query.from_user.id))


async def _download_and_send_song(context, message, user_id, vid, title,
                                  uploader="", record_kind="search"):
    """Berilgan YouTube video ID'dan MP3 yuklab yuboradi.

    Qidiruv tugmasi (ss|) ham, inline deep-link (dl_) ham shu oqimdan o'tadi.
    `record_kind` — tarixga qanday tur bilan yozilishi ("trend" bo'lsa,
    yozuv trend reytingiga qo'shilmaydi; qarang: trending_audio).
    """
    url = f"https://www.youtube.com/watch?v={vid}"
    lang = get_lang(user_id)
    status = await message.reply_text(t(lang, "downloading_title", title=title))

    user_sem = _user_sem(user_id)
    async with user_sem:
        async with download_semaphore:
            with tempfile.TemporaryDirectory() as tmp:
                _song_blocked = False
                try:
                    path = await asyncio.wait_for(
                        asyncio.to_thread(_download_song_audio, title, tmp, url),
                        timeout=DOWNLOAD_TIMEOUT,
                    )
                except Exception as e_dl:
                    path = None
                    _song_blocked = _is_yt_bot_blocked(e_dl)

                if not path or not os.path.exists(path):
                    if _song_blocked:
                        await status.edit_text(t(lang, "yt_bot_blocked"))
                        await _notify_owner_yt_blocked(context.bot)
                    else:
                        await status.edit_text(t(lang, "song_dl_failed"))
                    return

                caption = _with_signature(f"🎵 {title}")

                # Qo'shiq matni tugmasi: uploader'ni ijrochi sifatida eslab qolamiz.
                lyr_token = f"{status.chat_id}:{status.message_id}"
                _remember_lyrics(lyr_token, {"title": title, "artist": uploader,
                                             "lyrics": None, "fetched": False})
                lyr_row = [InlineKeyboardButton(
                    t(lang, "btn_lyrics"), callback_data=f"lrc|{lyr_token}")]
                share_row = [_share_button(user_id, title)]
                lyr_kb = InlineKeyboardMarkup([lyr_row, share_row])

                size_mb = os.path.getsize(path) / (1024 * 1024)
                try:
                    if size_mb <= MAX_SIZE_MB:
                        await status.edit_text(t(lang, "sending"))
                        with open(path, "rb") as f:
                            sent = await status.reply_audio(
                                audio=f, title=title, performer=uploader or None,
                                caption=caption, read_timeout=120, write_timeout=120,
                            )
                        dl_id = _record_download(user_id, record_kind, title,
                                                 sent)
                        if dl_id:
                            lyr_kb = InlineKeyboardMarkup(
                                [lyr_row,
                                 [_fav_button(dl_id), _ring_button(dl_id, lang)],
                                 [_profile_button(lang)], share_row])
                        await status.edit_text(f"✅ {title}", reply_markup=lyr_kb)
                    else:
                        # 50 MB+ — user-account orqali yuboramiz.
                        ok, big_dl = await _deliver_big(
                            context, status, status.chat_id, path, title,
                            media_type="audio", caption=caption,
                            record_kind=record_kind, lang=lang,
                        )
                        if ok:
                            if big_dl:
                                lyr_kb = InlineKeyboardMarkup(
                                    [lyr_row,
                                     [_fav_button(big_dl),
                                      _ring_button(big_dl, lang)],
                                     [_profile_button(lang)], share_row])
                            await status.edit_text(f"✅ {title}",
                                                   reply_markup=lyr_kb)
                except Exception as e:
                    await status.edit_text(t(lang, "send_error", e=e))


async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Yuklangan audio/voice/video fayldan qo'shiqni aniqlaydi."""
    _stats_touch(update.effective_user)

    msg = update.message
    media = (msg.audio or msg.voice or msg.video or msg.video_note
             or msg.document)
    if media is None:
        return

    lang = get_lang(update.effective_user.id)
    size = getattr(media, "file_size", 0) or 0
    if size > RECOGNIZE_MAX_MB * 1024 * 1024:
        await msg.reply_text(
            t(lang, "shz_too_big", mb=f"{size / 1024 / 1024:.0f}",
              max=RECOGNIZE_MAX_MB))
        return

    _stats_request(update.effective_user.id, "shazam",
                   getattr(media, "file_name", None))
    status = await msg.reply_text(t(lang, "shz_recognizing"))

    user_sem = _user_sem(update.effective_user.id)
    async with user_sem:
        async with download_semaphore:
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    tg_file = await media.get_file()
                    src = os.path.join(tmp, "input")
                    await tg_file.download_to_drive(src)
                except Exception as e:
                    await status.edit_text(t(lang, "file_get_error", e=e))
                    return
                song, err = await _safe_recognize(src, lang)
                await _deliver_recognition(status, song, err, tmp, context, lang)


def _yt_audio_only(url, tmp, browser_ua=False):
    """Linkdan faqat audioni yuklaydi (Shazam uchun). Fayl yo'lini qaytaradi.

    `browser_ua=True` — Twitter/X kabi saytlar uchun brauzer User-Agent'i
    qo'shiladi (handle_twitter'dagi bilan bir xil), aks holda ular yt-dlp'ni
    rad etishi mumkin.
    """
    outtmpl = os.path.join(tmp, "audio.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": SOCKET_TIMEOUT,
        **_yt_cookie_opts(),
    }
    if browser_ua:
        ydl_opts["http_headers"] = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/120.0.0.0 Safari/537.36"),
            "Accept": "*/*",
            "Connection": "keep-alive",
        }
    info = _run_download(ydl_opts, url)
    return _resolve_filepath(info, ydl_opts, tmp, is_audio=False)


async def _fetch_audio_source(desc, tmp):
    """Aniqlash manbasidan (YouTube/Instagram/boshqa sayt) media faylni tmp'ga oladi."""
    if desc["type"] in ("youtube", "generic"):
        # "generic" — Twitter/X va boshqa saytlar: brauzer User-Agent'i bilan.
        return await asyncio.wait_for(
            asyncio.to_thread(_yt_audio_only, desc["url"], tmp,
                              desc["type"] == "generic"),
            timeout=DOWNLOAD_TIMEOUT,
        )
    if desc["type"] == "instagram":
        # Instagram so'rovlarini ketma-ket bajaramiz (akkaunt bloklanmasligi uchun).
        async with instagram_lock:
            media_files, _, _ = await asyncio.to_thread(
                _ig_download, desc["target_id"], tmp,
                desc["is_story"], desc["story_username"],
            )
        # Audio video ichida — birinchi .mp4 ni tanlaymiz.
        for path in media_files:
            if path.lower().endswith(".mp4"):
                return path
        return media_files[0] if media_files else None
    return None


async def handle_recognize_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«🎵 Qo'shiqni aniqlash» tugmasi: linkdan audio olib, qo'shiqni topadi."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)

    token = query.data.split("|", 1)[1]
    desc = PENDING_SHAZAM.get(token)
    if not desc:
        await query.answer(t(lang, "req_expired"), show_alert=True)
        return

    # Qaysi manbadan aniqlanayotganini logga yozamiz (link ko'rinishida).
    if desc["type"] in ("youtube", "generic"):
        shz_src = desc.get("url")
    elif desc.get("is_story"):
        shz_src = (f"https://instagram.com/stories/"
                   f"{desc.get('story_username')}/{desc.get('target_id')}")
    else:
        shz_src = f"https://instagram.com/p/{desc.get('target_id')}"
    _stats_request(query.from_user.id, "shazam", shz_src)
    status = await query.message.reply_text(t(lang, "shz_recognizing"))

    user_sem = _user_sem(query.from_user.id)
    async with user_sem:
        async with download_semaphore:
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    src = await _fetch_audio_source(desc, tmp)
                except asyncio.TimeoutError:
                    await status.edit_text(t(lang, "audio_timeout"))
                    return
                except Exception as e:
                    await status.edit_text(t(lang, "audio_error", e=e))
                    return
                if not src or not os.path.exists(src):
                    await status.edit_text(t(lang, "audio_none"))
                    return
                song, err = await _safe_recognize(src, lang)
                await _deliver_recognition(status, song, err, tmp, context, lang)


async def handle_lyrics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«📜 Qo'shiq matni» tugmasi: original matnni topib, tarjima tugmalari bilan yuboradi."""
    query = update.callback_query
    await query.answer()
    lang = get_lang(query.from_user.id)
    token = query.data.split("|", 1)[1]  # "lrc|<token>"
    desc = PENDING_LYRICS.get(token)
    if not desc:
        await query.answer(t(lang, "lyr_expired"), show_alert=True)
        return

    artist, title = desc["artist"], desc["title"]
    status = await query.message.reply_text(t(lang, "lyr_searching"))

    if not desc["fetched"]:
        try:
            lyrics = await asyncio.wait_for(
                asyncio.to_thread(_fetch_lyrics, artist, title), timeout=20)
        except Exception:
            lyrics = None
        desc["lyrics"], desc["fetched"] = lyrics, True
    lyrics = desc["lyrics"]

    if not lyrics:
        url_kb = InlineKeyboardMarkup([[InlineKeyboardButton(
            t(lang, "btn_google"), url=_google_lyrics_url(artist, title))]])
        await status.edit_text(t(lang, "lyr_not_found"), reply_markup=url_kb)
        return

    header = f"📜 {artist} — {title}".strip(" —")
    await status.delete()
    await _send_long_text(query.message, lyrics, header, _translate_keyboard(token))


async def handle_translate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🇺🇿/🇷🇺/🇬🇧 tugmasi: keshlangan original matnni tanlangan tilga tarjima qiladi."""
    query = update.callback_query
    await query.answer()
    ui_lang = get_lang(query.from_user.id)
    _, code, token = query.data.split("|", 2)  # "tr|<lang>|<token>"
    lang = _TR_LANG.get(code, "en")
    desc = PENDING_LYRICS.get(token)
    if not desc:
        await query.answer(t(ui_lang, "lyr_expired"), show_alert=True)
        return

    artist, title = desc["artist"], desc["title"]
    lyrics = desc["lyrics"]
    if not lyrics and not desc["fetched"]:
        # Foydalanuvchi originalni ko'rmasdan to'g'ridan tarjimani bossa — shu yerda olamiz.
        try:
            lyrics = await asyncio.wait_for(
                asyncio.to_thread(_fetch_lyrics, artist, title), timeout=20)
        except Exception:
            lyrics = None
        desc["lyrics"], desc["fetched"] = lyrics, True

    if not lyrics:
        url_kb = InlineKeyboardMarkup([[InlineKeyboardButton(
            t(ui_lang, "btn_google"),
            url=_google_lyrics_url(artist, title, _TR_WORD.get(code, "")))]])
        await query.message.reply_text(
            t(ui_lang, "tr_no_text"), reply_markup=url_kb)
        return

    status = await query.message.reply_text(t(ui_lang, "tr_translating"))
    try:
        translated = await asyncio.wait_for(
            asyncio.to_thread(_translate_text, lyrics, lang), timeout=45)
    except Exception:
        await status.edit_text(t(ui_lang, "tr_error"))
        return

    header = f"{_TR_FLAG.get(code, '')} {artist} — {title}".strip(" —")
    await status.delete()
    await _send_long_text(query.message, translated, header, _translate_keyboard(token))


# --------------------------------------------------------------------------- #
# Tozalash yordamchilari
# --------------------------------------------------------------------------- #

def _safe_remove(path):
    """Bitta faylni o'chiradi; bo'lmasa yoki xato bo'lsa jim o'tadi."""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _cleanup_dir(directory):
    """Papka ichidagi barcha qolib ketgan fayllarni o'chiradi."""
    try:
        for name in os.listdir(directory):
            _safe_remove(os.path.join(directory, name))
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Ishga tushirish
# --------------------------------------------------------------------------- #

def _ig_init_session():
    """Instagram sessiyasini tayyorlaydi (ustuvorlik bo'yicha).

    1. Tayyor sessiya fayli (.ig_session) — ig_import_session.py cookie importidan.
       Eng ishonchli yo'l: reel'lar ham yuklanadi.
    2. Bo'lmasa va IG_USERNAME/IG_PASSWORD berilgan bo'lsa — parol bilan login
       (Instagram ko'pincha tasdiq so'raydi, shuning uchun ishonchsiz).
    3. Aks holda anonim — faqat ochiq postlar; reel'lar odatda 401 beradi.
    """
    global ig_logged_in, IG_LOGIN_USER

    # 1) Cookie importidan yasalgan sessiya fayli bormi?
    if os.path.exists(IG_SESSION_FILE):
        username = IG_LOGIN_USER
        if not username and os.path.exists(IG_USER_SIDECAR):
            try:
                with open(IG_USER_SIDECAR, encoding="utf-8") as f:
                    username = f.read().strip()
            except OSError:
                username = None
        if username:
            try:
                loader = _ig_apply_ua(instaloader.Instaloader(quiet=True))
                loader.load_session_from_file(username, IG_SESSION_FILE)
                _ig_apply_ua(loader)
                # Sessiya hali ham amalda ekanini tekshiramiz.
                try:
                    loader.test_login()
                    global _ig_session_mtime
                    _ig_session_mtime = os.path.getmtime(IG_SESSION_FILE)
                except Exception:
                    # Sessiya eskirgan — parol bilan qayta login qilamiz.
                    print(f"Instagram: '{username}' sessiyasi eskirgan, qayta login qilinmoqda...")
                    if IG_USERNAME and IG_PASSWORD:
                        result = _ig_relogin()
                        if result.get("status") == "ok":
                            print(f"Instagram: '{IG_USERNAME}' qayta login muvaffaqiyatli.")
                            return
                        print(f"Instagram: qayta login bo'lmadi: {result}")
                    # Sessiya faylini ham tozalaymiz (eskirgan cookie'lar zarar qilmasligi uchun).
                    ig_logged_in = False
                    # pastdagi 2-bosqich (parol bilan login) o'zi urinib ko'radi
                else:
                    ig_logged_in = True
                    IG_LOGIN_USER = username
                    print(f"Instagram: '{username}' sessiyasi yuklandi (cookie).")
                    return
            except Exception as e:
                print(f"Instagram sessiya faylini yuklab bo'lmadi: {e}")
        else:
            print("Instagram: sessiya fayli bor, lekin username noma'lum — "
                  ".ig_session.user yoki .env da IG_USERNAME kerak.")

    # 2) Parol bilan login (zaxira yo'l) — TOTP 2FA'ni ham qo'llab-quvvatlaydi.
    #    Sessiya eskirsa, bot ishlash paytida bu yo'l AVTOMATIK qayta chaqiriladi.
    if IG_USERNAME and IG_PASSWORD:
        result = _ig_relogin()
        st = result.get("status")
        if st == "ok":
            print(f"Instagram: '{IG_USERNAME}' sifatida login qilindi.")
            return
        if st == "2fa_needed":
            print("Instagram: 2FA kod kerak. Bot ishga tushgach owner /ig_code <kod> "
                  "yuborsin (yoki .env ga IG_TOTP_SECRET yozib to'liq avtomatlashtiring).")
        elif st == "checkpoint":
            print("Instagram: xavfsizlik tasdig'i (captcha/checkpoint) so'raldi. "
                  "Brauzerda tasdiqlab, ig_import_session.py bilan sessiya yarating.")
        else:
            print(f"Instagram login muvaffaqiyatsiz: {result.get('error', st)}")

    # 3) Anonim — reel'lar ishlamasligi mumkin.
    print("Instagram: login yo'q — anonim rejim (reel'lar 401 berishi mumkin).\n"
          "  Sessiya yaratish:  python ig_import_session.py --browser firefox")


# Fon vazifalar — cancel uchun.
_scheduler_task = None


async def _warm_pool_on_start(app):
    """Bot ishga tushganda barcha akkauntlarni "isitadi" (jonli ulab qo'yadi)."""
    global _scheduler_task
    # Soatlik rejalashtiruvchi: oylik konkurs + haftalik trend posti.
    _scheduler_task = asyncio.create_task(background_scheduler(app.bot))
    store = _get_store()
    if store is None:
        return
    try:
        from uploader import POOL
        await POOL.warm_all(store)
        warm = sum(1 for a in store.list() if POOL.is_warm(a["user_id"]))
        print(f"User-account pool isitildi: {warm} ta jonli klient.")
    except Exception as e:
        print(f"Pool isitilmadi: {e}")


async def _close_pool_on_shutdown(app):
    """Bot to'xtaganda jonli klientlarni yopadi."""
    for task in (_scheduler_task,):
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    try:
        from uploader import POOL
        await POOL.close_all()
    except Exception:
        pass


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN topilmadi. .env faylga yoz.")

    # Instagram sessiyasini tayyorlash — botdan oldin bir marta.
    _ig_init_session()

    # YouTube cookie tekshiruvi — "Sign in to confirm you're not a bot"
    # xatosini oldini olish uchun.
    if YT_COOKIE_FILE:
        if os.path.exists(YT_COOKIE_FILE):
            print(f"YouTube cookie: ✅ {YT_COOKIE_FILE}")
        else:
            print(f"⚠️  YouTube cookie fayli topilmadi: {YT_COOKIE_FILE}")
    elif YT_COOKIES_FROM_BROWSER:
        print(f"YouTube cookie: 🌐 brauzerdan ({YT_COOKIES_FROM_BROWSER})")
    else:
        print("⚠️  YouTube cookie sozlanmagan (YT_COOKIE_FILE yoki "
              "YT_COOKIES_FROM_BROWSER). YouTube yuklab olish ishlamasligi mumkin.")

    # concurrent_updates(True): har bir update alohida task'da ishlanadi —
    # bitta userning og'ir yuklashi qolgan userlarni bloklamaydi.
    # post_init: akkaunt klientlarini oldindan "isitamiz" (warm pool).
    app = (
        Application.builder()
        .token(TOKEN)
        .concurrent_updates(True)
        .post_init(_warm_pool_on_start)
        .post_shutdown(_close_pool_on_shutdown)
        .build()
    )
    # 💬 Anonim chat — uzatuvchi handler BARCHA boshqa MessageHandler'lardan
    # oldin turishi shart: suhbatdagi userning ovozli xabari Shazam'ga,
    # matni esa qo'shiq qidiruviga tushib ketmasligi kerak.
    try:
        from randomchat import register_chat_handlers
        register_chat_handlers(app)
        print("Anonim chat yoqildi (/chat).")
    except Exception as e:
        print(f"Anonim chat yoqilmadi: {e}")

    app.add_handler(CommandHandler("start", start))
    # Referral havolasi va til tanlash — barcha foydalanuvchilar uchun.
    app.add_handler(CommandHandler("invite", invite_cmd))
    app.add_handler(CommandHandler("lang", lang_cmd))
    app.add_handler(CallbackQueryHandler(handle_lang_pick, pattern=r"^lang\|"))
    # Tarix/sevimlilar: ro'yxatdan tanlash va ⭐ almashtirish.
    app.add_handler(CallbackQueryHandler(handle_history_pick, pattern=r"^hist\|"))
    app.add_handler(CallbackQueryHandler(handle_fav_toggle, pattern=r"^fav\|"))
    # 🔥 Trend: eng ko'p so'ralganlar — davr tanlash ("trp|") va ro'yxatdan
    # tanlash ("trd|"). "trend|" — eski xabarlar tugmalari uchun (moslik).
    app.add_handler(CommandHandler("trend", trend_cmd))
    app.add_handler(CallbackQueryHandler(handle_trend_period, pattern=r"^trp\|"))
    app.add_handler(CallbackQueryHandler(handle_trend_item, pattern=r"^trd\|"))
    app.add_handler(CallbackQueryHandler(handle_trend_pick, pattern=r"^trend\|"))
    # 🏆 Oylik referral reytingi.
    app.add_handler(CommandHandler("top", top_cmd))
    app.add_handler(CallbackQueryHandler(handle_top_cb, pattern=r"^top\|"))
    # ✂️ Ringtone: qism tanlash va kesish.
    app.add_handler(CallbackQueryHandler(handle_ring_menu, pattern=r"^ring\|"))
    app.add_handler(CallbackQueryHandler(handle_ring_cut, pattern=r"^rng\|"))
    app.add_handler(CallbackQueryHandler(handle_profile_howto, pattern=r"^profhow$"))
    # 📃 Playlist: video/playlist tanlovi, soni, bekor/to'xtatish.
    app.add_handler(CallbackQueryHandler(handle_pl_video, pattern=r"^plv\|"))
    app.add_handler(CallbackQueryHandler(handle_pl_list, pattern=r"^plp\|"))
    app.add_handler(CallbackQueryHandler(handle_pl_start, pattern=r"^pls\|"))
    app.add_handler(CallbackQueryHandler(handle_pl_cancel, pattern=r"^plx\|"))
    app.add_handler(CallbackQueryHandler(handle_pl_stop, pattern=r"^plstop\|"))
    # YouTube format tanlash tugmalari: "a|<token>" (audio) yoki "v|..." (video).
    app.add_handler(CallbackQueryHandler(handle_choice, pattern=r"^(a\||v\|)"))
    # Kanal videolari ro'yxati: sahifalash "ytpg|..." va video tanlash "yt|<id>".
    # ytpg yt'dan oldin ro'yxatga olinadi (naqshlar to'qnashmaydi, lekin xavfsizroq).
    app.add_handler(CallbackQueryHandler(handle_channel_page, pattern=r"^ytpg\|"))
    app.add_handler(CallbackQueryHandler(handle_channel_pick, pattern=r"^yt\|"))
    # Matnli qidiruv natijasidan qo'shiq tanlash: "ss|<token>|<idx>".
    app.add_handler(CallbackQueryHandler(handle_search_pick, pattern=r"^ss\|"))
    app.add_handler(CallbackQueryHandler(handle_video_search_pick,
                                         pattern=r"^sv\|"))
    # Instagram akkaunt videolari ro'yxati: "igpg|..." (sahifa), "ig|<shortcode>" (tanlash).
    app.add_handler(CallbackQueryHandler(handle_ig_channel_page, pattern=r"^igpg\|"))
    app.add_handler(CallbackQueryHandler(handle_ig_channel_pick, pattern=r"^ig\|"))
    # 📸 Instagram bo'limi: profil qidiruvidan tanlash.
    app.add_handler(CallbackQueryHandler(handle_ig_user_pick, pattern=r"^igu\|"))
    # «Qo'shiqni aniqlash» tugmasi: "shz|<token>" — linkdan audio olib Shazam qiladi.
    app.add_handler(CallbackQueryHandler(handle_recognize_link, pattern=r"^shz\|"))
    # «Qo'shiq matni» tugmasi: "lrc|<token>" — matn, "tr|<lang>|<token>" — tarjima.
    app.add_handler(CallbackQueryHandler(handle_lyrics, pattern=r"^lrc\|"))
    app.add_handler(CallbackQueryHandler(handle_translate, pattern=r"^tr\|"))
    # Inline rejim (@bot yozib qidirish) — BotFather'da /setinline yoqilgach
    # .env da INLINE_ENABLED=1 qilinadi.
    if INLINE_ENABLED:
        app.add_handler(InlineQueryHandler(handle_inline_query))
        print("Inline rejim yoqildi (@bot qidiruv).")

    # Yuklangan audio/voice/video fayllar — qo'shiqni aniqlash (Shazam).
    # Faqat private: guruhdagi har bir videoga Shazam qilish shovqin bo'lardi.
    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE
        & (filters.AUDIO | filters.VOICE | filters.VIDEO | filters.VIDEO_NOTE
           | filters.Document.AUDIO | filters.Document.VIDEO),
        handle_media,
    ))
    # Pastki menyu tugmalari — ANIQ moslik (barcha tillar yorliqlari), shuning
    # uchun handle_link'dagi qo'shiq qidiruviga tushib ketmaydi. handle_link'dan
    # OLDIN ro'yxatga olinishi shart.
    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE & filters.Text(i18n.ALL_MENU_LABELS),
        handle_menu_button,
    ))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))

    print("Bot ishga tushdi...")
    app.run_polling()


if __name__ == "__main__":
    main()
