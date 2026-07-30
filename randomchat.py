"""💬 Anonim random chat — foydalanuvchilarni bir-biriga ulaydi.

Oqim:
    menyu tugmasi -> (birinchi marta: jins/yosh so'raladi) -> kim bilan?
    -> navbat -> juftlik topildi -> xabarlar `copy_message` bilan uzatiladi
    -> ⏭ keyingisi / ⏹ to'xtatish / 🚩 shikoyat

Xabar uzatish `copy_message` orqali: forward emas, shuning uchun kim
yuborgani ko'rinmaydi (anonimlik shu yerda ta'minlanadi). Har qanday tur
qo'llab-quvvatlanadi — matn, foto, video, ovoz, stiker, fayl.

Handlerlar `register_chat_handlers(app)` orqali ro'yxatga olinadi. Uzatuvchi
handler `handle_media`/`handle_link`dan OLDIN turishi SHART, aks holda
suhbatdagi userning ovozli xabari Shazam'ga, matni esa qo'shiq qidiruviga
ketib qoladi.
"""

import asyncio
import os

from telegram import (InlineKeyboardButton, InlineKeyboardMarkup,
                      ReplyKeyboardMarkup, Update)
from telegram.constants import ChatType
from telegram.ext import (CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

import i18n
from chat_store import (AUTOBAN_HOURS, AUTOBAN_REPORTS, get_chat_store,
                        is_chatting)
from i18n import get_lang, t


# Navbatda shuncha soniya kutgandan keyin qidiruv to'xtatiladi.
QUEUE_TIMEOUT_SEC = 180

# user_id -> asyncio.Task — navbat kutish taymerlari.
# JobQueue ishlatilmaydi: `apscheduler` o'rnatilmagan, ya'ni `app.job_queue`
# None bo'ladi. Oddiy task yetarli va yangi bog'liqlik talab qilmaydi.
_queue_timeouts = {}


# --------------------------------------------------------------------------- #
# Klaviaturalar
# --------------------------------------------------------------------------- #

def chat_keyboard(lang):
    """Suhbat davomidagi pastki menyu (asosiy menyuni vaqtincha almashtiradi)."""
    return ReplyKeyboardMarkup(i18n.chat_menu_labels(lang),
                               resize_keyboard=True, is_persistent=True)


def _gender_kb(lang):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(t(lang, "rc_male"), callback_data="rc|sex|m"),
        InlineKeyboardButton(t(lang, "rc_female"), callback_data="rc|sex|f"),
    ]])


def _age_kb():
    rows, row = [], []
    for age in ("<18", "18-24", "25-34", "35+"):
        row.append(InlineKeyboardButton(age, callback_data=f"rc|age|{age}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)


def _want_kb(lang):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(lang, "rc_want_m"), callback_data="rc|find|m"),
         InlineKeyboardButton(t(lang, "rc_want_f"), callback_data="rc|find|f")],
        [InlineKeyboardButton(t(lang, "rc_want_any"),
                              callback_data="rc|find|any")],
    ])


def _cancel_kb(lang):
    return InlineKeyboardMarkup([[InlineKeyboardButton(
        t(lang, "rc_cancel"), callback_data="rc|cancel")]])


# --------------------------------------------------------------------------- #
# Kirish nuqtasi
# --------------------------------------------------------------------------- #

async def chat_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«💬 Anonim chat» menyu tugmasi va /chat buyrug'i."""
    message = update.effective_message
    user = update.effective_user
    lang = get_lang(user.id)
    store = get_chat_store()
    if not store:
        await message.reply_text(t(lang, "rc_unavailable"))
        return

    if store.partner_of(user.id):
        await message.reply_text(t(lang, "rc_already"),
                                 reply_markup=chat_keyboard(lang))
        return

    until = store.ban_until(user.id)
    if until:
        await message.reply_text(
            t(lang, "rc_banned", until=until.strftime("%d.%m.%Y %H:%M")))
        return

    if store.in_queue(user.id):
        await message.reply_text(t(lang, "rc_searching"),
                                 reply_markup=_cancel_kb(lang))
        return

    gender, age = store.get_profile(user.id)
    if not gender:
        await message.reply_text(t(lang, "rc_ask_gender"),
                                 reply_markup=_gender_kb(lang),
                                 parse_mode="Markdown")
        return
    if not age:
        await message.reply_text(t(lang, "rc_ask_age"),
                                 reply_markup=_age_kb())
        return

    await message.reply_text(t(lang, "rc_ask_want"), reply_markup=_want_kb(lang))


