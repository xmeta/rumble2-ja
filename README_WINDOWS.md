# Rumble 日本語文字起こし — Windowsネイティブ EXE版

## 起動

1. Windowsデスクトップの **Rumble 日本語文字起こし (Windows)** をダブルクリックします。
2. または `D:\Codex\rumble2-ja-windows\dist\RumbleJapanese\RumbleJapanese.exe` を直接実行します。
3. Windows標準のWebView2を利用した日本語ウィンドウが表示されます。
4. 音声ファイルをドラッグ＆ドロップ、またはマイクで録音し、「文字起こしを開始」。
5. **リアルタイム認識**：左側の「ライブ文字起こし」タブから「ライブ認識を開始」を押し、Windowsのマイク使用許可を与えます。話している間に、数秒単位で認識結果が追記されます。「終了して確定」を押すと、残りの音声も処理します。
6. 結果をコピーするか、TXTで保存します。
7. ウィンドウを閉じると推論サーバーが終了します。

**WSL、Linux、別途のPythonインストールは不要です。** 推論はWindows環境のCUDAまたはCPU上で実行します。推論用モデルも同梱しています。今回の配布フォルダーのサイズは約6.0GBです。DLL・依存ライブラリの収集を広めにしたため、サイズ最適化の余地があります。

## 配布

本アプリはフォルダー配布です。`RumbleJapanese.exe` のみをコピーせず、必ず以下のディレクトリを丸ごと保持してください：

```text
dist/
└── RumbleJapanese/
    ├── RumbleJapanese.exe   ← これをダブルクリック
    ├── _internal/            ← Pythonランタイムと依存ライブラリ
    ├── model/                ← 日本語対応モデル（約1GB）
    └── ffmpeg.exe            ← 音声デコード
```

Windows 11 x64、WebView2 Runtime、Visual C++ Redistributable x64が必要になる場合があります。
GPU実行はNVIDIAドライバの対応に依存します。対応しないGPUではCPUモード（`RUMBLE_DEVICE=cpu`）を利用できます。

アプリは端末内の `127.0.0.1` のランダムなポートにのみサーバーを公開します。音声ファイルは認識のためローカルの一時フォルダーで処理され、処理後に自動削除されます。ライブ音声はWebSocketでローカル転送してRAM上で処理します。外部APIへの音声アップロードはありません。

初回モデル取得は不要ですが、利用者の音源やGPUでの精度・処理時間は保証されません。ライブ認識はSilero VAD 6.2.1（CPU/TorchScript）で発話を検出し、無音時には文字起こしを行いません。発話開始前の約200msを保持し、約420msの非発話継続で区間を確定します。連続発話は約5秒で分割します。推論時間が追加されるため、文字単位の真のストリーミングではありません。話者分離や精密な字幕タイムスタンプは未対応です。Windowsの実マイク入力と権限ダイアログはユーザー環境での追加確認が必要です。

## 開発者向け

- `windows_main.py` — WindowsネイティブGUIエントリーポイント（pywebview）
- `app.py` — ローカルASRバックエンド（FastAPI）
- `live.py` — WebSocketライブ認識ジョブ管理
- `speech_vad.py` — Silero VADのオンライン発話区間検出
- `tests/test_live.py` — VAD区間、無音、連続発話、終了処理のテスト
- `static` — 日本語GUI
- `model` — Hugging Faceから取得したRumble-2-Flashモデル
- `build_native.cmd` — WindowsでPyInstallerビルド
- `windows_smoke.py` — Windows CUDA日本語ASR検証スクリプト

VAD依存の追加: `.venv\Scripts\python.exe -m pip install silero-vad==6.2.1`。ビルド時に `--collect-data silero_vad` でVADモデルを同梱します。起動時のモデルダウンロードはありません。

ビルド環境: Windows 11, Python 3.13, PyInstaller 6.20, Transformers 5.23, PyTorch 2.11 + CUDA 12.8。

## ライセンスと帰属

- Silero VAD (Silero Team): https://github.com/snakers4/silero-vad (MIT)
- Rumble-2-Flash (Reson8): https://huggingface.co/Reson8/Rumble-2-Flash (Apache 2.0)
- PyTorch: https://github.com/pytorch/pytorch/blob/main/LICENSE
- Transformers: https://github.com/huggingface/transformers/blob/main/LICENSE
- FFmpeg: https://ffmpeg.org/legal.html — 配布するビルドの構成によってGPL/LGPL等の義務が変わります。再配布前に必ず確認してください。

本アプリはReson8公式製品ではありません。
