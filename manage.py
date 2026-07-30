"""Gozilla botining lokal terminal boshqaruvi.

Bu fayl Telegram handler yoki web-server ochmaydi. MTProto sessiyalari va
tashqi bot bog'lanishlari faqat server terminalidan boshqariladi.
"""

import argparse
import asyncio
import getpass
import os
import sys

from dotenv import load_dotenv


def _fail(message):
    print(f"Xato: {message}", file=sys.stderr)
    raise SystemExit(2)


def _print_qr(url):
    import qrcode

    qr = qrcode.QRCode(border=2)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    print()
    for row in matrix:
        print("".join("██" if cell else "  " for cell in row))
    print("\nQR'ni Telegram mobil ilovasida skanerlang:")
    print("Sozlamalar → Qurilmalar → Desktop qurilmani ulash")
    print(f"Zaxira login havolasi: {url}\n")


def _account_store():
    try:
        from account_store import AccountStore
        return AccountStore()
    except Exception as exc:
        _fail(str(exc))


def _require_mtproto():
    try:
        api_id = int(os.getenv("API_ID") or "0")
    except ValueError:
        _fail("API_ID butun son bo'lishi kerak")
    api_hash = (os.getenv("API_HASH") or "").strip()
    if not api_id or not api_hash:
        _fail(".env ichida API_ID va API_HASH sozlanmagan")
    return api_id, api_hash


async def _account_add(args):
    api_id, api_hash = _require_mtproto()
    from qr_login import QrLogin

    qr = QrLogin(api_id, api_hash)
    try:
        url = await qr.start()
        _print_qr(url)

        async def refreshed(new_url):
            print("\nQR eskirdi, yangisi chiqarildi:")
            _print_qr(new_url)

        result = await qr.wait(timeout=args.timeout, on_refresh=refreshed)
        if result[0] == "password":
            password = getpass.getpass("Telegram 2FA paroli: ")
            if not password:
                _fail("2FA paroli kiritilmadi")
            result = await qr.submit_password(password)
        if result[0] != "success":
            _fail("QR skanerlanmadi yoki vaqt tugadi")

        _, session, me = result
        store = _account_store()
        store.add(
            user_id=me.id,
            phone=me.phone_number or "",
            name=" ".join(x for x in (me.first_name, me.last_name) if x),
            is_premium=bool(getattr(me, "is_premium", False)),
            session_string=session,
        )
        print(f"Akkaunt saqlandi: {me.id} — {me.first_name or ''}")

        if not args.no_channel:
            await _setup_channel_for(store, me.id)
    finally:
        await qr.close()


async def _setup_channel_for(store, user_id):
    bot_username = (os.getenv("BOT_USERNAME") or "").strip().lstrip("@")
    if not bot_username or bot_username == "your_bot":
        _fail(".env ichida BOT_USERNAME haqiqiy bot username'iga o'rnatilmagan")
    session = store.get_session(user_id)
    if not session:
        _fail(f"{user_id} akkaunti topilmadi")
    from uploader import setup_storage_channel_from_session
    channel_id = await setup_storage_channel_from_session(
        session, f"@{bot_username}")
    store.set_channel(user_id, channel_id)
    print(f"Storage kanal tayyor: {channel_id}; @{bot_username} kanal administratori.")


async def _account_channel(args):
    _require_mtproto()
    await _setup_channel_for(_account_store(), args.user_id)


def _accounts_list(_args):
    store = _account_store()
    rows = store.list()
    if not rows:
        print("MTProto akkauntlar yo'q.")
        return
    print("ID | holat | premium | storage kanal | nom")
    for row in rows:
        state = "faol" if row["active"] else "o'chiq"
        premium = "ha" if row["is_premium"] else "yo'q"
        channel = store.get_channel(row["user_id"]) or "—"
        print(f"{row['user_id']} | {state} | {premium} | {channel} | "
              f"{row['name'] or '—'}")


def _account_remove(args):
    store = _account_store()
    if not args.yes:
        answer = input(
            f"{args.user_id} akkauntining shifrlangan sessiyasi o'chirilsinmi? "
            "[y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Bekor qilindi.")
            return
    print("O'chirildi." if store.remove(args.user_id) else "Akkaunt topilmadi.")


