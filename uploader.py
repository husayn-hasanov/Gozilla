"""User-account (MTProto) orqali katta fayllarni yetkazib berish.

G'oya: Bot API faqat 50 MB yuklay oladi, lekin TAYYOR (Telegram serverida bor)
xabarni istalgan hajmda forward/copy qila oladi. Shuning uchun:

  1. Pool'dan akkaunt tanlanadi (>2 GB bo'lsa faqat Premium) — navbat bilan,
     ban xavfini tarqatish uchun.
  2. O'sha akkaunt faylni O'ZINING private kanaliga yuklaydi (2 GB / Premium 4 GB).
  3. Bot kanaldan end-userga copy_message qiladi (manba ko'rinmaydi).
  4. FloodWait tushsa, akkaunt belgilab qo'yiladi va boshqasiga o'tiladi.

Akkaunt qo'shilganda `setup_storage_channel_from_session` o'sha akkaunt uchun
private kanal ochib, botni admin qiladi.
"""

import asyncio
import os
import uuid

from pyrogram import Client
from pyrogram.errors import FloodWait
from pyrogram.types import ChatPrivileges

API_ID = int(os.getenv("API_ID") or "0")
API_HASH = os.getenv("API_HASH", "")
# Bitta klient ichida nechta parallel transmissiya (kurigram) — katta fayl
# bo'laklari shu qadar parallel ketadi.
UPLOAD_CONCURRENCY = int(os.getenv("UPLOAD_CONCURRENCY") or "4")

STORAGE_TITLE = "Gozilla storage"


def _client(session_string: str, name: str = None) -> Client:
    """Saqlangan session string'dan Pyrogram klienti quradi."""
    return Client(
        name=name or f"acc_{uuid.uuid4().hex}",
        api_id=API_ID,
        api_hash=API_HASH,
        session_string=session_string,
        in_memory=True,
        no_updates=True,
        max_concurrent_transmissions=UPLOAD_CONCURRENCY,
        sleep_threshold=30,  # <=30s FloodWait'ni klient o'zi kutib qayta uradi
    )


# --------------------------------------------------------------------------- #
# Warm pool — akkaunt klientlarini "jonli" ushlab turadi (har safar qayta
# ulanmaslik uchun). Bot ishga tushganda warm_all() bilan isitiladi.
# --------------------------------------------------------------------------- #

class WarmPool:
    def __init__(self):
        self._clients = {}   # user_id -> Client
        self._status = {}    # user_id -> "warm" | "down: <xato>"
        self._lock = asyncio.Lock()

    async def get(self, user_id, session, channel_id=None):
        """Akkaunt uchun ulangan (jonli) klient qaytaradi; kerak bo'lsa ishga tushiradi."""
        app = self._clients.get(user_id)
        if app is not None and app.is_connected:
            return app
        async with self._lock:
            # Lock ichida qayta tekshiramiz (poyga bo'lmasligi uchun).
            app = self._clients.get(user_id)
            if app is not None and app.is_connected:
                return app
            app = _client(session, name=f"acc_{user_id}")
            await app.start()
            if channel_id:
                try:
                    await _ensure_peer(app, channel_id)
                except Exception:
                    pass
            self._clients[user_id] = app
            self._status[user_id] = "warm"
            return app

    async def drop(self, user_id):
        """Nosoz klientni pooldan chiqaradi (keyingi safar qayta ulanadi)."""
        app = self._clients.pop(user_id, None)
        self._status[user_id] = "down"
        if app is not None:
            try:
                await app.stop()
            except Exception:
                pass

    async def warm_all(self, store):
        """Barcha faol akkauntlarni oldindan isitadi (ulaydi + kanal peer'ini keshlaydi)."""
        for a in store.list():
            if not a["active"]:
                continue
            uid = a["user_id"]
            session = store.get_session(uid)
            channel_id = store.get_channel(uid)
            try:
                await self.get(uid, session, channel_id)
            except Exception as e:
                self._status[uid] = f"down: {e}"

    async def close_all(self):
        for uid in list(self._clients):
            app = self._clients.pop(uid, None)
            if app is not None:
                try:
                    await app.stop()
                except Exception:
                    pass

    def is_warm(self, user_id) -> bool:
        app = self._clients.get(user_id)
        return bool(app is not None and app.is_connected)

    def status(self, user_id):
        return self._status.get(user_id)


POOL = WarmPool()


