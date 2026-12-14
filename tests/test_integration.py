from __future__ import annotations

import os
import re
import shutil
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

import pytest

from bili.engine import Engine, job_directory, run_process
from bili.models import BiliError, Cancelled, Request, Video


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    tools = Path(os.environ.get("BILI_DEV_TOOLS", "tools")).resolve()
    ytdlp, ffmpeg, ffprobe = (tools / (name + ".exe") for name in ("yt-dlp", "ffmpeg", "ffprobe"))
    if not all(path.is_file() for path in (ytdlp, ffmpeg, ffprobe)):
        pytest.skip("Set BILI_DEV_TOOLS to a folder with yt-dlp, FFmpeg, and FFprobe")
    folder = tmp_path_factory.mktemp("bili_media")

    def encode(*args):
        run_process([ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", *args], Event(), timeout=60)

    # Generated patterns and tones serve as the authorized test material.
    inputs = ("-f", "lavfi", "-i", "testsrc2=size=512x288:rate=30", "-f", "lavfi",
              "-i", "sine=frequency=880:sample_rate=44100")
    encode(*inputs, "-t", "5", "-c:v", "libx264", "-crf", "10", "-preset", "ultrafast", "-threads", "2",
           "-c:a", "aac", "-movflags", "+faststart", folder / "clip.mp4")
    encode("-i", folder / "clip.mp4", "-t", "2", "-c:v", "libvpx-vp9", "-deadline", "realtime",
           "-cpu-used", "6", "-threads", "2", "-c:a", "libopus", folder / "clip.webm")
    encode("-i", folder / "clip.mp4", "-c", "copy", "-f", "dash", "-seg_duration", "2", (folder / "dash.mpd").as_posix())
    encode("-i", folder / "clip.mp4", "-map", "0:v", "-c", "copy", "-f", "dash", "-seg_duration", "2",
           "-init_seg_name", "silent-init-$RepresentationID$.m4s",
           "-media_seg_name", "silent-chunk-$RepresentationID$-$Number$.m4s",
           (folder / "silent.mpd").as_posix())
    encode("-f", "lavfi", "-i", "color=skyblue:size=112x100", "-frames:v", "1", "-threads", "1", folder / "cover.png")
    slow = Event()
    ranges = []

    class Server(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_head(self):
            if self.path == "/clip.mp4" and (match := re.fullmatch(r"bytes=([0-9]+)-", self.headers.get("Range", ""))):
                start = int(match[1])
                path = folder / "clip.mp4"
                size = path.stat().st_size
                if start >= size:
                    self.send_error(416)
                    return None
                ranges.append(start)
                self.send_response(206)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.send_header("Content-Length", str(size - start))
                self.end_headers()
                file = path.open("rb")
                file.seek(start)
                return file
            return super().send_head()

        def copyfile(self, source, output):
            try:
                if self.path == "/clip.mp4" and slow.is_set():
                    while data := source.read(8192):
                        output.write(data)
                        time.sleep(0.022)
                else:
                    shutil.copyfileobj(source, output)
            except (ConnectionError, OSError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Server, directory=str(folder)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"

    class LocalEngine(Engine):
        def inspect(self, url, event, with_preview=True):
            info = super().inspect(url, event, with_preview)
            if not isinstance(info, Video) or not url.endswith((".mp4", ".webm")):
                return info
            # The generic extractor identifies direct files by extension without probing streams.
            mp4 = url.endswith(".mp4")
            return Video.from_data(url, {"title": "clip", "duration": 5 if mp4 else 2,
                                       "formats": [{"format_id": "mp4" if mp4 else "webm", "height": 288,
                                                    "vcodec": "avc1" if mp4 else "vp9",
                                                    "acodec": "mp4a" if mp4 else "opus"}]})

    try:
        yield LocalEngine(ytdlp, ffmpeg, ffprobe, test_origin=origin), origin, folder, slow, ranges
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_mp4_merge_and_verify(media, tmp_path):
    engine, origin, *_ = media
    url = origin + "/dash.mpd"
    info = engine.inspect(url, Event())
    assert isinstance(info, Video) and any(item.video and not item.audio for item in info.formats)
    request = Request(url, "日本語 视频", str(tmp_path), "日本語 <视频>", "mp4", "best")
    steps = []
    result = engine.download(request, uuid4().hex, Event(), steps.append)
    assert Path(result.path).name == "日本語 _视频_.mp4"
    assert (result.video_codec, result.audio_codec) == ("h264", "aac")
    assert result.duration == pytest.approx(5, abs=0.15)
    assert {"取得中", "変換中", "検証中"} <= {item.state for item in steps}
    assert not (tmp_path / ".bili-downloader").exists()
    with pytest.raises(BiliError, match="ファイル検証"):
        engine.verify(Path(result.path), request, 50, Event())


def test_mp4_compatibility_transcodes(media, tmp_path):
    engine, origin, *_ = media
    request = Request(origin + "/clip.webm", "clip", str(tmp_path), "compatible", "mp4", "best", True)
    result = engine.download(request, uuid4().hex, Event(), lambda _: None)
    assert (result.video_codec, result.audio_codec) == ("h264", "aac")


def test_mp4_can_save_video_without_audio(media, tmp_path):
    engine, origin, *_ = media
    request = Request(origin + "/silent.mpd", "clip", str(tmp_path), "silent", "mp4", "best", True)
    result = engine.download(request, uuid4().hex, Event(), lambda _: None)
    assert (result.video_codec, result.audio_codec) == ("h264", "")


@pytest.mark.parametrize("quality", ["128", "192", "256", "320", "VBR"])
def test_mp3_with_metadata_and_image(media, tmp_path, quality):
    engine, origin, folder, *_ = media
    source = "https://www.bilibili.com/video/BV1Fb4111732"
    request = Request(origin + "/dash.mpd", "sample", str(tmp_path), "音楽", "mp3", quality,
                      title="日本語の題名", artist="中文作者", cover=str(folder / "cover.png"), source_url=source)
    result = engine.download(request, uuid4().hex, Event(), lambda _: None)
    assert Path(result.path).is_file() and result.audio_codec == "mp3"
    data = engine.probe(Path(result.path), Event())
    assert data["format"]["tags"]["title"] == request.title
    assert data["format"]["tags"]["artist"] == request.artist
    assert data["format"]["tags"]["comment"] == source
    assert data["format"]["tags"]["purl"] == source
    assert any(stream["disposition"]["attached_pic"] == 1 for stream in data["streams"])
    if quality != "VBR":
        assert int(data["streams"][0]["bit_rate"]) == int(quality) * 1000


def test_cancel_and_resume(media, tmp_path):
    engine, origin, _, slow, ranges = media
    request = Request(origin + "/clip.mp4", "sample", str(tmp_path), "resume", "mp4", "best")
    key, event = uuid4().hex, Event()
    slow.set()
    try:
        def stop(progress):
            # Let yt-dlp flush its file buffer before terminating the process.
            if progress.downloaded > 400_000:
                event.set()

        with pytest.raises(Cancelled):
            engine.download(request, key, event, stop)
        partial = list(job_directory(tmp_path, key).glob("*.part"))
        assert partial and partial[0].stat().st_size > 0
        assert not (tmp_path / "resume.mp4").exists()
    finally:
        slow.clear()
    result = engine.download(request, key, Event(), lambda _: None)
    assert (tmp_path / "resume.mp4").is_file() and result.duration > 4
    assert any(start > 0 for start in ranges)
    assert not job_directory(tmp_path, key).exists()


def test_missing_media_tools_reports_japanese(tmp_path):
    engine = Engine(tmp_path / "yt-dlp.exe", tmp_path / "ffmpeg.exe", tmp_path / "ffprobe.exe")
    with pytest.raises(BiliError, match="FFmpegまたはFFprobe"):
        engine.check_tools()
