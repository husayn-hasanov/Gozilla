"""Bot foydalanuvchilari va so'rovlar statistikasi (SQLite).

- users:    har bir foydalanuvchi (birinchi/oxirgi ko'rilgan vaqti bilan)
- requests: har bir yuklash so'rovi (YouTube/Instagram) vaqti bilan

Owner /stats orqali ko'radi: jami userlar, yangi userlar (bugun/hafta/oy) va
so'rovlar soni (bugun/hafta/oy).
"""

import datetime as dt
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "stats.db")


class StatsStore:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init()

    def _conn(self):
        # Bazaga bot ham, admin panel (alohida jarayon) ham yozadi — qulflanish
        # xatolarini kutish bilan yumshatamiz.
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA busy_timeout=5000")
        return c

    def _init(self):
        with self._conn() as c:
            # WAL: bir yozuvchi boshqa o'quvchi/yozuvchilarni bloklamaydi
            # parallel jarayonlar ishlashi uchun. Doimiy saqlanadi.
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                """CREATE TABLE IF NOT EXISTS users(
                    user_id    INTEGER PRIMARY KEY,
                    username   TEXT,
                    name       TEXT,
                    first_seen TEXT,
                    last_seen  TEXT
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS requests(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id    INTEGER,
                    kind       TEXT,
                    created_at TEXT,
                    url        TEXT
                )"""
            )
            # Eski bazalarda url ustuni yo'q — migratsiya.
            cols = [r[1] for r in c.execute("PRAGMA table_info(requests)")]
            if "url" not in cols:
                c.execute("ALTER TABLE requests ADD COLUMN url TEXT")
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_req_created ON requests(created_at)"
            )
            # Referral va til — users jadvaliga migratsiya.
            ucols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
            if "referred_by" not in ucols:
                c.execute("ALTER TABLE users ADD COLUMN referred_by INTEGER")
            if "lang" not in ucols:
                c.execute("ALTER TABLE users ADD COLUMN lang TEXT DEFAULT 'uz'")
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_users_refby ON users(referred_by)"
            )
            # Yuklashlar tarixi (file_id keshi) — tarix/sevimlilar/inline uchun.
            c.execute(
                """CREATE TABLE IF NOT EXISTS downloads(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id    INTEGER,
                    kind       TEXT,
                    title      TEXT,
                    file_id    TEXT,
                    file_type  TEXT,
                    created_at TEXT,
                    fav        INTEGER DEFAULT 0
                )"""
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_dl_user ON downloads(user_id, id)"
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_dl_trend "
                "ON downloads(file_type, created_at)"
            )
            # Trend bo'limi barcha turdagi mediani sanaydi (file_type filtri
            # yo'q) — shuning uchun faqat sana bo'yicha alohida indeks.
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_dl_created "
                "ON downloads(created_at)"
            )
            # Katta (50 MB+) fayllar: bot file_id o'rniga MTProto-kanal manzili
            # saqlanadi — qayta yuborish copy_message, yuklab olish user-akkaunt
            # orqali (2 GB, Premium'da 4 GB gacha).
            dcols = [r[1] for r in c.execute("PRAGMA table_info(downloads)")]
            for col in ("channel_id", "channel_msg_id", "account_id"):
                if col not in dcols:
                    c.execute(f"ALTER TABLE downloads ADD COLUMN {col} INTEGER")
            # Global video keshi: bir marta yuklangan video (video_id + sifat)
            # keyingi HAR QANDAY user uchun qayta yuklanmaydi — kichik fayl
            # file_id bilan, katta fayl kanaldan copy_message bilan yuboriladi.
            # downloads'dan alohida jadval: u har userda HISTORY_KEEP tagacha
            # qisqartiriladi, kesh esa doimiy turishi kerak.
            c.execute(
                """CREATE TABLE IF NOT EXISTS video_cache(
                    video_id       TEXT NOT NULL,
                    height         INTEGER NOT NULL,
                    file_type      TEXT,
                    file_id        TEXT,
                    channel_id     INTEGER,
                    channel_msg_id INTEGER,
                    account_id     INTEGER,
                    title          TEXT,
                    created_at     TEXT,
                    PRIMARY KEY(video_id, height)
                )"""
            )
            # Kichik kalit-qiymat ombori (masalan, konkurs e'lon qilingan oy).
            c.execute(
                "CREATE TABLE IF NOT EXISTS settings("
                "key TEXT PRIMARY KEY, value TEXT)"
            )
            # ⭐ Yulduzlar ledgeri: har bir taklif = +N yulduz, order = -balans,
            # rad etilgan order = +qaytarish. Balans = SUM(amount).
            # UNIQUE(reason, ref_id) bir hodisaga ikki marta yozishdan saqlaydi.
            c.execute(
                """CREATE TABLE IF NOT EXISTS star_tx(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id    INTEGER,
                    amount     INTEGER,
                    reason     TEXT,
                    ref_id     INTEGER,
                    created_at TEXT,
                    UNIQUE(reason, ref_id)
                )"""
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_startx_user ON star_tx(user_id)"
            )
            # ⭐ Yechib olish orderlari (owner qo'lda to'laydi).
            c.execute(
                """CREATE TABLE IF NOT EXISTS star_orders(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id    INTEGER,
                    amount     INTEGER,
                    status     TEXT DEFAULT 'pending',
                    created_at TEXT,
                    decided_at TEXT
                )"""
            )
            # Har bir userda bir vaqtda faqat bitta pending order bo'lishi mumkin
            # (double-tap poygasini DB darajasida yopadi).
            c.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_order_pending "
                "ON star_orders(user_id) WHERE status='pending'"
            )
            # Guruh a'zolari — /inform_all uchun: bot guruhda ko'rgan har bir
            # foydalanuvchini eslab qoladi (Bot API a'zolar ro'yxatini bermaydi).
            c.execute(
                """CREATE TABLE IF NOT EXISTS group_members(
                    chat_id   INTEGER,
                    user_id   INTEGER,
                    name      TEXT,
                    last_seen TEXT,
                    PRIMARY KEY(chat_id, user_id)
                )"""
            )
            # Guruh ro'yxati oxirgi marta MTProto orqali to'liq olingan vaqt —
            # har /inform_all da akkauntni qayta qo'shib yurmaslik uchun.
            c.execute(
                """CREATE TABLE IF NOT EXISTS group_sync(
                    chat_id   INTEGER PRIMARY KEY,
                    synced_at TEXT
                )"""
            )

    # -- yozish ----------------------------------------------------------- #

    def touch_user(self, user_id, username, name):
        """Foydalanuvchini qo'shadi (yangi bo'lsa) yoki last_seen'ini yangilaydi."""
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO users(user_id, username, name, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                       last_seen = excluded.last_seen,
                       username  = excluded.username,
                       name      = excluded.name""",
                (user_id, username, name, now, now),
            )

    def touch_group_member(self, chat_id, user_id, name):
        """Guruhda ko'ringan a'zoni qo'shadi/yangilaydi (/inform_all ro'yxati)."""
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO group_members(chat_id, user_id, name, last_seen)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(chat_id, user_id) DO UPDATE SET
                       name      = excluded.name,
                       last_seen = excluded.last_seen""",
                (chat_id, user_id, name, now),
            )

    def mark_group_synced(self, chat_id):
        """Guruh a'zolari MTProto orqali to'liq olinganini belgilaydi."""
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT INTO group_sync(chat_id, synced_at) VALUES (?, ?)
                   ON CONFLICT(chat_id) DO UPDATE SET synced_at = excluded.synced_at""",
                (chat_id, now),
            )

    def group_synced_at(self, chat_id):
        """Oxirgi to'liq sinxron vaqti (datetime) yoki None."""
        with self._conn() as c:
            row = c.execute(
                "SELECT synced_at FROM group_sync WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        if not row or not row[0]:
            return None
        try:
            return dt.datetime.fromisoformat(row[0])
        except ValueError:
            return None

    def drop_group_member(self, chat_id, user_id):
        """Guruhdan chiqqan a'zoni ro'yxatdan o'chiradi."""
        with self._conn() as c:
            c.execute(
                "DELETE FROM group_members WHERE chat_id = ? AND user_id = ?",
                (chat_id, user_id),
            )

    def group_member_list(self, chat_id, limit=500):
        """Guruhning ma'lum a'zolari: [(user_id, name)] — oxirgi ko'ringanlar avval."""
        with self._conn() as c:
            return c.execute(
                """SELECT user_id, name FROM group_members
                   WHERE chat_id = ? ORDER BY last_seen DESC LIMIT ?""",
                (chat_id, limit),
            ).fetchall()

    def is_known(self, user_id) -> bool:
        """Foydalanuvchi bazada bormi (referral uchun: touch_user'dan OLDIN chaqiring!)."""
        with self._conn() as c:
            return c.execute(
                "SELECT EXISTS(SELECT 1 FROM users WHERE user_id = ?)", (user_id,)
            ).fetchone()[0] == 1

    def add_referral(self, new_user_id, referrer_id) -> bool:
        """Userga taklif qiluvchini yozadi. Muvaffaqiyatda True.

        Shartlar (hammasi DB darajasida, poygasiz):
        - hali referreri yo'q (har user faqat bir marta sanaladi);
        - o'zini-o'zi taklif qilmagan;
        - taklif qiluvchi bazada mavjud;
        - user botdan hali REAL foydalanmagan (requests bo'sh) — shunda
          avval bir marta /start bosib ketgan yoki guruhdan statistikaga
          tushib qolgan do'st ham sanaladi, faol user esa sanalMAYdi
          (yulduz farming oldini olish uchun).
        """
        if new_user_id == referrer_id:
            return False
        with self._conn() as c:
            cur = c.execute(
                "UPDATE users SET referred_by = ? "
                "WHERE user_id = ? AND referred_by IS NULL AND user_id != ? "
                "AND EXISTS(SELECT 1 FROM users WHERE user_id = ?) "
                "AND NOT EXISTS(SELECT 1 FROM requests WHERE user_id = ?)",
                (referrer_id, new_user_id, referrer_id, referrer_id,
                 new_user_id),
            )
            return cur.rowcount > 0

    def ref_count(self, user_id) -> int:
        """Foydalanuvchi taklif qilgan (ro'yxatdan o'tgan) odamlar soni."""
        with self._conn() as c:
            return c.execute(
                "SELECT COUNT(*) FROM users WHERE referred_by = ?", (user_id,)
            ).fetchone()[0]

    def top_referrers(self, limit=10):
        """Eng ko'p taklif qilganlar: (user_id, username, name, soni)."""
        with self._conn() as c:
            return c.execute(
                "SELECT u.user_id, u.username, u.name, COUNT(r.user_id) AS n "
                "FROM users u JOIN users r ON r.referred_by = u.user_id "
                "GROUP BY u.user_id ORDER BY n DESC LIMIT ?",
                (limit,),
            ).fetchall()

    def get_setting(self, key):
        with self._conn() as c:
            row = c.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row[0] if row else None

    def set_setting(self, key, value):
        with self._conn() as c:
            c.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def monthly_referrers(self, start_iso, end_iso=None, limit=10):
        """Davr bo'yicha taklif reytingi: (user_id, username, name, n).

        Taklif sanasi = taklif qilingan userning first_seen'i (referral faqat
        YANGI userga yoziladi, shuning uchun bu aniq mos keladi). Teng natijada
        oldinroq yiqqan (eng erta first_seen) yuqorida turadi.
        """
        end_iso = end_iso or "9999"
        with self._conn() as c:
            return c.execute(
                "SELECT u.user_id, u.username, u.name, COUNT(r.user_id) AS n "
                "FROM users u JOIN users r ON r.referred_by = u.user_id "
                "WHERE r.first_seen >= ? AND r.first_seen < ? "
                "GROUP BY u.user_id "
                "ORDER BY n DESC, MIN(r.first_seen) ASC LIMIT ?",
                (start_iso, end_iso, limit),
            ).fetchall()

    def monthly_ref_count(self, user_id, start_iso, end_iso=None) -> int:
        end_iso = end_iso or "9999"
        with self._conn() as c:
            return c.execute(
                "SELECT COUNT(*) FROM users "
                "WHERE referred_by = ? AND first_seen >= ? AND first_seen < ?",
                (user_id, start_iso, end_iso),
            ).fetchone()[0]

    def monthly_rank(self, user_id, start_iso, end_iso=None):
        """Foydalanuvchining davrdagi o'rni: (rank, count) yoki (None, 0)."""
        n = self.monthly_ref_count(user_id, start_iso, end_iso)
        if n == 0:
            return None, 0
        end_iso = end_iso or "9999"
        with self._conn() as c:
            higher = c.execute(
                "SELECT COUNT(*) FROM ("
                "  SELECT r.referred_by FROM users r "
                "  WHERE r.referred_by IS NOT NULL "
                "    AND r.first_seen >= ? AND r.first_seen < ? "
                "  GROUP BY r.referred_by HAVING COUNT(*) > ?)",
                (start_iso, end_iso, n),
            ).fetchone()[0]
        return higher + 1, n

    def get_lang(self, user_id) -> str:
        with self._conn() as c:
            row = c.execute(
                "SELECT lang FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return (row[0] if row and row[0] else "uz")

    def set_lang(self, user_id, lang):
        with self._conn() as c:
            c.execute("UPDATE users SET lang = ? WHERE user_id = ?",
                      (lang, user_id))

    # -- ⭐ yulduzlar (referral mukofoti) va yechib olish orderlari --------- #

    def star_balance(self, user_id) -> int:
        with self._conn() as c:
            return c.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM star_tx WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]

    def add_star_tx(self, user_id, amount, reason, ref_id) -> bool:
        """Ledgerga yozuv. UNIQUE(reason, ref_id) tufayli takror yozuv
        (masalan, bitta taklif uchun ikkinchi kredit) jimgina o'tkaziladi."""
        with self._conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO star_tx"
                "(user_id, amount, reason, ref_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, amount, reason, ref_id,
                 dt.datetime.now().isoformat()),
            )
            return cur.rowcount > 0

    def pending_star_order(self, user_id):
        """Hal qilinmagan order: (id, amount, created_at) yoki None."""
        with self._conn() as c:
            return c.execute(
                "SELECT id, amount, created_at FROM star_orders "
                "WHERE user_id = ? AND status = 'pending'",
                (user_id,),
            ).fetchone()

    def create_star_order(self, user_id, min_amount):
        """Butun balansga yechib olish orderi.

        Muvaffaqiyatda (order_id, amount); aks holda (None, "pending") —
        hal qilinmagan order bor, yoki (None, "low") — balans yetarli emas.
        Balans tekshiruvi, order INSERT va ayirish bitta tranzaksiyada;
        pending'ga unikal indeks parallel bosishlarni ham yopadi.
        """
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            balance = c.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM star_tx WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
            if balance < min_amount:
                return None, "low"
            try:
                cur = c.execute(
                    "INSERT INTO star_orders(user_id, amount, status, created_at) "
                    "VALUES (?, ?, 'pending', ?)",
                    (user_id, balance, now),
                )
            except sqlite3.IntegrityError:
                return None, "pending"
            order_id = cur.lastrowid
            c.execute(
                "INSERT OR IGNORE INTO star_tx"
                "(user_id, amount, reason, ref_id, created_at) "
                "VALUES (?, ?, 'order', ?, ?)",
                (user_id, -balance, order_id, now),
            )
            return order_id, balance

    def get_star_order(self, order_id):
        """(id, user_id, amount, status, created_at) yoki None."""
        with self._conn() as c:
            return c.execute(
                "SELECT id, user_id, amount, status, created_at "
                "FROM star_orders WHERE id = ?",
                (order_id,),
            ).fetchone()

    def set_star_order_status(self, order_id, status) -> bool:
        """Orderni yopish: 'paid' yoki 'rejected'.

        Faqat 'pending' holatdan o'tkazadi — bot tugmasi va web-admin bir
        vaqtda bossa, faqat bittasi g'olib bo'ladi (False = allaqachon hal
        qilingan). Rad etilganda yulduzlar refund yozuvi bilan qaytariladi.
        """
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            cur = c.execute(
                "UPDATE star_orders SET status = ?, decided_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (status, now, order_id),
            )
            if cur.rowcount == 0:
                return False
            if status == "rejected":
                row = c.execute(
                    "SELECT user_id, amount FROM star_orders WHERE id = ?",
                    (order_id,),
                ).fetchone()
                c.execute(
                    "INSERT OR IGNORE INTO star_tx"
                    "(user_id, amount, reason, ref_id, created_at) "
                    "VALUES (?, ?, 'refund', ?, ?)",
                    (row[0], row[1], order_id, now),
                )
            return True

    def count_star_orders(self, status=None) -> int:
        with self._conn() as c:
            if status:
                return c.execute(
                    "SELECT COUNT(*) FROM star_orders WHERE status = ?",
                    (status,),
                ).fetchone()[0]
            return c.execute("SELECT COUNT(*) FROM star_orders").fetchone()[0]

    def list_star_orders(self, status=None, limit=20, offset=0):
        """Orderlar (webadmin): (id, user_id, amount, status, created_at,
        decided_at, username, name) — yangi birinchi."""
        sql = (
            "SELECT o.id, o.user_id, o.amount, o.status, o.created_at, "
            "o.decided_at, u.username, u.name "
            "FROM star_orders o LEFT JOIN users u ON u.user_id = o.user_id "
        )
        params = []
        if status:
            sql += "WHERE o.status = ? "
            params.append(status)
        sql += "ORDER BY o.id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        with self._conn() as c:
            return c.execute(sql, params).fetchall()

    # -- yuklashlar tarixi (file_id keshi) --------------------------------- #

    HISTORY_KEEP = 50  # har bir userda saqlanadigan (sevimli bo'lmagan) yozuvlar

    def add_download(self, user_id, kind, title, file_id, file_type):
        """Muvaffaqiyatli yuborilgan medianing file_id sini saqlaydi, id qaytaradi.

        Eski (sevimli bo'lmagan) yozuvlar HISTORY_KEEP tadan oshsa o'chiriladi.
        """
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO downloads(user_id, kind, title, file_id, "
                "file_type, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, kind, title, file_id, file_type, now),
            )
            c.execute(
                "DELETE FROM downloads WHERE user_id = ? AND fav = 0 "
                "AND id NOT IN (SELECT id FROM downloads WHERE user_id = ? "
                "               AND fav = 0 ORDER BY id DESC LIMIT ?)",
                (user_id, user_id, self.HISTORY_KEEP),
            )
            return cur.lastrowid

    def add_download_big(self, user_id, kind, title, file_type,
                         channel_id, channel_msg_id, account_id):
        """Katta fayl yetkazilganda kanal-xabar manzilini tarixga yozadi.

        file_id yo'q (bot API orqali yuborilmagan) — qayta yuborish
        copy_message bilan, fayl kerak bo'lsa user-akkaunt yuklab oladi.
        """
        now = dt.datetime.now().isoformat()
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO downloads(user_id, kind, title, file_type, "
                "created_at, channel_id, channel_msg_id, account_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, kind, title, file_type, now,
                 channel_id, channel_msg_id, account_id),
            )
            c.execute(
                "DELETE FROM downloads WHERE user_id = ? AND fav = 0 "
                "AND id NOT IN (SELECT id FROM downloads WHERE user_id = ? "
                "               AND fav = 0 ORDER BY id DESC LIMIT ?)",
                (user_id, user_id, self.HISTORY_KEEP),
            )
            return cur.lastrowid

    def recent_downloads(self, user_id, limit=10):
        """Oxirgi yuklashlar: (id, kind, title, file_id, file_type, fav)."""
        with self._conn() as c:
            return c.execute(
                "SELECT id, kind, title, file_id, file_type, fav "
                "FROM downloads WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()

    def favorites(self, user_id, limit=10):
        with self._conn() as c:
            return c.execute(
                "SELECT id, kind, title, file_id, file_type, fav "
                "FROM downloads WHERE user_id = ? AND fav = 1 "
                "ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()

    def get_download(self, dl_id, user_id):
        """Bitta yozuv — faqat egasiga (boshqa userning file_id'si berilmaydi).

        (id, kind, title, file_id, file_type, fav,
         channel_id, channel_msg_id, account_id)
        """
        with self._conn() as c:
            return c.execute(
                "SELECT id, kind, title, file_id, file_type, fav, "
                "channel_id, channel_msg_id, account_id "
                "FROM downloads WHERE id = ? AND user_id = ?",
                (dl_id, user_id),
            ).fetchone()

    def delete_download(self, dl_id):
        with self._conn() as c:
            c.execute("DELETE FROM downloads WHERE id = ?", (dl_id,))

    def toggle_fav(self, dl_id, user_id):
        """Sevimli holatini almashtiradi; yangi holat (0/1) yoki None."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE downloads SET fav = 1 - fav "
                "WHERE id = ? AND user_id = ?", (dl_id, user_id),
            )
            if cur.rowcount == 0:
                return None
            return c.execute(
                "SELECT fav FROM downloads WHERE id = ?", (dl_id,)
            ).fetchone()[0]

    def trending_audio(self, days=7, limit=10):
        """Eng ko'p yuklangan qo'shiqlar (trend): (dl_id, title, file_id, count).

        Bir qo'shiqni har user yuklaganda file_id har xil chiqadi, nomi esa bir
        xil — shuning uchun nom bo'yicha (kichik harf, chetki bo'shliqsiz)
        guruhlaymiz. MAX(id) aggregate'i bilan SQLite title/file_id ni ENG
        YANGI qatordan oladi. Faqat audio — video/fayllar (shaxsiy bo'lishi
        mumkin) trendga chiqmaydi.

        Ro'yxat qotib qolmasligi uchun ikki qoida:
        * kind='trend' yozuvlari hisobga OLINMAYDI — trend ro'yxatidan
          bosilgan qo'shiq o'zining reytingini o'zi ko'tarib, TOP'da abadiy
          qolib ketardi (o'z-o'zini kuchaytiruvchi halqa).
        * COUNT(DISTINCT user_id) — mashhurlik = necha xil ODAM olgani;
          bitta user qayta-qayta olsa ham reyting ko'tarilmaydi.
        """
        since = (dt.datetime.now() - dt.timedelta(days=days)).isoformat()
        with self._conn() as c:
            return c.execute(
                "SELECT MAX(id) AS mid, title, file_id, "
                "       COUNT(DISTINCT user_id) AS n "
                "FROM downloads "
                "WHERE file_type = 'audio' AND created_at >= ? "
                "  AND (kind IS NULL OR kind != 'trend') "
                "  AND title IS NOT NULL AND trim(title) != '' "
                "GROUP BY lower(trim(title)) "
                "ORDER BY n DESC, mid DESC LIMIT ?",
                (since, limit),
            ).fetchall()

    # Trenddan chetlab o'tiladigan turlar: 'file' — userning o'zi yuborgan
    # fayllari (shaxsiy bo'lishi mumkin), 'trend' — trend ro'yxatidan qayta
    # yuborilganlar (aks holda TOP o'z reytingini o'zi ko'tarib qotib qoladi).
    _TREND_SKIP = "(kind IS NULL OR kind NOT IN ('file', 'trend'))"

    def trending_requests(self, since=None, limit=10):
        """Tizim bo'ylab eng ko'p so'ralganlar: (dl_id, title, kind, n).

        Media turidan qat'i nazar — qo'shiq, YouTube video, Instagram, Shazam
        — hammasi bitta reytingda, nom bo'yicha (kichik harf, chetki
        bo'shliqsiz) guruhlanadi. MAX(id) aggregate'i bilan SQLite title/kind
        ni ENG YANGI qatordan oladi.

        `since` — ISO sana (davr boshi) yoki None (All Time).
        n = COUNT(DISTINCT user_id): mashhurlik necha xil ODAM so'raganidan
        hisoblanadi, bitta userning takrori reytingni ko'tarmaydi.
        """
        where = [self._TREND_SKIP, "title IS NOT NULL", "trim(title) != ''"]
        params = []
        if since:
            where.append("created_at >= ?")
            params.append(since)
        params.append(limit)
        with self._conn() as c:
            return c.execute(
                "SELECT MAX(id) AS mid, title, kind, "
                "       COUNT(DISTINCT user_id) AS n "
                "FROM downloads WHERE " + " AND ".join(where) +
                " GROUP BY lower(trim(title)) "
                " ORDER BY n DESC, mid DESC LIMIT ?",
                params,
            ).fetchall()

    def get_download_public(self, dl_id):
        """Trend ro'yxatidagi yozuv — egalik tekshirmasdan, HAR QANDAY turda.

        get_download_any'dan farqi: audio bilan cheklanmaydi (trend endi
        video/Instagram'ni ham qamraydi), lekin userning shaxsiy fayllari
        (kind='file') baribir ochilmaydi. Ustunlar get_download bilan bir xil.
        """
        with self._conn() as c:
            return c.execute(
                "SELECT id, kind, title, file_id, file_type, fav, "
                "channel_id, channel_msg_id, account_id "
                "FROM downloads WHERE id = ? AND " + self._TREND_SKIP,
                (dl_id,),
            ).fetchone()

    def get_download_any(self, dl_id):
        """Egalik tekshirmasdan bitta yozuv — FAQAT audio bo'lsa.

        Trend/ringtone uchun: qo'shiq umumiy hisoblanadi. Audio filtri boshqa
        userlarning shaxsiy video/fayllariga yo'l ochib qo'ymaydi. Ustunlar
        get_download bilan bir xil (9 ta).
        """
        with self._conn() as c:
            return c.execute(
                "SELECT id, kind, title, file_id, file_type, fav, "
                "channel_id, channel_msg_id, account_id "
                "FROM downloads WHERE id = ? AND file_type = 'audio'",
                (dl_id,),
            ).fetchone()

    def find_cached_audio(self, query, limit=5):
        """Inline rejim uchun: nomi mos keshdagi audiolar.

        (id, title, file_id) qaytaradi; bir xil file_id lar yig'iladi.
        """
        like = f"%{query}%"
        with self._conn() as c:
            return c.execute(
                "SELECT MAX(id), title, file_id FROM downloads "
                "WHERE file_type = 'audio' AND file_id IS NOT NULL "
                "AND title LIKE ? "
                "GROUP BY file_id ORDER BY MAX(id) DESC LIMIT ?",
                (like, limit),
            ).fetchall()

    # -- global video keshi (video_id + sifat) ----------------------------- #

    def cache_put_video(self, video_id, height, file_type, *, file_id=None,
                        channel_id=None, channel_msg_id=None, account_id=None,
                        title=None):
        """Global keshga yozadi/yangilaydi. height=0 — audio (MP3)."""
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO video_cache(video_id, height, "
                "file_type, file_id, channel_id, channel_msg_id, account_id, "
                "title, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (video_id, height, file_type, file_id, channel_id,
                 channel_msg_id, account_id, title,
                 dt.datetime.now().isoformat()),
            )

    def cache_get_video(self, video_id, height):
        """(file_type, file_id, channel_id, channel_msg_id, account_id, title)
        yoki None."""
        with self._conn() as c:
            return c.execute(
                "SELECT file_type, file_id, channel_id, channel_msg_id, "
                "account_id, title FROM video_cache "
                "WHERE video_id = ? AND height = ?",
                (video_id, height),
            ).fetchone()

    def cache_drop_video(self, video_id, height):
        """Eskirgan yozuvni o'chiradi (kanal xabari/file_id yaroqsiz bo'lsa)."""
        with self._conn() as c:
            c.execute("DELETE FROM video_cache WHERE video_id = ? AND height = ?",
                      (video_id, height))

    def log_request(self, user_id, kind, url=None):
        """So'rovni yozadi. `url` — yuborilgan link (search'da — qidiruv matni)."""
        with self._conn() as c:
            c.execute(
                "INSERT INTO requests(user_id, kind, created_at, url) "
                "VALUES (?, ?, ?, ?)",
                (user_id, kind, dt.datetime.now().isoformat(), url),
            )

    # -- o'qish ----------------------------------------------------------- #

    # Admin jadvallari: URL'dagi saralash kaliti -> SQL ustuni (whitelist,
    # foydalanuvchi kiritgan qiymat hech qachon SQL'ga tushmaydi).
    USER_SORTS = {"id": "user_id", "name": "name", "username": "username",
                  "first": "first_seen", "last": "last_seen", "reqs": "reqs"}

    # Har bir userning so'rovlari soni — SELECT va WHERE'da bir xil ishlatiladi.
    _REQ_COUNT = ("(SELECT COUNT(*) FROM requests r "
                  "WHERE r.user_id = users.user_id)")
    REQ_SORTS = {"id": "r.id", "kind": "r.kind", "user": "u.name",
                 "username": "u.username", "link": "r.url",
                 "time": "r.created_at"}

    @classmethod
    def _user_where(cls, q, min_req=None, max_req=None):
        conds, params = [], []
        if q:
            like = f"%{q}%"
            conds.append("(username LIKE ? OR name LIKE ? "
                         "OR CAST(user_id AS TEXT) LIKE ?)")
            params += [like, like, like]
        if min_req is not None:
            conds.append(f"{cls._REQ_COUNT} >= ?")
            params.append(min_req)
        if max_req is not None:
            conds.append(f"{cls._REQ_COUNT} <= ?")
            params.append(max_req)
        return ("WHERE " + " AND ".join(conds) if conds else "", params)

    def count_users(self, q=None, min_req=None, max_req=None):
        where, params = self._user_where(q, min_req, max_req)
        with self._conn() as c:
            return c.execute(
                f"SELECT COUNT(*) FROM users {where}", params
            ).fetchone()[0]

    def query_users(self, q=None, sort="last", desc=True, limit=20, offset=0,
                    min_req=None, max_req=None):
        """Foydalanuvchilar jadvali: qidiruv (ism/username/ID) + saralash.

        min_req/max_req — so'rovlar soni bo'yicha filtr.
        Har biri: (user_id, username, name, first_seen, last_seen, reqs).
        """
        col = self.USER_SORTS.get(sort, "last_seen")
        where, params = self._user_where(q, min_req, max_req)
        with self._conn() as c:
            return c.execute(
                "SELECT user_id, username, name, first_seen, last_seen, "
                f"{self._REQ_COUNT} AS reqs "
                f"FROM users {where} "
                f"ORDER BY {col} {'DESC' if desc else 'ASC'}, user_id "
                "LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()

    def list_users(self, limit=10, offset=0):
        """Foydalanuvchilarni oxirgi faollik bo'yicha qaytaradi (yangi faollar birinchi).

        Har biri: (user_id, username, name, first_seen, last_seen).
        """
        with self._conn() as c:
            return c.execute(
                "SELECT user_id, username, name, first_seen, last_seen "
                "FROM users ORDER BY last_seen DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()

    def get_user(self, user_id):
        """Bitta foydalanuvchi qatorini qaytaradi yoki None."""
        with self._conn() as c:
            return c.execute(
                "SELECT user_id, username, name, first_seen, last_seen "
                "FROM users WHERE user_id = ?", (user_id,),
            ).fetchone()

    def get_user_ids_batch(self, after_user_id=0, limit=200):
        """Broadcast kursori: user_id bo'yicha tartiblangan keyingi partiya.

        `list_users` last_seen bo'yicha tartiblaydi — u kursor uchun yaroqsiz
        (yuborish davomida tartib o'zgarib ketadi). Bu yerda barqaror user_id
        tartibi ishlatiladi: har chaqiruvda oxirgi ko'rilgan ID'dan keyingilari.
        """
        with self._conn() as c:
            return [r[0] for r in c.execute(
                "SELECT user_id FROM users WHERE user_id > ? "
                "ORDER BY user_id LIMIT ?",
                (after_user_id, limit),
            ).fetchall()]

    @staticmethod
    def _req_where(q, kind):
        conds, params = [], []
        if kind:
            conds.append("r.kind = ?")
            params.append(kind)
        if q:
            like = f"%{q}%"
            conds.append("(r.url LIKE ? OR u.username LIKE ? OR u.name LIKE ? "
                         "OR CAST(r.user_id AS TEXT) LIKE ?)")
            params += [like, like, like, like]
        return ("WHERE " + " AND ".join(conds)) if conds else "", params

    def count_requests(self, q=None, kind=None):
        where, params = self._req_where(q, kind)
        with self._conn() as c:
            return c.execute(
                "SELECT COUNT(*) FROM requests r "
                f"LEFT JOIN users u ON u.user_id = r.user_id {where}", params
            ).fetchone()[0]

    def query_requests(self, q=None, kind=None, sort="id", desc=True,
                       limit=20, offset=0):
        """So'rovlar logi: qidiruv + tur filtri + saralash.

        Har biri: (id, user_id, kind, created_at, username, name, url).
        """
        col = self.REQ_SORTS.get(sort, "r.id")
        where, params = self._req_where(q, kind)
        with self._conn() as c:
            return c.execute(
                "SELECT r.id, r.user_id, r.kind, r.created_at, u.username, u.name, "
                "r.url "
                f"FROM requests r LEFT JOIN users u ON u.user_id = r.user_id {where} "
                f"ORDER BY {col} {'DESC' if desc else 'ASC'}, r.id DESC "
                "LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()

    def request_kinds(self):
        """Logda uchragan so'rov turlari (filtr uchun)."""
        with self._conn() as c:
            return [r[0] for r in c.execute(
                "SELECT DISTINCT kind FROM requests ORDER BY kind"
            ).fetchall()]

    def user_requests(self, user_id, limit=50):
        """Bitta foydalanuvchining oxirgi so'rovlari: (kind, created_at, url)."""
        with self._conn() as c:
            return c.execute(
                "SELECT kind, created_at, url FROM requests "
                "WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()

    def daily_requests(self, days=30):
        """Oxirgi `days` kun uchun kunlik so'rovlar soni: [(YYYY-MM-DD, count)].

        So'rov bo'lmagan kunlar 0 bilan to'ldiriladi (grafik uzluksiz bo'lsin).
        """
        start_day = dt.date.today() - dt.timedelta(days=days - 1)
        with self._conn() as c:
            rows = dict(
                c.execute(
                    "SELECT substr(created_at, 1, 10) AS d, COUNT(*) "
                    "FROM requests WHERE created_at >= ? GROUP BY d",
                    (start_day.isoformat(),),
                ).fetchall()
            )
        out = []
        for i in range(days):
            day = (start_day + dt.timedelta(days=i)).isoformat()
            out.append((day, rows.get(day, 0)))
        return out

    def _count_since(self, table, col, since):
        with self._conn() as c:
            return c.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {col} >= ?", (since,)
            ).fetchone()[0]

    def summary(self) -> dict:
        now = dt.datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        week = (now - dt.timedelta(days=7)).isoformat()
        month = (now - dt.timedelta(days=30)).isoformat()

        with self._conn() as c:
            total_users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            total_req = c.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
            # So'rov turlari bo'yicha (umumiy).
            by_kind = dict(
                c.execute("SELECT kind, COUNT(*) FROM requests GROUP BY kind").fetchall()
            )

        return {
            "total_users": total_users,
            "new_today": self._count_since("users", "first_seen", today),
            "new_week": self._count_since("users", "first_seen", week),
            "new_month": self._count_since("users", "first_seen", month),
            "total_requests": total_req,
            "req_today": self._count_since("requests", "created_at", today),
            "req_week": self._count_since("requests", "created_at", week),
            "req_month": self._count_since("requests", "created_at", month),
            "by_kind": by_kind,
        }


_stats = None
_stats_unavailable = False


def get_stats():
    """Yagona StatsStore (kechiktirilgan, xatoda None)."""
    global _stats, _stats_unavailable
    if _stats is None and not _stats_unavailable:
        try:
            _stats = StatsStore()
        except Exception as e:
            print(f"Stats store mavjud emas: {e}")
            _stats_unavailable = True
    return _stats
