"""Bot interfeysining lokalizatsiyasi (uz — asosiy, ru/en — qo'shimcha).

Barcha foydalanuvchiga ko'rinadigan matnlar (menyu, oqimlar, xatolar,
inline tugmalar) shu yerdan `t()` orqali olinadi. Owner/admin xabarlari
va kanal postlari o'zbekcha qoladi.

Ishlatish:
    from i18n import t, get_lang, set_lang
    await msg.reply_text(t(get_lang(user_id), "welcome"))

`get_lang` xotira keshidan o'qiydi (har xabarda DB'ga tushmaslik uchun);
kesh bo'sh bo'lsa stats.db dan olib keshlaydi.
"""

from stats import get_stats

LANGS = ("uz", "ru", "en")
_lang_cache = {}  # user_id -> "uz"|"ru"|"en"


def get_lang(user_id) -> str:
    lang = _lang_cache.get(user_id)
    if lang:
        return lang
    try:
        s = get_stats()
        lang = s.get_lang(user_id) if s else "uz"
    except Exception:
        lang = "uz"
    if lang not in LANGS:
        lang = "uz"
    _lang_cache[user_id] = lang
    return lang


def set_lang(user_id, lang):
    if lang not in LANGS:
        return
    _lang_cache[user_id] = lang
    try:
        s = get_stats()
        if s:
            s.set_lang(user_id, lang)
    except Exception:
        pass


def t(lang, key, **fmt) -> str:
    """Tarjima: berilgan tilda, topilmasa o'zbekcha, u ham bo'lmasa kalitning o'zi."""
    text = (TR.get(lang) or TR["uz"]).get(key) or TR["uz"].get(key) or key
    return text.format(**fmt) if fmt else text


# --------------------------------------------------------------------------- #
# Menyu tugmalari — yorliq -> amal xaritasi HAMMA tillar uchun quriladi,
# shunda til almashtirilgandan keyin eski (reply) klaviatura ham ishlayveradi.
# --------------------------------------------------------------------------- #

MENU = {
    # amal: (uz yorliq, ru yorliq, en yorliq)
    "search":  ("🎵 Qo'shiq topish",  "🎵 Найти песню",  "🎵 Find a song"),
    "vsearch": ("🎬 Video topish",    "🎬 Найти видео",  "🎬 Find a video"),
    "insta":   ("📸 Instagram",       "📸 Instagram",    "📸 Instagram"),
    "trend":   ("🔥 Trend",           "🔥 Тренды",       "🔥 Trending"),
    "history": ("🕘 Tarix",           "🕘 История",      "🕘 History"),
    "favs":    ("⭐ Sevimlilar",      "⭐ Избранное",    "⭐ Favorites"),
    "invite":  ("👥 Do'st taklif qilish", "👥 Пригласить друга",
                "👥 Invite a friend"),
    "help":    ("ℹ️ Yordam",          "ℹ️ Помощь",       "ℹ️ Help"),
    "lang":    ("🌐 Til",             "🌐 Язык",         "🌐 Language"),
    "taklif":  ("💡 Taklif Yuborish", "💡 Предложить идею", "💡 Suggest an idea"),
    "chat":    ("💬 Anonim chat",     "💬 Анонимный чат",  "💬 Anonymous chat"),
}
MENU_ACTIONS = {label: action
                for action, labels in MENU.items() for label in labels}
ALL_MENU_LABELS = list(MENU_ACTIONS)

# Anonim suhbat davomidagi klaviatura — asosiy menyuni vaqtincha almashtiradi.
# Xuddi MENU kabi, yorliq -> amal xaritasi HAMMA tillar uchun quriladi.
CHAT_MENU = {
    "next":   ("⏭ Keyingisi",   "⏭ Следующий",  "⏭ Next"),
    "stop":   ("⏹ To'xtatish",  "⏹ Стоп",       "⏹ Stop"),
    "report": ("🚩 Shikoyat",    "🚩 Пожаловаться", "🚩 Report"),
}
CHAT_ACTIONS = {label: action
                for action, labels in CHAT_MENU.items() for label in labels}
ALL_CHAT_LABELS = list(CHAT_ACTIONS)


MONTHS = {
    "uz": ("Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul",
           "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"),
    "ru": ("январь", "февраль", "март", "апрель", "май", "июнь", "июль",
           "август", "сентябрь", "октябрь", "ноябрь", "декабрь"),
    "en": ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"),
}


def month_name(lang, month):
    """1..12 -> oy nomi (til bo'yicha)."""
    return MONTHS.get(lang, MONTHS["uz"])[month - 1]


def menu_labels(lang):
    """Joriy til uchun menyu yorliqlari (ReplyKeyboard tartibida)."""
    i = {"uz": 0, "ru": 1, "en": 2}.get(lang, 0)
    return [
        [MENU["search"][i], MENU["vsearch"][i]],
        [MENU["insta"][i], MENU["trend"][i]],
        [MENU["history"][i], MENU["favs"][i]],
        [MENU["chat"][i], MENU["invite"][i]],
        [MENU["taklif"][i], MENU["help"][i]],
        [MENU["lang"][i]],
    ]


def chat_menu_labels(lang):
    """Anonim suhbat ichidagi klaviatura yorliqlari."""
    i = {"uz": 0, "ru": 1, "en": 2}.get(lang, 0)
    return [
        [CHAT_MENU["next"][i], CHAT_MENU["stop"][i]],
        [CHAT_MENU["report"][i]],
    ]


# --------------------------------------------------------------------------- #
# Matnlar
# --------------------------------------------------------------------------- #

