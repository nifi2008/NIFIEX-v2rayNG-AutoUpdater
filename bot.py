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
CACHE_FILE = Path("data/release_cache.json")

# Telegram's remote-URL fetch limit for documents is 20 MB.
# Larger files are downloaded to the runner and uploaded through the Local Bot API,
# which supports files up to 2 GB.
DIRECT_URL_LIMIT = 20 * 1024 * 1024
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
    try:
        payload = response.json()
    except ValueError:
        response.raise_for_status()
        raise RuntimeError(f"Invalid Telegram response: {response.text[:500]}")
    if not response.ok or not payload.get("ok"):
        description = payload.get("description", response.text[:500])
        raise RuntimeError(
            f"Telegram Bot API error (HTTP {response.status_code}): {description}"
        )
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
                "link_preview_options": {"is_disabled": True},
            },
            timeout=90,
        )
        api_result(response)
        text = text[len(part):]
        if text:
            time.sleep(0.7)


def send_document_url(asset: dict, project: str, version: str) -> None:
    name = asset["name"]
    caption = (
        f"📦 <b>{html.escape(project)}</b> · <code>{html.escape(version)}</code>\n"
        f"📄 <code>{html.escape(name)}</code>"
    )
    response = REQUEST.post(
        bot_api("sendDocument"),
        data={
            "chat_id": CHAT_ID,
            "document": asset["browser_download_url"],
            "caption": caption,
            "parse_mode": "HTML",
        },
        timeout=(45, 600),
    )
    api_result(response)


def download_asset(asset: dict) -> tuple[str, str]:
    name = asset.get("name") or "release-file"
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    if not url:
        raise RuntimeError(f"GitHub download URL is missing for {name}")
    if size > MAX_UPLOAD_BYTES:
        raise RuntimeError(
            f"{name} is {size} bytes and exceeds the Local Bot API 2 GB limit"
        )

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
        if actual_size == 0:
            raise RuntimeError(f"{name} downloaded as an empty file")
        print(f"Downloaded large asset {name} ({actual_size} bytes)")
        return temp_name, name
    except Exception:
        if temp_name and os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def send_document_file(path: str, original_name: str, project: str, version: str) -> None:
    caption = (
        f"📦 <b>{html.escape(project)}</b> · <code>{html.escape(version)}</code>\n"
        f"📄 <code>{html.escape(original_name)}</code>"
    )
    with open(path, "rb") as file_handle:
        response = REQUEST.post(
            bot_api("sendDocument"),
            data={
                "chat_id": CHAT_ID,
                "caption": caption,
                "parse_mode": "HTML",
            },
            files={"document": (original_name, file_handle, "application/octet-stream")},
            timeout=(60, 3600),
        )
    api_result(response)


def send_release_assets(
    assets: list[dict],
    project: str,
    version: str,
    already_sent: set[str],
    mark_sent,
) -> None:
    remaining = [asset for asset in assets if asset.get("name") not in already_sent]
    if not remaining:
        print(f"All assets for {project} {version} were already sent")
        return

    send_message(
        f"🚀 <b>شروع ارسال فایل‌های {html.escape(project)}</b>\n"
        f"📦 نسخه: <code>{html.escape(version)}</code>\n"
        f"📁 فایل‌های باقی‌مانده: <b>{len(remaining)}</b>\n"
        "⏳ فایل‌ها به‌ترتیب و هرکدام در یک پیام مستقل ارسال می‌شوند."
    )

    for index, asset in enumerate(remaining, start=1):
        name = asset.get("name") or "release-file"
        size = int(asset.get("size") or 0)
        print(f"Sending {index}/{len(assets)}: {name} ({size} bytes)")
        if size <= DIRECT_URL_LIMIT:
            # Telegram fetches the GitHub asset directly; it is not downloaded by Actions.
            send_document_url(asset, project, version)
        else:
            # Only large assets consume runner disk and GitHub Actions bandwidth.
            path, original_name = download_asset(asset)
            try:
                send_document_file(path, original_name, project, version)
            finally:
                if os.path.exists(path):
                    os.remove(path)
        # Persist each successful file immediately. If a later upload fails,
        # the next run resumes at the first unsent asset instead of duplicating files.
        mark_sent(name)
        time.sleep(1.2)

    send_message(
        f"✅ <b>ارسال فایل‌های نسخه {html.escape(version)} از {html.escape(project)} تمام شد.</b>\n"
        f"📨 {len(remaining)} فایل در پیام‌های جداگانه ارسال شد."
    )


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print(f"Warning: {path} is unreadable; starting with an empty cache/state")
        return default


