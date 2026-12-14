from __future__ import annotations

import os
import sqlite3
from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from uuid import uuid4

from PySide6.QtCore import QObject, QPropertyAnimation, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGraphicsOpacityEffect,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from . import VERSION
from .engine import Engine, Progress, discard_work, friendly_error
from .models import (
    BITRATES, BiliError, Cancelled, Request, Video, available_heights, file_size, normalize_url,
    parse_input, safe_filename, select_format, time_text,
)
from .store import Job, Store
from .theme import DARK, LIGHT, icon, style
from .updater import release_version, tool_version, update_tool


def label(text="", role="") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setProperty("role", role)
    return widget


def button(text, callback=None, primary=False) -> QPushButton:
    widget = QPushButton(text)
    widget.setProperty("primary", primary)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if callback:
        widget.clicked.connect(callback)
    return widget


def row(*widgets) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(9)
    for widget in widgets:
        layout.addStretch() if widget is None else layout.addWidget(widget)
    return layout


def card(*items):
    frame = QFrame()
    frame.setProperty("card", True)
    frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 17, 20, 18)
    layout.setSpacing(10)
    for item in items:
        if isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return frame, layout


def field(title, widget) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(5)
    caption = label(title, "label")
    caption.setBuddy(widget)
    widget.setAccessibleName(title)
    box.addWidget(caption)
    box.addWidget(widget)
    return box


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()


def combo() -> QComboBox:
    widget = QComboBox()
    widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(9)
    return widget


def status(widget, message, error=False):
    widget.setText(message)
    widget.setProperty("role", "error" if error else "status")
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.setVisible(bool(message))


def open_folder(path):
    if Path(path).is_dir():
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    else:
        raise BiliError("フォルダが見つかりません。保存先を選び直してください。")


def error_text(exc) -> str:
    if isinstance(exc, BiliError):
        return str(exc)
    if isinstance(exc, OSError):
        return friendly_error(str(exc))
    return "処理を完了できませんでした。設定と保存先を確認してください。"


class Signals(QObject):
    async_result = Signal(object, object, object)
    queue_progress = Signal(str, object)
    queue_result = Signal(str, object)
    analysis_progress = Signal(str)


@dataclass
class Fields:
    filename: str
    title: str
    artist: str
    source: str
    cover: str = "remote"


