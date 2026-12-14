from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .engine import check_cancel, run_process
from .models import BiliError

REPOSITORY = "https://github.com/yt-dlp/yt-dlp"
RELEASE = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
ALLOWED_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
                 "objects.githubusercontent.com"}
VERSION_RE = r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}(?:\.[0-9]+)?"


def validate_address(value: str):
    parts = urlsplit(value)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or parts.username or parts.port:
        raise BiliError("公式の更新サーバーを確認できません。")


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, event, limit, destination=None):
    validate_address(url)
    opener = build_opener(OfficialRedirect)
    result = bytearray()
    digest = hashlib.sha256()
    size = 0
    try:
        with opener.open(Request(url, headers={"User-Agent": "Bili-Downloader/1.0"}), timeout=12) as response:
            for chunk in iter(lambda: response.read(65536), b""):
                check_cancel(event)
                size += len(chunk)
                if size > limit:
                    raise BiliError("更新ファイルが想定サイズを超えています。")
                if destination is None:
                    result.extend(chunk)
                else:
                    destination.write(chunk)
                    digest.update(chunk)
    except OSError:
        raise BiliError("公式の更新ファイルを取得できません。接続を確認して再試行してください。") from None
    return digest.hexdigest() if destination is not None else bytes(result)


def tool_version(path: Path, event: Event) -> str:
    if not path.is_file():
        return ""
    return run_process([path, "--version"], event, timeout=15,
                       failure="yt-dlpのバージョンを確認できません。").strip()


def release_version(event: Event) -> str:
    try:
        data = json.loads(fetch(RELEASE, event, 3_000_000))
        tag = data.get("tag_name", "")
        if data.get("draft") or data.get("prerelease") or not re.fullmatch(VERSION_RE, tag):
            raise ValueError
        return tag
    except (ValueError, TypeError, AttributeError):
        raise BiliError("公式の安定版情報を確認できませんでした。") from None


def update_tool(tag: str, target: Path, event: Event) -> str:
    if not re.fullmatch(VERSION_RE, tag):
        raise BiliError("更新バージョンが無効です。")
    base = f"{REPOSITORY}/releases/download/{tag}"
    sums = fetch(base + "/SHA2-256SUMS", event, 500_000).decode("ascii", "replace")
    expected = re.search(r"(?im)^([a-f0-9]{64})\s+\*?yt-dlp\.exe\r?$", sums)
    if not expected:
        raise BiliError("公式のSHA-256照合値が見つかりません。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="update-", dir=target.parent) as folder:
        candidate = Path(folder) / "yt-dlp.exe"
        with candidate.open("xb") as stream:
            digest = fetch(base + "/yt-dlp.exe", event, 96 * 1024 * 1024, stream)
        if digest.lower() != expected[1].lower():
            raise BiliError("更新ファイルのSHA-256が一致しません。現在のバージョンを使用します。")
        if tool_version(candidate, event) != tag:
            raise BiliError("更新ファイルのバージョンが一致しません。現在のバージョンを使用します。")
        check_cancel(event)
        try:
            os.replace(candidate, target)
        except OSError:
            raise BiliError("更新ファイルを適用できません。現在のバージョンを使用します。") from None
    return tag