def load_state() -> dict:
    raw = load_json(STATE_FILE, {"sent": {}})
    if isinstance(raw.get("sent_ids"), list):
        return {"sent": {"2dust/v2rayNG": [str(x) for x in raw["sent_ids"]]}}
    raw.setdefault("sent", {})
    return raw


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def load_cache() -> dict:
    raw = load_json(CACHE_FILE, {"repositories": {}})
    raw.setdefault("repositories", {})
    return raw


def save_cache(cache: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def get_releases(repo: str, cache: dict) -> list[dict[str, Any]]:
    cached = cache["repositories"].get(repo, {})
    headers = {}
    if cached.get("etag"):
        headers["If-None-Match"] = cached["etag"]

    url = f"https://api.github.com/repos/{repo}/releases"
    response = REQUEST.get(
        url, params={"per_page": 100, "page": 1}, headers=headers, timeout=60
    )

    if response.status_code == 304 and cached.get("releases") is not None:
        print(f"GitHub releases unchanged for {repo}; using ETag cache")
        return cached["releases"]

    if response.status_code == 403 and cached.get("releases") is not None:
        print(f"GitHub API rate limit for {repo}; using last cached release list")
        return cached["releases"]

    response.raise_for_status()
    releases = [item for item in response.json() if not item.get("draft")]
    cache["repositories"][repo] = {
        "etag": response.headers.get("ETag"),
        "fetched_at": int(time.time()),
        "releases": releases,
    }
    print(f"Fetched {len(releases)} releases for {repo}")
    return releases


def releases_after_baseline(releases, baseline_id, repo):
    index = next(
        (i for i, item in enumerate(releases) if str(item["id"]) == str(baseline_id)),
        None,
    )
    if index is None:
        stable = next(
            (i for i, item in enumerate(releases) if not item["prerelease"]), None
        )
        if stable is None:
            raise RuntimeError(f"Could not locate stable baseline for {repo}")
        index = stable
        print(f"Baseline for {repo} not found; using {releases[index]['tag_name']}")
    return releases[:index]


def is_publishable_asset(asset):
    name = (asset.get("name") or "").lower()
    if not name or name.endswith(
        (".sig", ".asc", ".sha256", ".sha512", ".md5", ".blockmap")
    ):
        return False
    if "source code" in name or name in {"checksums.txt", "sha256sums.txt"}:
        return False
    if name.startswith(("v2rayn-public-key", "public-key")):
        return False
    return name.endswith(
        (
            ".apk", ".zip", ".exe", ".msix", ".msi", ".deb", ".rpm",
            ".dmg", ".pkg", ".ipa", ".appimage", ".tar.gz", ".7z",
        )
    )


def asset_sort_key(asset, repo):
    name = (asset.get("name") or "").lower()
    if repo == "2dust/v2rayNG":
        for i, arch in enumerate(APK_ORDER):
            if name.endswith(f"_{arch}.apk") and "-fdroid_" not in name:
                return (i, name)
        return (99, name)
    priorities = [
        ("android", 0), (".apk", 0), ("windows", 1), (".exe", 1),
        (".msix", 1), (".msi", 1), ("linux", 2), (".appimage", 2),
        (".deb", 2), (".rpm", 2), ("macos", 3), (".dmg", 3),
        (".pkg", 3), ("ios", 4), (".ipa", 4),
    ]
    for token, priority in priorities:
        if token in name:
            return (priority, name)
    return (5, name)


def release_message(project, release, assets):
    title = html.escape(release.get("name") or release.get("tag_name") or "بدون عنوان")
    tag = html.escape(release.get("tag_name") or "")
    status = (
        "🧪 نسخه آزمایشی (Pre-release)"
        if release.get("prerelease")
        else "✅ نسخه رسمی (Stable)"
    )
    date = html.escape(release.get("published_at") or release.get("created_at") or "نامشخص")
    url = html.escape(release.get("html_url") or "", quote=True)
    raw_changes = (
        (release.get("body") or "").strip()
        or "توضیحات تغییرات برای این نسخه ثبت نشده است."
    )
    if len(raw_changes) > 2200:
        raw_changes = (
            raw_changes[:2200].rsplit("\n", 1)[0]
            + "\n\n… ادامه تغییرات در صفحه رسمی GitHub"
        )
    changes = html.escape(raw_changes)
    return "\n".join(
        [
            "━━━━━━━━━━━━━━━━━━",
            f"🚀 <b>NIFIEX · {html.escape(project)}</b>",
            "✨ <b>نسخه جدید منتشر شد</b>",
            "",
            f"📦 <b>{title}</b>",
            f"🏷 نسخه: <code>{tag}</code>",
            f"🔖 وضعیت: {status}",
            f"🗓 تاریخ انتشار: {date}",
            "",
            "📝 <b>تغییرات نسخه</b>",
            changes,
            "",
            f"📁 تعداد فایل‌های قابل‌ارسال: <b>{len(assets)}</b>",
            f'<a href="{url}">مشاهده انتشار رسمی در GitHub</a>',
            "━━━━━━━━━━━━━━━━━━",
        ]
    )


def main():
    me = api_result(REQUEST.get(bot_api("getMe"), timeout=30)).get("result", {})
    print(f"Using Telegram bot @{me.get('username', 'unknown')}")

    state = load_state()
    state.setdefault("sent_assets", {})
    cache = load_cache()
    queue = []

    # Fetch each repository once; conditional ETags and a persistent cache
    # reduce GitHub API usage and keep the bot working through temporary rate limits.
    for config in REPOSITORIES:
        repo = config["repo"]
        releases = get_releases(repo, cache)
        sent_ids = set(str(x) for x in state["sent"].get(repo, []))
        candidates = releases_after_baseline(releases, config["baseline_id"], repo)
        for release in candidates:
            if str(release["id"]) in sent_ids:
                continue
            assets = [
                asset for asset in release.get("assets", [])
                if is_publishable_asset(asset)
            ]
            if repo == "2dust/v2rayNG":
                assets = [
                    asset for asset in assets
                    if asset["name"].lower().endswith(".apk")
                    and "-fdroid_" not in asset["name"].lower()
                ]
            assets.sort(key=lambda asset: asset_sort_key(asset, repo))
            queue.append(
                (release.get("published_at") or "", config, release, assets)
            )

    # Save the ETag cache even when there are no new releases.
    save_cache(cache)

    # Keep every release together: announce it, send every file, then move on.
    queue.sort(key=lambda item: (item[0], item[1]["repo"]))
    for _, config, release, assets in queue:
        repo = config["repo"]
        version = release.get("tag_name") or ""
        project = config["label"]
        print(f"Publishing {project} {version}; assets={len(assets)}")

        release_id = str(release["id"])
        sent_by_release = state["sent_assets"].setdefault(repo, {})
        already_sent = set(sent_by_release.get(release_id, []))

        if release_id not in set(str(x) for x in state["sent"].get(repo, [])):
            send_message(release_message(project, release, assets))

        def mark_asset_sent(asset_name):
            sent_by_release.setdefault(release_id, [])
            if asset_name not in sent_by_release[release_id]:
                sent_by_release[release_id].append(asset_name)
            save_state(state)

        send_release_assets(assets, project, version, already_sent, mark_asset_sent)

        # Mark the release complete only after every eligible file has been sent.
        state["sent"].setdefault(repo, []).append(release_id)
        state["sent"][repo] = sorted(set(state["sent"][repo]), key=int)
        sent_by_release.pop(release_id, None)
        save_state(state)
        time.sleep(1.5)

    print(
        "Completed. Releases tracked: "
        + str(sum(len(items) for items in state["sent"].values()))
    )


if __name__ == "__main__":
    main()
