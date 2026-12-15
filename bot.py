import html
import json
import os
import time
from pathlib import Path
from typing import Any

import requests

REPO = os.getenv("GITHUB_REPOSITORY_SOURCE", "2dust/v2rayNG")
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.github.com/repos/{REPO}/releases"
STATE_FILE = Path("data/sent_releases.json")
MAX_UPLOAD_BYTES = 49 * 1024 * 1024
SESSION = requests.Session()
SESSION.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "NIFIEX-v2rayNG-AutoUpdater",
})


def telegram(method: str, data: dict[str, Any] | None = None, files=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    response = SESSION.post(url, data=data, files=files, timeout=180)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")
    return payload["result"]


def send_text(message: str):
    while message:
        chunk = message[:4000]
        if len(message) > 4000:
            cut = chunk.rfind("\n")
            if cut > 1000:
                chunk = chunk[:cut]
        telegram("sendMessage", {
            "chat_id": CHAT_ID,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        })
        message = message[len(chunk):]
        if message:
            time.sleep(0.5)


def get_releases():
    releases = []
    page = 1
    while True:
        response = SESSION.get(API, params={"per_page": 100, "page": page}, timeout=45)
        response.raise_for_status()
        batch = response.json()
        if not batch:
            break
        releases.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return releases


def load_state():
    if not STATE_FILE.exists():
        return {"sent_ids": []}
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def release_message(release):
    name = html.escape(release.get("name") or release.get("tag_name") or "بدون عنوان")
    tag = html.escape(release.get("tag_name") or "")
    kind = "🧪 Pre-release / آزمایشی" if release.get("prerelease") else "✅ Stable / رسمی"
    published = html.escape(release.get("published_at") or release.get("created_at") or "نامشخص")
    url = html.escape(release.get("html_url") or "", quote=True)
    body = (release.get("body") or "").strip()
    if not body:
        body = "برای این نسخه توضیحات یا Changelog ثبت نشده است."
    body = html.escape(body)
    assets = release.get("assets", [])
    return "\n".join([
        "🚀 <b>NIFIEX | v2rayNG UPDATE</b>",
        "",
        f"📦 <b>{name}</b>",
        f"🏷 نسخه: <code>{tag}</code>",
        f"🔖 نوع انتشار: {kind}",
        f"🗓 تاریخ انتشار: {published}",
        "",
        "📝 <b>توضیحات و تغییرات نسخه:</b>",
        body,
        "",
        f"📁 تعداد فایل‌های ضمیمه: <b>{len(assets)}</b>",
        f'<a href="{url}">صفحه رسمی این انتشار در GitHub</a>',
        "",
        "⬇️ <b>فایل‌های انتشار در پیام‌های بعدی ارسال می‌شوند.</b>",
    ])


def send_asset(asset):
    name = asset.get("name") or "release-asset"
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    if not url:
        send_text(f"⚠️ <b>{html.escape(name)}</b>\nلینک دانلود در اطلاعات GitHub موجود نیست.")
        return

    if size > MAX_UPLOAD_BYTES:
        send_text(
            f"📎 <b>{html.escape(name)}</b>\n"
            f"حجم: {size / (1024 * 1024):.1f} MB\n"
            "این فایل از محدودیت آپلود مستقیم بزرگ‌تر است؛ لینک رسمی دانلود:\n"
            f'<a href="{html.escape(url, quote=True)}">دانلود از GitHub</a>'
        )
        return

    temp_path = Path("asset.tmp")
    try:
        with SESSION.get(url, stream=True, timeout=(30, 240)) as response:
            response.raise_for_status()
            with temp_path.open("wb") as out:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        out.write(chunk)
        with temp_path.open("rb") as file_obj:
            telegram("sendDocument", {
                "chat_id": CHAT_ID,
                "caption": name[:900],
            }, files={"document": (name, file_obj)})
    finally:
        temp_path.unlink(missing_ok=True)
    time.sleep(0.7)


def main():
    state = load_state()
    sent_ids = set(str(x) for x in state.get("sent_ids", []))
    releases = get_releases()
    if not releases:
        print("No releases found.")
        return

    # On first run, start with the latest release to avoid flooding the channel.
    if not sent_ids:
        pending = [releases[0]]
        print(f"First run: bootstrapping with {releases[0].get('tag_name')}")
    else:
        pending = [r for r in releases if str(r["id"]) not in sent_ids]
        pending.reverse()

    for release in pending:
        rid = str(release["id"])
        print(f"Publishing {release.get('tag_name')} (prerelease={release.get('prerelease')})")
        send_text(release_message(release))
        for asset in release.get("assets", []):
            send_asset(asset)
        sent_ids.add(rid)
        state["sent_ids"] = sorted(sent_ids, key=int)
        save_state(state)
        time.sleep(1)

    print(f"Done. Tracked {len(sent_ids)} releases.")


if __name__ == "__main__":
    main()
