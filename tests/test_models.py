from pathlib import Path
from threading import Event
from urllib.error import HTTPError

import pytest

from bili import updater
from bili.engine import Engine, Result, friendly_error, publish, resolve_short
from bili.models import BiliError, MediaFormat, Request, available_heights, normalize_url, parse_input, safe_filename, select_format
from bili.store import Job, Store


@pytest.mark.parametrize(("raw", "expected"), [
    ("bv1Fb4111732", "https://www.bilibili.com/video/BV1Fb4111732"),
    ("http://m.bilibili.com/video/av123/?spm_id_from=1&p=02#foo", "https://www.bilibili.com/video/av123?p=2"),
    ("b23.tv/Abc123/?x=1", "https://b23.tv/Abc123"),
    ("https://www.bilibili.com/bangumi/play/ep1024?x=1", "https://www.bilibili.com/bangumi/play/ep1024"),
])
def test_urls(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw", [
    "ftp://www.bilibili.com/video/BV1Fb4111732", "https://b23.tv@good.tld/abc",
    "https://bilibili.com.evil.tld/video/av100", "https://www.bilibili.com:8443/video/av123",
    "www.bilibili.com/video/av123?p=0", "https://b23.tv/a/b", "file:///c:/test.mp4",
    "https://bilibili.com/video/av123?p=1&p=2", "https://bilibili.com/video/av123?p=bad",
])
def test_reject_urls(raw):
    with pytest.raises(BiliError):
        normalize_url(raw)


def test_batch_and_safe_names():
    good, bad = parse_input("BV1Fb4111732\n https://www.bilibili.com/video/BV1Fb4111732/?spm=1, invalid、b23.tv/xyz")
    assert good == ["https://www.bilibili.com/video/BV1Fb4111732", "https://b23.tv/xyz"]
    assert bad == ["invalid"]
    assert safe_filename('你好/日本語?.') == "你好_日本語_"
    assert safe_filename("COM¹.txt") == "_COM¹.txt"
    assert len(safe_filename("🎬" * 240).encode("utf-16-le")) == 300


def test_short_redirect_validates_target(monkeypatch):
    class Redirect:
        def open(self, req, timeout):
            raise HTTPError(req.full_url, 302, "Found",
                            {"Location": "http://m.bilibili.com/video/av123/?p=2&spm=old"}, None)

    monkeypatch.setattr("bili.engine.build_opener", lambda *_: Redirect())
    assert resolve_short("https://b23.tv/xyz", Event()) == "https://www.bilibili.com/video/av123?p=2"


def test_select_real_formats():
    formats = (
        MediaFormat("audio", None, None, "none", "mp4a.40.2", 512, 128),
        MediaFormat("1080h", 1080, 30, "avc1.640028", "none", 1024, 3000),
        MediaFormat("1080v", 1080, 30, "vp9", "none", 1024, 3500),
        MediaFormat("2160", 2160, 60, "av01", "none", None, 15000),
        MediaFormat("720-incomplete", 720, 30, "avc1", "", None, 1500),
    )
    assert available_heights(formats) == [1080, 2160]
    assert select_format(formats, "mp4", "1080", True).primary.key == "1080h"
    assert select_format(formats, "mp4", "1080", True).size == 1536
    assert select_format(formats, "mp4", "best").primary.key == "2160"
    assert select_format(formats, "mp4", "best").size is None
    assert select_format(formats, "mp3", "VBR").primary.key == "audio"
    assert MediaFormat.from_data({"format_id": "drm", "vcodec": "h264", "has_drm": True}) is None
    with pytest.raises(BiliError, match="取得できません"):
        select_format(formats, "mp4", "720")


