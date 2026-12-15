import html
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
BOT_API_BASE = os.getenv("TELEGRAM_BOT_API_BASE", "http://127.0.0.1:8081").rstrip("/")
STATE_FILE = Path("data/sent_releases.json")
MAX_UPLOAD_BYTES = 2_000_000_000
REQUEST = requests.Session()
REQUEST.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "NIFIEX-Multi-VPN-Release-Publisher",
})
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
if GITHUB_TOKEN:
    REQUEST.headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

REPOSITORIES = [
    {"repo": "2dust/v2rayNG", "label": "v2rayNG", "baseline_id": "430414641"},
    {"repo": "2dust/v2rayN", "label": "v2rayN", "baseline_id": "409455931"},
    {"repo": "hiddify/hiddify-app", "label": "Hiddify", "baseline_id": "451019232"},
]
APK_ORDER = ("universal", "arm64-v8a", "armeabi-v7a", "arm7", "x86", "x86_64")


def bot_api(method: str) -> str:
    return f"{BOT_API_BASE}/bot{BOT_TOKEN}/{method}"


def api_result(response: requests.Response) -> dict:
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram Bot API error: {payload}")
    return payload


def send_message(text: str) -> None:
    while text:
        part = text[:3900]
        if len(text) > 3900:
            split_at = part.rfind("\n")
            if split_at > 1000:
                part = part[:split_at]
        response = REQUEST.post(
            bot_api("sendMessage"),
            json={
                "chat_id": CHAT_ID,
                "text": part,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=90,
        )
        api_result(response)
        text = text[len(part):]
        if text:
            time.sleep(0.7)


def send_document(path: str, original_name: str, caption: str) -> None:
    # Preserve the exact GitHub asset filename; the local tempfile name is never exposed.
    with open(path, "rb") as file_handle:
        response = REQUEST.post(
            bot_api("sendDocument"),
            data={"chat_id": CHAT_ID, "caption": caption[:900]},
            files={"document": (original_name, file_handle, "application/octet-stream")},
            timeout=(60, 3600),
        )
    api_result(response)


def send_document_group(files_to_send: list[tuple[str, str]], project: str, version: str) -> None:
    # Telegram media groups support up to 10 documents in one album.
    media = []
    opened = []
    uploads = {}
    try:
        for index, (path, original_name) in enumerate(files_to_send):
            handle = open(path, "rb")
            opened.append(handle)
            attach_name = f"file{index}"
            item = {"type": "document", "media": f"attach://{attach_name}"}
            if index == 0:
                item["caption"] = f"📦 {project} | {version}\\n📁 {len(files_to_send)} فایل پیوست"
            media.append(item)
            uploads[attach_name] = (original_name, handle, "application/octet-stream")
        response = REQUEST.post(
            bot_api("sendMediaGroup"),
            data={"chat_id": CHAT_ID, "media": json.dumps(media, ensure_ascii=False)},
            files=uploads,
            timeout=(60, 3600),
        )
        api_result(response)
    finally:
        for handle in opened:
            handle.close()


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
    if isinstance(raw.get("sent_ids"), list):
        return {"sent": {"2dust/v2rayNG": [str(x) for x in raw["sent_ids"]]}}
    raw.setdefault("sent", {})
    return raw


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def releases_after_baseline(releases, baseline_id, repo):
    index = next((i for i, item in enumerate(releases) if str(item["id"]) == str(baseline_id)), None)
    if index is None:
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
    return name.endswith((".apk", ".zip", ".exe", ".msix", ".msi", ".deb", ".rpm",
                         ".dmg", ".pkg", ".ipa", ".appimage", ".tar.gz", ".7z"))


def asset_sort_key(asset, repo):
    name = (asset.get("name") or "").lower()
    if repo == "2dust/v2rayNG":
        for i, arch in enumerate(APK_ORDER):
            if name.endswith(f"_{arch}.apk") and "-fdroid_" not in name:
                return (i, name)
        return (99, name)
    priorities = [
        ("android", 0), (".apk", 0), ("windows", 1), (".exe", 1), (".msix", 1),
        (".msi", 1), ("linux", 2), (".appimage", 2), (".deb", 2), (".rpm", 2),
        ("macos", 3), (".dmg", 3), (".pkg", 3), ("ios", 4), (".ipa", 4),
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
    raw_changes = (release.get("body") or "").strip() or "توضیحات تغییرات برای این نسخه ثبت نشده است."
    if len(raw_changes) > 2400:
        raw_changes = raw_changes[:2400].rsplit("\n", 1)[0] + "\n\n… ادامه تغییرات در صفحه رسمی GitHub"
    changes = html.escape(raw_changes)
    return "\n".join([
        "━━━━━━━━━━━━━━━━━━",
        f"🚀 <b>NIFIEX | {html.escape(project)}</b>",
        "📢 <b>انتشار نسخه جدید</b>",
        "",
        f"📦 <b>{title}</b>",
        f"🏷 <b>Version:</b> <code>{tag}</code>",
        f"🔖 <b>وضعیت:</b> {status}",
        f"🗓 <b>تاریخ انتشار:</b> {date}",
        "",
        "📝 <b>تغییرات این نسخه:</b>",
        changes,
        "",
        f"📁 <b>تعداد فایل‌ها:</b> {len(assets)}",
        f'<a href="{url}">صفحه رسمی انتشار در GitHub</a>',
        "",
        "⬇️ فایل‌های این نسخه پس از این معرفی، به‌صورت آلبوم و در کنار هم ارسال می‌شوند.",
        "━━━━━━━━━━━━━━━━━━",
    ])


def download_asset(asset):
    name = asset.get("name") or "release-file"
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    if not url:
        print(f"Skipping {name}: GitHub download URL is missing")
        return None
    if size > MAX_UPLOAD_BYTES:
        print(f"Skipping {name}: exceeds Telegram's 2 GB upload limit")
        return None

    suffix = Path(name).suffix or ".bin"
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(prefix="nifiex_", suffix=suffix, delete=False) as temp:
            temp_name = temp.name
            with REQUEST.get(url, stream=True, timeout=(45, 900)) as response:
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        temp.write(chunk)
        actual_size = os.path.getsize(temp_name)
        if actual_size > MAX_UPLOAD_BYTES:
            raise RuntimeError(f"{name} exceeds Telegram's 2 GB upload limit")
        print(f"Downloaded {name} ({actual_size} bytes)")
        return (temp_name, name)
    except Exception:
        if temp_name and os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def download_and_send_assets(assets, project, version):
    downloaded = []
    try:
        for asset in assets:
            item = download_asset(asset)
            if item:
                downloaded.append(item)

        if not downloaded:
            return

        if len(downloaded) == 1:
            path, original_name = downloaded[0]
            send_document(path, original_name, f"📦 {project} | {version}\\n📄 {original_name}")
        else:
            # Split only when necessary: Telegram allows at most 10 documents per album.
            for offset in range(0, len(downloaded), 10):
                send_document_group(downloaded[offset:offset + 10], project, version)
                time.sleep(1)
    finally:
        for path, _ in downloaded:
            if os.path.exists(path):
                os.remove(path)


def main():
    # Verify the local Bot API server and bot token before checking releases.
    me = api_result(REQUEST.get(bot_api("getMe"), timeout=30)).get("result", {})
    print(f"Using Telegram bot @{me.get('username', 'unknown')}")
    state = load_state()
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
                assets = [a for a in assets if a["name"].lower().endswith(".apk") and "-fdroid_" not in a["name"].lower()]
            assets.sort(key=lambda a: asset_sort_key(a, repo))
            queue.append((release.get("published_at") or "", config, release, assets))

    queue.sort(key=lambda item: item[0])
    for _, config, release, assets in queue:
        repo = config["repo"]
        version = release.get("tag_name") or ""
        print(f"Publishing {config['label']} {version}; assets={len(assets)}")
        send_message(release_message(config["label"], release, assets))
        download_and_send_assets(assets, config["label"], version)
        state["sent"].setdefault(repo, []).append(str(release["id"]))
        state["sent"][repo] = sorted(set(state["sent"][repo]), key=int)
        save_state(state)
        time.sleep(1)

    print(f"Completed. Releases tracked: {sum(len(v) for v in state['sent'].values())}")


if __name__ == "__main__":
    main()
