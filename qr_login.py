"""QR-kod orqali user-account login qilish (Pyrogram raw API).

Oqim:
    qr = QrLogin(API_ID, API_HASH)
    url = await qr.start()                 # tg://login?token=... -> QR rasm qiling
    status, session, me = await qr.wait()  # user QR ni skanlaguncha kutadi
    # 2FA bo'lsa: status == "password" -> qr.submit_password(parol)
    await qr.close()

Pyrogram'da Telethon'dagidek tayyor `qr_login()` yo'q, shuning uchun bu yerda
raw `auth.ExportLoginToken` / `auth.ImportLoginToken` bilan qo'lda quramiz.
Bu Pyrogram ichki API'siga tayanadi — kutubxona versiyasi yangilansa shu
modulni tekshirib turing.
"""

import asyncio
import base64
import time
import uuid

from pyrogram import Client, raw
from pyrogram.errors import SessionPasswordNeeded
from pyrogram.session import Auth, Session


def _token_to_url(token: bytes) -> str:
    """Login token'ni Telegram ilovasi tushunadigan tg://login URL'iga aylantiradi."""
    b64 = base64.urlsafe_b64encode(token).decode().rstrip("=")
    return "tg://login?token=" + b64


class QrLogin:
    """Bitta user-account uchun bitta QR-login urinishi."""

    def __init__(self, api_id: int, api_hash: str):
        self.api_id = api_id
        self.api_hash = api_hash
        # in_memory=True: session diskka yozilmaydi — biz uni o'zimiz
        # export_session_string() bilan olamiz va shifrlab saqlaymiz.
        self.app = Client(
            name=f"qr_{uuid.uuid4().hex}",
            api_id=api_id,
            api_hash=api_hash,
            in_memory=True,
            no_updates=True,  # update dispatcher kerak emas — "not started" shovqinini o'chiradi
        )
        self._token = None  # joriy login token (bytes)

    # -- ommaviy API ------------------------------------------------------ #

    async def start(self) -> str:
        """Ulanib, birinchi QR uchun tg://login URL qaytaradi."""
        await self.app.connect()
        await self._export()
        return _token_to_url(self._token)

    async def wait(self, timeout: int = 120, on_refresh=None):
        """User QR ni skanlaguncha kutadi.

        on_refresh(url): token yangilanganda (eski QR eskirganda) chaqiriladi —
        unda QR rasmni yangilash mumkin.

        Qaytaradi:
            ("success", session_string, me)  — muvaffaqiyat
            ("password", None, None)         — 2FA paroli kerak
            ("timeout", None, None)          — vaqt tugadi (skanlanmadi)
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(2)
            prev = self._token
            # SESSION_PASSWORD_NEEDED ExportLoginToken'da HAM, DC-migratsiyadan
            # keyingi ImportLoginToken'da HAM ko'tarilishi mumkin — ikkalasini ham
            # (ya'ni _handle ichini ham) shu try ostida ushlaymiz.
            try:
                r = await self.app.invoke(
                    raw.functions.auth.ExportLoginToken(
                        api_id=self.api_id, api_hash=self.api_hash, except_ids=[]
                    )
                )
                r = await self._handle(r)
            except SessionPasswordNeeded:
                return ("password", None, None)

            if isinstance(r, raw.types.auth.LoginTokenSuccess):
                return await self._finish()
            if on_refresh and self._token != prev:
                await on_refresh(_token_to_url(self._token))
        return ("timeout", None, None)

    async def submit_password(self, password: str):
        """2FA paroli kerak bo'lganda chaqiriladi."""
        await self.app.check_password(password)
        return await self._finish()

    async def close(self):
        try:
            await self.app.disconnect()
        except Exception:
            pass

    # -- ichki yordamchilar ---------------------------------------------- #

    async def _export(self):
        r = await self.app.invoke(
            raw.functions.auth.ExportLoginToken(
                api_id=self.api_id, api_hash=self.api_hash, except_ids=[]
            )
        )
        await self._handle(r)

    async def _handle(self, r):
        """ExportLoginToken javobini qayta ishlaydi (DC migratsiyasi bilan)."""
        # Skanlovchi akkaunt boshqa DC'da bo'lsa — o'sha DC'ga ko'chamiz.
        if isinstance(r, raw.types.auth.LoginTokenMigrateTo):
            await self.app.session.stop()
            await self.app.storage.dc_id(r.dc_id)
            await self.app.storage.auth_key(
                await Auth(
                    self.app, r.dc_id, await self.app.storage.test_mode()
                ).create()
            )
            self.app.session = Session(
                self.app,
                r.dc_id,
                await self.app.storage.auth_key(),
                await self.app.storage.test_mode(),
            )
            await self.app.session.start()
            r = await self.app.invoke(
                raw.functions.auth.ImportLoginToken(token=r.token)
            )
        if isinstance(r, raw.types.auth.LoginToken):
            self._token = r.token
        return r

    async def _finish(self):
        """Avtorizatsiyadan keyin session string va akkaunt ma'lumotini oladi."""
        session = await self.app.export_session_string()
        me = await self.app.get_me()
        return ("success", session, me)