TR = {
    "uz": {
        "welcome": (
            "Salom! 👋\n\n"
            "Men deyarli har qanday linkdan media yuklab beraman:\n\n"
            "▶️ *YouTube* linkini tashla — sifatni tanlaysan (video yoki MP3).\n"
            "📸 *Instagram* reel/post/karusel/stories linkini tashla.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* va 1000+ sayt.\n"
            "📁 *To'g'ridan-to'g'ri fayl* linki (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "🎵 *Qo'shiqni topish* — nomini yoz yoki audio/video yubor.\n"
            "🔥 *Trend* — hamma nima eshitayotganini ko'r va bir bosishda ol.\n\n"
            "Pastdagi menyudan ham foydalanishing mumkin 👇"
        ),
        "search_hint": (
            "🎵 Qo'shiq nomini yoki matnidan 1-2 qatorni yozib yubor — topib "
            "beraman.\n\nYoki YouTube/Instagram/TikTok linkini tashla."
        ),
        "vsearch_hint": (
            "🎬 Video nomini yozib yubor — YouTube'dan topib beraman.\n\n"
            "Tanlagan videoing uchun sifat (video yoki MP3) tanlaysan."
        ),
        "ig_prompt": (
            "📸 Instagram foydalanuvchisining username'ini yoki ismini yozib "
            "yubor — profilini topib, videolarini ko'rsataman.\n\n"
            "Profil havolasini (instagram.com/username) tashlasang ham bo'ladi."
        ),
        "ig_searching": "🔎 Instagram'da qidirilmoqda...",
        "ig_results": "📸 Topilgan profillar — birini tanla:",
        "ig_none": "😕 Bunday foydalanuvchi topilmadi. Username'ni aniqroq yozib ko'r.",
        "ig_reading": "📺 @{username} videolari o'qilmoqda...",
        "ig_no_videos": (
            "😕 @{username} profilida ochiq videolar topilmadi "
            "(profil yopiq bo'lishi mumkin 🔒)."
        ),
        "vsearch_searching": "🔎 Video qidirilmoqda...",
        "vsearch_results": "🎬 Topilgan videolar — birini tanla:",
        "vsearch_none": (
            "😕 Hech narsa topilmadi.\n"
            "Video nomini aniqroq yozib ko'r."
        ),
        "trend_dl": "⬇️ Trenddagi qo'shiq keshi eskirgan — yangidan olib beraman...",
        # 🔥 Trend bo'limi: davr tanlash va eng ko'p so'ralganlar ro'yxati.
        "trend_pick": (
            "🔥 *Trend* — bot bo'ylab eng ko'p so'ralganlar.\n"
            "Qaysi davrni ko'ramiz?"
        ),
        "trend_p_d": "📅 Bugungi",
        "trend_p_w": "🗓 Haftalik",
        "trend_p_m": "📆 Oylik",
        "trend_p_y": "🎊 Yillik",
        "trend_p_a": "♾ All Time",
        "trend_t_d": "🔥 Bugungi trend — eng ko'p so'ralganlar:",
        "trend_t_w": "🔥 Haftalik trend — eng ko'p so'ralganlar:",
        "trend_t_m": "🔥 Oylik trend — eng ko'p so'ralganlar:",
        "trend_t_y": "🔥 Yillik trend — eng ko'p so'ralganlar:",
        "trend_t_a": "🔥 All Time trend — eng ko'p so'ralganlar:",
        "trend_back": "⬅️ Davrlar",
        "trend_p_empty": (
            "🔥 Bu davrda hali hech narsa yo'q.\n"
            "Boshqa davrni tanlab ko'ring."
        ),
        "trend_item": "🔥 *{title}*\n👥 {n} kishi so'ragan",
        "trend_gone": "⌛ Ro'yxat eskirdi — 🔥 Trend'ni qaytadan oching.",
        "history_title": "🕘 Oxirgi yuklashlaring:",
        "history_empty": "🕘 Tarix bo'sh. Biror narsa yuklasang, shu yerda ko'rinadi.",
        "favs_title": "⭐ Sevimlilaring:",
        "favs_empty": (
            "⭐ Sevimlilar bo'sh. Yuklangan qo'shiq ostidagi ⭐ tugmasini "
            "bossang, shu yerga tushadi."
        ),
        "fav_added": "⭐ Sevimlilarga qo'shildi",
        "fav_removed": "Sevimlilardan olib tashlandi",
        "file_expired": "😕 Bu fayl eskirgan. Qaytadan yuklab oling.",
        "invite_text": (
            "👥 *Do'stlaringizni taklif qiling!*\n\n"
            "Shaxsiy havolangiz:\n{link}\n\n"
            "Siz taklif qilganlar: *{count}* ta\n\n"
            "Bot to'liq tekin — har bir taklif qilingan do'st uchun +1 ⭐ olasiz! 🎉"
        ),
        "ref_new": "🎉 +1 do'st qo'shildi! Jami: {n} ta · ⭐ balans: {stars}",
        "invite_stars": (
            "⭐ Yulduzlaringiz: *{stars}*\n"
            "Har bir do'st = +1 ⭐."
        ),
        "btn_withdraw": "⭐ Yechib olish ({stars} ⭐)",
        "wd_confirm": (
            "⭐ {amount} yulduzni yechib olish uchun order qoldirasizmi?\n"
            "Yulduzlar Telegram sovg'asi (gift) ko'rinishida yuboriladi — "
            "uni Stars'ga aylantirib olasiz."
        ),
        "wd_gift_sent": (
            "🎁 Order #{id}: sizga jami {sent} ⭐ qiymatidagi Telegram "
            "sovg'a(lar) yuborildi!\n\n"
            "⭐ Stars'ga aylantirish yo'riqnomasi:\n"
            "1️⃣ Sovg'a kelgan xabarni oching\n"
            "2️⃣ Sovg'aning ustiga bosing\n"
            "3️⃣ «Yulduzlarga aylantirish» (Convert to Stars) ni tanlang\n\n"
            "Shunda hisobingizga ~{conv} ⭐ o'tadi. Xohlasangiz, sovg'ani "
            "aylantirmasdan saqlab qolishingiz ham mumkin."
        ),
        "wd_gift_leftover": (
            "\n\nℹ️ {n} ⭐ sovg'a nominallariga to'g'ri kelmagani uchun bot "
            "balansingizga qaytarildi."
        ),
        "btn_wd_yes": "✅ Ha, order qoldirish",
        "btn_wd_no": "↩️ Bekor qilish",
        "wd_created": (
            "✅ Order #{id} qabul qilindi — {amount} ⭐.\n"
            "Admin tasdiqlagach xabar beramiz."
        ),
        "wd_pending": "⏳ Sizda hal qilinmagan order bor — avval u ko'rib chiqiladi.",
        "wd_pending_note": "\n⏳ Order #{id} ({amount} ⭐) ko'rib chiqilmoqda.",
        "wd_low": "Yulduz yetarli emas — kamida {min} ⭐ kerak.",
        "wd_cancelled": "↩️ Bekor qilindi.",
        "wd_paid_user": "🎉 Order #{id} to'landi — {amount} ⭐ hisobingizga o'tkazildi!",
        "wd_rejected_user": (
            "😕 Order #{id} rad etildi. {amount} ⭐ bot balansingizga qaytarildi."
        ),
        "sug_prompt": (
            "💡 Qaysi botdagi qanday funksiyani qo'shishni taklif qilasiz?\n"
            "Matnni to'liq qilib yozib yuboring:"
        ),
        "sug_thanks": ("Rahmat! Taklifingiz muvaffaqiyatli qabul qilindi va "
                       "adminga yetkazildi."),
        "btn_top": "🏆 Oylik reyting",
        "top_title": "🏆 {month} oyi taklif reytingi (TOP-10):",
        "top_empty": (
            "🏆 Bu oy hali hech kim do'st taklif qilmagan — birinchi bo'ling!\n"
            "👥 Menyudagi «Do'st taklif qilish»dan havolangizni oling."
        ),
        "top_you": "\nSizning natijangiz: {rank}-o'rin · {n} ta do'st",
        "top_you_none": (
            "\nSiz bu oy hali hech kimni taklif qilmagansiz — "
            "reytingga qo'shiling! 👥"
        ),
        "top_prize": "\n🎁 Oy sovrini: {prize}",
        "pl_reading": "📃 Playlist o'qilmoqda...",
        "pl_choice": "Bu havolada video ham, playlist ham bor. Qaysi birini yuklay?",
        "pl_btn_video": "🎬 Faqat shu video",
        "pl_btn_list": "📃 Butun playlist",
        "pl_found": "📃 *{title}*\n\n{n} ta trek topildi. Nechtasini MP3 qilib yuboray?",
        "pl_btn_10": "🎵 Birinchi 10 tasi",
        "pl_btn_all": "🎵 Hammasi ({n} ta)",
        "pl_btn_cancel": "❌ Bekor qilish",
        "pl_btn_stop": "⏹ To'xtatish",
        "pl_progress": "📃 {i}/{n}: {title}",
        "pl_done": "📃 Playlist yakunlandi: ✅ {ok} ta yuborildi{failed}",
        "pl_failed_suffix": " · ⚠️ {n} tasida xato",
        "pl_stopped": "⏹ To'xtatildi. Yuborilgani: {ok} ta.",
        "pl_empty": "😕 Playlistdan treklar topilmadi.",
        "pl_expired": "⏳ Bu playlist so'rovi eskirgan. Havolani qaytadan yuboring.",
        "pl_cancelled": "❌ Playlist bekor qilindi.",
        "ring_choose": "✂️ Qo'shiqning qaysi qismidan {sec} soniyalik ringtone kesay?",
        "ring_b": "▶️ Boshidan",
        "ring_m": "🎯 O'rtasidan",
        "ring_e": "🔚 Oxiridan",
        "ring_cutting": "✂️ Kesilmoqda...",
        "ring_short": "🙂 Bu qo'shiq ringtone uchun juda qisqa.",
        "ring_big": "😕 Fayl juda katta (20 MB+) — ringtone kesib bo'lmadi.",
        "ring_fail": "✂️ Kesib bo'lmadi — keyinroq qayta urinib ko'ring.",
        "lang_prompt": "🌐 Tilni tanlang / Выберите язык / Choose a language:",
        "lang_set": "✅ Til o'zgartirildi: O'zbekcha 🇺🇿",
        # Tugmalar
        "btn_share": "📤 Do'stga ulashish",
        "btn_recognize": "🎵 Qo'shiqni aniqlash",
        "btn_lyrics": "📜 Qo'shiq matni",
        "btn_ring": "✂️ Ringtone",
        "btn_profile": "👤 Profilga joylash",
        "profile_howto": ("👤 Profilga qo'yish uchun:\n\n"
                          "1. Musiqa ustiga uzoq bosing (yoki pleerda ⋮ menyu)\n"
                          "2. «Profilga qo'shish»ni tanlang\n\n"
                          "Musiqa profilingiz pastida ko'rinadi ✅"),
        "btn_prev": "⬅️ Avvalgi",
        "btn_next": "Keyingi ➡️",
        "btn_google": "🔎 Google'da qidirish",
        "share_text": "🎵 {title} — {bot} orqali yuklab oldim. Sen ham sina!",
        "share_text_generic": ("{bot} — YouTube/Instagram'dan video va musiqa "
                               "bepul yuklab beradi 🎬🎵"),
        "group_hint": "👋 Link tashlang — yuklab beraman. Shaxsiy chat: {bot}",
        "inform_only_group": "ℹ️ Bu buyruq faqat guruhlarda ishlaydi.",
        "inform_need_reply": ("↩️ Avval e'lon qilinadigan xabarga reply qiling, "
                              "keyin /inform_all yozing."),
        "inform_admins_only": "🔒 Bu buyruq faqat guruh adminlari uchun.",
        "inform_nobody": ("🤷 Belgilash uchun a'zolar ro'yxati hali bo'sh — bot "
                          "guruhdagi xabarlarni ko'rgani sari ro'yxat to'lib boradi."),
        # Umumiy holat/xato matnlari
        "err_generic": "❌ Xatolik:\n{e}",
        "yt_bot_blocked": ("🚫 YouTube hozir vaqtincha bu videoni yuklab "
                           "berolmayapti.\nIltimos, biroz kutib qaytadan "
                           "urinib ko'ring."),
        "yt_cookie_warn": ("⚠️ YouTube cookie eskirgan yoki sozlanmagan!\n\n"
                           "YouTube yuklab olish ishlamayapti. Cookie yangilang:\n"
                           "1. Brauzerda YouTube'ga kiring\n"
                           "2. Cookie'ni cookies.txt ga eksport qiling\n"
                           "3. .env da YT_COOKIE_FILE=cookies.txt"),
        "req_expired": "⏳ Bu so'rov eskirgan. Linkni qaytadan tashla.",
        "list_expired": "⏳ Bu ro'yxat eskirgan. Linkni qaytadan tashla.",
        "search_expired": "⏳ Bu ro'yxat eskirgan. Qidiruvni qaytadan yubor.",
        "queue_user": "⏳ Sizda {n} ta yuklash allaqachon ketmoqda — navbatda...",
        "queue_global": "⏳ Navbatda... biroz kuting.",
        "downloading": "⏳ Yuklab olinmoqda...",
        "downloading_pfx": "⬇️ Yuklab olinmoqda",
        "downloading_title": "⬇️ Yuklab olinmoqda: {title}",
        "sending": "📤 Yuborilmoqda...",
        "done": "✅ Tayyor!",
        "dl_failed": "❌ Faylni yuklab bo'lmadi.",
        "dl_failed_e": "❌ Yuklab bo'lmadi:\n{e}",
        "dl_timeout": "⏱ Yuklash juda uzoq davom etdi va to'xtatildi.",
        "dl_timeout_quality": ("⏱ Yuklash juda uzoq davom etdi va to'xtatildi.\n"
                               "Pastroq sifat tanlab qayta urinib ko'ring."),
        "send_error": "❌ Yuborishda xatolik:\n{e}",
        "served_from_cache": "⚡ Keshdan yuborildi.",
        "unknown": "Noma'lum",
        # YouTube oqimi
        "yt_reading_formats": "⏳ Formatlar o'qilmoqda...",
        "yt_no_formats": "❌ Bu video uchun format topilmadi.",
        "yt_pick_quality": "🎞 *{title}*\n\nSifatni tanla:",
        "sent_reading_channel": "✅ Yuborildi. 📺 Kanal videolari o'qilmoqda...",
        "sent_reading_account": "✅ Yuborildi. 📺 Akkaunt videolari o'qilmoqda...",
        "channel_more": ("📺 *{name}* kanalining boshqa videolari "
                         "({page}/{total}):\n\nYana yuklash uchun videoni "
                         "tanlang."),
        # Qidiruv
        "search_searching": "🔎 Qo'shiq qidirilmoqda...",
        "search_error": "❌ Qidiruvda xatolik:\n{e}",
        "search_none": ("😕 Hech narsa topilmadi.\n"
                        "Qo'shiq nomini yoki matnini aniqroq yozib ko'r."),
        "search_results": "🎶 Topilgan qo'shiqlar — birini tanla:",
        "song_dl_failed": "❌ Qo'shiqni yuklab bo'lmadi. Boshqasini tanlab ko'r.",
        "no_link_hint": (
            "🤔 Link topilmadi.\n"
            "YouTube, Instagram, TikTok, X (Twitter), Facebook va boshqa saytlar "
            "yoki to'g'ridan-to'g'ri fayl (.mp4 / .mp3 / .pdf ...) linkini tashla.\n\n"
            "Yoki qo'shiq nomini / matnidan 1-2 qatorni yozsang — topib beraman. 🎵"
        ),
        # Katta fayllar (50 MB+)
        "big_no_account": (
            "❌ Fayl katta ({mb} MB), uni yuborish uchun mos user-account yo'q.\n"
            "Bot egasi /addaccount bilan akkaunt qo'shsin "
            "(2 GB+ fayllar uchun Premium akkaunt kerak)."
        ),
        "big_preparing": "📤 Katta fayl ({mb} MB) tayyorlanmoqda...",
        "big_upload_pfx": "📤 Kanalga yuklanmoqda",
        "big_upload_timeout": ("⏱ Kanalga yuklash juda cho'zildi va to'xtatildi. "
                               "Qayta urinib ko'ring."),
        "big_failed": "❌ Katta faylni yuborib bo'lmadi: {err}",
        "big_via_account": "📤 Akkaunt orqali yuklanmoqda... (urinish {attempt})",
        "big_media_preparing": "📤 Katta media tayyorlanmoqda...",
        "ig_big_failed": "⚠️ {n} ta katta media yuborilmadi.",
        # To'g'ridan-to'g'ri fayl linklari
        "file_checking": "⏳ Fayl tekshirilmoqda...",
        "file_open_failed": "❌ Linkni ochib bo'lmadi:\n{e}",
        "file_too_big": "❌ Fayl juda katta ({mb} MB). Maksimal ~{max} MB.",
        # Instagram
        "ig_downloading": "⏳ Instagram'dan yuklab olinmoqda...",
        "ig_no_media": "❌ Bu postda yuklab bo'ladigan media topilmadi.",
        "ig_login_needed": (
            "🔒 Bu post/reel'ni ko'rish uchun Instagram'ga login kerak.\n"
            "Bot egasi sessiya yaratsin:\n"
            "python ig_import_session.py --browser firefox\n"
            "(alohida, asosiy bo'lmagan IG akkaunt tavsiya etiladi)."
        ),
        "ig_2fa_wait": ("🔒 Instagram tasdiq kodini so'radi. Bot egasi kod "
                        "kiritmoqda — biroz kuting va linkni qayta tashlang."),
        "ig_checkpoint_wait": ("🔒 Instagram xavfsizlik tasdig'ini (captcha) "
                               "so'radi. Bot egasi hal qilmoqda — birozdan "
                               "keyin qayta urinib ko'ring."),
        "ig_cooldown": ("⏳ Instagram sessiyasi yangilanmoqda. ~{sec} "
                        "soniyadan keyin linkni qayta tashlang."),
        "ig_relogin_failed": ("⚠️ Instagram'ga qayta login qilib bo'lmadi. "
                              "Bot egasi tekshiradi.\n"
                              "Birozdan keyin qayta urinib ko'ring."),
        "story_not_found": (
            "⚠️ Bu story topilmadi.\n"
            "Stories 24 soatdan keyin o'chadi — eskirgan yoki o'chirilgan "
            "bo'lishi mumkin.\n"
            "Yoki akkaunt yopiq (private) — bot uni ko'ra olmaydi."
        ),
        "ig_rejected": ("⚠️ Instagram so'rovni rad etdi.\n"
                        "Birozdan keyin qayta urinib ko'ring.{extra}\n\n`{e}`"),
        "ig_rejected_no_login": (
            "\n\nℹ️ Sabab odatda login yo'qligi. Bot egasi sessiya yaratsin:\n"
            "`python ig_import_session.py --browser firefox`"
        ),
        "ig_rejected_stale": (
            "\n\nℹ️ Login bor (`{user}`), lekin sessiya eskirgan yoki "
            "vaqtincha cheklangan. Bot egasi sessiyani yangilasin:\n"
            "`python ig_import_session.py --browser firefox`"
        ),
        "ig_session_broken": (
            "⚠️ Instagram'ga qayta login qilindi, lekin sessiya ishlamadi.\n"
            "Sabab: Instagram dasturiy loginni cheklagan (captcha/checkpoint).\n\n"
            "Yechim: Admin panelda Instagram sahifasidan sessiya boshqaring\n"
            "yoki brauzerda login qilib sessiya import qiling:\n"
            "python ig_import_session.py --browser firefox"
        ),
        "shz_offer": "🎶 Shu videodagi qo'shiqni aniqlab beraymi?",
        # Shazam / qo'shiq aniqlash
        "shz_too_big": ("⚠️ Fayl katta ({mb} MB). Qo'shiqni aniqlash uchun "
                        "{max} MB gacha (yoki qisqaroq parcha) yuboring."),
        "shz_recognizing": "🎵 Qo'shiq aniqlanmoqda...",
        "file_get_error": "❌ Faylni olishda xatolik:\n{e}",
        "shz_module_missing": ("⚙️ Qo'shiq aniqlash moduli o'rnatilmagan.\n"
                               "Bot egasi: `pip install shazamio`"),
        "shz_error": "❌ Aniqlashda xatolik:\n{e}",
        "shz_not_found": ("😕 Qo'shiq topilmadi.\n"
                          "Musiqa balandroq va shovqin kamroq parcha bilan "
                          "qayta urinib ko'ring."),
        "shz_downloading": "🎵 {label}\n⬇️ Qo'shiq yuklab olinmoqda...",
        "shz_view": "Shazam'da ko'rish",
        "audio_timeout": "⏱ Audioni olish juda uzoq davom etdi.",
        "audio_error": "❌ Audioni olishda xatolik:\n{e}",
        "audio_none": "❌ Bu linkdan audio olinmadi.",
        # Qo'shiq matni / tarjima
        "lyr_expired": "⏳ Bu so'rov eskirgan. Qo'shiqni qaytadan yuboring.",
        "lyr_searching": "📜 Qo'shiq matni qidirilmoqda...",
        "lyr_not_found": "😕 Qo'shiq matni topilmadi.",
        "tr_no_text": "😕 Tarjima qilish uchun matn topilmadi.",
        "tr_translating": "🌐 Tarjima qilinmoqda...",
        "tr_error": "❌ Tarjimada xatolik. Keyinroq urinib ko'ring.",
        "help": (
            "ℹ️ *Botning barcha imkoniyatlari*\n\n"
            "*⬇️ Yuklash:*\n"
            "▶️ *YouTube* — link tashlang, sifatni tanlaysiz (video yoki MP3).\n"
            "📸 *Instagram* — reel / post / karusel / stories linki.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* va 1000+ sayt.\n"
            "📁 To'g'ridan-to'g'ri fayl linklari (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "📃 *Playlist* — YouTube playlist linkini tashlang, MP3 to'plami "
            "qilib yuboraman.\n"
            "🐘 *Katta fayllar* — 50 MB dan katta videolar ham yuboriladi "
            "(2 GB gacha).\n\n"
            "*🔎 Qidiruv:*\n"
            "🎵 *Qo'shiq topish* — nomini yoki matnidan 1-2 qatorni yozing, "
            "MP3 qilib beraman.\n"
            "🎬 *Video topish* — menyudagi tugmani bosib, video nomini yozing "
            "— YouTube'dan topib, sifat tanlatib beraman.\n"
            "📸 *Instagram* — username yoki ism yozing — profilini topib, "
            "videolari ro'yxatini chiqaraman.\n"
            "🎙 *Shazam* — audio / voice / video yuboring, qaysi qo'shiqligini "
            "aniqlab, MP3 sini yuboraman.\n\n"
            "*🎵 Qo'shiq ostidagi tugmalar:*\n"
            "📜 Qo'shiq matni (lyrics) va uning tarjimasi.\n"
            "✂️ Ringtone — qo'shiqdan 30 soniyalik parcha (boshi / o'rtasi / "
            "oxiri).\n"
            "⭐ Sevimlilarga saqlash · 📤 Do'stga ulashish.\n\n"
            "*📚 Menyu:*\n"
            "🔥 *Trend* — haftaning eng ko'p yuklangan qo'shiqlari, bir bosishda "
            "keladi (/trend).\n"
            "🕘 *Tarix* — oxirgi yuklashlaringiz.\n"
            "⭐ *Sevimlilar* — saqlangan qo'shiqlaringiz.\n"
            "👥 *Do'st taklif qilish* — har bir do'st = +1 ⭐, yig'ib yechib "
            "olish mumkin (/invite).\n"
            "🏆 *Oylik reyting* — eng ko'p do'st taklif qilganlar konkursi (/top).\n"
            "🌐 *Til* — O'zbekcha / Русский / English (/lang).\n\n"
            "*⚡️ Qo'shimcha:*\n"
            "🔍 Istalgan chatda {bot} deb yozib qo'shiq qidiring (inline rejim).\n"
            "📺 Video yuklangach, o'sha kanalning boshqa videolari ro'yxati "
            "chiqadi — keyingisini bir bosishda oling."
        ),

        # 💬 Anonim chat
        "rc_unavailable": "💬 Anonim chat hozir ishlamayapti. Keyinroq urinib ko'ring.",
        "rc_ask_gender": "💬 *Anonim chat*\n\nAvval o'zingiz haqingizda: jinsingiz?",
        "rc_ask_age": "Yoshingiz qaysi oraliqda?",
        "rc_ask_want": "Kim bilan suhbatlashmoqchisiz?",
        "rc_male": "👨 Erkak",
        "rc_female": "👩 Ayol",
        "rc_want_m": "👨 Erkak",
        "rc_want_f": "👩 Ayol",
        "rc_want_any": "🎲 Farqi yo'q",
        "rc_cancel": "❌ Bekor qilish",
        "rc_searching": (
            "🔎 Suhbatdosh qidirilmoqda...\n\n"
            "Mos odam topilishi bilan xabar beraman."
        ),
        "rc_cancelled": "❌ Qidiruv bekor qilindi.",
        "rc_no_match": (
            "😔 Hozircha mos suhbatdosh topilmadi.\n\n"
            "Birozdan keyin yana urinib ko'ring — 💬 Anonim chat."
        ),
        "rc_session_over": (
            "Suhbat tugagan. Yangi suhbat uchun — 💬 Anonim chat."
        ),
        "rc_menu_back": "Asosiy menyu:",
        "rc_found": "✅ Suhbatdosh topildi!",
        "rc_connected": (
            "🎉 *Suhbatdosh topildi!*\n\n"
            "Endi yozgan hamma narsangiz unga anonim yetib boradi — "
            "matn, rasm, video, ovozli xabar, stiker.\n\n"
            "⏭ Keyingisi — boshqa odam bilan ulanish\n"
            "⏹ To'xtatish — suhbatni tugatish\n"
            "🚩 Shikoyat — qoidabuzarlik haqida xabar berish"
        ),
        "rc_already": "💬 Siz allaqachon suhbatdasiz.",
        "rc_not_in_chat": "Siz hozir suhbatda emassiz.",
        "rc_stopped": "⏹ Suhbat tugadi.",
        "rc_partner_left": "👋 Suhbatdosh suhbatni tugatdi.",
        "rc_partner_gone": "👋 Suhbatdoshga xabar yetmadi — suhbat tugatildi.",
        "rc_report_ok": (
            "🚩 Shikoyatingiz qabul qilindi va adminlarga yuborildi. "
            "Suhbat tugatildi."
        ),
        "rc_report_dup": "Bu suhbat uchun shikoyat allaqachon yuborilgan.",
        "rc_banned": (
            "⛔️ Siz anonim chatdan vaqtincha chetlatilgansiz.\n"
            "Muddat: {until} gacha."
        ),
        "rc_you_banned": (
            "⛔️ Bir nechta shikoyat sababli anonim chatdan {hours} soatga "
            "chetlatildingiz."
        ),
    },
    "ru": {
        "welcome": (
            "Привет! 👋\n\n"
            "Скачаю медиа почти с любой ссылки:\n\n"
            "▶️ *YouTube* — пришли ссылку, выберешь качество (видео или MP3).\n"
            "📸 *Instagram* — reel/пост/карусель/stories.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* и 1000+ сайтов.\n"
            "📁 *Прямые ссылки на файлы* (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "🎵 *Найти песню* — напиши название или пришли аудио/видео.\n"
            "🔥 *Тренды* — смотри, что слушают все, и качай в один тап.\n\n"
            "Можно пользоваться меню внизу 👇"
        ),
        "search_hint": (
            "🎵 Напишите название песни или 1-2 строки из текста — найду.\n\n"
            "Или пришлите ссылку YouTube/Instagram/TikTok."
        ),
        "vsearch_hint": (
            "🎬 Напишите название видео — найду его на YouTube.\n\n"
            "Для выбранного видео можно выбрать качество (видео или MP3)."
        ),
        "ig_prompt": (
            "📸 Напишите username или имя пользователя Instagram — найду "
            "профиль и покажу его видео.\n\n"
            "Можно и ссылку на профиль (instagram.com/username)."
        ),
        "ig_searching": "🔎 Ищу в Instagram...",
        "ig_results": "📸 Найденные профили — выберите один:",
        "ig_none": "😕 Пользователь не найден. Попробуйте написать username точнее.",
        "ig_reading": "📺 Читаю видео @{username}...",
        "ig_no_videos": (
            "😕 У @{username} не нашлось открытых видео "
            "(возможно, профиль закрыт 🔒)."
        ),
        "vsearch_searching": "🔎 Ищу видео...",
        "vsearch_results": "🎬 Найденные видео — выберите одно:",
        "vsearch_none": (
            "😕 Ничего не нашлось.\n"
            "Попробуйте написать название точнее."
        ),
        "trend_dl": "⬇️ Кеш этой песни устарел — скачаю заново...",
        "trend_pick": (
            "🔥 *Тренды* — самое запрашиваемое по всему боту.\n"
            "За какой период показать?"
        ),
        "trend_p_d": "📅 За сегодня",
        "trend_p_w": "🗓 За неделю",
        "trend_p_m": "📆 За месяц",
        "trend_p_y": "🎊 За год",
        "trend_p_a": "♾ За всё время",
        "trend_t_d": "🔥 Тренды за сегодня — самое запрашиваемое:",
        "trend_t_w": "🔥 Тренды за неделю — самое запрашиваемое:",
        "trend_t_m": "🔥 Тренды за месяц — самое запрашиваемое:",
        "trend_t_y": "🔥 Тренды за год — самое запрашиваемое:",
        "trend_t_a": "🔥 Тренды за всё время — самое запрашиваемое:",
        "trend_back": "⬅️ Периоды",
        "trend_p_empty": (
            "🔥 За этот период пока ничего нет.\n"
            "Попробуйте выбрать другой период."
        ),
        "trend_item": "🔥 *{title}*\n👥 запросили: {n}",
        "trend_gone": "⌛ Список устарел — откройте 🔥 Тренды заново.",
        "history_title": "🕘 Ваши последние загрузки:",
        "history_empty": "🕘 История пуста. Скачайте что-нибудь — появится здесь.",
        "favs_title": "⭐ Ваше избранное:",
        "favs_empty": (
            "⭐ Избранное пусто. Нажмите ⭐ под скачанной песней, "
            "чтобы сохранить её сюда."
        ),
        "fav_added": "⭐ Добавлено в избранное",
        "fav_removed": "Удалено из избранного",
        "file_expired": "😕 Файл устарел. Скачайте заново.",
        "invite_text": (
            "👥 *Приглашайте друзей!*\n\n"
            "Ваша персональная ссылка:\n{link}\n\n"
            "Вы пригласили: *{count}*\n\n"
            "Бот полностью бесплатный — за каждого приглашённого друга "
            "вы получаете +1 ⭐! 🎉"
        ),
        "ref_new": "🎉 +1 друг! Всего приглашено: {n} · ⭐ баланс: {stars}",
        "invite_stars": (
            "⭐ Ваши звёзды: *{stars}*\n"
            "Каждый друг = +1 ⭐."
        ),
        "btn_withdraw": "⭐ Вывести ({stars} ⭐)",
        "wd_confirm": (
            "⭐ Оставить заявку на вывод {amount} звёзд?\n"
            "Звёзды придут в виде подарка (gift) Telegram — вы сможете "
            "конвертировать его в Stars."
        ),
        "wd_gift_sent": (
            "🎁 Заявка #{id}: вам отправлен(ы) подарок(и) Telegram на "
            "{sent} ⭐!\n\n"
            "⭐ Как конвертировать в Stars:\n"
            "1️⃣ Откройте сообщение с подарком\n"
            "2️⃣ Нажмите на подарок\n"
            "3️⃣ Выберите «Конвертировать в звёзды» (Convert to Stars)\n\n"
            "На ваш счёт поступит ~{conv} ⭐. Если хотите — можете оставить "
            "подарок и не конвертировать."
        ),
        "wd_gift_leftover": (
            "\n\nℹ️ {n} ⭐ не поместились в номиналы подарков и возвращены "
            "на ваш баланс в боте."
        ),
        "btn_wd_yes": "✅ Да, оставить заявку",
        "btn_wd_no": "↩️ Отмена",
        "wd_created": (
            "✅ Заявка #{id} принята — {amount} ⭐.\n"
            "Сообщим, как только админ подтвердит."
        ),
        "wd_pending": "⏳ У вас уже есть нерассмотренная заявка — сначала рассмотрят её.",
        "wd_pending_note": "\n⏳ Заявка #{id} ({amount} ⭐) на рассмотрении.",
        "wd_low": "Недостаточно звёзд — нужно минимум {min} ⭐.",
        "wd_cancelled": "↩️ Отменено.",
        "wd_paid_user": "🎉 Заявка #{id} оплачена — {amount} ⭐ переведены вам!",
        "wd_rejected_user": (
            "😕 Заявка #{id} отклонена. {amount} ⭐ возвращены на ваш баланс в боте."
        ),
        "sug_prompt": (
            "💡 Какую функцию и в каком боте вы предлагаете добавить?\n"
            "Напишите текст полностью:"
        ),
        "sug_thanks": "Спасибо! Ваше предложение принято и передано админу.",
        "btn_top": "🏆 Рейтинг месяца",
        "top_title": "🏆 Рейтинг приглашений за {month} (ТОП-10):",
        "top_empty": (
            "🏆 В этом месяце ещё никто не приглашал друзей — будьте первым!\n"
            "👥 Возьмите свою ссылку в меню «Пригласить друга»."
        ),
        "top_you": "\nВаш результат: {rank}-е место · {n} друзей",
        "top_you_none": (
            "\nВ этом месяце вы ещё никого не пригласили — "
            "присоединяйтесь к рейтингу! 👥"
        ),
        "top_prize": "\n🎁 Приз месяца: {prize}",
        "pl_reading": "📃 Читаю плейлист...",
        "pl_choice": "В этой ссылке есть и видео, и плейлист. Что скачать?",
        "pl_btn_video": "🎬 Только это видео",
        "pl_btn_list": "📃 Весь плейлист",
        "pl_found": "📃 *{title}*\n\nНайдено треков: {n}. Сколько отправить в MP3?",
        "pl_btn_10": "🎵 Первые 10",
        "pl_btn_all": "🎵 Все ({n})",
        "pl_btn_cancel": "❌ Отмена",
        "pl_btn_stop": "⏹ Остановить",
        "pl_progress": "📃 {i}/{n}: {title}",
        "pl_done": "📃 Плейлист готов: ✅ отправлено {ok}{failed}",
        "pl_failed_suffix": " · ⚠️ ошибок: {n}",
        "pl_stopped": "⏹ Остановлено. Отправлено: {ok}.",
        "pl_empty": "😕 В плейлисте не нашлось треков.",
        "pl_expired": "⏳ Этот запрос устарел. Пришлите ссылку заново.",
        "pl_cancelled": "❌ Плейлист отменён.",
        "ring_choose": "✂️ Из какой части песни вырезать рингтон ({sec} сек)?",
        "ring_b": "▶️ С начала",
        "ring_m": "🎯 С середины",
        "ring_e": "🔚 С конца",
        "ring_cutting": "✂️ Вырезаю...",
        "ring_short": "🙂 Эта песня слишком короткая для рингтона.",
        "ring_big": "😕 Файл слишком большой (20 МБ+) — не получилось вырезать.",
        "ring_fail": "✂️ Не получилось вырезать — попробуйте позже.",
        "lang_prompt": "🌐 Tilni tanlang / Выберите язык / Choose a language:",
        "lang_set": "✅ Язык изменён: Русский 🇷🇺",
        # Кнопки
        "btn_share": "📤 Поделиться с другом",
        "btn_recognize": "🎵 Определить песню",
        "btn_lyrics": "📜 Текст песни",
        "btn_ring": "✂️ Рингтон",
        "btn_profile": "👤 Добавить в профиль",
        "profile_howto": ("👤 Чтобы добавить музыку в профиль:\n\n"
                          "1. Долго нажмите на трек (или ⋮ в плеере)\n"
                          "2. Выберите «Добавить в профиль»\n\n"
                          "Музыка появится внизу вашего профиля ✅"),
        "btn_prev": "⬅️ Назад",
        "btn_next": "Вперёд ➡️",
        "btn_google": "🔎 Искать в Google",
        "share_text": "🎵 {title} — скачал(а) через {bot}. Попробуй и ты!",
        "share_text_generic": ("{bot} — бесплатно скачивает видео и музыку "
                               "с YouTube/Instagram 🎬🎵"),
        "group_hint": "👋 Пришлите ссылку — скачаю. Личный чат: {bot}",
        "inform_only_group": "ℹ️ Эта команда работает только в группах.",
        "inform_need_reply": ("↩️ Сначала ответьте (reply) на нужное сообщение, "
                              "затем отправьте /inform_all."),
        "inform_admins_only": "🔒 Эта команда только для админов группы.",
        "inform_nobody": ("🤷 Список участников пока пуст — он будет пополняться "
                          "по мере того, как бот видит сообщения в группе."),
        # Общие статусы/ошибки
        "err_generic": "❌ Ошибка:\n{e}",
        "yt_bot_blocked": ("🚫 YouTube временно не может загрузить это видео.\n"
                           "Пожалуйста, подождите и попробуйте снова."),
        "yt_cookie_warn": ("⚠️ YouTube cookie устарел или не настроен!\n\n"
                           "Загрузка с YouTube не работает. Обновите cookie:\n"
                           "1. Войдите в YouTube в браузере\n"
                           "2. Экспортируйте cookie в cookies.txt\n"
                           "3. В .env: YT_COOKIE_FILE=cookies.txt"),
        "req_expired": "⏳ Этот запрос устарел. Пришлите ссылку заново.",
        "list_expired": "⏳ Этот список устарел. Пришлите ссылку заново.",
        "search_expired": "⏳ Этот список устарел. Отправьте поиск заново.",
        "queue_user": "⏳ У вас уже идёт загрузок: {n} — вы в очереди...",
        "queue_global": "⏳ В очереди... немного подождите.",
        "downloading": "⏳ Скачиваю...",
        "downloading_pfx": "⬇️ Скачиваю",
        "downloading_title": "⬇️ Скачиваю: {title}",
        "sending": "📤 Отправляю...",
        "done": "✅ Готово!",
        "dl_failed": "❌ Не удалось скачать файл.",
        "dl_failed_e": "❌ Не удалось скачать:\n{e}",
        "dl_timeout": "⏱ Загрузка длилась слишком долго и была остановлена.",
        "dl_timeout_quality": ("⏱ Загрузка длилась слишком долго и была "
                               "остановлена.\nПопробуйте ещё раз с более "
                               "низким качеством."),
        "send_error": "❌ Ошибка при отправке:\n{e}",
        "served_from_cache": "⚡ Отправлено из кеша.",
        "unknown": "Неизвестно",
        # YouTube
        "yt_reading_formats": "⏳ Читаю форматы...",
        "yt_no_formats": "❌ Для этого видео не нашлось форматов.",
        "yt_pick_quality": "🎞 *{title}*\n\nВыберите качество:",
        "sent_reading_channel": "✅ Отправлено. 📺 Читаю видео канала...",
        "sent_reading_account": "✅ Отправлено. 📺 Читаю видео аккаунта...",
        "channel_more": ("📺 Другие видео канала *{name}* ({page}/{total}):\n\n"
                         "Выберите видео, чтобы скачать ещё."),
        # Поиск
        "search_searching": "🔎 Ищу песню...",
        "search_error": "❌ Ошибка поиска:\n{e}",
        "search_none": ("😕 Ничего не нашлось.\n"
                        "Попробуйте написать название или текст точнее."),
        "search_results": "🎶 Найденные песни — выберите одну:",
        "song_dl_failed": "❌ Не удалось скачать песню. Попробуйте выбрать другую.",
        "no_link_hint": (
            "🤔 Ссылка не найдена.\n"
            "Пришлите ссылку YouTube, Instagram, TikTok, X (Twitter), Facebook "
            "и других сайтов или прямую ссылку на файл (.mp4 / .mp3 / .pdf ...).\n\n"
            "Или напишите название песни / 1-2 строки из текста — найду. 🎵"
        ),
        # Большие файлы (50 МБ+)
        "big_no_account": (
            "❌ Файл большой ({mb} MB), для его отправки нет подходящего "
            "user-аккаунта.\nВладелец бота может добавить аккаунт через "
            "/addaccount (для файлов 2 ГБ+ нужен Premium)."
        ),
        "big_preparing": "📤 Готовлю большой файл ({mb} MB)...",
        "big_upload_pfx": "📤 Загружаю в канал",
        "big_upload_timeout": ("⏱ Загрузка в канал затянулась и была "
                               "остановлена. Попробуйте ещё раз."),
        "big_failed": "❌ Не удалось отправить большой файл: {err}",
        "big_via_account": "📤 Загружаю через аккаунт... (попытка {attempt})",
        "big_media_preparing": "📤 Готовлю большое медиа...",
        "ig_big_failed": "⚠️ Не отправлено больших медиа: {n}.",
        # Прямые ссылки на файлы
        "file_checking": "⏳ Проверяю файл...",
        "file_open_failed": "❌ Не удалось открыть ссылку:\n{e}",
        "file_too_big": "❌ Файл слишком большой ({mb} MB). Максимум ~{max} MB.",
        # Instagram
        "ig_downloading": "⏳ Скачиваю из Instagram...",
        "ig_no_media": "❌ В этом посте нет медиа, которое можно скачать.",
        "ig_login_needed": (
            "🔒 Чтобы посмотреть этот пост/reel, нужен вход в Instagram.\n"
            "Владелец бота должен создать сессию:\n"
            "python ig_import_session.py --browser firefox\n"
            "(рекомендуется отдельный, не основной IG-аккаунт)."
        ),
        "ig_2fa_wait": ("🔒 Instagram запросил код подтверждения. Владелец "
                        "бота вводит код — подождите немного и пришлите "
                        "ссылку ещё раз."),
        "ig_checkpoint_wait": ("🔒 Instagram запросил проверку безопасности "
                               "(captcha). Владелец бота решает — попробуйте "
                               "чуть позже."),
        "ig_cooldown": ("⏳ Сессия Instagram обновляется. Пришлите ссылку "
                        "снова через ~{sec} сек."),
        "ig_relogin_failed": ("⚠️ Не удалось заново войти в Instagram. "
                              "Владелец бота проверит.\n"
                              "Попробуйте чуть позже."),
        "story_not_found": (
            "⚠️ Эта story не найдена.\n"
            "Stories исчезают через 24 часа — возможно, устарела или удалена.\n"
            "Или аккаунт закрытый (private) — бот его не видит."
        ),
        "ig_rejected": ("⚠️ Instagram отклонил запрос.\n"
                        "Попробуйте чуть позже.{extra}\n\n`{e}`"),
        "ig_rejected_no_login": (
            "\n\nℹ️ Обычно причина — нет входа. Владелец бота должен создать "
            "сессию:\n`python ig_import_session.py --browser firefox`"
        ),
        "ig_rejected_stale": (
            "\n\nℹ️ Вход есть (`{user}`), но сессия устарела или временно "
            "ограничена. Владелец бота должен обновить сессию:\n"
            "`python ig_import_session.py --browser firefox`"
        ),
        "ig_session_broken": (
            "⚠️ Повторный вход в Instagram выполнен, но сессия не работает.\n"
            "Причина: Instagram ограничил программный вход (captcha/checkpoint).\n\n"
            "Решение: владелец бота может управлять сессией на странице "
            "Instagram в админ-панели\nили импортировать сессию из браузера:\n"
            "python ig_import_session.py --browser firefox"
        ),
        "shz_offer": "🎶 Определить песню из этого видео?",
        # Shazam / распознавание песни
        "shz_too_big": ("⚠️ Файл большой ({mb} MB). Для распознавания "
                        "пришлите до {max} MB (или более короткий отрывок)."),
        "shz_recognizing": "🎵 Распознаю песню...",
        "file_get_error": "❌ Ошибка при получении файла:\n{e}",
        "shz_module_missing": ("⚙️ Модуль распознавания песен не установлен.\n"
                               "Владелец бота: `pip install shazamio`"),
        "shz_error": "❌ Ошибка распознавания:\n{e}",
        "shz_not_found": ("😕 Песня не найдена.\n"
                          "Попробуйте отрывок, где музыка громче и меньше шума."),
        "shz_downloading": "🎵 {label}\n⬇️ Скачиваю песню...",
        "shz_view": "Открыть в Shazam",
        "audio_timeout": "⏱ Получение аудио заняло слишком много времени.",
        "audio_error": "❌ Ошибка при получении аудио:\n{e}",
        "audio_none": "❌ Не удалось получить аудио по этой ссылке.",
        # Текст песни / перевод
        "lyr_expired": "⏳ Этот запрос устарел. Пришлите песню заново.",
        "lyr_searching": "📜 Ищу текст песни...",
        "lyr_not_found": "😕 Текст песни не найден.",
        "tr_no_text": "😕 Не нашлось текста для перевода.",
        "tr_translating": "🌐 Перевожу...",
        "tr_error": "❌ Ошибка перевода. Попробуйте позже.",
        "help": (
            "ℹ️ *Все возможности бота*\n\n"
            "*⬇️ Загрузка:*\n"
            "▶️ *YouTube* — пришлите ссылку, выберете качество (видео или MP3).\n"
            "📸 *Instagram* — reel / пост / карусель / stories.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* и 1000+ сайтов.\n"
            "📁 Прямые ссылки на файлы (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "📃 *Плейлист* — пришлите ссылку на YouTube-плейлист, отправлю "
            "подборкой MP3.\n"
            "🐘 *Большие файлы* — видео тяжелее 50 МБ тоже отправляются "
            "(до 2 ГБ).\n\n"
            "*🔎 Поиск:*\n"
            "🎵 *Найти песню* — напишите название или 1-2 строки из текста, "
            "пришлю MP3.\n"
            "🎬 *Найти видео* — нажмите кнопку в меню и напишите название — "
            "найду на YouTube и дам выбрать качество.\n"
            "📸 *Instagram* — напишите username или имя — найду профиль и "
            "покажу список его видео.\n"
            "🎙 *Shazam* — пришлите аудио / голосовое / видео — определю, "
            "что за песня, и пришлю MP3.\n\n"
            "*🎵 Кнопки под песней:*\n"
            "📜 Текст песни (lyrics) и его перевод.\n"
            "✂️ Рингтон — 30-секундный отрывок (начало / середина / конец).\n"
            "⭐ Сохранить в избранное · 📤 Поделиться с другом.\n\n"
            "*📚 Меню:*\n"
            "🔥 *Тренды* — самые скачиваемые песни недели, приходят в один "
            "тап (/trend).\n"
            "🕘 *История* — ваши последние загрузки.\n"
            "⭐ *Избранное* — сохранённые песни.\n"
            "👥 *Пригласить друга* — каждый друг = +1 ⭐, звёзды можно "
            "вывести (/invite).\n"
            "🏆 *Рейтинг месяца* — конкурс на самое число приглашений (/top).\n"
            "🌐 *Язык* — O'zbekcha / Русский / English (/lang).\n\n"
            "*⚡️ Дополнительно:*\n"
            "🔍 Напишите {bot} в любом чате — поиск песен прямо там "
            "(inline-режим).\n"
            "📺 После загрузки видео покажу список других видео этого канала "
            "— следующее качается в один тап."
        ),

        # 💬 Анонимный чат
        "rc_unavailable": "💬 Анонимный чат сейчас недоступен. Попробуйте позже.",
        "rc_ask_gender": "💬 *Анонимный чат*\n\nСначала о вас: ваш пол?",
        "rc_ask_age": "Ваш возраст?",
        "rc_ask_want": "С кем хотите пообщаться?",
        "rc_male": "👨 Мужчина",
        "rc_female": "👩 Женщина",
        "rc_want_m": "👨 Мужчина",
        "rc_want_f": "👩 Женщина",
        "rc_want_any": "🎲 Неважно",
        "rc_cancel": "❌ Отменить",
        "rc_searching": (
            "🔎 Ищу собеседника...\n\n"
            "Сообщу, как только найдётся подходящий человек."
        ),
        "rc_cancelled": "❌ Поиск отменён.",
        "rc_no_match": (
            "😔 Пока не нашлось подходящего собеседника.\n\n"
            "Попробуйте чуть позже — 💬 Анонимный чат."
        ),
        "rc_session_over": (
            "Диалог завершён. Для нового — 💬 Анонимный чат."
        ),
        "rc_menu_back": "Главное меню:",
        "rc_found": "✅ Собеседник найден!",
        "rc_connected": (
            "🎉 *Собеседник найден!*\n\n"
            "Теперь всё, что вы напишете, придёт ему анонимно — "
            "текст, фото, видео, голосовые, стикеры.\n\n"
            "⏭ Следующий — подключиться к другому человеку\n"
            "⏹ Стоп — завершить диалог\n"
            "🚩 Пожаловаться — сообщить о нарушении"
        ),
        "rc_already": "💬 Вы уже в диалоге.",
        "rc_not_in_chat": "Вы сейчас не в диалоге.",
        "rc_stopped": "⏹ Диалог завершён.",
        "rc_partner_left": "👋 Собеседник завершил диалог.",
        "rc_partner_gone": "👋 Сообщение не дошло до собеседника — диалог завершён.",
        "rc_report_ok": (
            "🚩 Жалоба принята и отправлена админам. Диалог завершён."
        ),
        "rc_report_dup": "Жалоба на этот диалог уже отправлена.",
        "rc_banned": (
            "⛔️ Вы временно отстранены от анонимного чата.\n"
            "Срок: до {until}."
        ),
        "rc_you_banned": (
            "⛔️ Из-за нескольких жалоб вы отстранены от анонимного чата "
            "на {hours} ч."
        ),
    },
    "en": {
        "welcome": (
            "Hi! 👋\n\n"
            "I can download media from almost any link:\n\n"
            "▶️ *YouTube* — send a link and pick the quality (video or MP3).\n"
            "📸 *Instagram* — reel / post / carousel / stories link.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* and 1000+ sites.\n"
            "📁 *Direct file links* (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "🎵 *Find a song* — type its name or send an audio/video.\n"
            "🔥 *Trending* — see what everyone is listening to, grab it in one tap.\n\n"
            "You can also use the menu below 👇"
        ),
        "search_hint": (
            "🎵 Type a song name or 1-2 lines of its lyrics — I'll find it.\n\n"
            "Or send a YouTube/Instagram/TikTok link."
        ),
        "vsearch_hint": (
            "🎬 Type a video name — I'll find it on YouTube.\n\n"
            "You'll pick the quality (video or MP3) for the one you choose."
        ),
        "ig_prompt": (
            "📸 Type an Instagram username or name — I'll find the profile "
            "and show its videos.\n\n"
            "A profile link (instagram.com/username) works too."
        ),
        "ig_searching": "🔎 Searching Instagram...",
        "ig_results": "📸 Profiles found — pick one:",
        "ig_none": "😕 No such user found. Try typing the username more precisely.",
        "ig_reading": "📺 Reading @{username}'s videos...",
        "ig_no_videos": (
            "😕 No public videos found on @{username}'s profile "
            "(it may be private 🔒)."
        ),
        "vsearch_searching": "🔎 Searching for videos...",
        "vsearch_results": "🎬 Videos found — pick one:",
        "vsearch_none": (
            "😕 Nothing found.\n"
            "Try typing the video name more precisely."
        ),
        "trend_dl": "⬇️ This song's cache has expired — downloading it again...",
        "trend_pick": (
            "🔥 *Trending* — the most requested across the bot.\n"
            "Which period should I show?"
        ),
        "trend_p_d": "📅 Today",
        "trend_p_w": "🗓 This week",
        "trend_p_m": "📆 This month",
        "trend_p_y": "🎊 This year",
        "trend_p_a": "♾ All Time",
        "trend_t_d": "🔥 Today's trending — most requested:",
        "trend_t_w": "🔥 Weekly trending — most requested:",
        "trend_t_m": "🔥 Monthly trending — most requested:",
        "trend_t_y": "🔥 Yearly trending — most requested:",
        "trend_t_a": "🔥 All Time trending — most requested:",
        "trend_back": "⬅️ Periods",
        "trend_p_empty": (
            "🔥 Nothing here for this period yet.\n"
            "Try another period."
        ),
        "trend_item": "🔥 *{title}*\n👥 requested by {n}",
        "trend_gone": "⌛ This list has expired — open 🔥 Trending again.",
        "history_title": "🕘 Your recent downloads:",
        "history_empty": "🕘 History is empty. Download something and it will appear here.",
        "favs_title": "⭐ Your favorites:",
        "favs_empty": (
            "⭐ Favorites is empty. Tap ⭐ under a downloaded song "
            "to save it here."
        ),
        "fav_added": "⭐ Added to favorites",
        "fav_removed": "Removed from favorites",
        "file_expired": "😕 This file has expired. Please download it again.",
        "invite_text": (
            "👥 *Invite your friends!*\n\n"
            "Your personal link:\n{link}\n\n"
            "You have invited: *{count}*\n\n"
            "The bot is completely free — you get +1 ⭐ for every friend "
            "you invite! 🎉"
        ),
        "ref_new": "🎉 +1 friend! Total invites: {n} · ⭐ balance: {stars}",
        "invite_stars": (
            "⭐ Your stars: *{stars}*\n"
            "Each friend = +1 ⭐."
        ),
        "btn_withdraw": "⭐ Withdraw ({stars} ⭐)",
        "wd_confirm": (
            "⭐ Place a withdrawal order for {amount} stars?\n"
            "The stars arrive as a Telegram gift — you can convert it "
            "into Stars."
        ),
        "wd_gift_sent": (
            "🎁 Order #{id}: you've been sent Telegram gift(s) worth "
            "{sent} ⭐ in total!\n\n"
            "⭐ How to convert to Stars:\n"
            "1️⃣ Open the message with the gift\n"
            "2️⃣ Tap the gift\n"
            "3️⃣ Choose «Convert to Stars»\n\n"
            "You'll receive ~{conv} ⭐ on your account. You can also keep "
            "the gift instead of converting it."
        ),
        "wd_gift_leftover": (
            "\n\nℹ️ {n} ⭐ didn't fit the gift denominations and were "
            "returned to your bot balance."
        ),
        "btn_wd_yes": "✅ Yes, place the order",
        "btn_wd_no": "↩️ Cancel",
        "wd_created": (
            "✅ Order #{id} accepted — {amount} ⭐.\n"
            "We'll let you know once the admin confirms it."
        ),
        "wd_pending": "⏳ You already have a pending order — it will be reviewed first.",
        "wd_pending_note": "\n⏳ Order #{id} ({amount} ⭐) is under review.",
        "wd_low": "Not enough stars — you need at least {min} ⭐.",
        "wd_cancelled": "↩️ Cancelled.",
        "wd_paid_user": "🎉 Order #{id} has been paid — {amount} ⭐ transferred to you!",
        "wd_rejected_user": (
            "😕 Order #{id} was rejected. {amount} ⭐ returned to your bot balance."
        ),
        "sug_prompt": (
            "💡 Which feature would you like added, and to which bot?\n"
            "Write your idea in full:"
        ),
        "sug_thanks": "Thanks! Your suggestion has been received and sent to the admin.",
        "btn_top": "🏆 Monthly leaderboard",
        "top_title": "🏆 Invite leaderboard for {month} (TOP-10):",
        "top_empty": (
            "🏆 Nobody has invited friends this month yet — be the first!\n"
            "👥 Get your link via «Invite a friend» in the menu."
        ),
        "top_you": "\nYour result: place {rank} · {n} friends",
        "top_you_none": (
            "\nYou haven't invited anyone this month yet — "
            "join the leaderboard! 👥"
        ),
        "top_prize": "\n🎁 Prize of the month: {prize}",
        "pl_reading": "📃 Reading the playlist...",
        "pl_choice": "This link has both a video and a playlist. Which one should I download?",
        "pl_btn_video": "🎬 Just this video",
        "pl_btn_list": "📃 The whole playlist",
        "pl_found": "📃 *{title}*\n\nFound {n} tracks. How many should I send as MP3?",
        "pl_btn_10": "🎵 First 10",
        "pl_btn_all": "🎵 All ({n})",
        "pl_btn_cancel": "❌ Cancel",
        "pl_btn_stop": "⏹ Stop",
        "pl_progress": "📃 {i}/{n}: {title}",
        "pl_done": "📃 Playlist finished: ✅ {ok} sent{failed}",
        "pl_failed_suffix": " · ⚠️ {n} failed",
        "pl_stopped": "⏹ Stopped. Sent: {ok}.",
        "pl_empty": "😕 No tracks found in the playlist.",
        "pl_expired": "⏳ This playlist request has expired. Send the link again.",
        "pl_cancelled": "❌ Playlist cancelled.",
        "ring_choose": "✂️ Which part of the song should I cut a {sec}-second ringtone from?",
        "ring_b": "▶️ From the start",
        "ring_m": "🎯 From the middle",
        "ring_e": "🔚 From the end",
        "ring_cutting": "✂️ Cutting...",
        "ring_short": "🙂 This song is too short for a ringtone.",
        "ring_big": "😕 The file is too big (20 MB+) — couldn't cut a ringtone.",
        "ring_fail": "✂️ Couldn't cut it — please try again later.",
        "lang_prompt": "🌐 Tilni tanlang / Выберите язык / Choose a language:",
        "lang_set": "✅ Language changed: English 🇬🇧",
        # Buttons
        "btn_share": "📤 Share with a friend",
        "btn_recognize": "🎵 Identify the song",
        "btn_lyrics": "📜 Lyrics",
        "btn_ring": "✂️ Ringtone",
        "btn_profile": "👤 Add to Profile",
        "profile_howto": ("👤 To add this music to your profile:\n\n"
                          "1. Long-press the track (or ⋮ in the player)\n"
                          "2. Choose “Add to Profile”\n\n"
                          "The song will show at the bottom of your profile ✅"),
        "btn_prev": "⬅️ Previous",
        "btn_next": "Next ➡️",
        "btn_google": "🔎 Search on Google",
        "share_text": "🎵 {title} — downloaded via {bot}. Try it too!",
        "share_text_generic": ("{bot} — downloads videos and music from "
                               "YouTube/Instagram for free 🎬🎵"),
        "group_hint": "👋 Send a link — I'll download it. Private chat: {bot}",
        "inform_only_group": "ℹ️ This command works only in groups.",
        "inform_need_reply": ("↩️ First reply to the message you want to announce, "
                              "then send /inform_all."),
        "inform_admins_only": "🔒 This command is for group admins only.",
        "inform_nobody": ("🤷 The member list is still empty — it fills up as the "
                          "bot sees messages in the group."),
        # Generic statuses/errors
        "err_generic": "❌ Error:\n{e}",
        "yt_bot_blocked": ("🚫 YouTube temporarily can't load this video.\n"
                           "Please wait and try again."),
        "yt_cookie_warn": ("⚠️ YouTube cookie is expired or not configured!\n\n"
                           "YouTube downloads are not working. Update cookie:\n"
                           "1. Sign in to YouTube in your browser\n"
                           "2. Export cookies to cookies.txt\n"
                           "3. In .env: YT_COOKIE_FILE=cookies.txt"),
        "req_expired": "⏳ This request has expired. Send the link again.",
        "list_expired": "⏳ This list has expired. Send the link again.",
        "search_expired": "⏳ This list has expired. Send your search again.",
        "queue_user": "⏳ You already have {n} downloads running — queued...",
        "queue_global": "⏳ In the queue... please wait a bit.",
        "downloading": "⏳ Downloading...",
        "downloading_pfx": "⬇️ Downloading",
        "downloading_title": "⬇️ Downloading: {title}",
        "sending": "📤 Sending...",
        "done": "✅ Done!",
        "dl_failed": "❌ Couldn't download the file.",
        "dl_failed_e": "❌ Couldn't download:\n{e}",
        "dl_timeout": "⏱ The download took too long and was stopped.",
        "dl_timeout_quality": ("⏱ The download took too long and was stopped.\n"
                               "Try again with a lower quality."),
        "send_error": "❌ Error while sending:\n{e}",
        "served_from_cache": "⚡ Sent from cache.",
        "unknown": "Unknown",
        # YouTube flow
        "yt_reading_formats": "⏳ Reading formats...",
        "yt_no_formats": "❌ No formats found for this video.",
        "yt_pick_quality": "🎞 *{title}*\n\nPick a quality:",
        "sent_reading_channel": "✅ Sent. 📺 Reading the channel's videos...",
        "sent_reading_account": "✅ Sent. 📺 Reading the account's videos...",
        "channel_more": ("📺 More videos from *{name}* ({page}/{total}):\n\n"
                         "Pick a video to download another one."),
        # Search
        "search_searching": "🔎 Searching for the song...",
        "search_error": "❌ Search error:\n{e}",
        "search_none": ("😕 Nothing found.\n"
                        "Try typing the song name or lyrics more precisely."),
        "search_results": "🎶 Songs found — pick one:",
        "song_dl_failed": "❌ Couldn't download the song. Try another one.",
        "no_link_hint": (
            "🤔 No link found.\n"
            "Send a YouTube, Instagram, TikTok, X (Twitter), Facebook or other "
            "site link, or a direct file link (.mp4 / .mp3 / .pdf ...).\n\n"
            "Or type a song name / 1-2 lines of its lyrics — I'll find it. 🎵"
        ),
        # Big files (50 MB+)
        "big_no_account": (
            "❌ The file is big ({mb} MB) and there is no suitable "
            "user account to send it.\nThe bot owner can add one with "
            "/addaccount (files over 2 GB need a Premium account)."
        ),
        "big_preparing": "📤 Preparing the big file ({mb} MB)...",
        "big_upload_pfx": "📤 Uploading to the channel",
        "big_upload_timeout": ("⏱ Uploading to the channel took too long and "
                               "was stopped. Please try again."),
        "big_failed": "❌ Couldn't send the big file: {err}",
        "big_via_account": "📤 Uploading via account... (attempt {attempt})",
        "big_media_preparing": "📤 Preparing big media...",
        "ig_big_failed": "⚠️ {n} big media file(s) were not sent.",
        # Direct file links
        "file_checking": "⏳ Checking the file...",
        "file_open_failed": "❌ Couldn't open the link:\n{e}",
        "file_too_big": "❌ The file is too big ({mb} MB). Maximum ~{max} MB.",
        # Instagram
        "ig_downloading": "⏳ Downloading from Instagram...",
        "ig_no_media": "❌ No downloadable media found in this post.",
        "ig_login_needed": (
            "🔒 An Instagram login is required to view this post/reel.\n"
            "The bot owner should create a session:\n"
            "python ig_import_session.py --browser firefox\n"
            "(a separate, non-primary IG account is recommended)."
        ),
        "ig_2fa_wait": ("🔒 Instagram asked for a confirmation code. The bot "
                        "owner is entering it — wait a bit and send the link "
                        "again."),
        "ig_checkpoint_wait": ("🔒 Instagram asked for a security check "
                               "(captcha). The bot owner is resolving it — "
                               "try again a bit later."),
        "ig_cooldown": ("⏳ The Instagram session is being refreshed. "
                        "Send the link again in ~{sec} seconds."),
        "ig_relogin_failed": ("⚠️ Couldn't log back into Instagram. The bot "
                              "owner will check.\n"
                              "Please try again a bit later."),
        "story_not_found": (
            "⚠️ This story wasn't found.\n"
            "Stories disappear after 24 hours — it may have expired or been "
            "deleted.\nOr the account is private — the bot can't see it."
        ),
        "ig_rejected": ("⚠️ Instagram rejected the request.\n"
                        "Please try again a bit later.{extra}\n\n`{e}`"),
        "ig_rejected_no_login": (
            "\n\nℹ️ The usual cause is a missing login. The bot owner should "
            "create a session:\n`python ig_import_session.py --browser firefox`"
        ),
        "ig_rejected_stale": (
            "\n\nℹ️ Logged in as `{user}`, but the session has expired or is "
            "temporarily limited. The bot owner should refresh it:\n"
            "`python ig_import_session.py --browser firefox`"
        ),
        "ig_session_broken": (
            "⚠️ Logged back into Instagram, but the session doesn't work.\n"
            "Reason: Instagram restricted programmatic login "
            "(captcha/checkpoint).\n\n"
            "Fix: the bot owner can manage the session on the Instagram page "
            "of the admin panel\nor import a session from a browser:\n"
            "python ig_import_session.py --browser firefox"
        ),
        "shz_offer": "🎶 Should I identify the song in this video?",
        # Shazam / song identification
        "shz_too_big": ("⚠️ The file is big ({mb} MB). For song "
                        "identification send up to {max} MB "
                        "(or a shorter clip)."),
        "shz_recognizing": "🎵 Identifying the song...",
        "file_get_error": "❌ Error while fetching the file:\n{e}",
        "shz_module_missing": ("⚙️ The song identification module is not "
                               "installed.\nBot owner: `pip install shazamio`"),
        "shz_error": "❌ Identification error:\n{e}",
        "shz_not_found": ("😕 Song not found.\n"
                          "Try a clip where the music is louder and there is "
                          "less noise."),
        "shz_downloading": "🎵 {label}\n⬇️ Downloading the song...",
        "shz_view": "View on Shazam",
        "audio_timeout": "⏱ Fetching the audio took too long.",
        "audio_error": "❌ Error while fetching the audio:\n{e}",
        "audio_none": "❌ Couldn't get audio from this link.",
        # Lyrics / translation
        "lyr_expired": "⏳ This request has expired. Send the song again.",
        "lyr_searching": "📜 Searching for the lyrics...",
        "lyr_not_found": "😕 Lyrics not found.",
        "tr_no_text": "😕 No text found to translate.",
        "tr_translating": "🌐 Translating...",
        "tr_error": "❌ Translation error. Please try again later.",
        "help": (
            "ℹ️ *Everything the bot can do*\n\n"
            "*⬇️ Downloading:*\n"
            "▶️ *YouTube* — send a link, pick the quality (video or MP3).\n"
            "📸 *Instagram* — reel / post / carousel / stories.\n"
            "🌐 *TikTok, X (Twitter), Facebook, Vimeo, SoundCloud* and 1000+ sites.\n"
            "📁 Direct file links (.mp4 / .mp3 / .pdf / .zip ...).\n"
            "📃 *Playlist* — send a YouTube playlist link, I'll deliver it "
            "as a set of MP3s.\n"
            "🐘 *Big files* — videos over 50 MB are delivered too "
            "(up to 2 GB).\n\n"
            "*🔎 Search:*\n"
            "🎵 *Find a song* — type its name or 1-2 lines of lyrics, "
            "I'll send the MP3.\n"
            "🎬 *Find a video* — tap the menu button and type a name — "
            "I'll find it on YouTube and let you pick the quality.\n"
            "📸 *Instagram* — type a username or name — I'll find the "
            "profile and list its videos.\n"
            "🎙 *Shazam* — send an audio / voice / video — I'll identify "
            "the song and send the MP3.\n\n"
            "*🎵 Buttons under a song:*\n"
            "📜 Lyrics and their translation.\n"
            "✂️ Ringtone — a 30-second clip (start / middle / end).\n"
            "⭐ Save to favorites · 📤 Share with a friend.\n\n"
            "*📚 Menu:*\n"
            "🔥 *Trending* — the week's most downloaded songs, one tap away "
            "(/trend).\n"
            "🕘 *History* — your recent downloads.\n"
            "⭐ *Favorites* — your saved songs.\n"
            "👥 *Invite a friend* — every friend = +1 ⭐, collect and "
            "withdraw them (/invite).\n"
            "🏆 *Monthly leaderboard* — contest for the most invites (/top).\n"
            "🌐 *Language* — O'zbekcha / Русский / English (/lang).\n\n"
            "*⚡️ Extras:*\n"
            "🔍 Type {bot} in any chat to search for songs right there "
            "(inline mode).\n"
            "📺 After a video downloads, I'll show a list of that channel's "
            "other videos — grab the next one in a single tap."
        ),

        # 💬 Anonymous chat
        "rc_unavailable": "💬 Anonymous chat is unavailable right now. Try again later.",
        "rc_ask_gender": "💬 *Anonymous chat*\n\nFirst, about you: your gender?",
        "rc_ask_age": "Which age range are you in?",
        "rc_ask_want": "Who would you like to chat with?",
        "rc_male": "👨 Male",
        "rc_female": "👩 Female",
        "rc_want_m": "👨 Male",
        "rc_want_f": "👩 Female",
        "rc_want_any": "🎲 Anyone",
        "rc_cancel": "❌ Cancel",
        "rc_searching": (
            "🔎 Looking for a partner...\n\n"
            "I'll let you know as soon as someone matching shows up."
        ),
        "rc_cancelled": "❌ Search cancelled.",
        "rc_no_match": (
            "😔 No suitable partner found right now.\n\n"
            "Try again in a bit — 💬 Anonymous chat."
        ),
        "rc_session_over": (
            "The chat has ended. For a new one — 💬 Anonymous chat."
        ),
        "rc_menu_back": "Main menu:",
        "rc_found": "✅ Partner found!",
        "rc_connected": (
            "🎉 *Partner found!*\n\n"
            "Everything you send now reaches them anonymously — "
            "text, photos, video, voice messages, stickers.\n\n"
            "⏭ Next — connect to someone else\n"
            "⏹ Stop — end the chat\n"
            "🚩 Report — flag a rule violation"
        ),
        "rc_already": "💬 You're already in a chat.",
        "rc_not_in_chat": "You're not in a chat right now.",
        "rc_stopped": "⏹ Chat ended.",
        "rc_partner_left": "👋 Your partner ended the chat.",
        "rc_partner_gone": "👋 The message didn't reach your partner — chat ended.",
        "rc_report_ok": (
            "🚩 Your report was received and sent to the admins. Chat ended."
        ),
        "rc_report_dup": "You've already reported this chat.",
        "rc_banned": (
            "⛔️ You're temporarily suspended from anonymous chat.\n"
            "Until: {until}."
        ),
        "rc_you_banned": (
            "⛔️ Multiple reports have suspended you from anonymous chat "
            "for {hours} hours."
        ),
    },
}
