"""Anonim random chat uchun ma'lumotlar qatlami (SQLite, chat.db).

Jadvallar:
- profiles: foydalanuvchi jinsi va yosh oralig'i (filtr uchun)
- queue:    suhbatdosh kutayotganlar navbati
- sessions: har bir suhbat (boshlangan/tugagan vaqti bilan)
- pairs:    yaqinda uchrashgan juftliklar (darrov qayta tushmasligi uchun)
- reports:  shikoyatlar
- bans:     avtoban / qo'lda ban

MUHIM: bot `concurrent_updates(True)` bilan ishlaydi — ikki user bir vaqtda
"qidirish" bosishi mumkin. Juftlashtirish shu sababli `_MATCH_LOCK` ostida,
bitta tranzaksiyada bajariladi: navbatdan o'chirish va sessiya ochish
bo'linmas bo'lishi shart, aks holda bitta odam ikki kishiga biriktiriladi.

Faol suhbatlar `_active` xotira keshida ham saqlanadi — har bir kelgan
xabarda (filtr bosqichida) DB'ga tushmaslik uchun. Kesh `load_active()` bilan
bot ishga tushganda DB'dan tiklanadi.
"""

import datetime as dt
import os
import sqlite3
import threading

DB_PATH = os.path.join(os.path.dirname(__file__), "chat.db")

# Bir xil juftlik necha soat davomida qayta uchrashmaydi.
PAIR_COOLDOWN_HOURS = 6
# Nechta shikoyatdan keyin avtoban (turli suhbatdoshlardan).
AUTOBAN_REPORTS = 3
# Avtoban muddati (soat).
AUTOBAN_HOURS = 24

GENDERS = ("m", "f")
WANTS = ("m", "f", "any")
AGES = ("<18", "18-24", "25-34", "35+")
# Voyaga yetmaganlar faqat o'zaro juftlashadi (qattiq qoida, xavfsizlik uchun).
MINOR_AGE = "<18"

_MATCH_LOCK = threading.Lock()

# user_id -> (partner_id, session_id) — faol suhbatlar keshi.
_active = {}


def _now():
    # Naive UTC: bazadagi barcha vaqtlar `isoformat()` bilan tzsiz yozilgan,
    # tz qo'shilsa "+00:00" paydo bo'lib matn taqqoslashlari (until > ?,
    # ts < ?) eski qatorlar bilan buziladi.
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _iso(t=None):
    return (t or _now()).isoformat()


