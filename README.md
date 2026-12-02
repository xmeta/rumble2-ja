# Rumble 日本語文字起こし (`rumble2-ja`)

Windows 11 x64 向けのローカル音声文字起こしデスクトップアプリです。WSL・Python環境・外部APIキーなしで動作し、音声ファイル・マイク録音・ライブ文字起こしに対応しています。

## 主な機能
- **2種類のローカルASRモデル**: [Rumble-2-Flash](https://huggingface.co/Reson8/Rumble-2-Flash)（多言語・NVIDIA GPU/CPU）および [Haas-ja-v1.0-dialogue](https://huggingface.co/dena-ai/Haas-ja-v1.0-dialogue)（日本語会話向け・CPU量子化ONNX）をUIから切替可能
- **ライブ文字起こし**: Silero VAD 6.2.1 による発話検出とローリング再認識（最大12秒・5区間）
- **任意のノイズ除去**: Inworld Voice Isolator（完全オフライン・Apache-2.0）または Clear by Desert Ant Labs（ブラウザWASM・別途利用条件同意が必要）
- **ローカル完結・セキュリティ設計**: `127.0.0.1` のランダムポート専用で起動し、`Host`/`Origin`/`Sec-Fetch-Site` 検証、CSPヘッダー、FFmpeg `-protocol_whitelist file` 制限、Inworldモデル実行時SHA-256検証を実施

## クイックスタート（GitHub Releases）
1. [Releases](https://github.com/xmeta/rumble2-ja/releases) から最新版の分割アーカイブ（`RumbleJapanese-*-win64.7z.001`, `.002`, ...）をすべて同じフォルダーにダウンロードします。
2. [7-Zip](https://www.7-zip.org/) で `.7z.001` を展開します（任意で `SHA256SUMS.txt` による整合性確認を行ってください）。
3. 展開された `RumbleJapanese\RumbleJapanese.exe` をダブルクリックして起動します。

詳細な使い方・ビルド手順・モデル取得・ライセンス情報は [README_WINDOWS.md](README_WINDOWS.md) を参照してください。
