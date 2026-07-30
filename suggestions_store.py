import os
import sqlite3
import datetime as dt

DB_PATH = os.path.join(os.path.dirname(__file__), "suggestions.db")

class SuggestionStore:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init_db()

    def _conn(self):
        return sqlite3.connect(self.path)

    def _init_db(self):
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS suggestions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT,
                    text TEXT,
                    created_at TEXT,
                    status TEXT DEFAULT 'new'
                )"""
            )

    def add(self, user_id: int, username: str, text: str) -> int:
        now = dt.datetime.utcnow().isoformat()
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO suggestions (user_id, username, text, created_at, status) VALUES (?, ?, ?, ?, 'new')",
                (user_id, username or "", text, now)
            )
            return cur.lastrowid

    def set_status(self, suggestion_id: int, status: str):
        with self._conn() as c:
            c.execute("UPDATE suggestions SET status=? WHERE id=?", (status, suggestion_id))

    def list(self, status_filter=None):
        with self._conn() as c:
            if status_filter:
                rows = c.execute("SELECT id, user_id, username, text, created_at, status FROM suggestions WHERE status=? ORDER BY created_at DESC", (status_filter,)).fetchall()
            else:
                rows = c.execute("SELECT id, user_id, username, text, created_at, status FROM suggestions ORDER BY created_at DESC").fetchall()
        
        out = []
        for r in rows:
            out.append({
                "id": r[0],
                "user_id": r[1],
                "username": r[2],
                "text": r[3],
                "created_at": r[4],
                "status": r[5]
            })
        return out