def test_flat_and_selected_parts(monkeypatch):
    base = "https://www.bilibili.com/video/BV1Fb4111732"
    monkeypatch.setattr("bili.engine.run_process", lambda *_args, **_kwargs: """
        {"_type":"playlist","entries":[{"url":"https://www.bilibili.com/video/BV1Fb4111732?p=1"},
        {"url":"https://www.bilibili.com/video/BV1Fb4111732?p=2","title":"タイトル"},
        {"url":"https://untrusted.example/video"}]}
    """)
    engine = Engine(Path("yt-dlp.exe"), Path("ffmpeg.exe"), Path("ffprobe.exe"))
    parts = engine.inspect(base, Event())
    assert [(part.url, part.label) for part in parts] == [(base + "?p=1", "不明"), (base + "?p=2", "タイトル")]
    monkeypatch.setattr("bili.engine.run_process", lambda *_args, **_kwargs: '{"title":"二つ目","id":"test_p2"}')
    assert engine.inspect(parts[1].url, Event()).video_id == "test_p2"


@pytest.mark.parametrize(("detail", "phrase"), [
    ("getaddrinfo failed", "インターネット"), ("HTTP Error 404", "見つかりません"),
    ("This video is private", "非公開"), ("geo-restricted", "現在の地域"),
    ("Login required", "ログイン"), ("Requested format is not available", "再解析"),
    ("[WinError 112]", "容量"), ("Permission denied", "書き込めません"),
    ("Connection reset", "通信が中断"), ("unable to extract initial state", "更新"),
])
def test_japanese_errors(detail, phrase):
    assert phrase in friendly_error(detail)


def test_database_and_publish(tmp_path):
    db = Store(tmp_path / "local.sqlite3")
    request = Request("https://www.bilibili.com/video/av1", "動画", str(tmp_path), "動画", "mp4", "best")
    job = Job("a" * 32, request, "running")
    db.set("theme", "dark")
    db.save_job(job)
    db.close()
    db = Store(tmp_path / "local.sqlite3")
    assert db.settings({}) == {"theme": "dark"}
    assert db.load_queue()[0].state == "cancelled"
    existing = tmp_path / "動画.mp4"
    existing.write_bytes(b"first")
    staged = tmp_path / "staged.mp4"
    staged.write_bytes(b"second")
    path = publish(staged, tmp_path, "動画", "mp4")
    assert path.name == "動画 (2).mp4" and existing.read_bytes() == b"first"
    db.complete(job, Result(str(path), 12, 6, "h264", "aac"))
    assert not db.load_queue()
    assert db.history()[0][2].path == str(path)
    db.delete_history(job.id)
    assert not db.history() and path.exists()
    db.close()


def test_update_rejects_mismatch_and_preserves_current(monkeypatch, tmp_path):
    installed = tmp_path / "tools" / "yt-dlp.exe"
    installed.parent.mkdir()
    installed.write_bytes(b"working")
    monkeypatch.setattr(updater, "fetch", lambda url, event, limit, destination=None:
                        "1" * 64 if destination else (("0" * 64) + "  yt-dlp.exe\n").encode("ascii"))
    with pytest.raises(BiliError, match="SHA-256"):
        updater.update_tool("2026.12.12", installed, Event())
    assert installed.read_bytes() == b"working"
    assert list(installed.parent.iterdir()) == [installed]
    with pytest.raises(BiliError):
        updater.validate_address("https://untrusted.example/yt-dlp.exe")


def test_update_replaces_only_after_version_check(monkeypatch, tmp_path):
    target = tmp_path / "yt-dlp.exe"
    target.write_bytes(b"old")
    version = "2026.12.12"

    def fetch(url, event, limit, destination=None):
        checksum = "0" * 64
        if destination:
            destination.write(b"new")
            return checksum
        return (checksum + "  yt-dlp.exe\n").encode("ascii")

    monkeypatch.setattr(updater, "fetch", fetch)
    monkeypatch.setattr(updater, "tool_version", lambda path, event: "unexpected")
    with pytest.raises(BiliError, match="バージョン"):
        updater.update_tool(version, target, Event())
    assert target.read_bytes() == b"old"
    monkeypatch.setattr(updater, "tool_version", lambda path, event: version)
    assert updater.update_tool(version, target, Event()) == version and target.read_bytes() == b"new"
