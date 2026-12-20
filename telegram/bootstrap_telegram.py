"""Authorize the pilot account interactively and verify its identity."""

import argparse
import asyncio
import os
import re
import sys
from getpass import getpass
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.tl import types


async def sign_in(client: TelegramClient, phone: str) -> None:
    sent = await client.send_code_request(phone)
    delivery = sent.type
    if isinstance(delivery, types.auth.SentCodeTypeApp):
        print("Check the Telegram service chat in an existing session of the pilot account.")
    elif isinstance(delivery, types.auth.SentCodeTypeEmailCode):
        print(f"Check the login email: {delivery.email_pattern}")
    elif isinstance(delivery, (types.auth.SentCodeTypeSms, types.auth.SentCodeTypeSmsWord, types.auth.SentCodeTypeSmsPhrase)):
        print("Check SMS on the pilot number.")
    else:
        print(f"Telegram selected delivery type: {type(delivery).__name__}")

    code = getpass("Telegram login code (Enter to stop): ").strip()
    if not code:
        raise SystemExit("Login stopped.")
    try:
        await client.sign_in(phone, code, phone_code_hash=sent.phone_code_hash)
    except SessionPasswordNeededError:
        await client.sign_in(password=getpass("Telegram two-step password: "))


async def sign_in_with_qr(client: TelegramClient) -> None:
    import qrcode

    print("On the pilot phone open Telegram > Settings > Devices > Link Desktop Device.")
    input("With the scanner ready, press Enter to generate a QR code: ")
    login = await client.qr_login()
    for attempt in range(3):
        if attempt:
            print("The QR expired. Scan the new one below.")
            await login.recreate()
        qr = qrcode.QRCode(border=4)
        qr.add_data(login.url)
        qr.print_ascii(tty=False, invert=True)
        sys.stdout.flush()
        try:
            await login.wait()
        except TimeoutError:
            continue
        except SessionPasswordNeededError:
            await client.sign_in(password=getpass("Telegram two-step password: "))
        return
    raise SystemExit("No QR code was confirmed in time. Run --qr again with the scanner ready.")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qr", action="store_true", help="Authorize from the Telegram mobile app by QR.")
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit("Run from an interactive terminal (ssh -t).")

    os.umask(0o077)
    root = Path(__file__).resolve().parent
    api_id = input("App api_id: ").strip()
    api_hash = getpass("App api_hash: ").strip()
    if not re.fullmatch(r"[0-9]+", api_id) or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
        raise SystemExit("Invalid application credential format.")
    phone = re.sub(r"[\s()-]", "", getpass("Pilot phone (+country code): "))
    if not re.fullmatch(r"\+[1-9][0-9]{6,14}", phone):
        raise SystemExit("Use the international phone format.")

    client = TelegramClient(str(root / "pilot"), int(api_id), api_hash, receive_updates=args.qr)
    client.session.save_entities = False
    try:
        await client.connect()
        was_authorized = await client.is_user_authorized()
        if not was_authorized:
            if args.qr:
                await sign_in_with_qr(client)
            else:
                await sign_in(client, phone)
        account = await client.get_me()
        if account is None or account.phone != phone[1:]:
            if account is not None and not was_authorized:
                await client.log_out()
            raise SystemExit("Session belongs to a different account. Stop and inspect it.")
        config = root / ".env"
        try:
            with config.open("x", encoding="utf-8") as file:
                file.write(f"TG_API_ID={api_id}\nTG_API_HASH={api_hash}\nSESSION_PATH={root / 'pilot.session'}\n")
        except FileExistsError:
            print("Session verified. Existing .env was retained.")
        else:
            print("Session verified. Protected configuration saved.")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())

