"""User-account (MTProto) sessiyalarini xavfsiz saqlovchi ombor.

Har bir akkaunt uchun Pyrogram session string'i Fernet bilan SHIFRLAB
SQLite bazaga yoziladi. Session string = akkauntga to'liq kirish, shuning
uchun u hech qachon ochiq holda diskka tushmaydi.

Bu modul faqat SAQLASH va POOL tanlashga javob beradi — login (QR) qilish
Sessiyalarni tayyorlash alohida, lokal konfiguratsiya jarayoni orqali bajariladi.
"""

import datetime as dt
import os
import sqlite3

from cryptography.fernet import Fernet

DB_PATH = os.path.join(os.path.dirname(__file__), "accounts.db")

# >2 GB fayllar uchun Premium akkaunt kerak (oddiy akkaunt 2 GB, Premium 4 GB).
PREMIUM_THRESHOLD = 2 * 1024 * 1024 * 1024


def _fernet() -> Fernet:
    """.env dagi SESSION_KEY asosida shifrlovchini quradi."""
    key = os.getenv("SESSION_KEY")
    if not key:
        raise RuntimeError(
            "SESSION_KEY topilmadi. Yangi kalit yarating:\n"
            "  python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\"\n"
            "va uni .env ga SESSION_KEY=... qilib yozing."
        )
    return Fernet(key.encode())


