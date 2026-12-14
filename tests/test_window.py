import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from bili.engine import Progress, Result
from bili.models import Cancelled, Video
from bili.store import Store
from bili.window import Window


def test_gui_queue_history_and_theme(tmp_path, monkeypatch):
    monkeypatch.setenv("BILI_NO_ANIMATION", "1")
    monkeypatch.setattr("bili.window.tool_version", lambda *_: "2026.12.12")
    app = QApplication.instance() or QApplication([])
    url1 = "https://www.bilibili.com/video/BV1Fb4111732"
    url2 = "https://www.bilibili.com/video/BV1234567890"

    class DemoEngine:
        ytdlp = tmp_path / "yt-dlp.exe"

        def inspect(self, url, _):
            return Video.from_data(url, {
                "title": "試験映像" if url == url1 else "別の映像", "uploader": "試験投稿者", "duration": 2,
                "formats": [{"format_id": "v", "vcodec": "avc1", "acodec": "none", "height": 360, "fps": 25},
                            {"format_id": "a", "vcodec": "none", "acodec": "mp4a"}],
            })

        def download(self, request, job_id, event, progress):
            progress(Progress("取得中", 32, 1234, 5000, 0.25))
            if request.url == url1 and event.wait(6):
                raise Cancelled
            path = tmp_path / (request.filename + ".mp3")
            path.write_bytes(b"fake test output, never published by the real media engine")
            return Result(str(path), 2, path.stat().st_size, "", "mp3")

    def until(predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert predicate()

    store = Store(tmp_path / "test.sqlite3")
    window = Window(store, DemoEngine(), tmp_path / "updated.exe",
                    Path(__file__).resolve().parents[1] / "resources" / "app.ico", tmp_path)
    window.show()
    app.processEvents()
    try:
        assert not window.settings["clipboard"]
        window.url_box.setPlainText(url1 + "\n" + url2 + "\ninvalid")
        window.analyze.click()
        until(lambda: window.results.count() == 2)
        assert "無効な入力" in window.home_status.text()
        assert window.quality.findData("360") > -1 and window.quality.findData("720") == -1
        window.mp3.click()
        assert window.tag_artist.text() == "試験投稿者" and window.audio_metadata.isVisible()
        assert not window.enqueue.isEnabled()
        window.rights.click()
        assert window.enqueue.isEnabled()
        window.change_concurrency(1)
        window.enqueue_many.click()
        assert len(window.jobs) == 2 and len(window.active) == 1
        first = next(iter(window.active))
        window.cancel_job(first)
        until(lambda: window.jobs[first].state == "cancelled" and len(store.history()) == 1)
        assert store.history()[0][1].url == url2
        window.nav_buttons[2].click()
        window.history_filter.setText("別の映像")
        assert window.history_body.count() == 1
        window.change_theme("dark")
        window.resize(750, 590)
        app.processEvents()
        assert "#111923" in window.styleSheet() and window.width() == 750
    finally:
        window.close()
        app.processEvents()
