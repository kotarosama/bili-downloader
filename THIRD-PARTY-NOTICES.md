# 第三者ソフトウェア

ポータブル版には次のコンポーネントが含まれます。各配布条件の本文は同梱の `licenses` フォルダを参照してください。

| コンポーネント | バージョン・配布条件 | ソースと通知 |
| --- | --- | --- |
| CPython | 3.12.16 / PSF License と同梱の第三者ライセンス | [CPython のソース](https://www.python.org/downloads/source/) · [Python Standalone Build](https://github.com/astral-sh/python-build-standalone/releases/tag/20261211) · `CPython.txt` |
| SQLite | 3.55.0 / パブリックドメイン | [SQLite 公式](https://www.sqlite.org/copyright.html) |
| Qt・PySide6 Essentials・Shiboken6 | 6.12.1 / LGPL-3.0 の適用を選択 | [Qt 6 ライセンス](https://doc.qt.io/qt-6/licensing.html) · [Qt ソース](https://download.qt.io/archive/qt/6.12/6.12.1/) · [Qt for Python ソース](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.12.1) · `Qt-LGPL-3.0.txt` · `Qt-GPL-3.0.txt` |
| PyInstaller | 6.22.3 / GPL-2.0-or-later と配布例外 | [PyInstaller のソースとライセンス](https://github.com/pyinstaller/pyinstaller/tree/v6.22.3) · `PyInstaller.txt` |
| yt-dlp | 2026.12.12 / 公式 Windows exe は GPL-3.0-or-later、アプリ本体のソースは Unlicense | [公式リリース、ソース、照合値](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12) · `yt-dlp-Unlicense.txt` · `yt-dlp-ThirdParty.txt` · `Qt-GPL-3.0.txt` |
| FFmpeg・FFprobe | 9.1 Gyan Essentials Windows x64 / GPLv3 ビルド | [配布元とビルド情報](https://www.gyan.dev/ffmpeg/builds/) · [FFmpeg のソース](https://github.com/FFmpeg/FFmpeg/tree/74e4393595) · `FFmpeg-GPL-3.0.txt` · `FFmpeg-Gyan-README.txt` |
| pytest（開発時） | 9.2.0 / MIT | [pytest のソース](https://github.com/pytest-dev/pytest/tree/9.2.0) · `pytest-MIT.txt` |

Qt と PySide6 は共有ライブラリとして `_internal` に配置されています。LGPL に従い、互換性のある修正版と置き換え、修正のデバッグに必要なリバースエンジニアリングを行えます。バンドルした yt-dlp と FFmpeg は個別の実行ファイルです。アプリ内更新で取得した yt-dlp の通知とソースは、そのバージョンの公式リリースページから取得できます。 [yt-dlp の公式安定版リリース一覧](https://github.com/yt-dlp/yt-dlp/releases)
