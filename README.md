# Rumble 日本語文字起こし (`rumble2-ja`)

## Haas-ja-v1.5（日本語ASR・公式ONNX）

モデル選択から **Haas-ja-v1.5** を選択できます。初回は「Haas-ja-v1.5をダウンロード（約733MB）」をクリックします。取得完了後は `%LOCALAPPDATA%\RumbleJapanese\models\haas_v15\Haas-ja-v1.5-int8` を再利用するため、音声を外部に送信せずオフラインで動作します。既存のRumble-2-FlashおよびHaas-ja-v1.0はそのまま選択できます。

推論は開発元 [Third Intelligence公式ONNX INT8](https://huggingface.co/third-intelligence/Haas-ja-v1.5-ONNX) を使用し、WindowsではONNX Runtime CPUを使用します。音声ファイルとライブマイクの両方に対応し、通常のライブ認識では公式のネイティブストリーミング（標準のアルゴリズム遅延0.8秒）を利用します。Inworldノイズ除去ON時は従来のSilero VADとローリング認識に切り替わります。

高度な設定の「言い直しを残す」のONで `verbatim`、OFFで `intended`（整文）に切り替わります。「専門用語」は `Haas=ハース` のように表記と読みを `=` でつないで登録できます。Focusモードでは、優先したい話者だけの0.5～60秒の音声を指定してください。登録した音声は一時処理後に削除され、192次元の話者特徴は未使用時は5分で自動削除し、使用後は認識終了までメモリ内にのみ保管します。ライブのFocusモードとInworldノイズ除去の同時使用には対応していません。

推論コードは [Haas-ASR](https://github.com/third-intelligence/Haas-ASR) の固定リビジョン `b4c7a4febb51c91ca8ec9d11e1851ae61022866c`、モデルは `c456bae7792f550169e40c6141ce311f112795c7` に固定。モデル取得時は全13ファイルのサイズと固定SHA-256を検証します。ライセンス文書は `licenses/Haas-ASR-APACHE-2.0.txt` を参照してください。

Windows 11 x64 向けのローカル音声文字起こしデスクトップアプリです。WSL・Python環境・外部APIキーなしで動作し、音声ファイル・マイク録音・ライブ文字起こしに対応しています。

## 主な機能
- **2種類のローカルASRモデル**: [Rumble-2-Flash](https://huggingface.co/Reson8/Rumble-2-Flash)（多言語・NVIDIA GPU/CPU）および [Haas-ja-v1.0-dialogue](https://huggingface.co/dena-ai/Haas-ja-v1.0-dialogue)（日本語会話向け・CPU量子化ONNX）をUIから切替可能
- **ライブ文字起こし**: Silero VAD 6.2.1 による発話検出とローリング再認識（最大12秒・5区間）
- **任意のノイズ除去**: Inworld Voice Isolator（完全オフライン・Apache-2.0）または Clear by Desert Ant Labs（ブラウザWASM・別途利用条件同意が必要）
- **軽量クライアント配布 + オンデマンドモデル取得**: GitHub Releases ではクライアント本体のみを配布し、モデルはアプリ画面のダウンロードボタンから `%LOCALAPPDATA%\RumbleJapanese\` 配下へ取得可能
- **ローカル完結・セキュリティ設計**: `127.0.0.1` のランダムポート専用で起動し、`Host`/`Origin`/`Sec-Fetch-Site` 検証、CSPヘッダー、FFmpeg `-protocol_whitelist file` 制限、Inworldモデル実行時SHA-256検証を実施

## クイックスタート（GitHub Releases）
1. [Releases](https://github.com/xmeta/rumble2-ja/releases) から最新版の `.7z` アーカイブ（2GB超で分割されている場合は `.7z.001` 以降すべて）をダウンロードします。
2. 最新の [7-Zip](https://www.7-zip.org/) で展開し、`RumbleJapanese\RumbleJapanese.exe` をダブルクリックして起動します（任意で `SHA256SUMS.txt` で整合性確認。古い7-Zip 18.05では一部の圧縮方式に非対応です）。
3. **モデルのダウンロード**:
   - **Rumble-2-Flash**: モデルを選択して「Rumble-2-Flashモデルをダウンロード（約1.03GB）」を押します。取得後は `%LOCALAPPDATA%\RumbleJapanese\hf_cache\rumble-2-flash` からオフラインで読み込みます。取得済み・同梱済みの場合は再取得しません。
   - **Haas / Inworld Voice Isolator**: UI上で選択した際に表示されるダウンロードボタンから取得できます。

詳細な使い方・ビルド手順・モデル取得・ライセンス情報は [README_WINDOWS.md](README_WINDOWS.md) を参照してください。

## ディレクトリ構成
```text
rumble2-ja/
├── src/                # アプリ本体（FastAPI・VAD・ローリングASR・WebView2起動）
├── static/             # フロントエンド（HTML / JS / AudioWorklet / PWAアセット）
├── packaging/          # PyInstaller spec・Windowsビルドスクリプト・ショートカット作成
├── scripts/            # モデル取得・Clearランタイム準備・スモーク検証スクリプト
├── clear_runtime/      # ClearブラウザSDKバンドル設定
├── tests/              # 単体テスト（tests/integration/ に実機GPU・ブラウザ統合テスト）
└── .github/workflows/  # Windows自動ビルド＆GitHub Releaseワークフロー
```