class ChatStore:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init()

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA busy_timeout=5000")
        return c

    def _init(self):
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                """CREATE TABLE IF NOT EXISTS profiles(
                    user_id    INTEGER PRIMARY KEY,
                    gender     TEXT,
                    age        TEXT,
                    created_at TEXT
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS queue(
                    user_id   INTEGER PRIMARY KEY,
                    gender    TEXT,
                    want      TEXT,
                    lang      TEXT,
                    age       TEXT,
                    joined_at TEXT
                )"""
            )
            # Migratsiya: `age` ustuni keyin qo'shilgan — eski chat.db da yo'q.
            cols = {r[1] for r in c.execute("PRAGMA table_info(queue)")}
            if "age" not in cols:
                c.execute("ALTER TABLE queue ADD COLUMN age TEXT")
            c.execute(
                """CREATE TABLE IF NOT EXISTS sessions(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    a          INTEGER,
                    b          INTEGER,
                    started_at TEXT,
                    ended_at   TEXT,
                    msgs       INTEGER DEFAULT 0
                )"""
            )
            # Faol sessiyalarni (ended_at IS NULL) tez topish uchun.
            c.execute("CREATE INDEX IF NOT EXISTS idx_sess_a ON sessions(a)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_sess_b ON sessions(b)")
            c.execute(
                """CREATE TABLE IF NOT EXISTS pairs(
                    lo INTEGER,
                    hi INTEGER,
                    ts TEXT,
                    PRIMARY KEY (lo, hi)
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS reports(
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER,
                    reporter   INTEGER,
                    target     INTEGER,
                    created_at TEXT,
                    UNIQUE(session_id, reporter)
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS bans(
                    user_id INTEGER PRIMARY KEY,
                    until   TEXT,
                    reason  TEXT
                )"""
            )

    # ----------------------------------------------------------------- #
    # Profil
    # ----------------------------------------------------------------- #

    def get_profile(self, user_id):
        """(gender, age) yoki (None, None)."""
        with self._conn() as c:
            row = c.execute(
                "SELECT gender, age FROM profiles WHERE user_id=?", (user_id,)
            ).fetchone()
        return (row[0], row[1]) if row else (None, None)

    def set_gender(self, user_id, gender):
        if gender not in GENDERS:
            return
        with self._conn() as c:
            c.execute(
                """INSERT INTO profiles(user_id, gender, created_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET gender=excluded.gender""",
                (user_id, gender, _iso()),
            )

    def set_age(self, user_id, age):
        if age not in AGES:
            return
        with self._conn() as c:
            c.execute(
                """INSERT INTO profiles(user_id, age, created_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET age=excluded.age""",
                (user_id, age, _iso()),
            )

    # ----------------------------------------------------------------- #
    # Ban
    # ----------------------------------------------------------------- #

    def ban_until(self, user_id):
        """Ban tugash vaqti (datetime) yoki None — muddati o'tgan ban o'chiriladi."""
        with self._conn() as c:
            row = c.execute(
                "SELECT until FROM bans WHERE user_id=?", (user_id,)
            ).fetchone()
            if not row:
                return None
            try:
                until = dt.datetime.fromisoformat(row[0])
            except (TypeError, ValueError):
                return None
            if until <= _now():
                c.execute("DELETE FROM bans WHERE user_id=?", (user_id,))
                return None
            return until

    def ban(self, user_id, hours=AUTOBAN_HOURS, reason="reports"):
        until = _iso(_now() + dt.timedelta(hours=hours))
        with self._conn() as c:
            c.execute(
                """INSERT INTO bans(user_id, until, reason) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE
                   SET until=excluded.until, reason=excluded.reason""",
                (user_id, until, reason),
            )
        return until

    def unban(self, user_id):
        with self._conn() as c:
            c.execute("DELETE FROM bans WHERE user_id=?", (user_id,))

    # ----------------------------------------------------------------- #
    # Navbat va juftlashtirish
    # ----------------------------------------------------------------- #

    def in_queue(self, user_id):
        with self._conn() as c:
            return bool(c.execute(
                "SELECT 1 FROM queue WHERE user_id=?", (user_id,)
            ).fetchone())

    def leave_queue(self, user_id):
        # Qulf ostida: bekor qilish juftlashtirish o'rtasiga tushib, user
        # navbatdan chiqdim deb o'ylagani holda ulanib qolmasligi kerak.
        with _MATCH_LOCK:
            with self._conn() as c:
                c.execute("DELETE FROM queue WHERE user_id=?", (user_id,))

    def queue_size(self):
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def find_or_enqueue(self, user_id, gender, age, want, lang):
        """Mos suhbatdosh topsa (partner_id, session_id) qaytaradi, aks holda None.

        Mosllik ikki tomonlama: mening filtrim unga, uning filtri menga
        to'g'ri kelishi shart. Bir xil tildagilar birinchi navbatda tanlanadi
        (qattiq shart emas — aks holda kam userli tilda hech kim topilmaydi).

        Yosh ikki xil ishlaydi:
        - `<18` — QATTIQ to'siq: voyaga yetmagan faqat voyaga yetmagan bilan
          juftlashadi (va aksincha). Bu xavfsizlik qoidasi.
        - qolgan oraliqlar — faqat afzallik (til kabi ORDER BY orqali), aks
          holda kam userli paytda hech kim topilmay qoladi.
        """
        cutoff = _iso(_now() - dt.timedelta(hours=PAIR_COOLDOWN_HOURS))
        with _MATCH_LOCK:
            with self._conn() as c:
                # Eskirgan juftlik yozuvlarini tozalab turamiz.
                c.execute("DELETE FROM pairs WHERE ts < ?", (cutoff,))
                row = c.execute(
                    """SELECT q.user_id, q.lang FROM queue q
                       WHERE q.user_id != ?
                         AND (? = 'any' OR q.gender = ?)
                         AND (q.want = 'any' OR q.want = ?)
                         AND (CASE WHEN ? = ?
                                   THEN COALESCE(q.age, '') = ?
                                   ELSE COALESCE(q.age, '') != ? END)
                         AND NOT EXISTS (SELECT 1 FROM bans b
                                         WHERE b.user_id = q.user_id
                                           AND b.until > ?)
                         AND NOT EXISTS (SELECT 1 FROM pairs p
                                         WHERE p.lo = MIN(q.user_id, ?)
                                           AND p.hi = MAX(q.user_id, ?))
                       ORDER BY (q.lang = ?) DESC, (q.age = ?) DESC,
                                q.joined_at ASC
                       LIMIT 1""",
                    (user_id, want, want, gender,
                     age, MINOR_AGE, MINOR_AGE, MINOR_AGE,
                     _iso(), user_id, user_id, lang, age),
                ).fetchone()

                if not row:
                    c.execute(
                        """INSERT INTO queue(user_id, gender, want, lang, age,
                                             joined_at)
                           VALUES (?, ?, ?, ?, ?, ?)
                           ON CONFLICT(user_id) DO UPDATE
                           SET gender=excluded.gender, want=excluded.want,
                               lang=excluded.lang, age=excluded.age,
                               joined_at=excluded.joined_at""",
                        (user_id, gender, want, lang, age, _iso()),
                    )
                    return None

                partner_id = row[0]
                # Ikkalasi ham navbatdan chiqadi — shu qulf ostida, shuning
                # uchun uchinchi user ularning birortasini "o'g'irlay" olmaydi.
                c.execute("DELETE FROM queue WHERE user_id IN (?, ?)",
                          (user_id, partner_id))
                cur = c.execute(
                    "INSERT INTO sessions(a, b, started_at) VALUES (?, ?, ?)",
                    (user_id, partner_id, _iso()),
                )
                session_id = cur.lastrowid
                c.execute(
                    """INSERT INTO pairs(lo, hi, ts) VALUES (?, ?, ?)
                       ON CONFLICT(lo, hi) DO UPDATE SET ts=excluded.ts""",
                    (min(user_id, partner_id), max(user_id, partner_id), _iso()),
                )

        _active[user_id] = (partner_id, session_id)
        _active[partner_id] = (user_id, session_id)
        return partner_id, session_id

    # ----------------------------------------------------------------- #
    # Sessiya
    # ----------------------------------------------------------------- #

    def partner_of(self, user_id):
        """Faol suhbatdosh ID'si yoki None (keshdan — DB'ga tushmaydi)."""
        pair = _active.get(user_id)
        return pair[0] if pair else None

    def session_of(self, user_id):
        pair = _active.get(user_id)
        return pair[1] if pair else None

    def end_session(self, user_id):
        """Suhbatni yopadi. Suhbatdosh ID'sini (yoki None) qaytaradi."""
        pair = _active.pop(user_id, None)
        if not pair:
            return None
        partner_id, session_id = pair
        # Suhbatdoshda boshqa sessiya ochilib ulgurmagan bo'lsa — uni ham yopamiz.
        if _active.get(partner_id, (None, None))[1] == session_id:
            _active.pop(partner_id, None)
        with self._conn() as c:
            c.execute(
                "UPDATE sessions SET ended_at=? WHERE id=? AND ended_at IS NULL",
                (_iso(), session_id),
            )
        return partner_id

    def bump_msgs(self, session_id):
        with self._conn() as c:
            c.execute("UPDATE sessions SET msgs = msgs + 1 WHERE id=?",
                      (session_id,))

    def load_active(self):
        """Bot qayta ishga tushganda tugallanmagan sessiyalarni yopadi.

        Restartdan keyin suhbatni tiklamaymiz: user allaqachon "menyu" holatida
        deb o'ylaydi, xabari kutilmaganda begonaga ketib qolmasligi kerak.
        """
        _active.clear()
        with self._conn() as c:
            c.execute("UPDATE sessions SET ended_at=? WHERE ended_at IS NULL",
                      (_iso(),))
            c.execute("DELETE FROM queue")

    # ----------------------------------------------------------------- #
    # Shikoyat
    # ----------------------------------------------------------------- #

    def add_report(self, session_id, reporter, target):
        """Shikoyatni yozadi.

        (yozildi, targetning_jami_shikoyatlari) qaytaradi. UNIQUE(session_id,
        reporter) tufayli bitta suhbat uchun bir marta — spam qilib avtoban
        keltirib chiqarib bo'lmaydi.
        """
        with self._conn() as c:
            try:
                c.execute(
                    """INSERT INTO reports(session_id, reporter, target, created_at)
                       VALUES (?, ?, ?, ?)""",
                    (session_id, reporter, target, _iso()),
                )
            except sqlite3.IntegrityError:
                return False, self.report_count(target)
            total = c.execute(
                "SELECT COUNT(DISTINCT reporter) FROM reports WHERE target=?",
                (target,),
            ).fetchone()[0]
        return True, total

    def report_count(self, user_id):
        with self._conn() as c:
            return c.execute(
                "SELECT COUNT(DISTINCT reporter) FROM reports WHERE target=?",
                (user_id,),
            ).fetchone()[0]

    def clear_reports(self, user_id):
        with self._conn() as c:
            c.execute("DELETE FROM reports WHERE target=?", (user_id,))

    # ----------------------------------------------------------------- #
    # Statistika (admin panel uchun)
    # ----------------------------------------------------------------- #

    def stats(self):
        with self._conn() as c:
            total = c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            today = c.execute(
                "SELECT COUNT(*) FROM sessions WHERE started_at >= ?",
                (_now().strftime("%Y-%m-%d"),),
            ).fetchone()[0]
            reports = c.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
            banned = c.execute(
                "SELECT COUNT(*) FROM bans WHERE until > ?", (_iso(),)
            ).fetchone()[0]
            # Xotira keshidan emas, DB'dan: boshqa jarayon ham
            # ishlaydi va `_active` keshini umuman ko'rmaydi.
            active = c.execute(
                "SELECT COUNT(*) FROM sessions WHERE ended_at IS NULL"
            ).fetchone()[0]
        return {
            "sessions_total": total,
            "sessions_today": today,
            "active_now": active,
            "in_queue": self.queue_size(),
            "reports": reports,
            "banned": banned,
        }


_store = None


def get_chat_store():
    """Yagona ChatStore nusxasi (xato bo'lsa None — chaqiruvchilar tekshiradi)."""
    global _store
    if _store is None:
        try:
            _store = ChatStore()
        except Exception as e:
            print(f"ChatStore ochilmadi: {e}")
            return None
    return _store


def is_chatting(user_id):
    """Tez tekshiruv — har bir kelgan xabarda filtr shuni chaqiradi."""
    return user_id in _active
