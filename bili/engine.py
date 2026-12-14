from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event, Thread
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request as HTTPRequest, build_opener

from .models import (
    BITRATES, BiliError, Cancelled, Part, Request, Video, normalize_url, number,
    safe_filename, select_format,
)

YTDLP_FLAGS = (
    "--ignore-config", "--no-plugin-dirs", "--no-remote-components", "--no-cookies",
    "--no-cookies-from-browser", "--no-cache-dir", "--no-colors",
    "--encoding", "utf-8", "--socket-timeout", "12", "--retries", "2", "--fragment-retries", "2",
)
EXTRACTORS = "BiliBili,BiliBiliBangumi,BiliBiliBangumiMedia,BiliBiliBangumiSeason"


@dataclass(frozen=True)
class Progress:
    state: str
    percent: float | None = None
    downloaded: int = 0
    speed: float | None = None
    eta: float | None = None


@dataclass(frozen=True)
class Result:
    path: str
    duration: float
    size: int
    video_codec: str
    audio_codec: str


def friendly_error(message: str) -> str:
    detail = message.lower()
    rules = (
        (("no space", "not enough space", "disk full", "disk quota", "errno 28", "winerror 112"),
         "ディスク容量が不足しています。空き容量を確保するか、別の保存先を選んでください。"),
        (("permission denied", "access is denied", "winerror 5", "errno 13", "read-only"),
         "保存先に書き込めません。書き込み可能なフォルダを選んでください。"),
        (("deleted or geo-restricted",), "動画が削除されているか、現在の地域では視聴できません。"),
        (("geo-restrict", "not available in your country", "not available in your region", "region restriction"),
         "この動画は現在の地域では視聴できません。"),
        (("private video", "this video is private", "non-public", "非公开"), "動画は非公開です。公開範囲を確認してください。"),
        (("login", "log in", "sign in", "premium", "paid", "subscription", "http error 401", "authentication"),
         "ログインまたは利用権限が必要な動画です。公開されている動画を指定してください。"),
        (("deleted", "http error 404", "has been removed", "video unavailable", "not found"),
         "動画が見つかりません。URLが正しいか、公開が終了していないか確認してください。"),
        (("requested format", "no video formats", "no formats found", "format is not available"),
         "選んだ画質または音質を取得できません。動画を再解析してください。"),
        (("rate limit", "http error 412", "http error 429"),
         "Bilibiliへのアクセスが制限されています。時間をおいて再試行してください。"),
        (("getaddrinfo", "name resolution", "network is unreachable", "winerror 10051"),
         "インターネット接続を確認してください。サーバーへ接続できませんでした。"),
        (("timed out", "timeout", "connection", "incomplete", "unable to download", "http error 5"),
         "通信が中断したか、サーバーが応答しません。接続を確認して再試行してください。"),
        (("http error 403",), "サーバーが取得を拒否しました。動画の公開範囲を確認してください。"),
    )
    return next((advice for phrases, advice in rules if any(term in detail for term in phrases)),
                "yt-dlpで動画を処理できませんでした。設定から更新を確認して再解析してください。")


def check_cancel(event: Event) -> None:
    if event.is_set():
        raise Cancelled