async def setup_storage_channel(app: Client, bot_username: str) -> int:
    """Akkaunt uchun private kanal ochadi va botni admin qiladi.

    Qaytaradi: kanalning -100... ko'rinishidagi ID'si.
    """
    chat = await app.create_channel(STORAGE_TITLE)
    channel_id = chat.id
    # Botni a'zo qilamiz (ba'zan to'g'ridan-to'g'ri promote ham yetadi).
    try:
        await app.add_chat_members(channel_id, bot_username)
    except Exception:
        pass
    # Bot kanaldan xabar o'qishi/forward qilishi uchun admin bo'lishi shart.
    await app.promote_chat_member(
        channel_id,
        bot_username,
        privileges=ChatPrivileges(
            can_post_messages=True,
            can_edit_messages=True,
            can_delete_messages=True,
            can_invite_users=True,
        ),
    )
    return channel_id


async def setup_storage_channel_from_session(session_string: str, bot_username: str) -> int:
    """Session'dan klient ochib, storage kanalini sozlaydi va ID qaytaradi."""
    app = _client(session_string)
    try:
        await app.start()
        return await setup_storage_channel(app, bot_username)
    finally:
        try:
            await app.stop()
        except Exception:
            pass


async def _ensure_peer(app, channel_id):
    """Fresh klient peer-keshini to'ldiradi (access_hash ni topadi).

    Session string peer-keshni saqlamaydi, shuning uchun id bo'yicha to'g'ridan-
    to'g'ri yuborishda 'Peer id invalid' chiqadi. Dialoglarni bir marta o'qib,
    kanal peer'ini keshga olamiz.
    """
    try:
        return await app.resolve_peer(channel_id)
    except Exception:
        pass
    async for _ in app.get_dialogs():
        pass
    return await app.resolve_peer(channel_id)


async def list_group_members(store, chat_id, username=None, invite_link=None,
                             max_tries=2):
    """Guruh a'zolarini user-akkaunt (MTProto) orqali oladi.

    Bot API guruh a'zolari ro'yxatini bermaydi — user-akkaunt esa oladi.
    Kirish tartibi: akkaunt guruhni taniydimi -> public username -> private
    bo'lsa invite_link orqali vaqtincha qo'shilib, o'qib bo'lgach chiqib ketadi.

    Qaytaradi: ([(user_id, name)], None) yoki ([], xato_matni).
    Botlar va o'chirilgan akkauntlar ro'yxatga kirmaydi.
    """
    from pyrogram.errors import UserAlreadyParticipant
    from pyrogram.enums import ChatMemberStatus

    tried = set()
    last_err = None
    for _ in range(max_tries):
        # Doim BITTA (deterministik) akkaunt ishlatiladi — guruhga har safar
        # boshqa-boshqa akkauntlar kirib-chiqmasligi uchun.
        account_id = store.pick_scout(exclude=tried)
        if account_id is None:
            break
        tried.add(account_id)
        session = store.get_session(account_id)
        if not session:
            continue
        try:
            app = await POOL.get(account_id, session)
            chat = None
            joined = False
            try:
                chat = await app.get_chat(chat_id)
            except Exception:
                pass
            if chat is None and username:
                try:
                    chat = await app.get_chat(username)
                except Exception:
                    pass
            if chat is None and invite_link:
                try:
                    chat = await app.join_chat(invite_link)
                    joined = True
                except UserAlreadyParticipant:
                    # Oldingi chaqiruvdan qolib ketgan a'zo — baribir oxirida
                    # chiqib ketishi kerak.
                    chat = await app.get_chat(chat_id)
                    joined = True
            if chat is None:
                last_err = "akkaunt guruhga kira olmadi"
                continue

            me_id = None
            try:
                me_id = (await app.get_me()).id
            except Exception:
                pass
            members = []
            me_status = None
            try:
                async for m in app.get_chat_members(chat.id):
                    u = m.user
                    if u and me_id and u.id == me_id:
                        me_status = m.status
                    if u and not u.is_bot and not u.is_deleted:
                        name = " ".join(
                            x for x in (u.first_name, u.last_name) if x)
                        members.append((u.id, name or (u.username or "")))
            finally:
                # Akkaunt guruhda AVVALDAN admin/owner bo'lsa — bu uning
                # haqiqiy guruhi, chiqarmaymiz.
                privileged = me_status in (ChatMemberStatus.OWNER,
                                           ChatMemberStatus.ADMINISTRATOR)
                # Aks holda faqat o'qish uchun kirgan — qolib ketmasin.
                # `joined` bo'lmasa ham a'zolar orasida o'zi chiqib qolsa
                # (masalan oldingi urinishda leave o'xshamagan) — chiqamiz.
                in_group = joined or (me_id and any(uid == me_id
                                                    for uid, _ in members))
                if in_group and not privileged:
                    try:
                        await app.leave_chat(chat.id)
                    except Exception:
                        pass
            if me_id and not privileged:
                # Xizmat akkauntining o'zi teg-ro'yxatiga tushmasin
                # (admin/owner bo'lsa — haqiqiy a'zo, ro'yxatda qoladi).
                members = [(uid, n) for uid, n in members if uid != me_id]
            store.mark_used(account_id)
            return members, None
        except FloodWait as e:
            store.mark_flood(account_id, int(e.value))
            last_err = f"FloodWait {e.value}s"
            continue
        except Exception as e:
            last_err = str(e)
            continue
    return [], last_err or "mos akkaunt topilmadi"