class Preview(QLabel):
    def __init__(self):
        super().__init__("サムネイル不明")
        self.setObjectName("preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(175, 99)
        self.setMaximumHeight(156)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.original = QPixmap()

    def set_cover(self, data):
        self.original = QPixmap()
        if data:
            self.original.loadFromData(data)
        self.refresh()

    def refresh(self):
        if self.original.isNull():
            self.setText("サムネイル不明")
        else:
            self.setPixmap(self.original.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh()


class Window(QMainWindow):
    def __init__(self, store: Store, engine: Engine, update_path: Path, icon_path: Path, default_folder: Path):
        super().__init__()
        self.store, self.engine, self.update_path = store, engine, update_path
        self.setWindowTitle("Bili Downloader")
        self.resize(1100, 800)
        self.setMinimumSize(750, 590)
        self.setWindowIcon(QIcon(str(icon_path)))
        self.resources = icon_path.parent
        self.settings = store.settings({"folder": str(default_folder), "theme": "system", "clipboard": False,
                                        "concurrency": 2, "compatible": False})
        self.jobs = {job.id: job for job in store.load_queue()}
        self.active = {}
        self.queue_rows = {}
        self.removing = set()
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="download")
        self.aux = ThreadPoolExecutor(max_workers=2, thread_name_prefix="app")
        self.signals = Signals()
        self.signals.async_result.connect(self.finish_async)
        self.signals.analysis_progress.connect(lambda message: status(self.home_status, message))
        self.signals.queue_progress.connect(self.show_progress)
        self.signals.queue_result.connect(self.finish_job)
        self.tasks = set()
        self.analysis_event = None
        self.update_busy = False
        self.closing = False
        self.ready_to_close = False
        self.release = ""
        self.version = ""
        self.clipboard_text = ""
        self.videos = {}
        self.edits = {}
        self.chosen = None
        self.kind = "mp4"
        self.icons = []

        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(208)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(14, 24, 14, 16)
        side.setSpacing(7)
        brand = label("Bili Downloader", "brand")
        brand.setWordWrap(False)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(28, 28))
        mark.setFixedSize(29, 31)
        side.addLayout(row(mark, brand))
        side.addSpacing(24)
        self.nav = QButtonGroup(self)
        self.pages = QStackedWidget()
        self.pages.setProperty("page", True)
        self.nav_buttons = []
        names = (("ホーム", "home"), ("ダウンロード中", "download"), ("ダウンロード履歴", "history"), ("設定", "settings"))
        for index, (title, glyph) in enumerate(names):
            item = button(title)
            item.setProperty("nav", True)
            item.setCheckable(True)
            item.setIconSize(QSize(19, 19))
            side.addWidget(item)
            self.nav.addButton(item, index)
            self.nav_buttons.append(item)
            self.icons.append((item, glyph))
        self.nav.idClicked.connect(self.navigate)
        side.addStretch()
        self.side_status = label("", "muted")
        side.addWidget(self.side_status)
        side.addWidget(label(f"バージョン {VERSION}", "muted"))
        outer.addWidget(self.sidebar)
        outer.addWidget(self.pages, 1)

        self.home()
        self.queue_page()
        self.history_page()
        self.settings_page()
        self.navigate(0, animate=False)
        QApplication.styleHints().colorSchemeChanged.connect(self.apply_theme)
        QApplication.clipboard().dataChanged.connect(self.detect_clipboard)
        self.clipboard_timer = QTimer(self)
        self.clipboard_timer.setSingleShot(True)
        self.clipboard_timer.setInterval(200)
        self.clipboard_timer.timeout.connect(self.detect_clipboard_now)
        self.apply_theme()
        self.render_queue()
        self.render_history()
        self.detect_clipboard()
        self.submit(lambda event: tool_version(self.engine.ytdlp, event), self.got_version)
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(lambda: self.begin_analysis() if self.pages.currentIndex() == 0 else None)

    def new_page(self, title, subtitle):
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setProperty("page", True)
        content = QVBoxLayout(page)
        content.setContentsMargins(27, 24, 27, 25)
        content.setSpacing(14)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        heading.addWidget(label(title, "heading"))
        if subtitle:
            heading.addWidget(label(subtitle, "muted"))
        content.addLayout(heading)
        scroll.setWidget(page)
        self.pages.addWidget(scroll)
        return content

    def home(self):
        content = self.new_page("ホーム", "Bilibiliの動画を、選んだ画質や音質で保存します。")
        self.url_box = QTextEdit()
        self.url_box.setAccessibleName("動画URLまたはBV番号")
        self.url_box.setAcceptRichText(False)
        self.url_box.setPlaceholderText("https://www.bilibili.com/video/…")
        self.url_box.setFixedHeight(67)
        self.paste = button("貼り付け", self.paste_clipboard)
        self.analyze = button("動画を解析", self.begin_analysis, True)
        self.stop_analysis = button("解析を中止", self.cancel_analysis)
        self.stop_analysis.hide()
        self.clip_notice = button("クリップボードのリンクを入力", self.paste_clipboard)
        self.clip_notice.hide()
        self.home_status = label()
        self.home_status.hide()
        self.icons.extend([(self.paste, "paste"), (self.analyze, "search")])
        self.url_fields = QWidget()
        self.url_fields.setProperty("ghost", True)
        inputs = QVBoxLayout(self.url_fields)
        inputs.setContentsMargins(0, 0, 0, 0)
        inputs.setSpacing(9)
        for item in (
            field("動画URLまたはBV番号", self.url_box),
            label("BilibiliのURL・b23.tv・BV番号に対応。複数件は改行して入力できます。", "muted"),
            row(self.paste, None, self.stop_analysis, self.analyze), self.clip_notice,
        ):
            inputs.addWidget(item) if isinstance(item, QWidget) else inputs.addLayout(item)
        self.url_collapsed = QWidget()
        self.url_collapsed.setProperty("ghost", True)
        compact = row(label("動画URLまたはBV番号", "label"), None, button("URLを編集", self.edit_url))
        self.url_collapsed.setLayout(compact)
        self.url_collapsed.hide()
        url_card, _ = card(self.url_fields, self.url_collapsed, self.home_status)
        content.addWidget(url_card)

        self.results = combo()
        self.results.currentIndexChanged.connect(self.change_video)
        self.preview = Preview()
        self.video_title = label("", "title")
        self.video_summary = label("", "muted")
        self.video_formats = label("", "muted")
        details = QVBoxLayout()
        details.setSpacing(6)
        for item in (self.video_title, self.video_summary, self.video_formats):
            details.addWidget(item)
        details.addStretch()
        thumbnail_row = QHBoxLayout()
        thumbnail_row.setSpacing(16)
        thumbnail_row.addWidget(self.preview, 2)
        thumbnail_row.addLayout(details, 3)
        self.media_card, _ = card(field("動画・パート", self.results), thumbnail_row)
        content.addWidget(self.media_card)

        self.mp4, self.mp3 = button("MP4  動画"), button("MP3  音声")
        self.formats_group = QButtonGroup(self)
        for index, item in enumerate((self.mp4, self.mp3)):
            item.setCheckable(True)
            item.setProperty("segment", True)
            self.formats_group.addButton(item, index)
        self.formats_group.idClicked.connect(self.change_kind)
        self.quality = combo()
        self.quality.currentIndexChanged.connect(self.refresh_selection)
        self.filename = QLineEdit()
        self.filename.setMaxLength(190)
        self.filename.setPlaceholderText("拡張子は自動で付きます")
        self.filename.textEdited.connect(lambda value: self.update_edit("filename", value))
        self.folder_edit = QLineEdit(self.settings["folder"])
        self.folder_edit.setReadOnly(True)
        self.choose_folder = button("変更", self.pick_folder)
        self.open_home_folder = button("開く", self.open_current_folder)
        self.icons.append((self.open_home_folder, "folder"))
        self.compatible = QCheckBox("互換性優先（必要に応じて H.264 / AAC に変換）")
        self.compatible.setChecked(self.settings["compatible"])
        self.compatible.toggled.connect(self.set_compatible)
        self.estimate = label("", "muted")
        self.audio_metadata = self.metadata_form()
        self.enqueue = button("ダウンロード開始", lambda: self.enqueue_videos(False), True)
        self.enqueue_many = button("解析済みを一括追加", lambda: self.enqueue_videos(True))
        self.rights = QCheckBox("保存する権利または許可のあるコンテンツです")
        self.rights.toggled.connect(self.refresh_selection)
        self.save_status = label()
        self.save_status.hide()
        choices = QHBoxLayout()
        choices.setSpacing(14)
        choices.addLayout(field("画質・音質", self.quality), 2)
        choices.addLayout(field("ファイル名", self.filename), 3)
        folder_row = row(self.folder_edit, self.choose_folder, self.open_home_folder)
        folder_row.setStretch(0, 1)
        folder_group = QVBoxLayout()
        folder_group.setSpacing(5)
        folder_group.addWidget(label("保存先", "label"))
        folder_group.addLayout(folder_row)
        self.save_card, _ = card(
            label("保存オプション", "title"), row(self.mp4, self.mp3, None), choices, self.compatible,
            self.estimate, self.audio_metadata, folder_group, self.rights,
            row(None, self.enqueue_many, self.enqueue), self.save_status,
        )
        content.addWidget(self.save_card)
        self.media_card.hide()
        self.save_card.hide()
        content.addStretch()

    def metadata_form(self):
        widget = QWidget()
        widget.setProperty("ghost", True)
        content = QVBoxLayout(widget)
        content.setContentsMargins(0, 1, 0, 3)
        content.setSpacing(8)
        content.addWidget(label("設定したビットレートで変換しても、元の音質を超えることはありません。", "muted"))
        content.addWidget(label("埋め込むメタデータ", "label"))
        identity = QHBoxLayout()
        editors = []
        for title, key in (("タイトル", "title"), ("アーティスト", "artist"), ("元動画URL", "source")):
            edit = QLineEdit()
            edit.setMaxLength(2048 if key == "source" else 250)
            edit.textEdited.connect(lambda value, field_key=key: self.update_edit(field_key, value))
            editors.append(edit)
            section = field(title, edit)
            if key == "source":
                content.addLayout(section)
            else:
                identity.addLayout(section, 1)
        self.tag_title, self.tag_artist, self.tag_source = editors
        content.insertLayout(2, identity)
        self.cover_choice = combo()
        for text, value in (("元のサムネイル", "remote"), ("画像ファイルを選択…", "file"), ("画像を埋め込まない", "")):
            self.cover_choice.addItem(text, value)
        self.cover_choice.activated.connect(self.change_cover)
        self.cover_name = label("", "muted")
        self.cover_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cover_line = row(self.cover_choice, self.cover_name)
        cover_line.setStretch(1, 1)
        content.addWidget(label("カバー画像", "label"))
        content.addLayout(cover_line)
        return widget

    def queue_page(self):
        page = self.new_page("ダウンロード中", "進捗を確認し、中断や再試行を操作できます。")
        self.queue_summary = label("", "muted")
        self.queue_message = label()
        self.queue_message.hide()
        page.addWidget(self.queue_summary)
        page.addWidget(self.queue_message)
        self.queue_body = QVBoxLayout()
        self.queue_body.setSpacing(11)
        page.addLayout(self.queue_body)
        page.addStretch()

    def history_page(self):
        page = self.new_page("ダウンロード履歴", "検証が完了したファイルを開けます。")
        self.history_filter = QLineEdit()
        self.history_filter.setPlaceholderText("タイトル・ファイル名で検索")
        self.history_filter.setAccessibleName("履歴の検索")
        self.history_filter.textChanged.connect(self.render_history)
        page.addWidget(self.history_filter)
        self.history_body = QVBoxLayout()
        page.addLayout(self.history_body)
        page.addStretch()

    def settings_page(self):
        page = self.new_page("設定", "保存先、表示、ダウンロードエンジンを設定できます。")
        self.settings_folder = QLineEdit(self.settings["folder"])
        self.settings_folder.setReadOnly(True)
        directory = row(self.settings_folder, button("変更", self.pick_folder), button("開く", self.open_current_folder))
        directory.setStretch(0, 1)
        count = QSpinBox()
        count.setRange(1, 6)
        count.setValue(self.settings["concurrency"])
        count.valueChanged.connect(self.change_concurrency)
        clip = QCheckBox("クリップボードの動画リンクを検出する")
        clip.setChecked(self.settings["clipboard"])
        clip.toggled.connect(self.change_clipboard)
        page.addWidget(card(label("ダウンロード", "title"), label("既定の保存先", "label"), directory,
                            field("同時ダウンロード数", count), clip)[0])
        modes = combo()
        for text, mode in (("システムに合わせる", "system"), ("ライト", "light"), ("ダーク", "dark")):
            modes.addItem(text, mode)
        modes.setCurrentIndex(max(modes.findData(self.settings["theme"]), 0))
        modes.currentIndexChanged.connect(lambda: self.change_theme(modes.currentData()))
        page.addWidget(card(label("外観", "title"), field("テーマ", modes))[0])
        self.ytdlp_version = label("yt-dlpのバージョンを確認中…", "muted")
        self.update_check = button("更新を確認", self.check_update)
        self.update_install = button("公式版に更新", self.install_update, True)
        self.update_install.setEnabled(False)
        self.update_status = label()
        self.update_status.hide()
        page.addWidget(card(label("ダウンロードエンジン", "title"), self.ytdlp_version,
                            label("GitHubの公式リリースから取得し、SHA-256を照合して更新します。", "muted"),
                            row(self.update_check, self.update_install, None), self.update_status)[0])
        self.settings_status = label()
        self.settings_status.hide()
        page.addWidget(self.settings_status)
        page.addStretch()

    def navigate(self, index, animate=True):
        current = self.pages.currentIndex()
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if animate and current != index and not self.closing and not os.environ.get("BILI_NO_ANIMATION"):
            widget = self.pages.currentWidget()
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
            animation = QPropertyAnimation(effect, b"opacity", widget)
            animation.setStartValue(0.76)
            animation.setEndValue(1.0)
            animation.setDuration(150)
            animation.finished.connect(lambda: widget.setGraphicsEffect(None))
            animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def apply_theme(self, *_):
        selected = self.settings["theme"]
        dark = selected == "dark" or (selected == "system" and QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        c = DARK if dark else LIGHT
        self.setStyleSheet(style(c, self.resources))
        for item, glyph in self.icons:
            item.setIcon(icon(glyph, "#ffffff" if item.property("primary") else c["muted"]))

    def setting(self, key, value):
        self.store.set(key, value)
        self.settings[key] = value

    def change_theme(self, mode):
        self.setting("theme", mode)
        self.apply_theme()

    def change_concurrency(self, count):
        self.setting("concurrency", count)
        self.pump_queue()

    def set_compatible(self, enabled):
        self.setting("compatible", enabled)
        self.refresh_selection()

    def change_clipboard(self, enabled):
        self.setting("clipboard", enabled)
        if not enabled:
            self.clipboard_text = ""
            self.clip_notice.hide()
        else:
            self.detect_clipboard()

    def detect_clipboard(self):
        if self.settings["clipboard"]:
            self.clipboard_timer.start()

    def detect_clipboard_now(self):
        if not self.settings["clipboard"]:
            return
        detected, _ = parse_input(QApplication.clipboard().text()[:64_000])
        self.clipboard_text = "\n".join(detected[:100])
        self.clip_notice.setVisible(bool(self.clipboard_text) and self.clipboard_text != self.url_box.toPlainText().strip())

    def paste_clipboard(self):
        text = self.clipboard_text if self.sender() is self.clip_notice else QApplication.clipboard().text()[:64_000]
        if text:
            self.url_box.setPlainText(text.strip())
            self.clip_notice.hide()
        else:
            status(self.home_status, "クリップボードにテキストがありません。", True)

    def pick_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "保存先フォルダを選択", self.settings["folder"])
        if chosen:
            self.setting("folder", chosen)
            self.folder_edit.setText(chosen)
            self.settings_folder.setText(chosen)

    def open_current_folder(self):
        try:
            open_folder(self.settings["folder"])
        except BiliError as exc:
            status(self.settings_status if self.pages.currentIndex() == 3 else self.save_status, str(exc), True)

    def submit(self, function, handler):
        event = Event()
        self.tasks.add(event)
        future = self.aux.submit(function, event)
        future.add_done_callback(lambda result: self.signals.async_result.emit(event, handler, result))
        return event

    def finish_async(self, event, handler, future):
        self.tasks.discard(event)
        try:
            value = future.result()
        except (Cancelled, CancelledError):
            value = Cancelled()
        except Exception as exc:
            value = exc
        if not self.closing:
            handler(value)
        self.close_if_ready()

    def begin_analysis(self):
        if self.analysis_event or self.update_busy or not self.url_fields.isVisible():
            return
        valid, invalid = parse_input(self.url_box.toPlainText()[:64_000])
        if not valid:
            status(self.home_status, "Bilibiliの動画URL、b23.tvの短縮URL、またはBV番号を入力してください。", True)
            return
        self.analyze.setEnabled(False)
        self.stop_analysis.show()
        self.media_card.hide()
        self.save_card.hide()
        self.rights.setChecked(False)
        status(self.home_status, f"{len(valid)} 件のURLを解析しています…")
        engine = self.engine

        def analyze(event):
            found, errors = {}, []
            for index, url in enumerate(valid, 1):
                self.signals.analysis_progress.emit(f"URLを解析中　{index} / {len(valid)}")
                try:
                    info = engine.inspect(url, event)
                    if isinstance(info, Video):
                        found[info.url] = (info, info.title or "タイトル不明")
                    else:
                        for part_index, part in enumerate(info, 1):
                            self.signals.analysis_progress.emit(f"パートを解析中　{part_index} / {len(info)}")
                            try:
                                video = engine.inspect(part.url, event)
                                if isinstance(video, Video):
                                    label_text = video.title or part.label
                                    found[video.url] = (video, f"パート {part_index} / {len(info)}  ·  {label_text}")
                                else:
                                    errors.append("子パートを個別に解析できません。")
                            except BiliError as exc:
                                errors.append(f"パート {part_index}  {exc}")
                    if event.is_set():
                        raise Cancelled
                except BiliError as exc:
                    errors.append(f"URL {index}  {exc}")
            return found, errors

        self.analysis_event = self.submit(analyze, lambda value: self.finish_analysis(value, invalid))

    def edit_url(self):
        self.url_collapsed.hide()
        self.url_fields.show()
        self.url_box.setFocus()

    def cancel_analysis(self):
        if self.analysis_event:
            self.analysis_event.set()
            self.stop_analysis.setEnabled(False)

    def finish_analysis(self, value, invalid):
        self.analysis_event = None
        self.analyze.setEnabled(True)
        self.stop_analysis.setEnabled(True)
        self.stop_analysis.hide()
        if isinstance(value, Exception):
            status(self.home_status, "解析を中止しました。" if isinstance(value, Cancelled) else error_text(value), True)
            return
        found, errors = value
        self.set_videos(found)
        text = [f"{len(found)} 件を解析しました。" if found else "解析できる動画がありませんでした。"]
        if invalid:
            text.append(f"無効な入力 {len(invalid)} 件  " + "、".join(item[:50] for item in invalid[:3]))
        text.extend(errors[:5])
        if len(errors) > 5:
            text.append(f"ほか {len(errors) - 5} 件のエラー")
        status(self.home_status, "\n".join(text), bool(errors or invalid or not found))

    def set_videos(self, found):
        self.videos = found
        self.edits = {key: Fields(safe_filename(video.title), video.title, video.uploader, video.url)
                      for key, (video, _) in found.items()}
        self.results.blockSignals(True)
        self.results.clear()
        for key, (_, display) in found.items():
            self.results.addItem(display, key)
        self.results.blockSignals(False)
        self.media_card.setVisible(bool(found))
        self.save_card.setVisible(bool(found))
        self.url_fields.setVisible(not found)
        self.url_collapsed.setVisible(bool(found))
        self.change_video()

    def change_video(self, *_):
        self.chosen = self.results.currentData()
        if not self.chosen:
            return
        video, _ = self.videos[self.chosen]
        fields = self.edits[self.chosen]
        self.preview.set_cover(video.preview)
        self.video_title.setText(video.title or "タイトル不明")
        self.video_summary.setText(f"投稿者  {video.uploader or '不明'}  ·  {time_text(video.duration)}\nID  {video.video_id or '不明'}")
        heights = sorted({fmt.height for fmt in video.formats if fmt.video and fmt.height})
        frames = sorted({fmt.fps for fmt in video.formats if fmt.video and fmt.fps})
        vcodecs = sorted({fmt.vcodec for fmt in video.formats if fmt.video})
        acodecs = sorted({fmt.acodec for fmt in video.formats if fmt.audio})
        self.video_formats.setText(
            "解像度  " + (" / ".join(f"{n}p" for n in heights) or "不明") +
            "\nフレームレート  " + (" / ".join(f"{n:g} fps" for n in frames) or "不明") +
            "\n映像  " + (" / ".join(vcodecs) or "不明") + "\n音声  " + (" / ".join(acodecs) or "不明")
        )
        self.filename.setText(fields.filename)
        self.tag_title.setText(fields.title)
        self.tag_artist.setText(fields.artist)
        self.tag_source.setText(fields.source)
        self.sync_cover()
        self.mp4.setEnabled(self.supports(video, "mp4", "best"))
        self.mp3.setEnabled(self.supports(video, "mp3", "192"))
        if self.kind == "mp4" and not self.mp4.isEnabled() and self.mp3.isEnabled():
            self.kind = "mp3"
        elif self.kind == "mp3" and not self.mp3.isEnabled() and self.mp4.isEnabled():
            self.kind = "mp4"
        self.change_kind(0 if self.kind == "mp4" else 1)
        status(self.save_status, "")

    @staticmethod
    def supports(video, kind, quality):
        try:
            select_format(video.formats, kind, quality)
            return True
        except BiliError:
            return False

    def change_kind(self, index):
        last = self.quality.currentData()
        self.kind = "mp3" if index == 1 else "mp4"
        self.formats_group.button(index).setChecked(True)
        self.compatible.setVisible(index == 0)
        self.audio_metadata.setVisible(index == 1)
        self.quality.blockSignals(True)
        self.quality.clear()
        if self.chosen:
            video, _ = self.videos[self.chosen]
            if index == 0 and self.mp4.isEnabled():
                self.quality.addItem("利用可能な最高画質", "best")
                for height in available_heights(video.formats):
                    self.quality.addItem(f"{height}p", str(height))
            elif index == 1 and self.mp3.isEnabled():
                for bitrate in BITRATES:
                    self.quality.addItem("VBR（可変ビットレート）" if bitrate == "VBR" else f"{bitrate} kbps", bitrate)
            desired = self.quality.findData(last)
            self.quality.setCurrentIndex(desired if desired >= 0 else max(0, self.quality.findData("192")))
        self.quality.blockSignals(False)
        self.refresh_selection()

    def refresh_selection(self, *_):
        if not self.chosen:
            return
        quality = self.quality.currentData()
        enabled = bool(quality and self.rights.isChecked() and not self.update_busy)
        self.enqueue.setEnabled(enabled)
        self.enqueue_many.setVisible(len(self.videos) > 1)
        self.enqueue_many.setEnabled(enabled)
        if not quality:
            self.estimate.setText("取得できる動画・音声フォーマットがありません。")
            return
        video, _ = self.videos[self.chosen]
        selection = select_format(video.formats, self.kind, quality, self.compatible.isChecked())
        description = f"推定取得サイズ  {file_size(selection.size)}"
        if self.kind == "mp4":
            track = selection.primary
            sound = selection.audio or track
            resolution = f"{track.height}p" if track.height else "不明"
            fps = f"{track.fps:g} fps" if track.fps else "不明"
            audio_label = sound.acodec if selection.has_audio else "音声なし"
            description += f"  ·  {resolution}  ·  {fps}  ·  {track.vcodec} / {audio_label}"
        self.estimate.setText(description)

    def update_edit(self, key, value):
        if self.chosen:
            setattr(self.edits[self.chosen], key, value)

    def change_cover(self):
        mode = self.cover_choice.currentData()
        if mode == "file":
            path, _ = QFileDialog.getOpenFileName(self, "カバー画像を選択", "",
                                                  "画像 (*.jpg *.jpeg *.png *.webp *.gif *.bmp)")
            if path:
                self.update_edit("cover", path)
        else:
            self.update_edit("cover", mode)
        self.sync_cover()

    def sync_cover(self):
        cover = self.edits[self.chosen].cover
        self.cover_choice.setCurrentIndex(self.cover_choice.findData(cover if cover in {"", "remote"} else "file"))
        self.cover_name.setText(Path(cover).name if cover and cover != "remote" else "")

    def enqueue_videos(self, all_videos):
        if not self.chosen or not self.rights.isChecked() or self.update_busy:
            return
        quality = self.quality.currentData()
        if not quality:
            return
        folder = self.settings["folder"]
        if not Path(folder).is_dir():
            status(self.save_status, "保存先が見つかりません。別のフォルダを選択してください。", True)
            return
        added, skipped = 0, []
        for key in (self.videos if all_videos else [self.chosen]):
            video, display = self.videos[key]
            data = self.edits[key]
            if not self.supports(video, self.kind, quality):
                skipped.append(f"{display}  選んだ画質を取得できません")
                continue
            source = data.source.strip() if self.kind == "mp3" else ""
            if source:
                try:
                    normalize_url(source)
                except BiliError:
                    skipped.append(f"{display}  埋め込む元動画URLが無効です")
                    continue
            request = Request(video.url, video.title or "タイトル不明", folder, safe_filename(data.filename),
                              self.kind, quality, self.kind == "mp4" and self.compatible.isChecked(),
                              data.title.strip(), data.artist.strip(), data.cover, video.thumbnail_url, source)
            if all_videos and any(job.request == request for job in self.jobs.values()):
                skipped.append(f"{display}  同じ設定の項目がキューにあります")
                continue
            job = Job(uuid4().hex, request, "waiting")
            try:
                self.store.save_job(job)
            except sqlite3.Error:
                skipped.append("キューを書き込めません。保存領域の空き容量と書き込み権限を確認してください。")
                break
            self.jobs[job.id] = job
            added += 1
        message = f"{added} 件をキューに追加しました。"
        if skipped:
            message += "\n" + "\n".join(skipped[:5])
            if len(skipped) > 5:
                message += f"\nほか {len(skipped) - 5} 件をスキップ"
        status(self.save_status, message, bool(skipped))
        self.render_queue()
        self.pump_queue()
        if added and not skipped:
            self.navigate(1)

    def render_queue(self):
        clear(self.queue_body)
        self.queue_rows = {}
        waiting = sum(job.state == "waiting" for job in self.jobs.values())
        running = len(self.active)
        left = len(self.jobs) - waiting - running
        summary = f"実行中 {running} 件  ·  待機中 {waiting} 件"
        if left > 0:
            summary += f"  ·  中断・失敗 {left} 件"
        self.queue_summary.setText(summary)
        self.side_status.setText(f"{running} 件をダウンロード中" if running else "ダウンロード待機中")
        if not self.jobs:
            self.queue_body.addWidget(card(label("キューは空です", "title"),
                                           label("ホームで動画を解析してダウンロードを開始できます。", "muted"),
                                           row(button("ホームへ", lambda: self.navigate(0)), None))[0])
            return
        for job in self.jobs.values():
            request = job.request
            meter = QProgressBar()
            meter.setTextVisible(False)
            meter.setRange(0, 100)
            meter.setAccessibleName("ダウンロードの進捗")
            info = label("", "muted")
            title = label(request.filename, "title")
            title.setToolTip(request.label)
            quality = ("最高画質" if request.quality == "best" else request.quality + "p") if request.kind == "mp4" else (
                "VBR" if request.quality == "VBR" else request.quality + " kbps")
            chip = label(f"{request.kind.upper()}  ·  {quality}")
            chip.setObjectName("chip")
            chip.setWordWrap(False)
            actions = row(None)
            if job.state in {"waiting", "running"}:
                stop = button("キャンセル", lambda checked=False, key=job.id: self.cancel_job(key))
                stop.setEnabled(job.id not in self.active or not self.active[job.id][0].is_set())
                actions.addWidget(stop)
            else:
                remove = button("キューから削除", lambda checked=False, key=job.id: self.remove_job(key))
                remove.setEnabled(job.id not in self.removing)
                actions.addWidget(remove)
                retry = button("再試行", lambda checked=False, key=job.id: self.retry_job(key), True)
                retry.setEnabled(not self.update_busy and job.id not in self.removing)
                actions.addWidget(retry)
            job_card, _ = card(row(title, None, chip), meter, info, actions)
            self.queue_body.addWidget(job_card)
            self.queue_rows[job.id] = (meter, info)
            if job.id in self.active:
                event, progress = self.active[job.id]
                self.draw_progress(job.id, Progress("中止しています…") if event.is_set() else progress)
            else:
                meter.setVisible(job.state == "waiting")
                message = {"waiting": "待機中", "cancelled": "中断", "failed": "失敗"}.get(job.state, "待機中")
                status(info, message + ("  ·  " + job.message if job.message else ""), job.state == "failed")

    def draw_progress(self, job_id, progress):
        widgets = self.queue_rows.get(job_id)
        if not widgets:
            return
        meter, info = widgets
        meter.setRange(0, 0 if progress.percent is None else 100)
        if progress.percent is not None:
            meter.setValue(int(progress.percent))
        summary = [progress.state]
        if progress.percent is not None:
            summary.append(f"{progress.percent:.0f}%")
        if progress.state in {"取得中", "変換中", "検証中"}:
            summary.append("取得済み " + file_size(progress.downloaded))
        if progress.state == "取得中":
            summary.extend(("速度 " + (file_size(progress.speed) + "/s" if progress.speed else "不明"),
                            "残り " + time_text(progress.eta)))
        info.setText("  ·  ".join(summary))

    def pump_queue(self):
        if self.closing or self.update_busy:
            return
        changed = False
        for job in self.jobs.values():
            if len(self.active) >= self.settings["concurrency"]:
                break
            if job.state != "waiting":
                continue
            job.state = "running"
            self.store.save_job(job)
            event = Event()
            self.active[job.id] = (event, Progress("解析中"))
            future = self.pool.submit(self.engine.download, job.request, job.id, event,
                                      lambda data, key=job.id: self.signals.queue_progress.emit(key, data))
            future.add_done_callback(lambda result, key=job.id: self.signals.queue_result.emit(key, result))
            changed = True
        if changed:
            self.render_queue()

    def show_progress(self, key, progress):
        if key in self.active:
            event, _ = self.active[key]
            if not event.is_set():
                self.active[key] = (event, progress)
                self.draw_progress(key, progress)

    def finish_job(self, key, future):
        self.active.pop(key, None)
        job = self.jobs[key]
        try:
            result = future.result()
        except (Cancelled, CancelledError):
            job.state = "cancelled"
            job.message = "再試行すると利用可能な途中ファイルを使います。"
            self.store.save_job(job)
        except Exception as exc:
            job.state = "failed"
            job.message = error_text(exc)
            self.store.save_job(job)
        else:
            self.store.complete(job, result)
            self.jobs.pop(key)
            status(self.queue_message, f"保存しました  ·  {Path(result.path).name}")
            self.render_history()
        self.render_queue()
        self.pump_queue()
        self.close_if_ready()

    def cancel_job(self, key):
        if key in self.active:
            self.active[key][0].set()
        else:
            job = self.jobs[key]
            job.state, job.message = "cancelled", "開始前にキャンセルしました。"
            self.store.save_job(job)
        self.render_queue()

    def retry_job(self, key):
        job = self.jobs[key]
        job.state, job.message = "waiting", ""
        self.store.save_job(job)
        self.render_queue()
        self.pump_queue()

    def remove_job(self, key):
        if key in self.removing:
            return
        job = self.jobs[key]
        self.removing.add(key)
        self.render_queue()
        self.submit(lambda event: discard_work(Path(job.request.folder), key),
                    lambda result: self.removed_job(key, result))

    def removed_job(self, key, result):
        self.removing.discard(key)
        if isinstance(result, Exception):
            status(self.queue_message, error_text(result), True)
        elif key in self.jobs:
            self.store.remove(key)
            self.jobs.pop(key)
        self.render_queue()

    def render_history(self, *_):
        clear(self.history_body)
        search = self.history_filter.text().strip().casefold()
        found = False
        for key, request, result, completed in self.store.history():
            path = Path(result.path)
            if search and search not in (request.label + " " + path.name).casefold():
                continue
            found = True
            date = datetime.fromisoformat(completed).replace(tzinfo=timezone.utc).astimezone().strftime("%Y/%m/%d %H:%M")
            codecs = " / ".join(value.upper() for value in (result.video_codec, result.audio_codec) if value)
            load = button("ファイルを開く", lambda checked=False, local=path: self.open_history(local))
            load.setEnabled(path.is_file())
            folder = button("保存先を開く", lambda checked=False, local=path.parent: self.open_history(local))
            folder.setEnabled(path.parent.is_dir())
            remove = button("履歴から削除", lambda checked=False, job_id=key: self.remove_history(job_id))
            details = label(f"{request.kind.upper()}  ·  {codecs}  ·  {time_text(result.duration)}  ·  {file_size(result.size)}  ·  {date}", "muted")
            full_path = label(str(path), "muted")
            full_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.history_body.addWidget(card(label(path.name, "title"), details, full_path,
                                             row(remove, None, folder, load))[0])
        if not found:
            title = "一致する履歴がありません" if search else "ダウンロード履歴はありません"
            self.history_body.addWidget(card(label(title, "title"))[0])

    def open_history(self, path):
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, "ファイルを開けません", "ファイルまたはフォルダの場所を確認してください。")

    def remove_history(self, key):
        answer = QMessageBox.question(self, "履歴を削除", "この項目を履歴から削除しますか？",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete_history(key)
            self.render_history()

    def got_version(self, value):
        self.version = value if isinstance(value, str) else ""
        self.ytdlp_version.setText("現在のバージョン  " + (self.version or "不明"))
        if isinstance(value, Exception):
            status(self.update_status, error_text(value), True)

    def check_update(self):
        self.update_check.setEnabled(False)
        self.update_install.setEnabled(False)
        status(self.update_status, "公式リリースを確認しています…")
        self.submit(release_version, self.update_checked)

    def update_checked(self, value):
        self.update_check.setEnabled(True)
        if isinstance(value, Exception):
            status(self.update_status, error_text(value), True)
            return
        self.release = value
        can_update = not self.version or value > self.version
        self.update_install.setEnabled(can_update)
        status(self.update_status, f"公式の安定版  {value}  ·  " + ("更新できます" if can_update else "更新はありません"))

    def install_update(self):
        if not self.release or self.update_busy:
            return
        if self.active or self.analysis_event:
            status(self.update_status, "解析やダウンロードが終わってから更新してください。", True)
            return
        self.update_busy = True
        self.update_install.setEnabled(False)
        self.update_check.setEnabled(False)
        self.analyze.setEnabled(False)
        self.refresh_selection()
        status(self.update_status, "公式版を取得して検証しています…")
        tag = self.release
        self.submit(lambda event: update_tool(tag, self.update_path, event), self.updated)

    def updated(self, value):
        self.update_busy = False
        self.update_check.setEnabled(True)
        self.analyze.setEnabled(True)
        if isinstance(value, Exception):
            self.update_install.setEnabled(True)
            status(self.update_status, error_text(value), True)
        else:
            self.engine = Engine(self.update_path, self.engine.ffmpeg, self.engine.ffprobe)
            self.got_version(value)
            status(self.update_status, f"yt-dlpを {value} に更新しました。")
        self.refresh_selection()
        self.pump_queue()

    def close_if_ready(self):
        if self.closing and not self.active and not self.tasks:
            self.ready_to_close = True
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.ready_to_close or not self.active and not self.tasks:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.aux.shutdown(wait=False, cancel_futures=True)
            self.store.close()
            event.accept()
            return
        event.ignore()
        if self.closing:
            return
        if self.active:
            answer = QMessageBox.question(self, "Bili Downloaderを終了",
                                          "ダウンロードを中断して終了しますか？再試行で途中ファイルを使えます。",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.closing = True
        self.setEnabled(False)
        for task in self.tasks:
            task.set()
        for task, _ in self.active.values():
            task.set()
        self.close_if_ready()