def run_process(args, event: Event, on_line=None, timeout=120, failure=None) -> str:
    check_cancel(event)
    try:
        process = subprocess.Popen(
            [os.fspath(arg) for arg in args], shell=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        raise BiliError(f"{Path(args[0]).name} が見つかりません。設定と配布ファイルを確認してください。") from None
    output, errors = [], deque(maxlen=50)
    callbacks = []

    def read_output():
        with process.stdout:
            for line in process.stdout:
                if on_line:
                    try:
                        on_line(line.rstrip())
                    except Exception as exc:
                        callbacks.append(exc)
                        return
                else:
                    output.append(line)

    def read_errors():
        with process.stderr:
            errors.extend(line.strip() for line in process.stderr)

    readers = [Thread(target=read_output, daemon=True), Thread(target=read_errors, daemon=True)]
    for reader in readers:
        reader.start()
    try:
        deadline = time.monotonic() + timeout if timeout else None
        while process.poll() is None:
            if event.wait(0.08):
                raise Cancelled
            if callbacks:
                raise callbacks[0]
            if deadline and time.monotonic() >= deadline:
                raise BiliError(failure or "応答がタイムアウトしました。接続を確認して再試行してください。")
    finally:
        if process.poll() is None:
            if os.name == "nt":
                try:
                    subprocess.run([Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe",
                                    "/PID", str(process.pid), "/T", "/F"], shell=False,
                                   capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                process.kill()
            process.wait()
        for reader in readers:
            reader.join()
    check_cancel(event)
    if callbacks:
        raise callbacks[0]
    if process.returncode:
        detail = "\n".join(errors)
        if re.search(r"space left|disk full|denied|read-only", detail, re.IGNORECASE):
            raise BiliError(friendly_error(detail))
        raise BiliError(failure or friendly_error(detail))
    return "".join(output)


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_short(url: str, event: Event) -> str:
    opener = build_opener(RejectRedirect)
    for _ in range(5):
        check_cancel(event)
        if urlsplit(url).hostname != "b23.tv":
            return url
        try:
            with opener.open(HTTPRequest(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10):
                raise BiliError("短縮URLの転送先が見つかりません。元の動画URLを入力してください。")
        except URLError as exc:
            if getattr(exc, "code", None) not in (301, 302, 303, 307, 308):
                raise BiliError(friendly_error(str(exc))) from None
            try:
                target = exc.headers.get("Location")
                if not target:
                    raise BiliError("短縮URLの転送先がありません。元の動画URLを入力してください。")
                url = normalize_url(urljoin(url, target))
            finally:
                exc.close()
    raise BiliError("短縮URLを解決できません。元の動画URLを入力してください。")


def fetch_cover(url: str, event: Event) -> bytes:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme == "http" and host.endswith(".hdslb.com"):
        parts = parts._replace(scheme="https")
        url = parts.geturl()
    if (parts.scheme != "https" or not host.endswith(".hdslb.com")
            or parts.username is not None or parts.port):
        raise BiliError("サムネイルの取得元を確認できません。画像ファイルを選んでください。")
    data = bytearray()
    try:
        with build_opener(RejectRedirect).open(HTTPRequest(url, headers={
            "Referer": "https://www.bilibili.com/", "User-Agent": "Mozilla/5.0",
        }), timeout=6) as response:
            if response.headers.get_content_type() not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
                raise BiliError("サムネイルの画像形式に対応していません。")
            for chunk in iter(lambda: response.read(65536), b""):
                check_cancel(event)
                data.extend(chunk)
                if len(data) > 8 * 1024 * 1024:
                    raise BiliError("サムネイルが8 MiBを超えています。別の画像を選んでください。")
    except OSError:
        raise BiliError("サムネイルを取得できません。画像ファイルを選ぶか、画像なしで保存してください。") from None
    return bytes(data)


class Engine:
    def __init__(self, ytdlp: Path, ffmpeg: Path, ffprobe: Path, test_origin=""):
        self.ytdlp, self.ffmpeg, self.ffprobe = ytdlp, ffmpeg, ffprobe
        self.test_origin = test_origin

    def _url(self, url: str) -> str:
        if self.test_origin and url.startswith(self.test_origin + "/"):
            return url
        return normalize_url(url)

    def _yt(self, url: str, *args):
        if not self.test_origin:
            args = ("--use-extractors", EXTRACTORS, *args)
        return [self.ytdlp, *YTDLP_FLAGS, *args, "--", self._url(url)]

    def inspect(self, url: str, event: Event, with_preview=True) -> Video | list[Part]:
        url = self._url(url)
        if url.startswith("https://b23.tv/"):
            url = resolve_short(url, event)
        output = run_process(self._yt(
            url, "--skip-download", "--flat-playlist", "--yes-playlist", "--dump-single-json",
        ), event)
        try:
            data = json.loads(output)
            if data.get("_type") in ("playlist", "multi_video"):
                parts = {}
                for item in data.get("entries") or []:
                    if not item:
                        continue
                    try:
                        target = self._url(item.get("webpage_url") or item.get("url") or "")
                    except BiliError:
                        continue
                    if target != url:
                        parts[target] = Part(target, item.get("title") or "不明")
                if parts:
                    return list(parts.values())
                raise BiliError("この動画のパートを個別に解析できません。パートのURLを指定してください。")
            if data.get("_has_drm") or data.get("has_drm"):
                raise BiliError("DRMで保護された動画は保存できません。")
            video = Video.from_data(url, data)
        except (ValueError, AttributeError, TypeError):
            raise BiliError("動画情報を読み取れません。設定からyt-dlpの更新を確認してください。") from None
        if with_preview and video.thumbnail_url:
            try:
                video = replace(video, preview=fetch_cover(video.thumbnail_url, event))
            except BiliError:
                pass
        return video

    def check_tools(self) -> None:
        if not self.ffmpeg.is_file() or not self.ffprobe.is_file():
            raise BiliError("FFmpegまたはFFprobeが見つかりません。配布フォルダの tools を確認してください。")
        if not self.ytdlp.is_file():
            raise BiliError("yt-dlpが見つかりません。設定から公式版を取得してください。")

    def download(self, request: Request, job_id: str, event: Event, progress) -> Result:
        self.check_tools()
        url = self._url(request.url)
        if request.kind not in {"mp4", "mp3"} or request.kind == "mp3" and request.quality not in BITRATES:
            raise BiliError("保存形式または音質の指定が無効です。")
        progress(Progress("解析中"))
        video = self.inspect(url, event, with_preview=False)
        if isinstance(video, list):
            raise BiliError("保存するパートを選択してください。")
        selection = select_format(video.formats, request.kind, request.quality, request.compatible)
        destination = Path(request.folder)
        if not destination.is_absolute() or not destination.is_dir():
            raise BiliError("保存先フォルダが見つかりません。書き込み可能なフォルダを選んでください。")
        if selection.size and shutil.disk_usage(destination).free < selection.size * 2:
            raise BiliError("ディスク容量が不足しています。空き容量を確保して再試行してください。")
        scratch = job_directory(destination, job_id)
        scratch.mkdir(parents=True, exist_ok=True)
        converted = scratch / ("output." + request.kind)
        converted.unlink(missing_ok=True)
        tracks, saved = [], 0
        try:
            for index, item in enumerate(selection.tracks):
                base = scratch / f"track{index}-{item.key}"

                def report(line):
                    if not line.startswith("BILI:"):
                        return
                    try:
                        data = json.loads(line[5:])
                    except ValueError:
                        return
                    downloaded = int(number(data.get("downloaded_bytes")) or 0)
                    total = number(data.get("total_bytes")) or number(data.get("total_bytes_estimate"))
                    fraction = min(downloaded / total, 1) if total else None
                    percent = (index + fraction) / len(selection.tracks) * 90 if fraction is not None else None
                    progress(Progress("取得中", percent, saved + downloaded,
                                      number(data.get("speed")), number(data.get("eta"))))

                progress(Progress("取得中", downloaded=saved))
                run_process(self._yt(
                    url, "--no-playlist", "--no-mtime", "--continue", "--part", "--no-overwrites",
                    "--fixup", "never", "--no-simulate", "--newline", "--progress", "--progress-delta", "0.3",
                    "--progress-template", "download:BILI:%(progress)j", "-f", item.key,
                    "--ffmpeg-location", str(self.ffmpeg.parent), "-o", str(base).replace("%", "%%") + ".%(ext)s",
                ), event, on_line=report, timeout=None)
                paths = [path for path in scratch.glob(base.name + ".*")
                         if path.is_file() and path.suffix.lower() in {".mp4", ".m4a", ".webm", ".mkv", ".aac",
                                                                      ".mp3", ".flac", ".ogg", ".opus", ".mov",
                                                                      ".ts", ".flv", ".m4v", ".wav"}]
                if len(paths) != 1:
                    raise BiliError("取得したトラックが見つかりません。動画を再解析してください。")
                tracks.append(paths[0])
                saved += paths[0].stat().st_size
            progress(Progress("変換中", 90, saved))
            self._convert(request, tracks, converted, video.duration, selection.has_audio, event,
                          lambda percent: progress(Progress("変換中", percent, saved)))
            progress(Progress("検証中", 99, saved))
            media = self.verify(converted, request, video.duration, event, has_audio=selection.has_audio)
            check_cancel(event)
            path = publish(converted, destination, request.filename, request.kind)
        except OSError as exc:
            raise BiliError(friendly_error(str(exc))) from None
        finally:
            converted.unlink(missing_ok=True)
            (scratch / "cover.jpg").unlink(missing_ok=True)
            (scratch / "cover-input").unlink(missing_ok=True)
        discard_work(destination, job_id)
        return replace(media, path=str(path))

    def probe(self, path: Path, event: Event) -> dict:
        output = run_process([self.ffprobe, "-v", "error", "-protocol_whitelist", "file", "-show_format",
                              "-show_streams", "-of", "json", path], event, timeout=45,
                             failure="FFprobeでメディアファイルを読み取れません。再取得してください。")
        try:
            return json.loads(output)
        except ValueError:
            raise BiliError("FFprobeからファイル情報を取得できませんでした。") from None

    def _cover(self, request: Request, folder: Path, event: Event) -> Path | None:
        if not request.cover or request.cover == "remote" and not request.cover_url:
            return None
        cover = folder / "cover-input"
        if request.cover == "remote":
            cover.write_bytes(fetch_cover(request.cover_url, event))
        else:
            path = Path(request.cover)
            if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"} or not path.is_file():
                raise BiliError("指定されたカバー画像を開けません。画像を選び直してください。")
            with path.open("rb") as image:
                content = image.read(8 * 1024 * 1024 + 1)
            if len(content) > 8 * 1024 * 1024:
                raise BiliError("カバー画像が8 MiBを超えています。別の画像を選んでください。")
            cover.write_bytes(content)
        jpeg = folder / "cover.jpg"
        run_process([self.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file",
                     "-format_whitelist", "jpeg_pipe,png_pipe,webp_pipe,gif,bmp_pipe,image2",
                     "-i", cover, "-map", "0:v:0", "-frames:v", "1", "-vf",
                     "scale=640:640:force_original_aspect_ratio=decrease", "-q:v", "3", "-threads", "1", jpeg],
                    event, timeout=30, failure="カバー画像を読み取れません。JPEGやPNGで選び直してください。")
        return jpeg

    def _convert(self, request, tracks, output, duration, has_audio, event, progress):
        args = [self.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-y", "-progress", "pipe:1"]
        for track in tracks:
            args += ["-protocol_whitelist", "file", "-i", track]
        if request.kind == "mp4":
            args += ["-map", "0:V:0"]
            if has_audio:
                args += ["-map", f"{len(tracks) - 1}:a:0"]
            args += ["-map_metadata", "-1", "-c", "copy", "-movflags", "+faststart"]
            if request.compatible:
                video = find_stream(self.probe(tracks[0], event), "video")
                if video.get("codec_name") != "h264" or video.get("pix_fmt") not in {"yuv420p", "yuvj420p"}:
                    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20"]
                if has_audio and find_stream(self.probe(tracks[-1], event), "audio").get("codec_name") != "aac":
                    args += ["-c:a", "aac", "-b:a", "192k"]
        else:
            image = self._cover(request, output.parent, event)
            if image:
                args += ["-protocol_whitelist", "file", "-i", image]
            args += ["-map", "0:a:0", "-map_metadata", "-1", "-c:a", "libmp3lame", "-id3v2_version", "3"]
            args += ["-q:a", "2"] if request.quality == "VBR" else ["-b:a", f"{request.quality}k"]
            if image:
                args += ["-map", "1:v:0", "-c:v", "copy", "-disposition:v:0", "attached_pic",
                         "-metadata:s:v", "comment=Cover (front)"]
            for key, value in (("title", request.title), ("artist", request.artist),
                               ("comment", request.source_url), ("purl", request.source_url)):
                if value:
                    args += ["-metadata", f"{key}={value}"]

        def report(line):
            if duration and line.startswith("out_time_us=") and (value := number(line.split("=", 1)[1])):
                progress(90 + min(value / 1_000_000 / duration, 1) * 8)

        run_process([*args, "-f", request.kind, output], event, on_line=report, timeout=None,
                    failure="FFmpegで保存形式に変換できません。MP4では互換性優先を選ぶか、画質を変えてください。")

    def verify(self, path: Path, request: Request, expected: float | None, event: Event, has_audio=True) -> Result:
        data = self.probe(path, event)
        container = data.get("format", {})
        duration = number(container.get("duration"))
        video = find_stream(data, "video").get("codec_name", "")
        audio = find_stream(data, "audio").get("codec_name", "")
        names = container.get("format_name", "").split(",")
        matches = ("mp4" in names and video and bool(audio) == has_audio) if request.kind == "mp4" else (
            "mp3" in names and audio == "mp3" and not video)
        if request.compatible and request.kind == "mp4":
            matches = matches and video == "h264" and (not has_audio or audio == "aac")
        if not matches or not duration or expected and abs(duration - expected) > max(2, expected * 0.005):
            raise BiliError("ファイル検証に失敗しました。形式・コーデック・再生時間を確認できませんでした。")
        return Result(str(path), duration, path.stat().st_size, video, audio)


def find_stream(data: dict, kind: str) -> dict:
    return next((item for item in data.get("streams", []) if item.get("codec_type") == kind
                 and not item.get("disposition", {}).get("attached_pic")), {})


def job_directory(destination: Path, job_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise BiliError("ダウンロードIDが無効です。")
    root = destination / ".bili-downloader"
    folder = root / job_id
    if any(path.is_symlink() or path.is_junction() for path in (root, folder)):
        raise BiliError("一時フォルダが別の場所を指しています。保存先を変更してください。")
    return folder


def discard_work(destination: Path, job_id: str) -> None:
    folder = job_directory(destination, job_id)
    shutil.rmtree(folder, ignore_errors=True)
    try:
        folder.parent.rmdir()
    except OSError:
        pass


def publish(staged: Path, destination: Path, name: str, kind: str) -> Path:
    stem = safe_filename(name)
    for index in range(1, 10000):
        suffix = "" if index == 1 else f" ({index})"
        target = destination / f"{stem}{suffix}.{kind}"
        try:
            if os.name == "nt":
                staged.rename(target)
            else:
                os.link(staged, target)
                staged.unlink()
            return target
        except FileExistsError:
            continue
    raise BiliError("同名ファイルが多すぎます。ファイル名を変更してください。")