async def send_stars_gift(store, user_id, username, amount, text=None,
                          max_tries=3):
    """Withdraw: userga jami `amount` ⭐ gacha qiymatdagi Telegram gift(lar) yuboradi.

    Akkaunt tanlash: stars_balance >= amount bo'lgan faol akkaunt (admin panelda
    kiritilgan balans). Gift tanlash: oddiy (limitsiz, premium bo'lmagan)
    giftlardan greedy kombinatsiya — nominallar amount'ga to'liq tushmasa,
    yetmagan qoldiqni chaqiruvchi user balansiga qaytaradi.

    Qaytaradi: (sent, conv, account_id, err)
      sent — yuborilgan giftlarning ⭐ nominali yig'indisi (0 = muvaffaqiyatsiz),
      conv — user konvertatsiya qilsa oladigan taxminiy ⭐ (convert_star_count),
      err  — oxirgi xato matni (sent > 0 bo'lsa ham qisman xato bo'lishi mumkin).
    """
    tried = set()
    last_err = None
    for _ in range(max_tries):
        account_id = store.pick_gifter(amount, exclude=tried)
        if account_id is None:
            break
        tried.add(account_id)
        session = store.get_session(account_id)
        if not session:
            continue
        try:
            app = await POOL.get(account_id, session)

            # Qabul qiluvchini topamiz: id keshda bo'lmasa — username orqali.
            target = None
            try:
                await app.resolve_peer(user_id)
                target = user_id
            except Exception:
                if username:
                    try:
                        target = (await app.get_chat(f"@{username}")).id
                    except Exception:
                        pass
            if target is None:
                last_err = "akkaunt foydalanuvchini topa olmadi (username yo'q)"
                continue

            gifts = await app.get_available_gifts()
            usable = sorted(
                (g for g in gifts
                 if (g.star_count or 0) > 0
                 and not getattr(g, "is_sold_out", False)
                 and not getattr(g, "is_limited", False)
                 and not getattr(g, "is_premium", False)),
                key=lambda g: g.star_count, reverse=True,
            )
            # Greedy: eng katta nominaldan boshlab, sig'guncha takror olamiz.
            combo, remaining = [], amount
            for g in usable:
                while g.star_count <= remaining:
                    combo.append(g)
                    remaining -= g.star_count
            if not combo:
                last_err = "amount'ga mos gift topilmadi"
                continue

            sent = conv = 0
            gift_err = None
            for g in combo:
                try:
                    await app.send_gift(chat_id=target, gift_id=g.id, text=text)
                except Exception as e:
                    gift_err = str(e)
                    break
                # Yuborilgan zahoti ayiramiz — o'rtada uzilsa ham hisob to'g'ri.
                store.spend_stars(account_id, g.star_count)
                sent += g.star_count
                conv += (getattr(g, "convert_star_count", None) or g.star_count)
                await asyncio.sleep(1.5)  # ketma-ket giftlarda flood bo'lmasin
            if sent == 0:
                # Hech narsa ketmadi — boshqa akkaunt bilan urinamiz.
                last_err = gift_err or "gift yuborilmadi"
                continue
            store.mark_used(account_id)
            # Qisman yuborilgan bo'lsa ham qaytaramiz — qolgani user balansiga
            # qaytadi (takror yuborib, ikki marta to'lab yubormaslik uchun).
            return sent, conv, account_id, gift_err

        except FloodWait as e:
            store.mark_flood(account_id, int(e.value))
            last_err = f"FloodWait {e.value}s"
            continue
        except Exception as e:
            last_err = str(e)
            continue
    return 0, 0, None, last_err or "balansi yetarli akkaunt topilmadi"


