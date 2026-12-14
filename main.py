from __future__ import annotations

import argparse
import os
import shutil
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLockFile, QStandardPaths, QTimer, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from bili.engine import Engine
from bili.store import Store
from bili.window import Window


def find_tool(name: str, tools: Path) -> Path:
    bundled = tools / (name + ".exe")
    if bundled.is_file():
        return bundled
    if not getattr(sys, "frozen", False) and (found := shutil.which(name)):
        return Path(found)
    return bundled


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    frozen = getattr(sys, "frozen", False)
    root = Path(sys.executable).parent if frozen else Path(__file__).resolve().parent
    resources = Path(getattr(sys, "_MEIPASS", root)) / "resources"
    icon_path = resources / "app.ico"
    tools = root / "tools"
    if not frozen and "BILI_DEV_TOOLS" in os.environ:
        tools = Path(os.environ["BILI_DEV_TOOLS"])

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Bili Downloader")
    app.setOrganizationName("Bili Downloader")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(icon_path)))
    translator = QTranslator(app)
    qt_translations = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    if translator.load("qtbase_ja", str(qt_translations)) or translator.load("qtbase_ja", str(resources)):
        app.installTranslator(translator)

    if args.smoke_test:
        data_root = args.smoke_test.resolve()
    elif (root / "portable.flag").exists():
        data_root = root / "data"
    else:
        data_root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    try:
        data_root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(data_root / "app.lock"))
        if not lock.tryLock(0):
            if not args.smoke_test:
                QMessageBox.information(None, "Bili Downloader", "同じ保存データを使う Bili Downloader が起動しています。")
            return 1
        update_path = data_root / "tools" / "yt-dlp.exe"
        engine = Engine(update_path if update_path.is_file() else find_tool("yt-dlp", tools),
                        find_tool("ffmpeg", tools), find_tool("ffprobe", tools))
        default_folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
        window = Window(Store(data_root / "bili.sqlite3"), engine, update_path, icon_path, default_folder)
    except Exception:
        if args.smoke_test:
            (data_root / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
        else:
            QMessageBox.critical(None, "Bili Downloader", "アプリを起動できません。保存領域の書き込み権限と空き容量を確認してください。")
        return 1
    window.show()
    if args.smoke_test:
        start_smoke_test(app, window, data_root)
    return app.exec()


def start_smoke_test(app, window, data_root):
    import time

    deadline = time.monotonic() + 20

    def exercise():
        if window.tasks and time.monotonic() < deadline:
            QTimer.singleShot(100, exercise)
            return
        try:
            window.engine.check_tools()
            assert window.version and window.isVisible() and window.width() >= 750
            assert window.pages.count() == 4 and not window.settings["clipboard"]
            from bili.models import Video
            example = Video.from_data("https://www.bilibili.com/video/BV1234567890", {
                "title": "動画プレビュー", "uploader": "サンプル投稿者", "id": "BV1234567890", "duration": 95,
                "formats": [{"format_id": "15", "height": 1080, "fps": 60, "vcodec": "avc1.640028",
                             "acodec": "none", "filesize": 10_000_000},
                            {"format_id": "16", "vcodec": "none", "acodec": "mp4a.40.2", "filesize": 1_500_000}],
            })
            window.change_theme("light")
            app.processEvents()
            assert window.grab().save(str(data_root / "home.png"))
            window.set_videos({example.url: (example, example.title)})
            assert window.quality.findData("1080") >= 0 and window.quality.findData("2160") < 0
            window.mp3.click()
            assert window.tag_artist.text() == example.uploader and window.quality.findData("320") >= 0
            window.mp4.click()
            app.processEvents()
            assert window.grab().save(str(data_root / "video.png"))
            window.nav_buttons[3].click()
            window.change_theme("dark")
            window.resize(750, 590)
            app.processEvents()
            assert window.pages.currentIndex() == 3
            assert window.grab().save(str(data_root / "dark.png"))
            (data_root / "success.txt").write_text(f"Qt GUI / SQLite / yt-dlp {window.version} / media tools OK\n",
                                                   encoding="utf-8")
            window.close()
        except Exception:
            (data_root / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
            app.exit(1)

    QTimer.singleShot(200, exercise)


if __name__ == "__main__":
    raise SystemExit(main())
