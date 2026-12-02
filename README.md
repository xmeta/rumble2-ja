# Rumble 日本語文字起こし (`rumble2-ja`)

Windows 11 x64 向けのローカル音声文字起こしデスクトップアプリです。WSL・Python環境・外部APIキーなしで動作し、音声ファイル・マイク録音・ライブ文字起こしに対応しています。

## 主な機能
- **2種類のローカルASRモデル**: [Rumble-2-Flash](https://huggingface.co/Reson8/Rumble-2-Flash)（多言語・NVIDIA GPU/CPU）および [Haas-ja-v1.0-dialogue](https://huggingface.co/dena-ai/Haas-ja-v1.0-dialogue)（日本語会話向け・CPU量子化ONNX）をUIから切替可能
- **ライブ文字起こし**: Silero VAD 6.2.1 による発話検出とローリング再認識（最大12秒・5区間）
- **任意のノイズ除去**: Inworld Voice Isolator（完全オフライン・Apache-2.0）または Clear by Desert Ant Labs（ブラウザWASM・別途利用条件同意が必要）
- **軽量クライアント配布 + オンデマンドモデル取得**: GitHub Releases ではクライアント本体のみを配布し、モデルは初回利用時またはアプリ画面のダウンロードボタンから `%LOCALAPPDATA%\RumbleJapanese\` 配下へ取得可能
- **ローカル完結・セキュリティ設計**: `127.0.0.1` のランダムポート専用で起動し、`Host`/`Origin`/`Sec-Fetch-Site` 検証、CSPヘッダー、FFmpeg `-protocol_whitelist file` 制限、Inworldモデル実行時SHA-256検証を実施

## クイックスタート（GitHub Releases）
1. [Releases](https://github.com/xmeta/rumble2-ja/releases) から最新版の `.7z` アーカイブ（2GB超で分割されている場合は `.7z.001` 以降すべて）をダウンロードします。
2. [7-Zip](https://www.7-zip.org/) で展開し、`RumbleJapanese\RumbleJapanese.exe` をダブルクリックして起動します（任意で `SHA256SUMS.txt` で整合性確認）。
3. **モデルのダウンロード**:
   - **Rumble-2-Flash**: 初回の文字起こし開始時に自動でダウンロードされます。
   - **Haas / Inworld Voice Isolator**: UI上で選択した際に表示されるダウンロードボタンから取得できます。

詳細な使い方・ビルド手順・モデル取得・ライセンス情報は [README_WINDOWS.md](README_WINDOWS.md) を参照してください。