async def _send_to_channel(app, channel_id, file_path, caption, media_type,
                           progress=None, file_name=None, video_meta=None):
    # duration/width/height ma'lum bo'lsa (yt-dlp'dan) uzatamiz — Telegram
    # pleyerda to'g'ri preview/seek chiqadi, qo'shimcha probe kerak emas.
    # DIQQAT: bu maydonlar int bo'lishi shart (standarti 0) — None uzatilsa
    # pyrogram serializatsiyada "'NoneType' ... 'to_bytes'" bilan yiqiladi.
    meta = video_meta or {}
    if media_type == "video":
        return await app.send_video(
            channel_id, file_path, caption=caption,
            supports_streaming=True, progress=progress,
            file_name=file_name,
            duration=int(meta.get("duration") or 0),
            width=int(meta.get("width") or 0),
            height=int(meta.get("height") or 0),
        )
    if media_type == "audio":
        return await app.send_audio(
            channel_id, file_path, caption=caption, progress=progress,
            file_name=file_name,
            duration=int(meta.get("duration") or 0),
        )
    return await app.send_document(
        channel_id, file_path, caption=caption, progress=progress,
        file_name=file_name,
    )


async def deliver_large_file(
    store,
    file_path,
    user_chat_id,
    bot,
    caption=None,
    media_type="video",
    on_status=None,
    progress=None,
    max_tries=3,
    file_name=None,
    video_meta=None,
    uploading_text=None,
):
    """Katta faylni akkaunt orqali kanalga yuklab, botdan userga copy qiladi.

    Warm pool'dagi jonli klientni ishlatadi (har safar qayta ulanmaydi).
    progress: (current, total) qabul qiluvchi async callback (yuklash foizi uchun).

    Qaytaradi: (ok: bool, error: str | None, info: dict | None)
    info = {"account_id", "channel_id", "message_id"} — kanaldagi nusxaning
    manzili; tarix/ringtone keyin faylni shu yerdan oladi (Bot API'ning 20 MB
    yuklab olish cheklovisiz).
    """
    size = os.path.getsize(file_path)
    tried = set()
    last_err = None

    for attempt in range(1, max_tries + 1):
        account_id = store.pick(size, exclude=tried)
        if account_id is None:
            break
        tried.add(account_id)

        session = store.get_session(account_id)
        channel_id = store.get_channel(account_id)
        if not session or not channel_id:
            last_err = "akkauntda kanal sozlanmagan"
            continue

        try:
            app = await POOL.get(account_id, session, channel_id)
            # Kanal peer'i keshda bo'lishi shart (warm bo'lsa allaqachon bor).
            await _ensure_peer(app, channel_id)
            if on_status:
                # uploading_text — foydalanuvchi tilidagi shablon ({attempt} bilan).
                tmpl = (uploading_text
                        or "📤 Akkaunt orqali yuklanmoqda... (urinish {attempt})")
                await on_status(tmpl.format(attempt=attempt))

            msg = await _send_to_channel(
                app, channel_id, file_path, caption, media_type, progress,
                file_name=file_name, video_meta=video_meta,
            )
            store.mark_used(account_id)

            # Bot kanaldan userga ko'chiradi (file_id orqali — hajm cheklovsiz).
            await bot.copy_message(
                chat_id=user_chat_id,
                from_chat_id=channel_id,
                message_id=msg.id,
            )
            return True, None, {"account_id": account_id,
                                "channel_id": channel_id,
                                "message_id": msg.id}

        except FloodWait as e:
            # Bu akkaunt vaqtincha bloklandi — chetga surib, boshqasiga o'tamiz.
            store.mark_flood(account_id, int(e.value))
            last_err = f"FloodWait {e.value}s"
            continue
        except Exception as e:
            # Klient nosoz bo'lishi mumkin — pooldan chiqarib, boshqasiga o'tamiz.
            await POOL.drop(account_id)
            last_err = str(e)
            continue

    return False, last_err or "mos akkaunt topilmadi", None


async def download_channel_file(store, account_id, channel_id, message_id, dest):
    """Kanaldagi xabar mediasi'ni user-akkaunt orqali diskka yuklab oladi.

    Bot API 20 MB dan katta faylni yuklab OLOLMAYDI — MTProto klient esa
    2 GB (Premium: 4 GB) gacha bemalol oladi. Ringtone va shu kabi qayta
    ishlovlar katta fayllarda shu yo'ldan foydalanadi.

    Qaytaradi: (ok: bool, error: str | None)
    """
    session = store.get_session(account_id)
    if not session:
        return False, "akkaunt topilmadi (o'chirilgan bo'lishi mumkin)"
    try:
        app = await POOL.get(account_id, session, channel_id)
        await _ensure_peer(app, channel_id)
        msg = await app.get_messages(channel_id, message_id)
        if not msg or getattr(msg, "empty", False):
            return False, "kanaldagi xabar topilmadi (o'chirilgan)"
        path = await app.download_media(msg, file_name=dest)
        if not path or not os.path.exists(path):
            return False, "yuklab olib bo'lmadi"
        return True, None
    except Exception as e:
        return False, str(e)
