import asyncio
import html
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import requests
from telethon import TelegramClient
from telethon.sessions import StringSession

CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_ID = int(os.environ["TELEGRAM_API_ID"])
API_HASH = os.environ["TELEGRAM_API_HASH"]
SESSION_STRING = os.environ["TELEGRAM_SESSION_STRING"]
STATE_FILE = Path("data/sent_releases.json")
MAX_TELEGRAM_BYTES = 2 * 1024 * 1024 * 1024
REQUEST = requests.Session()
REQUEST.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "NIFIEX-Multi-VPN-Release-Publisher",
})

# Only releases newer than each repository's latest stable baseline are queued.
# Existing v2rayNG history is retained to avoid reposting what was already sent.
REPOSITORIES = [
    {
        "repo": "2dust/v2rayNG",
        "label": "v2rayNG",
        "baseline_id": "430414641",  # 2.3.15
        "kind": "android",
    },
    {
        "repo": "2dust/v2rayN",
        "label": "v2rayN",
        "baseline_id": "409455931",  # 7.25.6
        "kind": "desktop",
    },
    {
        "repo": "hiddify/hiddify-app",
        "label": "Hiddify",
        "baseline_id": "451019232",  # v5.9.15
        "kind": "multi",
    },
]
APK_ORDER = ("universal", "arm64-v8a", "armeabi-v7a", "arm7", "x86", "x86_64")


def get_releases(repo: str) -> list[dict[str, Any]]:
    result = []
    page = 1
    while True:
        response = REQUEST.get(
            f"https://api.github.com/repos/{repo}/releases",
            params={"per_page": 100, "page": page},
            timeout=60,
        )
        response.raise_for_status()
        batch = response.json()
        if not batch:
            break
        result.extend(x for x in batch if not x.get("draft"))
        if len(batch) < 100:
            break
        page += 1
    return result


def load_state():
    if not STATE_FILE.exists():
        return {"sent": {}}
    raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    # Migrate the previous single-repository state format.
    if isinstance(raw.get("sent_ids"), list):
        return {"sent": {"2dust/v2rayNG": [str(x) for x in raw["sent_ids"]]}}
    raw.setdefault("sent", {})
    return raw


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def releases_after_baseline(releases, baseline_id, repo):
    index = next(
        (i for i, item in enumerate(releases) if str(item["id"]) == str(baseline_id)),
        None,
    )
    if index is None:
        # Fail closed: do not accidentally publish the entire archive if the
        # configured stable baseline disappeared from the public API.
        stable = next((i for i, item in enumerate(releases) if not item["prerelease"]), None)
        if stable is None:
            raise RuntimeError(f"Could not locate stable baseline for {repo}")
        index = stable
        print(f"Baseline for {repo} not found; using {releases[index]['tag_name']}")
    return releases[:index]


def is_publishable_asset(asset):
    name = (asset.get("name") or "").lower()
    if not name or name.endswith((".sig", ".asc", ".sha256", ".sha512", ".md5", ".blockmap")):
        return False
    if "source code" in name or name in {"checksums.txt", "sha256sums.txt"}:
        return False
    if name.startswith(("v2rayn-public-key", "public-key")):
        return False
    if name.endswith((".apk", ".zip", ".exe", ".msix", ".deb", ".rpm", ".dmg",
                      ".pkg", ".ipa", ".appimage", ".tar.gz", ".7z")):
        return True
    return False


def asset_sort_key(asset, repo):
    name = (asset.get("name") or "").lower()
    if repo == "2dust/v2rayNG":
        for i, arch in enumerate(APK_ORDER):
            if name.endswith(f"_{arch}.apk") and "-fdroid_" not in name:
                return (i, name)
        return (99, name)
    # Platform-oriented order for desktop and multi-platform projects.
    priorities = [
        ("android", 0), (".apk", 0),
        ("windows", 1), (".exe", 1), (".msix", 1),
        ("linux", 2), (".appimage", 2), (".deb", 2), (".rpm", 2),
        ("macos", 3), (".dmg", 3), (".pkg", 3),
        ("ios", 4), (".ipa", 4),
    ]
    for token, priority in priorities:
        if token in name:
            return (priority, name)
    return (5, name)


