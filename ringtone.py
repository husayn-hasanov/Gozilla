"""Qo'shiqdan ringtone — 30 soniyalik parcha kesish (FFmpeg, shazam_id uslubida).

Kesilgan parcha yumshoq eshitilishi uchun boshiga 0.5s fade-in, oxiriga 2s
fade-out qo'yiladi (shu sabab -c copy emas, qayta enkodlanadi — 30 soniya
uchun bu juda tez).
"""

import asyncio
import os

RING_SECONDS = 30
FADE_OUT = 2.0


async def probe_duration(path):
    """Fayl davomiyligini (sekund, float) qaytaradi; aniqlab bo'lmasa None."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "quiet",
        "-show_entries", "format=duration", "-of", "csv=p=0", path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    if proc.returncode != 0:
        return None
    try:
        return float(out.decode().strip())
    except ValueError:
        return None


async def cut(src, dst, start, seconds=RING_SECONDS):
    """`src` dan `start` sekunddan boshlab parcha kesib `dst` (mp3) ga yozadi.

    Muvaffaqiyatda True. Fade-lar parcha ichida: in 0.5s, out oxirgi 2s.
    """
    fade = (f"afade=t=in:st=0:d=0.5,"
            f"afade=t=out:st={max(0.0, seconds - FADE_OUT)}:d={FADE_OUT}")
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-nostdin",
        "-ss", str(max(0.0, start)),
        "-i", src,
        "-t", str(seconds),
        "-vn",                      # muqova rasmini tashlab, faqat audio
        "-af", fade,
        "-c:a", "libmp3lame", "-b:a", "192k",
        dst,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.communicate()
    return (proc.returncode == 0
            and os.path.exists(dst)
            and os.path.getsize(dst) > 0)


def pick_start(duration, part, seconds=RING_SECONDS):
    """Parcha boshlanish nuqtasi: part = 'b' (bosh) | 'm' (o'rta) | 'e' (oxir).

    'm' — qo'shiqning ~40% joyidan (xor odatda shu atrofda boshlanadi).
    Natija har doim [0, duration - seconds] oralig'iga qisiladi.
    """
    if part == "m":
        start = duration * 0.4
    elif part == "e":
        start = duration - seconds - 3
    else:
        start = 0.0
    return max(0.0, min(start, max(0.0, duration - seconds)))