async def handle_profile_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """rc|sex|<m|f> va rc|age|<oraliq> — profilni to'ldirish."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    await query.answer()
    if not store:
        return

    _, kind, value = query.data.split("|", 2)
    if kind == "sex":
        store.set_gender(user_id, value)
        _, age = store.get_profile(user_id)
        if not age:
            await query.message.edit_text(t(lang, "rc_ask_age"),
                                          reply_markup=_age_kb())
            return
    else:
        store.set_age(user_id, value)

    await query.message.edit_text(t(lang, "rc_ask_want"),
                                  reply_markup=_want_kb(lang))


# --------------------------------------------------------------------------- #
# Qidiruv va juftlashtirish
# --------------------------------------------------------------------------- #

async def handle_find_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """rc|find|<m|f|any> — navbatga qo'shilish yoki darrov juftlik topish."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    await query.answer()
    if not store:
        return

    if store.partner_of(user_id):
        await query.message.edit_text(t(lang, "rc_already"))
        return

    until = store.ban_until(user_id)
    if until:
        await query.message.edit_text(
            t(lang, "rc_banned", until=until.strftime("%d.%m.%Y %H:%M")))
        return

    want = query.data.split("|")[2]
    gender, age = store.get_profile(user_id)
    if not gender:
        await query.message.edit_text(t(lang, "rc_ask_gender"),
                                      reply_markup=_gender_kb(lang),
                                      parse_mode="Markdown")
        return
    if not age:
        await query.message.edit_text(t(lang, "rc_ask_age"),
                                      reply_markup=_age_kb())
        return

    match = store.find_or_enqueue(user_id, gender, age, want, lang)
    if not match:
        _arm_queue_timeout(context, user_id, lang)
        await query.message.edit_text(t(lang, "rc_searching"),
                                      reply_markup=_cancel_kb(lang))
        return

    partner_id, _session_id = match
    # Juftlik topildi — ikkala tomonning kutish taymeri endi keraksiz.
    _cancel_queue_timeout(user_id)
    _cancel_queue_timeout(partner_id)

    await query.message.edit_text(t(lang, "rc_found"))
    p_lang = get_lang(partner_id)
    ok_self = await _announce(context, user_id, lang)
    ok_partner = await _announce(context, partner_id, p_lang)

    # Bir tomon botni bloklagan bo'lsa — sessiyani yarim ochiq qoldirmaymiz,
    # aks holda ikkinchisi hech qachon kelmaydigan javobni kutib o'tiraveradi.
    if not (ok_self and ok_partner):
        alive, alive_lang = ((user_id, lang) if ok_self
                             else (partner_id, p_lang))
        await _stop_chat(context, alive, alive_lang, notify_partner=False)
        try:
            await context.bot.send_message(
                alive, t(alive_lang, "rc_partner_gone"),
                reply_markup=_main_menu_keyboard(alive_lang))
        except Exception:
            pass


async def _announce(context, user_id, lang):
    """Juftlik topilganini xabar qiladi. Yetib borgani — bool."""
    try:
        await context.bot.send_message(
            user_id, t(lang, "rc_connected"), reply_markup=chat_keyboard(lang),
            parse_mode="Markdown")
        return True
    except Exception:
        return False  # user botni bloklagan bo'lishi mumkin


# --------------------------------------------------------------------------- #
# Navbatda kutish taymeri
# --------------------------------------------------------------------------- #

def _cancel_queue_timeout(user_id):
    task = _queue_timeouts.pop(user_id, None)
    if task and not task.done():
        task.cancel()


def _arm_queue_timeout(context, user_id, lang):
    """QUEUE_TIMEOUT_SEC dan keyin navbatdan chiqarib, xabar beradi.

    Eski taymer bekor qilinadi — user qayta-qayta qidirsa ikkita task
    qolib ketmasligi kerak.
    """
    _cancel_queue_timeout(user_id)

    async def _wait():
        try:
            await asyncio.sleep(QUEUE_TIMEOUT_SEC)
        except asyncio.CancelledError:
            return
        store = get_chat_store()
        # Shu orada juftlik topilgan bo'lsa — tegmaymiz.
        if not store or store.partner_of(user_id) or not store.in_queue(user_id):
            return
        store.leave_queue(user_id)
        try:
            await context.bot.send_message(
                user_id, t(lang, "rc_no_match"),
                reply_markup=_main_menu_keyboard(lang))
        except Exception:
            pass

    _queue_timeouts[user_id] = asyncio.create_task(_wait())