def release_message(project, release, assets):
    title = html.escape(release.get("name") or release.get("tag_name") or "بدون عنوان")
    tag = html.escape(release.get("tag_name") or "")
    status = "🧪 نسخه آزمایشی (Pre-release)" if release.get("prerelease") else "✅ نسخه رسمی (Stable)"
    date = html.escape(release.get("published_at") or release.get("created_at") or "نامشخص")
    url = html.escape(release.get("html_url") or "", quote=True)
    raw_changes = (release.get("body") or "").strip() or "توضیحات تغییرات برای این نسخه ثبت نشده است."\n    if len(raw_changes) > 2400:\n        raw_changes = raw_changes[:2400].rsplit("\\n", 1)[0] + "\\n\\n… ادامه تغییرات در صفحه رسمی GitHub"\n    changes = html.escape(raw_changes)
    return "\n".join([
        "━━━━━━━━━━━━━━━━━━",
        f"🚀 <b>NIFIEX  |  {html.escape(project)}</b>",
        "📢 <b>انتشار نسخه جدید</b>",
        "━━━━━━━━━━━━━━━━━━",
        "",
        f"📦 <b>{title}</b>",
        f"🏷 <b>Version:</b> <code>{tag}</code>",
        f"🔖 <b>وضعیت:</b> {status}",
        f"🗓 <b>تاریخ انتشار:</b> {date}",
        "",
        "📝 <b>تغییرات این نسخه:</b>",
        changes,
        "",
        f"📁 <b>تعداد فایل‌های قابل دریافت:</b> {len(assets)}",
        f'🔗 <a href="{url}">صفحه رسمی انتشار در GitHub</a>',
        "",
        "⬇️ فایل‌های این نسخه در پیام‌های مستقل بعدی ارسال می‌شوند.",
        "━━━━━━━━━━━━━━━━━━",
    ])


async def send_long_message(client, entity, message):
    while message:
        part = message[:3900]
        if len(message) > 3900:
            split_at = part.rfind("\n")
            if split_at > 1000:
                part = part[:split_at]
        await client.send_message(entity, part, parse_mode="html", link_preview=False)
        message = message[len(part):]
        if message:
            await asyncio.sleep(0.7)


async def download_and_send(client, entity, asset, project, version):
    name = asset.get("name") or "release-file"
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    if not url:
        await client.send_message(entity, f"⚠️ لینک فایل {html.escape(name)} در GitHub موجود نیست.")
        return
    if size > MAX_TELEGRAM_BYTES:
        await client.send_message(
            entity,
            f"⚠️ فایل <code>{html.escape(name)}</code> از سقف ۲ گیگابایت بیشتر است؛ "
            f'<a href="{html.escape(url, quote=True)}">لینک رسمی دانلود</a>',
            parse_mode="html",
            link_preview=False,
        )
        return

    suffix = Path(name).suffix or ".bin"
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(prefix="nifiex_", suffix=suffix, delete=False) as temp:
            temp_name = temp.name
            with REQUEST.get(url, stream=True, timeout=(45, 600)) as response:
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        temp.write(chunk)
        actual_size = os.path.getsize(temp_name)
        if actual_size > MAX_TELEGRAM_BYTES:
            raise RuntimeError(f"{name} exceeds Telegram's 2 GB upload limit")
        caption = f"📦 {project} | {version}\n📄 {name}"
        await client.send_file(
            entity,
            temp_name,
            caption=caption[:900],
            force_document=True,
            part_size_kb=512,
        )
    finally:
        if temp_name and os.path.exists(temp_name):
            os.remove(temp_name)
    await asyncio.sleep(1)


async def main():
    state = load_state()
    entity_id = int(CHAT_ID) if CHAT_ID.lstrip("-").isdigit() else CHAT_ID
    client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Telegram session is not authorized. Regenerate TELEGRAM_SESSION_STRING.")
        entity = await client.get_entity(entity_id)

        queue = []
        for config in REPOSITORIES:
            repo = config["repo"]
            releases = get_releases(repo)
            sent_ids = set(str(x) for x in state["sent"].get(repo, []))
            candidates = releases_after_baseline(releases, config["baseline_id"], repo)
            for release in candidates:
                rid = str(release["id"])
                if rid in sent_ids:
                    continue
                assets = [a for a in release.get("assets", []) if is_publishable_asset(a)]
                if repo == "2dust/v2rayNG":
                    assets = [a for a in assets if a["name"].endswith(".apk") and "-fdroid_" not in a["name"]]
                assets.sort(key=lambda a: asset_sort_key(a, repo))
                queue.append((release.get("published_at") or "", config, release, assets))

        queue.sort(key=lambda item: item[0])  # oldest release first across all projects
        for _, config, release, assets in queue:
            repo = config["repo"]
            version = release.get("tag_name") or ""
            print(f"Publishing {config['label']} {version}; assets={len(assets)}")
            await send_long_message(client, entity, release_message(config["label"], release, assets))
            for asset in assets:
                await download_and_send(client, entity, asset, config["label"], version)
            state["sent"].setdefault(repo, []).append(str(release["id"]))
            state["sent"][repo] = sorted(set(state["sent"][repo]), key=int)
            save_state(state)
            await asyncio.sleep(1)
        print(f"Completed. Releases tracked: {sum(len(v) for v in state['sent'].values())}")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
