from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

VIDEO_HOSTS = {"bilibili.com", "www.bilibili.com", "m.bilibili.com"}
VIDEO_PATH = re.compile(r"/video/(BV[A-Za-z0-9]{10}|av[0-9]{1,16})/?", re.ASCII)
BANGUMI_PATH = re.compile(r"/bangumi/play/(?:ep|ss)[0-9]{1,16}/?", re.ASCII)
SHORT_PATH = re.compile(r"/[A-Za-z0-9_-]{1,64}/?", re.ASCII)
HEIGHTS = (360, 480, 720, 1080, 1440, 2160)
BITRATES = ("128", "192", "256", "320", "VBR")


class BiliError(Exception):
    pass


class Cancelled(Exception):
    pass


def normalize_url(value: str) -> str:
    value = value.strip()
    error = BiliError("無効なURLです。Bilibiliの動画URL、b23.tvの短縮URL、またはBV番号を入力してください。")
    if not value or len(value) > 2048 or re.search(r"[\s\x00-\x1f\\]", value):
        raise error
    if re.fullmatch(r"(?i:BV)[A-Za-z0-9]{10}", value, re.ASCII):
        return "https://www.bilibili.com/video/BV" + value[2:]
    if "://" not in value:
        value = "https://" + value
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or url.netloc.lower() != url.hostname:
            raise error
    except ValueError:
        raise error from None
    if url.hostname == "b23.tv" and SHORT_PATH.fullmatch(url.path):
        return "https://b23.tv" + url.path.rstrip("/")
    if url.hostname not in VIDEO_HOSTS:
        raise error
    match = VIDEO_PATH.fullmatch(url.path)
    bangumi = BANGUMI_PATH.fullmatch(url.path)
    if not (match or bangumi):
        raise error
    canonical = "https://www.bilibili.com" + url.path.rstrip("/")
    if match:
        part = parse_qs(url.query, keep_blank_values=True).get("p", [])
        if part:
            if len(part) != 1 or not re.fullmatch(r"[0-9]{1,5}", part[0]) or int(part[0]) < 1:
                raise BiliError("動画のパート番号が無効です。1以上の番号を指定してください。")
            canonical += f"?p={int(part[0])}"
    return canonical


def parse_input(value: str) -> tuple[list[str], list[str]]:
    valid, invalid = [], []
    for entry in dict.fromkeys(re.split(r"[\s,、]+", value.strip())):
        if not entry:
            continue
        try:
            valid.append(normalize_url(entry))
        except BiliError:
            invalid.append(entry)
    return list(dict.fromkeys(valid)), invalid


def safe_filename(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", value).strip(" .")
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])", value.split(".")[0].rstrip()):
        value = "_" + value
    # Bound UTF-16 units for NTFS, including when filenames contain emoji.
    value = value.encode("utf-16-le", "replace")[:300].decode("utf-16-le", "ignore")
    return value.rstrip(" .") or "Bili Downloader"


def number(value) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) and result > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def file_size(value: float | None) -> str:
    if value is None:
        return "不明"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024


def time_text(value: float | None) -> str:
    if value is None:
        return "不明"
    hours, rest = divmod(int(value), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def codec_family(value: str) -> str:
    prefix = value.lower().split(".")[0]
    return {
        "avc1": "h264", "avc3": "h264", "hev1": "hevc", "hvc1": "hevc",
        "av01": "av1", "vp09": "vp9", "mp4a": "aac",
    }.get(prefix, prefix)


@dataclass(frozen=True)
class MediaFormat:
    key: str
    height: int | None
    fps: float | None
    vcodec: str
    acodec: str
    size: float | None
    bitrate: float

    @property
    def video(self) -> bool:
        return self.vcodec not in ("", "none")

    @property
    def audio(self) -> bool:
        return self.acodec not in ("", "none")

    @classmethod
    def from_data(cls, data: dict) -> MediaFormat | None:
        key = str(data.get("format_id", ""))
        if data.get("has_drm") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", key):
            return None
        height = number(data.get("height"))
        item = cls(
            key, int(height) if height else None, number(data.get("fps")),
            str(data.get("vcodec") or ""), str(data.get("acodec") or ""),
            number(data.get("filesize")) or number(data.get("filesize_approx")),
            number(data.get("abr")) or number(data.get("tbr")) or 0,
        )
        return item if item.video or item.audio else None


@dataclass(frozen=True)
class Part:
    url: str
    label: str


@dataclass(frozen=True)
class Video:
    url: str
    title: str
    uploader: str
    duration: float | None
    video_id: str
    thumbnail_url: str
    formats: tuple[MediaFormat, ...]
    preview: bytes | None = field(default=None, repr=False)

    @classmethod
    def from_data(cls, url: str, data: dict) -> Video:
        formats = tuple(item for raw in data.get("formats") or ()
                        if isinstance(raw, dict) and (item := MediaFormat.from_data(raw)))
        return cls(url, data.get("title") or "", data.get("uploader") or data.get("channel") or "",
                   number(data.get("duration")), data.get("id") or "", data.get("thumbnail") or "", formats)


@dataclass(frozen=True)
class Selection:
    primary: MediaFormat
    audio: MediaFormat | None = None

    @property
    def tracks(self) -> tuple[MediaFormat, ...]:
        return (self.primary, self.audio) if self.audio else (self.primary,)

    @property
    def size(self) -> float | None:
        sizes = [item.size for item in self.tracks]
        return sum(sizes) if all(size is not None for size in sizes) else None

    @property
    def has_audio(self) -> bool:
        return self.primary.audio or self.audio is not None


def select_format(formats: tuple[MediaFormat, ...], kind: str, quality: str, compatible=False) -> Selection:
    audio = [item for item in formats if item.audio and not item.video and item.vcodec == "none"]

    def audio_rank(item: MediaFormat):
        aac = codec_family(item.acodec) == "aac"
        return (aac if compatible else False, item.bitrate, aac)

    best_audio = max(audio, key=audio_rank, default=None)
    if kind == "mp3":
        if best_audio:
            return Selection(best_audio)
        raise BiliError("この動画には単独で取得できる音声トラックがありません。")

    candidates = [
        item for item in formats
        if item.video and (item.audio or item.acodec == "none")
        and (quality == "best" or str(item.height) == quality)
    ]
    if not candidates:
        raise BiliError("選択した画質は取得できません。動画を再解析して選び直してください。")

    def rank(item: MediaFormat):
        h264 = codec_family(item.vcodec) == "h264"
        sound = item if item.audio else best_audio
        aac = sound is None or codec_family(sound.acodec) == "aac"
        return (item.height or 0, h264 and aac if compatible else False, item.fps or 0,
                h264, item.bitrate, aac)

    primary = max(candidates, key=rank)
    return Selection(primary, None if primary.audio else best_audio)


def available_heights(formats: tuple[MediaFormat, ...]) -> list[int]:
    result = []
    for height in HEIGHTS:
        try:
            select_format(formats, "mp4", str(height))
        except BiliError:
            continue
        result.append(height)
    return result


@dataclass(frozen=True)
class Request:
    url: str
    label: str
    folder: str
    filename: str
    kind: str
    quality: str
    compatible: bool = False
    title: str = ""
    artist: str = ""
    cover: str = "remote"
    cover_url: str = ""
    source_url: str = ""