def _account_active(args):
    store = _account_store()
    known = {row["user_id"] for row in store.list()}
    if args.user_id not in known:
        _fail("akkaunt topilmadi")
    store.set_active(args.user_id, args.enabled)
    print("Akkaunt yoqildi." if args.enabled else "Akkaunt vaqtincha o'chirildi.")


def _bots_list(_args):
    from bot_store import BotStore
    try:
        rows = BotStore().list()
    except RuntimeError as exc:
        _fail(str(exc))
    if not rows:
        print("Tashqi bot bog'lanishlari yo'q.")
        return
    print("Bot | holat | platformalar | MTProto akkauntlar")
    for row in rows:
        state = "faol" if row["active"] else "o'chiq"
        print(f"@{row['username']} | {state} | "
              f"{','.join(row['platforms']) or '—'} | "
              f"{','.join(map(str, row['allowed_users'])) or '—'}")


def _bots_validate(_args):
    from bot_store import BotStore
    try:
        rows = BotStore().list()
    except RuntimeError as exc:
        _fail(str(exc))
    if not rows:
        print("EXTERNAL_BOTS_JSON to'g'ri; tashqi botlar sozlanmagan.")
        return
    known = {row["user_id"] for row in _account_store().list()}
    missing = sorted({
        uid for row in rows for uid in row["allowed_users"] if uid not in known
    })
    if missing:
        _fail("accounts.db ichida topilmagan MTProto ID: " +
              ", ".join(map(str, missing)))
    print(f"EXTERNAL_BOTS_JSON to'g'ri: {len(rows)} ta bot, "
          f"{len(known)} ta mavjud MTProto akkaunt.")


def _keygen(_args):
    from cryptography.fernet import Fernet
    print(Fernet.generate_key().decode())


def build_parser():
    parser = argparse.ArgumentParser(
        description="Gozilla lokal terminal boshqaruvi")
    groups = parser.add_subparsers(dest="group", required=True)

    keygen = groups.add_parser(
        "keygen", help="SESSION_KEY uchun yangi Fernet kalit chiqarish")
    keygen.set_defaults(func=_keygen)

    accounts = groups.add_parser(
        "accounts", help="MTProto user-accountlarni boshqarish")
    account_cmd = accounts.add_subparsers(dest="command", required=True)
    account_cmd.add_parser("list", help="akkauntlarni ko'rish").set_defaults(
        func=_accounts_list)
    add = account_cmd.add_parser("add", help="QR orqali akkaunt qo'shish")
    add.add_argument("--timeout", type=int, default=180,
                     help="QR kutish vaqti, sekund (standart: 180)")
    add.add_argument("--no-channel", action="store_true",
                     help="storage kanalni hozir yaratmaslik")
    add.set_defaults(async_func=_account_add)
    channel = account_cmd.add_parser(
        "setup-channel", help="akkaunt uchun storage kanal yaratish")
    channel.add_argument("user_id", type=int)
    channel.set_defaults(async_func=_account_channel)
    remove = account_cmd.add_parser("remove", help="akkauntni o'chirish")
    remove.add_argument("user_id", type=int)
    remove.add_argument("--yes", action="store_true",
                        help="tasdiqlash savolisiz o'chirish")
    remove.set_defaults(func=_account_remove)
    for name, enabled in (("enable", True), ("disable", False)):
        command = account_cmd.add_parser(name)
        command.add_argument("user_id", type=int)
        command.set_defaults(func=_account_active, enabled=enabled)

    bots = groups.add_parser(
        "bots", help=".env dagi tashqi bot konfiguratsiyasini tekshirish")
    bot_cmd = bots.add_subparsers(dest="command", required=True)
    bot_cmd.add_parser("list", help="EXTERNAL_BOTS_JSON ni ko'rish").set_defaults(
        func=_bots_list)
    bot_cmd.add_parser(
        "validate",
        help="JSON va MTProto account ID'larini tekshirish"
    ).set_defaults(func=_bots_validate)
    return parser


def main():
    load_dotenv()
    args = build_parser().parse_args()
    if hasattr(args, "async_func"):
        asyncio.run(args.async_func(args))
    else:
        args.func(args)


if __name__ == "__main__":
    main()