async def handle_cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """rc|cancel — navbatdan chiqish."""
    query = update.callback_query
    user_id = query.from_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    await query.answer()
    _cancel_queue_timeout(user_id)
    if store:
        store.leave_queue(user_id)
    await query.message.edit_text(t(lang, "rc_cancelled"))
    try:
        await context.bot.send_message(
            user_id, t(lang, "rc_menu_back"),
            reply_markup=_main_menu_keyboard(lang))
    except Exception:
        pass


def _main_menu_keyboard(lang):
    # bot.py bilan aylanma import bo'lmasligi uchun shu yerda quramiz.
    return ReplyKeyboardMarkup(i18n.menu_labels(lang),
                               resize_keyboard=True, is_persistent=True)


# --------------------------------------------------------------------------- #
# Suhbatni tugatish
# --------------------------------------------------------------------------- #

async def _stop_chat(context, user_id, lang, notify_partner=True):
    """Suhbatni yopadi va suhbatdoshga xabar beradi. Suhbatdosh ID yoki None."""
    store = get_chat_store()
    if not store:
        return None
    partner_id = store.end_session(user_id)
    if partner_id and notify_partner:
        p_lang = get_lang(partner_id)
        try:
            await context.bot.send_message(
                partner_id, t(p_lang, "rc_partner_left"),
                reply_markup=_main_menu_keyboard(p_lang))
        except Exception:
            pass
    return partner_id


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/stop — suhbatni yoki qidiruvni to'xtatish."""
    user_id = update.effective_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    _cancel_queue_timeout(user_id)
    if store:
        store.leave_queue(user_id)
    partner_id = await _stop_chat(context, user_id, lang)
    key = "rc_stopped" if partner_id else "rc_not_in_chat"
    await update.effective_message.reply_text(
        t(lang, key), reply_markup=_main_menu_keyboard(lang))


async def next_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/next — joriy suhbatni yopib, darhol yangi suhbatdosh qidirish."""
    user_id = update.effective_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    if not store:
        return
    await _stop_chat(context, user_id, lang)

    # Ban tekshiruvi — `chat_entry`/`handle_find_cb` dagi kabi. Bo'lmasa
    # banlangan user /next orqali afzallik oqimiga qaytib kiraveradi.
    until = store.ban_until(user_id)
    if until:
        await update.effective_message.reply_text(
            t(lang, "rc_banned", until=until.strftime("%d.%m.%Y %H:%M")),
            reply_markup=_main_menu_keyboard(lang))
        return

    gender, age = store.get_profile(user_id)
    if not gender:
        await update.effective_message.reply_text(
            t(lang, "rc_ask_gender"), reply_markup=_gender_kb(lang),
            parse_mode="Markdown")
        return
    if not age:
        await update.effective_message.reply_text(
            t(lang, "rc_ask_age"), reply_markup=_age_kb())
        return
    await update.effective_message.reply_text(
        t(lang, "rc_ask_want"), reply_markup=_want_kb(lang))


# --------------------------------------------------------------------------- #
# Shikoyat
# --------------------------------------------------------------------------- #

async def _report(context, update, user_id, lang):
    store = get_chat_store()
    if not store:
        await update.effective_message.reply_text(t(lang, "rc_unavailable"))
        return
    session_id = store.session_of(user_id)
    partner_id = store.partner_of(user_id)
    if not partner_id:
        await update.effective_message.reply_text(t(lang, "rc_not_in_chat"))
        return

    written, total = store.add_report(session_id, user_id, partner_id)
    if not written:
        await update.effective_message.reply_text(t(lang, "rc_report_dup"))
        return

    # Shikoyat qilingandan keyin suhbat darrov yopiladi — jabrlanuvchi
    # yozishmani davom ettirishga majbur bo'lmasligi kerak.
    await _stop_chat(context, user_id, lang)
    await update.effective_message.reply_text(
        t(lang, "rc_report_ok"), reply_markup=_main_menu_keyboard(lang))

    banned = False
    if total >= AUTOBAN_REPORTS:
        store.ban(partner_id, AUTOBAN_HOURS, "auto: reports")
        banned = True
        p_lang = get_lang(partner_id)
        try:
            await context.bot.send_message(
                partner_id, t(p_lang, "rc_you_banned", hours=AUTOBAN_HOURS))
        except Exception:
            pass



# --------------------------------------------------------------------------- #
# Xabarlarni uzatish
# --------------------------------------------------------------------------- #

class _InChatFilter(filters.MessageFilter):
    """Faqat faol anonim suhbatdagi private xabarlarni ushlaydi.

    Tekshiruv xotira keshidan (`is_chatting`) — har bir kelgan xabarda
    DB'ga tushmaydi. Buyruqlar chetlab o'tiladi: /stop, /next kabilar
    o'z handlerlariga tushishi kerak.
    """

    def filter(self, message):
        user = message.from_user
        if not user or message.chat.type != ChatType.PRIVATE:
            return False
        if message.text and message.text.startswith("/"):
            return False
        return is_chatting(user.id)


IN_CHAT = _InChatFilter()


async def relay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Suhbatdagi har qanday xabarni juftga anonim uzatadi."""
    message = update.effective_message
    user_id = update.effective_user.id
    lang = get_lang(user_id)
    store = get_chat_store()
    if not store:
        return

    # Suhbat klaviaturasi tugmalari — uzatilmaydi, amalga aylanadi.
    action = i18n.CHAT_ACTIONS.get((message.text or "").strip())
    if action == "stop":
        await stop_cmd(update, context)
        return
    if action == "next":
        await next_cmd(update, context)
        return
    if action == "report":
        await _report(context, update, user_id, lang)
        return

    partner_id = store.partner_of(user_id)
    if not partner_id:
        return

    try:
        await context.bot.copy_message(
            chat_id=partner_id,
            from_chat_id=message.chat_id,
            message_id=message.message_id,
        )
        store.bump_msgs(store.session_of(user_id))
    except Exception:
        # Suhbatdosh botni bloklagan/o'chirgan — suhbatni yopamiz.
        await _stop_chat(context, user_id, lang, notify_partner=False)
        await message.reply_text(t(lang, "rc_partner_gone"),
                                 reply_markup=_main_menu_keyboard(lang))


