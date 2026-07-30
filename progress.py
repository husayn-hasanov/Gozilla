"""Foydalanuvchiga jonli progress (foiz + bar) ko'rsatuvchi yordamchi.

Telegram xabarni tez-tez tahrirlash flood beradi, shuning uchun yangilanish
vaqt (min_interval) yoki foiz qadami (min_step) bo'yicha cheklab turiladi.
"""

import time

_UNITS = ["B", "KB", "MB", "GB", "TB"]


def human(n) -> str:
    n = float(n or 0)
    for unit in _UNITS:
        if n < 1024 or unit == "TB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def bar(pct: float, width: int = 12) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = int(pct / 100 * width)
    return "█" * filled + "░" * (width - filled)


class Progress:
    """Chaqirilganda (current, total) bilan xabarni yangilaydigan throttled callback.

    edit: async funksiya — matnni qabul qilib, xabarni tahrirlaydi
          (masalan status_msg.edit_text yoki query.edit_message_text).
    """

    def __init__(self, edit, prefix="📤 Yuklanmoqda", min_interval=2.5, min_step=5):
        self._edit = edit
        self.prefix = prefix
        self.min_interval = min_interval
        self.min_step = min_step
        self._last_t = 0.0
        self._last_pct = -100.0

    async def __call__(self, current, total):
        pct = (current / total * 100) if total else 0.0
        now = time.monotonic()
        done = bool(total) and current >= total
        # Tugamagan bo'lsa va na vaqt, na qadam yetarli bo'lmasa — o'tkazib yuboramiz.
        if not done and (now - self._last_t) < self.min_interval \
                and (pct - self._last_pct) < self.min_step:
            return
        self._last_t = now
        self._last_pct = pct
        text = (f"{self.prefix} {pct:.0f}%\n"
                f"[{bar(pct)}]  {human(current)} / {human(total)}")
        try:
            await self._edit(text)
        except Exception:
            # "message is not modified" yoki flood — jim o'tamiz.
            pass
