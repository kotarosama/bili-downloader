# Bili Downloader 1.0.0

Bilibiliの公開動画をMP4またはMP3で保存する、Windows 11 64bit向けのデスクトップアプリです。保存する権利または許可のある素材を対象としています。

## ポータブル版の起動

1. ZIPを、書き込み可能なフォルダへ展開します。
2. 展開した `Bili Downloader` フォルダの `Bili Downloader.exe` を開きます。PythonやFFmpegの事前インストールは不要です。
3. ホームで動画URL、短縮URL、またはBV番号を入力し、**動画を解析**を押します。複数のURLは改行で区切れます。
4. 動画やパート、MP4またはMP3、画質・音質と保存先を選び、保存権限の確認欄にチェックを入れて**ダウンロード開始**を押します。複数件を同じ形式・画質で保存するときは**解析済みを一括追加**を使えます。

`_internal` と `tools` は実行ファイルと同じフォルダに置きます。設定・キュー・履歴は `data\bili.sqlite3` に保存されます。フォルダごと移動するとそのデータを引き継げます。既定の動画保存先はWindowsの「ダウンロード」フォルダです。

## 保存と再試行

- MP4では360p、480p、720p、1080p、1440p、2160pのうち、動画ごとに選択できる画質が表示されます。「利用可能な最高画質」は中間サイズも含めて選択します。通常は映像と音声をストリームコピーし、互換性優先では必要なトラックをH.264／AACに変換します。
- MP3では単独で取得できる音声トラックを使います。128／192／256／320 kbpsとVBRに対応します。タイトル、アーティスト、元動画URL、カバー画像をキュー登録前に変更できます。設定を上げても元の音質は向上しません。
- パート番号を指定したURLではそのパートを解析します。複数パートの動画URLをパート番号なしで入力すると、選べるパートを一覧に表示します。推定取得サイズやコーデック情報を取得できなければ「不明」と表示します。
- キューの同時ダウンロード数は1〜6件です。キャンセルや通信エラーの後は、対応するトラックの途中ファイルを**再試行**で利用できます。配信側が再開に対応していない場合や、ディスクへの書き込み前に中断した場合は再取得します。**キューから削除**を選ぶと該当ジョブの作業ファイルを削除できます。
- FFprobeが保存形式とコーデック、再生時間を検証した後に完成ファイルを保存先へ移動し、履歴に記録します。同名のファイルがあれば連番が付きます。履歴からファイルと保存先を開けます。
- クリップボードの自動検出は設定画面で有効にできます。検出したリンクは貼り付けを選んだ時点で入力されます。

## yt-dlpの更新

**設定 → 更新を確認**から安定版を照合し、更新があれば**公式版に更新**を選べます。GitHubの公式リリースから取得した候補のSHA-256と実行バージョンを検証してから `data\tools` に適用します。取得や検証の失敗時は現在の実行ファイルで動作を続けます。動画と履歴に関する情報は外部の分析サービスへ送信されません。 [yt-dlp 公式リリース](https://github.com/yt-dlp/yt-dlp/releases)

ログインが必要な動画や会員限定・地域限定・DRM保護の動画は、通常の匿名アクセスで取得できる範囲が対象です。ブラウザーの認証情報の読み取り、制限回避、ログイン機能は提供していません。

## ソースからの起動とビルド

Windows 11 x64のPowerShellでソースフォルダを開きます。開発・ビルドには64bit版Python 3.12が必要です。

```powershell
.\scripts\run-dev.ps1
.\scripts\run-dev.ps1 -Test
.\scripts\build.ps1
```

`run-dev.ps1` は開発用仮想環境と固定バージョンの依存関係を準備します。`build.ps1` は `dist\Bili Downloader\Bili Downloader.exe` とその配布フォルダを生成します。エンジンの固定版だけを取得するには `.\scripts\setup-tools.ps1` を実行します。Pythonランチャーを使わない環境では、両方のスクリプトに `-Python` でPython 3.12の実行ファイルを指定できます。

| ファイル | 担当 |
| --- | --- |
| `main.py`、`bili/window.py` | アプリの起動、画面、ワーカーとキューの制御 |
| `bili/models.py`、`bili/engine.py` | URLの正規化、形式選択、yt-dlpの進捗取得、FFmpeg変換、FFprobe検証 |
| `bili/store.py`、`bili/updater.py` | SQLiteの設定・キュー・履歴、公式エンジンの検証と更新 |
| `tests` | 単体テスト、自作素材を使ったHTTP統合テスト、GUIテスト |

ビルド環境はPython 3.12.16、PySide6 Essentials 6.12.1、SQLite 3.55.0、yt-dlp 2026.12.12、FFmpeg／FFprobe 9.1、PyInstaller 6.22.3、pytest 9.2.0です。 [Qt for Python](https://doc.qt.io/qtforpython-6/gettingstarted.html) · [PythonのSQLite API](https://docs.python.org/3.12/library/sqlite3.html) · [yt-dlp CLI](https://github.com/yt-dlp/yt-dlp) · [FFmpeg](https://ffmpeg.org/documentation.html) · [FFprobe](https://www.ffmpeg.org/ffprobe.html) · [PyInstaller](https://pyinstaller.org/en/stable/operating-mode.html) · [pytest](https://docs.pytest.org/en/stable/)

## 検証

pytestは41件すべて合格しました。Windows 11 x64で、ポータブルEXEの起動、日本語GUI、ライト・ダークテーマ、ウィンドウの縮小、および同梱エンジンの認識を確認しました。起動テストではPATHからシステム外のPythonを除外しました。別PCのクリーン環境での検証は未実施です。配布する実行ファイルは未署名です。

実サイトではBlender FoundationのCC BY 3.0作品『Big Buck Bunny』を使用し、360p MP4のH.264／AAC、128 kbps MP3の元動画URL・カバー画像、および別投稿の2パートの解析を確認しました。テスト動画は配布物に含みません。 [作品のライセンス](https://peach.blender.org/about/) · [Bilibiliのテスト動画](https://www.bilibili.com/video/BV1Fb4111732/) · [複数パートのテスト投稿](https://www.bilibili.com/video/BV1Zs411o7Ee/)

アプリのライセンスは `LICENSE.txt`、第三者ライセンスは `THIRD-PARTY-NOTICES.md` と `licenses` を参照してください。
