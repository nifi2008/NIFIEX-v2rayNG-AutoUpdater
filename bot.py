import html
import json
import os
import re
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
# Start at the newest official (non-pre-release) version available when this
# publisher was configured. Releases newer than it, including pre-releases,
# are included; older archive releases are ignored.
INITIAL_BASELINE_RELEASE_ID = "430414641"  # v2.3.15
APK_ORDER = ("universal", "arm64-v8a", "armeabi-v7a", "x86", "x86_64")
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
        return {"sent_ids": [], "baseline_release_id": INITIAL_BASELINE_RELEASE_ID}
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    state.setdefault("sent_ids", [])
    state.setdefault("baseline_release_id", INITIAL_BASELINE_RELEASE_ID)
    return state


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def baseline_window(releases, state):
    baseline_id = str(state.get("baseline_release_id") or INITIAL_BASELINE_RELEASE_ID)
    baseline_index = next(
        (i for i, release in enumerate(releases) if str(release.get("id")) == baseline_id),
        None,
    )
    if baseline_index is None:
        # If GitHub no longer returns the configured baseline, use the latest
        # official release rather than accidentally publishing the full archive.
        baseline_index = next(
            (i for i, release in enumerate(releases) if not release.get("prerelease")),
            0,
        )
        baseline_id = str(releases[baseline_index]["id"])
        state["baseline_release_id"] = baseline_id
    return releases[:baseline_index + 1]


def ordered_apk_assets(release):
    # Publish only the regular APK builds shown in the channel's desired list.
    # Skip F-Droid duplicates, signatures, public keys and source archives.
    assets = [
        asset for asset in release.get("assets", [])
        if (asset.get("name") or "").endswith(".apk")
        and "-fdroid_" not in (asset.get("name") or "")
    ]

    def order(asset):
        name = (asset.get("name") or "").lower()
        for index, architecture in enumerate(APK_ORDER):
            if name.endswith(f"_{architecture}.apk"):
                return (index, name)
        return (len(APK_ORDER), name)

    return sorted(assets, key=order)


def release_message(release):
    name = html.escape(release.get("name") or release.get("tag_name") or "بدون عنوان")
    tag = html.escape(release.get("tag_name") or "")
    kind = "🧪 نسخه آزمایشی (Pre-release)" if release.get("prerelease") else "✅ نسخه رسمی (Stable)"
    published = html.escape(release.get("published_at") or release.get("created_at") or "نامشخص")
    url = html.escape(release.get("html_url") or "", quote=True)
    body = (release.get("body") or "").strip()
    if not body:
        body = "برای این نسخه توضیحات یا Changelog ثبت نشده است."
    body = html.escape(body)
    apk_assets = ordered_apk_assets(release)

    return "\n".join([
        "━━━━━━━━━━━━━━━━━━",
        "🚀 <b>NIFIEX  |  v2rayNG</b>",
        "📢 <b>انتشار نسخه جدید</b>",
        "━━━━━━━━━━━━━━━━━━",
        "",
        f"📦 <b>{name}</b>",
        f"🏷 <b>Version:</b> <code>{tag}</code>",
        f"🔖 <b>وضعیت انتشار:</b> {kind}",
        f"🗓 <b>تاریخ:</b> {published}",
        "",
        "📝 <b>تغییرات این نسخه:</b>",
        body,
        "",
        f"📲 <b>تعداد فایل‌های APK:</b> {len(apk_assets)}",
        f'🔗 <a href="{url}">مشاهده انتشار در GitHub</a>',
        "",
        "⬇️ <b>فایل‌های نصب در پیام‌های بعدی، به‌ترتیب معماری ارسال می‌شوند.</b>",
        "━━━━━━━━━━━━━━━━━━",
    ])


def send_asset(asset, release):
    name = asset.get("name") or "release.apk"
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    version = html.escape(release.get("tag_name") or "")
    if not url:
        send_text(f"⚠️ لینک دانلود فایل <code>{html.escape(name)}</code> موجود نیست.")
        return

    if size > MAX_UPLOAD_BYTES:
        send_text(
            f"📎 <b>{html.escape(name)}</b>\n"
            f"نسخه: <code>{version}</code>\n"
            f"حجم: {size / (1024 * 1024):.1f} MB\n"
            "این فایل از محدودیت آپلود مستقیم بزرگ‌تر است؛ لینک رسمی دانلود:\n"
            f'<a href="{html.escape(url, quote=True)}">دانلود APK</a>'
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
        caption = f"📱 v2rayNG {version}\n📦 {name}"
        with temp_path.open("rb") as file_obj:
            telegram("sendDocument", {
                "chat_id": CHAT_ID,
                "caption": caption[:900],
            }, files={"document": (name, file_obj)})
    finally:
        temp_path.unlink(missing_ok=True)
    time.sleep(0.8)


def main():
    state = load_state()
    sent_ids = set(str(x) for x in state.get("sent_ids", []))
    releases = get_releases()
    if not releases:
        print("No releases found.")
        return

    eligible = baseline_window(releases, state)
    pending = [r for r in eligible if str(r["id"]) not in sent_ids]
    pending.reverse()  # oldest to newest, with each release kept together

    if not pending:
        print("No new releases to publish.")
        return

    for release in pending:
        rid = str(release["id"])
        print(f"Publishing {release.get('tag_name')} (prerelease={release.get('prerelease')})")
        # First send the release announcement/changelog, then its APK files.
        send_text(release_message(release))
        for asset in ordered_apk_assets(release):
            send_asset(asset, release)
        sent_ids.add(rid)
        state["sent_ids"] = sorted(sent_ids, key=int)
        save_state(state)
        time.sleep(1)

    print(f"Done. Tracked {len(sent_ids)} releases.")


if __name__ == "__main__":
    main()
