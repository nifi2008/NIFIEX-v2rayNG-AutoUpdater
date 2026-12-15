import asyncio
import getpass

from telethon import TelegramClient
from telethon.sessions import StringSession


async def main():
    print("Telegram session generator for NIFIEX release publisher")
    api_id = int(input("API ID from my.telegram.org: ").strip())
    api_hash = input("API HASH from my.telegram.org: ").strip()
    phone = input("Your Telegram phone number (with country code): ").strip()

    client = TelegramClient(StringSession(), api_id, api_hash)
    await client.connect()
    try:
        await client.send_code_request(phone)
        code = input("Login code received in Telegram: ").strip()
        try:
            await client.sign_in(phone=phone, code=code)
        except Exception as exc:
            if "SessionPasswordNeededError" not in type(exc).__name__:
                raise
            password = getpass.getpass("Telegram two-step verification password: ")
            await client.sign_in(password=password)

        print("\nLOGIN SUCCESSFUL. Copy the full line below into GitHub Secret TELEGRAM_SESSION_STRING.")
        print("Do not share this session string with anyone. It gives access to your Telegram account.")
        print("\n" + client.session.save() + "\n")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