class AccountStore:
    """User-account sessiyalarining shifrlangan ombori va pool tanlovchisi."""

    _COLS = ["user_id", "phone", "name", "is_premium", "last_used",
             "flood_until", "active"]

    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.f = _fernet()
        self._init_db()

    def _conn(self):
        return sqlite3.connect(self.path)

    def _init_db(self):
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS accounts(
                    user_id     INTEGER PRIMARY KEY,
                    phone       TEXT,
                    name        TEXT,
                    is_premium  INTEGER DEFAULT 0,
                    session_enc BLOB NOT NULL,
                    added_at    TEXT,
                    last_used   TEXT,
                    flood_until TEXT,
                    active      INTEGER DEFAULT 1
                )"""
            )
            # Migratsiya: eski bazalarga channel_id ustunini qo'shamiz.
            cols = [r[1] for r in c.execute("PRAGMA table_info(accounts)").fetchall()]
            if "channel_id" not in cols:
                c.execute("ALTER TABLE accounts ADD COLUMN channel_id INTEGER")
            # Migratsiya: akkauntdagi Telegram Stars balansi (withdraw-gift
            # uchun) — admin panelda qo'lda kiritiladi.
            if "stars_balance" not in cols:
                c.execute("ALTER TABLE accounts ADD COLUMN "
                          "stars_balance INTEGER DEFAULT 0")
        os.chmod(self.path, 0o600)

    # -- yozish ----------------------------------------------------------- #

    def add(self, user_id, phone, name, is_premium, session_string):
        """Akkauntni qo'shadi yoki mavjudini (session bilan) yangilaydi."""
        enc = self.f.encrypt(session_string.encode())
        now = dt.datetime.utcnow().isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO accounts
                       (user_id, phone, name, is_premium, session_enc, added_at, active)
                   VALUES (?, ?, ?, ?, ?, ?, 1)
                   ON CONFLICT(user_id) DO UPDATE SET
                       phone       = excluded.phone,
                       name        = excluded.name,
                       is_premium  = excluded.is_premium,
                       session_enc = excluded.session_enc,
                       added_at    = excluded.added_at,
                       active      = 1""",
                (user_id, phone, name, int(is_premium), enc, now),
            )

    def remove(self, user_id) -> bool:
        with self._conn() as c:
            cur = c.execute("DELETE FROM accounts WHERE user_id=?", (user_id,))
            return cur.rowcount > 0

    def mark_used(self, user_id):
        with self._conn() as c:
            c.execute(
                "UPDATE accounts SET last_used=? WHERE user_id=?",
                (dt.datetime.utcnow().isoformat(), user_id),
            )

    def mark_flood(self, user_id, seconds):
        """FloodWait tushgan akkauntni shuncha sekundga chetga suradi."""
        until = (dt.datetime.utcnow() + dt.timedelta(seconds=seconds)).isoformat()
        with self._conn() as c:
            c.execute(
                "UPDATE accounts SET flood_until=? WHERE user_id=?", (until, user_id)
            )

    def set_active(self, user_id, active: bool):
        with self._conn() as c:
            c.execute(
                "UPDATE accounts SET active=? WHERE user_id=?",
                (int(active), user_id),
            )

    def set_channel(self, user_id, channel_id):
        with self._conn() as c:
            c.execute(
                "UPDATE accounts SET channel_id=? WHERE user_id=?",
                (channel_id, user_id),
            )

    def get_channel(self, user_id):
        with self._conn() as c:
            row = c.execute(
                "SELECT channel_id FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
        return row[0] if row and row[0] else None

    # -- o'qish ----------------------------------------------------------- #

    def list(self):
        with self._conn() as c:
            rows = c.execute(
                """SELECT user_id, phone, name, is_premium, last_used,
                          flood_until, active
                   FROM accounts ORDER BY added_at"""
            ).fetchall()
        return [dict(zip(self._COLS, r)) for r in rows]

    # -- ⭐ Stars balansi (withdraw-gift uchun) ---------------------------- #

    def set_stars(self, user_id, amount) -> bool:
        """Akkauntdagi Stars balansini qo'lda o'rnatadi (admin panel)."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE accounts SET stars_balance=? WHERE user_id=?",
                (max(0, int(amount)), user_id),
            )
            return cur.rowcount > 0

    def get_stars(self, user_id) -> int:
        with self._conn() as c:
            row = c.execute(
                "SELECT COALESCE(stars_balance, 0) FROM accounts WHERE user_id=?",
                (user_id,),
            ).fetchone()
        return row[0] if row else 0

    def spend_stars(self, user_id, amount) -> bool:
        """Balansdan atomik ayiradi — yetmasa False (parallel xarajatlarga chidamli)."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE accounts SET stars_balance = stars_balance - ? "
                "WHERE user_id=? AND COALESCE(stars_balance, 0) >= ?",
                (int(amount), user_id, int(amount)),
            )
            return cur.rowcount > 0

    def pick_gifter(self, min_stars, exclude=None):
        """Gift yuborish uchun akkaunt: faol, flood'da emas, balansi yetarli.

        Balansi eng kattasi avval (mayda qoldiqlar sochilib ketmasin).
        Mos akkaunt topilmasa None.
        """
        exclude = exclude or set()
        now = dt.datetime.utcnow().isoformat()
        with self._conn() as c:
            rows = c.execute(
                "SELECT user_id, flood_until FROM accounts "
                "WHERE active=1 AND COALESCE(stars_balance, 0) >= ? "
                "ORDER BY stars_balance DESC",
                (int(min_stars),),
            ).fetchall()
        for user_id, flood_until in rows:
            if user_id in exclude:
                continue
            if flood_until and flood_until > now:
                continue
            return user_id
        return None

    def get_session(self, user_id):
        """Shifrdan ochilgan session string (yo'q bo'lsa None)."""
        with self._conn() as c:
            row = c.execute(
                "SELECT session_enc FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
        if not row:
            return None
        return self.f.decrypt(row[0]).decode()

    def pick(self, file_size: int = 0, exclude=None):
        """Yuklash uchun mos akkaunt tanlaydi (eng kam ishlatilgani).

        - file_size > 2 GB bo'lsa faqat Premium akkauntlar ko'riladi.
        - FloodWait ichidagi, o'chirilgan va kanali yo'q akkauntlar tashlanadi.
        - exclude: shu urinishda allaqachon sinab ko'rilgan akkaunt ID'lari.
        Mos akkaunt topilmasa None qaytaradi.
        """
        exclude = exclude or set()
        need_premium = file_size > PREMIUM_THRESHOLD
        now = dt.datetime.utcnow().isoformat()
        # channel_id NULL bo'lsa yetkazib bo'lmaydi — bunday akkauntlarni o'tkazamiz.
        q = ("SELECT user_id, flood_until FROM accounts "
             "WHERE active=1 AND channel_id IS NOT NULL")
        if need_premium:
            q += " AND is_premium=1"
        q += " ORDER BY COALESCE(last_used, '') ASC"
        with self._conn() as c:
            rows = c.execute(q).fetchall()
        for user_id, flood_until in rows:
            if user_id in exclude:
                continue
            if flood_until and flood_until > now:
                continue  # hali FloodWait ichida
            return user_id
        return None

    def pick_scout(self, exclude=None):
        """Guruh a'zolarini o'qish uchun DOIMIY akkaunt tanlaydi.

        Har safar bir xil akkaunt qaytishi kerak (deterministik tartib) —
        guruhlarga turli akkauntlar kirib-chiqib yurmasligi uchun. Faqat
        tanlangani FloodWait'da bo'lsa navbatdagisiga o'tiladi.

        Premium akkauntlar BU ISHGA UMUMAN tegilmaydi — ular qimmat
        (>2GB yuklash uchun kerak), guruh kirdi-chiqdisida xavfga
        qo'yilmaydi. Non-premium topilmasa None qaytadi.
        """
        exclude = exclude or set()
        now = dt.datetime.utcnow().isoformat()
        q = ("SELECT user_id, flood_until FROM accounts "
             "WHERE active=1 AND is_premium=0 "
             "ORDER BY user_id ASC")
        with self._conn() as c:
            rows = c.execute(q).fetchall()
        for user_id, flood_until in rows:
            if user_id in exclude:
                continue
            if flood_until and flood_until > now:
                continue
            return user_id
        return None
