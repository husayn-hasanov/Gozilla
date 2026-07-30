"""Uchinchi tomon botlarini boshqarish.

Bu modul qaysi bot qaysi platformalar (instagram, tiktok) bilan ishlashi va
qaysi Telegram MTProto akkauntlari shu botga so'rov bera olishini saqlaydi.

Asosiy konfiguratsiya `.env` dagi EXTERNAL_BOTS_JSON orqali olinadi. Eski
bots.db faqat EXTERNAL_BOTS_JSON berilmagan loyihalar uchun fallback sifatida
qoldirilgan.
"""

import json
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "bots.db")
ENV_NAME = "EXTERNAL_BOTS_JSON"
VALID_PLATFORMS = {
    "youtube", "facebook", "instagram", "tiktok", "twitter", "snapchat"
}


class BotStore:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        # .env konfiguratsiyasi ishlatilsa bots.db yaratishning o'zi ham kerak
        # emas. Bu public deploylarda yagona source of truth beradi.
        if not self.managed_by_env:
            self._init_db()

    @property
    def managed_by_env(self) -> bool:
        return bool((os.getenv(ENV_NAME) or "").strip())

    def _env_list(self):
        raw = (os.getenv(ENV_NAME) or "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"{ENV_NAME} yaroqli JSON emas: {exc.msg} "
                f"(pozitsiya {exc.pos})"
            ) from exc
        if not isinstance(data, list):
            raise RuntimeError(f"{ENV_NAME} JSON array bo'lishi kerak")

        result = []
        seen = set()
        for index, item in enumerate(data, start=1):
            if not isinstance(item, dict):
                raise RuntimeError(
                    f"{ENV_NAME}[{index}] object bo'lishi kerak")
            username = str(item.get("username") or "").strip().lstrip("@")
            if not username or any(ch.isspace() for ch in username):
                raise RuntimeError(
                    f"{ENV_NAME}[{index}].username noto'g'ri")
            if username.lower() in seen:
                raise RuntimeError(
                    f"{ENV_NAME}: @{username} takrorlangan")
            seen.add(username.lower())

            platforms = item.get("platforms")
            if not isinstance(platforms, list) or not platforms:
                raise RuntimeError(
                    f"{ENV_NAME}[{index}].platforms bo'sh bo'lmagan array "
                    "bo'lishi kerak")
            platforms = list(dict.fromkeys(
                str(p).strip().lower() for p in platforms if str(p).strip()))
            invalid = sorted(set(platforms) - VALID_PLATFORMS)
            if invalid:
                raise RuntimeError(
                    f"{ENV_NAME}[{index}] noma'lum platforma: "
                    + ", ".join(invalid))

            # README'dagi sodda nom — accounts. allowed_users eski DB/API bilan
            # moslik uchun ham qabul qilinadi.
            accounts = item.get("accounts", item.get("allowed_users"))
            if not isinstance(accounts, list) or not accounts:
                raise RuntimeError(
                    f"{ENV_NAME}[{index}].accounts bo'sh bo'lmagan array "
                    "bo'lishi kerak")
            try:
                accounts = list(dict.fromkeys(int(uid) for uid in accounts))
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    f"{ENV_NAME}[{index}].accounts faqat Telegram user ID "
                    "sonlaridan iborat bo'lishi kerak") from exc
            if any(uid <= 0 for uid in accounts):
                raise RuntimeError(
                    f"{ENV_NAME}[{index}].accounts ichida noto'g'ri ID bor")

            result.append({
                "id": index,
                "username": username,
                "platforms": platforms,
                "allowed_users": accounts,
                "active": bool(item.get("active", True)),
            })
        return result

    def _require_database_mode(self):
        if self.managed_by_env:
            raise RuntimeError(
                f"Tashqi botlar {ENV_NAME} orqali boshqarilmoqda. "
                ".env faylini tahrirlang va botni qayta ishga tushiring.")

    def _conn(self):
        return sqlite3.connect(self.path)

    def _init_db(self):
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS external_bots(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE,
                    platforms TEXT,
                    allowed_users TEXT,
                    active INTEGER DEFAULT 1
                )"""
            )
        os.chmod(self.path, 0o600)

    def add(self, username: str, platforms: list, allowed_users: list):
        """Botni bazaga qo'shadi yoki yangilaydi."""
        self._require_database_mode()
        username = username.strip().lstrip("@")
        platforms_str = ",".join(platforms)
        allowed_users_str = json.dumps(allowed_users)
        with self._conn() as c:
            c.execute(
                """INSERT INTO external_bots (username, platforms, allowed_users, active)
                   VALUES (?, ?, ?, 1)
                   ON CONFLICT(username) DO UPDATE SET
                       platforms = excluded.platforms,
                       allowed_users = excluded.allowed_users,
                       active = 1""",
                (username, platforms_str, allowed_users_str)
            )

    def remove(self, username: str) -> bool:
        """Botni bazadan o'chiradi."""
        self._require_database_mode()
        username = username.strip().lstrip("@")
        with self._conn() as c:
            cur = c.execute("DELETE FROM external_bots WHERE username=?", (username,))
            return cur.rowcount > 0

    def set_active(self, username: str, active: bool):
        self._require_database_mode()
        username = username.strip().lstrip("@")
        with self._conn() as c:
            c.execute("UPDATE external_bots SET active=? WHERE username=?", (int(active), username))

    def list(self):
        """Barcha botlarni ro'yxatini qaytaradi."""
        if self.managed_by_env:
            return self._env_list()
        with self._conn() as c:
            rows = c.execute("SELECT id, username, platforms, allowed_users, active FROM external_bots").fetchall()
        
        out = []
        for r in rows:
            out.append({
                "id": r[0],
                "username": r[1],
                "platforms": r[2].split(",") if r[2] else [],
                "allowed_users": json.loads(r[3]) if r[3] else [],
                "active": bool(r[4])
            })
        return out

    def get_for_platform(self, platform: str):
        """Berilgan platformaga (masalan 'instagram') javob beruvchi botlar ro'yxatini qaytaradi."""
        bots = self.list()
        return [b for b in bots if b["active"] and platform in b["platforms"]]
