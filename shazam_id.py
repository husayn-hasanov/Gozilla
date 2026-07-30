"""
Shazam — qo'shiqni tanib olish yordamchisi.

shazamio: bepul, API kalit talab qilmaydigan kutubxona. Audio/video fayldan
ffmpeg bilan qisqa parcha ajratib, Shazam bazasidan qo'shiqni qidiradi.

    pip install shazamio

Tizimda FFmpeg ham bo'lishi shart (bu loyihada allaqachon talab qilinadi).
"""

import asyncio
import os
import tempfile

# Shazamga yuboriladigan parcha uzunligi (sekund). Qisqa parcha — tezroq, va
# odatda qo'shiqni tanish uchun yetarli.
CLIP_SECONDS = 30


async def _ffmpeg_extract(src, dst, seconds=CLIP_SECONDS):
    """Manba fayldan `seconds` sekundlik mono audio ajratadi (wav).

    Video ham, ovozli xabar (ogg) ham, mp3/m4a ham bir xil normallashtiriladi —
    shunda Shazam har qanday kirish formatini bir xil ko'radi. Muvaffaqiyatda
    True qaytaradi.
    """
    cmd = [
        "ffmpeg", "-y", "-nostdin",
        "-i", src,
        "-t", str(seconds),
        "-vn",            # video oqimini tashlab, faqat audio
        "-ac", "1",       # mono
        "-ar", "44100",   # standart sample rate
        dst,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.communicate()
    return (
        proc.returncode == 0
        and os.path.exists(dst)
        and os.path.getsize(dst) > 0
    )


async def recognize_path(path):
    """Bitta audio/video fayldan qo'shiqni aniqlaydi.

    Qaytaradi: dict {title, artist, url, cover} yoki topilmasa None.
    shazamio o'rnatilmagan bo'lsa ImportError ko'tariladi (chaqiruvchi ushlaydi).
    """
    from shazamio import Shazam

    with tempfile.TemporaryDirectory() as tmp:
        clip = os.path.join(tmp, "clip.wav")
        # ffmpeg parcha ajrata olsa — o'shani, aks holda asl faylni beramiz.
        target = clip if await _ffmpeg_extract(path, clip) else path

        shazam = Shazam()
        # shazamio versiyasiga qarab metod nomi farq qiladi: yangi — recognize,
        # eski — recognize_song.
        recognize = getattr(shazam, "recognize", None) or shazam.recognize_song
        out = await recognize(target)

    track = (out or {}).get("track")
    if not track:
        return None

    images = track.get("images") or {}
    share = track.get("share") or {}
    return {
        "title": track.get("title") or "",
        "artist": track.get("subtitle") or "",
        "url": track.get("url") or share.get("href") or "",
        "cover": images.get("coverart") or images.get("background") or "",
    }