async def chat_label_fallback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Suhbat tugagach ekranda qolib ketgan chat klaviaturasi tugmalari.

    Bu yerga faqat suhbatda BO'LMAGAN user tushadi — suhbatdagisini `IN_CHAT`
    oldinroq ushlab qoladi. Bo'lmasa bu tugmalar `handle_link` ga tushib
    qo'shiq qidiruviga aylanardi (masalan bot restartdan keyin: `load_active()`
    hamma sessiyani yopadi, klaviatura esa userda qolaveradi).
    """
    message = update.effective_message
    lang = get_lang(update.effective_user.id)
    action = i18n.CHAT_ACTIONS.get((message.text or "").strip())
    if action == "next":
        await chat_entry(update, context)
        return
    await message.reply_text(t(lang, "rc_session_over"),
                             reply_markup=_main_menu_keyboard(lang))


# --------------------------------------------------------------------------- #
# Ro'yxatga olish
# --------------------------------------------------------------------------- #

def register_chat_handlers(app):
    """Anonim chat handlerlari.

    MUHIM: `relay` boshqa MessageHandler'lardan (handle_media, menyu,
    handle_link) OLDIN ro'yxatga olinadi — suhbatdagi xabar yuklab olish
    oqimlariga tushib ketmasligi uchun.
    """
    app.add_handler(MessageHandler(IN_CHAT, relay))
    # Suhbatdan keyin qolib ketgan chat klaviaturasi — `handle_link`dan oldin
    # ushlanishi shart, aks holda tugma qo'shiq qidiruviga aylanadi.
    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE & filters.Text(i18n.ALL_CHAT_LABELS),
        chat_label_fallback,
    ))
    app.add_handler(CommandHandler("chat", chat_entry))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("next", next_cmd))
    app.add_handler(CallbackQueryHandler(handle_profile_cb,
                                         pattern=r"^rc\|(sex|age)\|"))
    app.add_handler(CallbackQueryHandler(handle_find_cb, pattern=r"^rc\|find\|"))
    app.add_handler(CallbackQueryHandler(handle_cancel_cb,
                                         pattern=r"^rc\|cancel$"))

    # Restartdan keyin osilib qolgan sessiya/navbatlarni tozalaymiz.
    store = get_chat_store()
    if store:
        store.load_active()
