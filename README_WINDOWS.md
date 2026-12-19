# Rumble 日本語文字起こし — Windowsネイティブ EXE版

## Haas-ja-v1.5への対応

モデル選択で **Haas-ja-v1.5（日本語・公式ONNX INT8・CPU）** を選び、初回だけ約733MBのモデルをダウンロードしてください。モデルは `%LOCALAPPDATA%\RumbleJapanese\models\haas_v15\Haas-ja-v1.5-int8` に保存し、次回以降はネットワークを使わず推論します。RumbleとHaas v1.0のキャッシュは変更されません。

音声ファイル・マイク入力・ネイティブストリーミングに対応します。逐語（verbatim）／整文（intended）の切替は「言い直しを残す」で行います。専門用語は `表記=読み`（例 `Haas=ハース`）形式で登録できます。話者を優先するFocusモードは0.5～60秒の対象者音声を指定してください。登録音声は一時保存後に削除され、話者特徴は未使用時は5分で自動削除し、使用後は認識終了までメモリ内で処理されます。Inworldノイズ除去を有効にしたライブでは従来のSilero VAD・ローリング認識を用い、Focusとの同時利用はできません。

Windows配布では `onnxruntime==1.24.3` を同梱し、EXEの `--verify-runtime` でONNX Runtimeのロードを検証します。開発元の [公式ONNXモデル](https://huggingface.co/third-intelligence/Haas-ja-v1.5-ONNX) と [推論コード](https://github.com/third-intelligence/Haas-ASR) を固定リビジョンで取り込み、モデルのサイズ・SHA-256を確認します。推論コードのApache-2.0ライセンスは `licenses/Haas-ASR-APACHE-2.0.txt` を参照してください。

## 起動

1. Windowsデスクトップの **Rumble 日本語文字起こし (Windows)** をダブルクリックします。
2. または展開したフォルダー（自作ビルドの場合は `dist_haas\RumbleJapanese\` 等）内の `RumbleJapanese.exe` を直接実行します（Rumble/Haas切替対応版）。
3. Windows標準のWebView2を利用した日本語ウィンドウが表示されます。
4. 音声ファイルをドラッグ＆ドロップ、またはマイクで録音し、「文字起こしを開始」。
5. **リアルタイム認識**：左側の「ライブ文字起こし」タブから「ライブ認識を開始」を押し、Windowsのマイク使用許可を与えます。話している間に、数秒単位で認識結果が追記されます。「終了して確定」を押すと、残りの音声も処理します。
6. 結果をコピーするか、TXTで保存します。
7. ウィンドウを閉じると推論サーバーが終了します。

**WSL、Linux、別途のPythonインストールは不要です。** 推論はWindows環境のCUDAまたはCPU上で実行します。推論用モデルも同梱しています。軽量版の配布フォルダーは約5.4GB（従来版約6.0GB）です。CUDA DLLが最大の容量要因です。

## 配布

本アプリはフォルダー配布です。`RumbleJapanese.exe` のみをコピーせず、必ず以下のディレクトリを丸ごと保持してください：

```text
RumbleJapanese/
├── RumbleJapanese.exe        ← これをダブルクリック
├── _internal/                ← Pythonランタイムと依存ライブラリ
├── model/                    ← Rumble-2-Flashモデル（約1GB）
├── haas_model/               ← Haas日本語会話モデル（同梱時）
├── voice_models/             ← Inworld Voice Isolator（同梱時）
├── ffmpeg.exe                ← 音声デコード
└── *_LICENSE.txt / NOTICE    ← 同梱コンポーネントのライセンス
```

### GitHub Releases からの入手と展開（クライアント単体配布）

GitHub Releases ではモデル重みを同梱しないクライアント本体（`RumbleJapanese-<tag>-win64.7z`、1.9GB超の場合のみ分割）を公開しています。

1. [Releases](https://github.com/xmeta/rumble2-ja/releases) からアーカイブをダウンロードし、最新の7-Zipで展開します（必要に応じて `SHA256SUMS.txt` で検証。古い7-Zip 18.05では一部の圧縮方式に非対応です）。
   **Windowsのブロック解除:** 公式配布元とSHA-256を確認後、7zのプロパティで「ブロックの解除」を選択してから新規フォルダーに展開してください。既に展開済みの場合は、信頼できる配布物に限り `Get-ChildItem -LiteralPath 'D:\Program Files\RumbleJapanese' -Recurse -File | Unblock-File` をPowerShellで実行できます（パスは実際の配置先に変更）。アプリは自動解除しません。
2. `RumbleJapanese\RumbleJapanese.exe` を実行します。
3. **Rumble-2-Flash** はモデル選択欄の「Rumble-2-Flashモデルをダウンロード（約1.03GB）」を押して `%LOCALAPPDATA%\RumbleJapanese\hf_cache\rumble-2-flash` へ取得します。ダウンロード完了後に認識開始ボタンが有効になり、推論時はローカルファイルのみを使います。取得失敗時はボタンから再試行できます。既存の完全な同梱モデルや対応するキャッシュも利用します。**Haas** や **Inworld Voice Isolator** は画面上で選択時に表示されるダウンロードボタンから `%LOCALAPPDATA%\RumbleJapanese\models` へ取得できます。

v0.1.1 では空のキャッシュからの実ダウンロード（15ファイル）、GPUによる日本語ファイル認識、再読み込み後の取得済み判定をWindows上のブラウザで確認しました。再検証は `\.venv\Scripts\python.exe tests\integration\test_rumble_download_browser.py` で実行できます（Playwrightとネット接続が必要です）。

Windows 11 x64、WebView2 Runtime、Visual C++ Redistributable x64が必要になる場合があります。
GPU実行はNVIDIAドライバの対応に依存します。対応しないGPUではCPUモード（`RUMBLE_DEVICE=cpu`）を利用できます。

アプリは端末内の `127.0.0.1` のランダムなポートにのみサーバーを公開し、`Host`/`Origin`/`Sec-Fetch-Site` 検証およびCSP等のセキュリティヘッダーを適用しています。音声ファイルは FFmpeg（`-protocol_whitelist file` 指定）でローカルの一時フォルダーに展開して処理後に自動削除され、異常終了時に残った古い一時ディレクトリも次回起動時に掃除されます。ライブ音声はWebSocketでローカル転送してRAM上で処理します。外部APIへの音声アップロードはありません。

初回モデル取得は不要ですが、利用者の音源やGPUでの精度・処理時間は保証されません。ライブ認識はSilero VAD 6.2.1（CPU/TorchScript）で発話を検出し、無音時には文字起こしを行いません。発話開始前の約200msを保持し、約420msの非発話継続で区間を確定します。連続発話は約5秒で分割します。推論時間が追加されるため、文字単位の真のストリーミングではありません。話者分離や精密な字幕タイムスタンプは未対応です。Windowsの実マイク入力と権限ダイアログはユーザー環境での追加確認が必要です。

## 開発者向け

- `src/windows_main.py` — WindowsネイティブGUIエントリーポイント（pywebview）
- `src/app.py` — ローカルASRバックエンド（FastAPI）
- `src/live.py` — WebSocketライブ認識ジョブ管理
- `src/speech_vad.py` — Silero VADのオンライン発話区間検出
- `tests/test_live.py` — VAD区間、無音、連続発話、終了処理のテスト
- `static` — 日本語GUI
- `model` — Hugging Faceから取得したRumble-2-Flashモデル
- `packaging/build_native.cmd` — WindowsでPyInstallerビルド
- `scripts/windows_smoke.py` — Windows CUDA日本語ASR検証スクリプト

VAD依存の追加: `.venv\Scripts\python.exe -m pip install silero-vad==6.2.1`。ビルド時に `--collect-data silero_vad` でVADモデルを同梱します。起動時のモデルダウンロードはありません。

ビルド環境: Windows 11, Python 3.13, PyInstaller 6.20, Transformers 5.23, PyTorch 2.11 + CUDA 12.8。

## ライセンスと帰属

- Silero VAD (Silero Team): https://github.com/snakers4/silero-vad (MIT)
- Rumble-2-Flash (Reson8): https://huggingface.co/Reson8/Rumble-2-Flash (Apache 2.0)
- PyTorch: https://github.com/pytorch/pytorch/blob/main/LICENSE
- Transformers: https://github.com/huggingface/transformers/blob/main/LICENSE
- FFmpeg: https://ffmpeg.org/legal.html — 配布するビルドの構成によってGPL/LGPL等の義務が変わります。再配布前に必ず確認してください。

本アプリはReson8公式製品ではありません。

## 軽量版ビルド

通常の `packaging/build_native.cmd` は従来版を再生成するために残しています。
`packaging/build_lean.cmd` は `packaging/RumbleJapanese-lean.spec` を用い、現行ビルド環境にある不要な
学習・画像認識・分析・実験用パッケージを除外して、
`dist_lean\RumbleJapanese` に**別の候補版**を作ります。

CUDAで使用するPyTorchランタイム・Rumbleモデル・Silero VAD・FFmpegは維持します。
RTX 2070 SUPERで利用するため、無検証のCUDA DLL除去やCPU版PyTorchへの置き換えは行いません。

リポジトリのルートディレクトリ（Windows環境）で実行:

```bat
packaging\build_lean.cmd
.venv\Scripts\python.exe tests\integration\test_exe.py dist_lean\RumbleJapanese\RumbleJapanese.exe
```

`tests/integration/test_exe.py` はオフライン設定で候補EXEを実際に起動し、
**音声ファイル認識・ライブ音声WebSocket・日本語認識結果**を検証します。
動作確認前に既存の `dist\RumbleJapanese` を上書きしないでください。
ライセンスファイルおよび `model` と `_internal` を含むフォルダー全体が配布単位です。

なお、旧版と軽量版の両方を保持するとディスク使用量は一時的に増えます。

実測（`du -sh`）：従来版約6.0GB、軽量版約5.4GB。約600MBを削減しました。PyTorchのCUDA DLL約4GBは維持します。RTX 2070 SUPERでの音声ファイル認識、Silero VAD付きライブ認識、オフライン実行を検証済みです。

Windowsによって既存の配布フォルダーがロックされていることがあるため、移動・上書きはしません。`packaging\create_shortcut.py --variant optimized` でデスクトップショートカットを軽量版へ切り替えます。`packaging\create_shortcut.py --variant full` で従来版へ戻せます。両方を保持するためディスク使用量は増えます。

## ローリング再認識と暫定結果の修正

Silero VADで発話区間を検出し、最初の認識結果を `partial` イベントとして画面に暫定表示します。
後続発話が届くと、前の区間の**音声データを含めてRumbleに再入力**し、直近の暫定範囲全体を新しい認識結果で置換します。
以前に認識した文字列を後続の文字列と単純連結する方式ではありません。

再認識対象は最大12秒、またはVADの5区間までです。発話間の無音が4秒を超える場合も、それまでの範囲を確定します。
VAD区間間には最大480msまでの無音を残します。長時間の無音はバッファに保存しません。
範囲が切り替わった時点、および録音終了時に `commit` イベントを送ります。
確定済みテキストは変更されず、**次の発話で修正できるのは現在の暫定範囲だけ**です。
GUIには、テキスト全体とは別に暫定部分を識別できる表示を追加しています。

単語単位のタイムスタンプや単語アラインメントを実装していないため、
これは「複数回一致した文字列だけを確定する」アルゴリズムではありません。
精度の改善は未保証であり、再推論によりGPU負荷と遅延が増える可能性があります。

### Windows版の再ビルドと切り替え

検証済みの軽量版 (`dist_lean`) を保持するため、新版は別ディレクトリにビルドします。

```bat
set RUMBLE_DIST_DIR=dist_rolling
set RUMBLE_BUILD_DIR=build_rolling
packaging\build_lean.cmd
.venv\Scripts\python.exe tests\integration\test_exe.py dist_rolling\RumbleJapanese\RumbleJapanese.exe
.venv\Scripts\python.exe packaging\create_shortcut.py --variant rolling
```

従来の軽量版へ戻すには `packaging\create_shortcut.py --variant optimized` を、
さらに以前のフルビルド版へ戻すには `--variant full` を使います。
音声ファイルを選んで認識する機能と「録音して変換」機能は従来どおりです。

## 精度改善版（確定制御・専門語・最終確認）

複数回の認識で句点・疑問符・感嘆符まで一致した先頭文を検出し、
ライブ画面では「一致した文頭（未確定）」と表示します。
音声と文字の精密なアラインメントがないため、文字数を使って音声を途中で削除する処理は行いません。
安定した文全体が約1.8秒以上の無音を挟んで続く場合には、その文を確定します。
そうでない場合も、4秒超の無音、最大12秒・5区間のバッファ上限、録音終了時には確定します。
バッファ上限による確定は精度を保証する意味ではありません。

会話・固有名詞の設定画面では、Rumble公式のfiller（フィラー保持）、
verbatim（繰り返し保持）、digits（数字表記）を変更できます。
専門用語は300文字以内の語彙リストをVocabulary形式でモデルに渡します。
音声に含まれない語を誘導する可能性があるため、効果は実音声で評価してください。
録音を始めた時点のオプションをジョブ単位で固定し、ライブとファイル認識に適用します。

ライブの2区間以上を確定する際は、オプションが有効なら、
途中のgreedy推論と異なる2ビーム探索で一度だけ確認します。
GPUメモリ不足が発生した場合は明示的に警告して前の結果を保持します。
高負荷時は「発話終了時に2候補で確認」をオフにできます。
ファイルの通常認識にはローリング最終確認を適用しません。

### 新版のビルドとロールバック

        set RUMBLE_DIST_DIR=dist_quality
    set RUMBLE_BUILD_DIR=build_quality
    packaging\build_lean.cmd
    .venv\Scripts\python.exe tests\integration\test_exe.py dist_quality\RumbleJapanese\RumbleJapanese.exe
    .venv\Scripts\python.exe packaging\create_shortcut.py --variant quality

前のローリング版へ戻す場合は packaging\create_shortcut.py --variant rolling、
以前の軽量版へ戻す場合は --variant optimized を指定します。
アプリの展開後サイズはCUDA関連DLLを含むため約5.4GBです。
精度・処理時間が本当に改善するかは、日本語の正解付き会話音声でCERと遅延を比較してください。

## Inworld Voice Isolatorのノイズ除去（任意）

アプリの「Inworld Voice Isolatorでノイズ除去」をONにすると、Rumbleに渡す前に
48kHzの音声分離モデルで背景雑音を抑えます。**初期設定はOFF**です。
音声ファイル・録音して変換・ライブ認識で同じチェックボックスを使用します。
ON/OFFは認識開始前に切り替え、セッション中は変更できません。

OFFでは旧来の16kHzの認識経路を保ち、Inworldモデルを読み込みません。
ONでは録音ファイルを48kHzモノラルにデコードして録音向けチェックポイントを使い、
ライブ認識ではブラウザの48kHzマイク入力をストリーミング向けチェックポイントに通します。
それぞれの出力は16kHzに変換してSilero VADやRumbleに渡します。
元のアップロードファイルを上書きせず、使用後の一時処理ファイルは削除します。

ノイズ除去ONは追加のCPU/GPUメモリと処理時間を消費します。
RTX 2070 SUPERの8GB VRAMではInworldもCUDA上へ置くとWindows WDDM環境で
推論が長時間停滞したため、VRAMが10GiB以下の場合はInworldをCPUへ自動配置し、
RumbleをGPUで動かします。CPUのノイズ除去はライブ用途でも遅延する可能性があります。
VRAMが十分ある環境ではInworldもGPUを利用し、RumbleとのGPU推論はロックで
直列化して同時CUDA推論を避けます。
必要に応じて環境変数 RUMBLE_ISOLATOR_DEVICE=cpu または cuda で明示できます。
モデルが見つからない場合、入力レートが異なる場合、推論が失敗した場合は
**OFFとして処理したように見せかけず、エラーで中止**します。
会議の同時発話では静かな話者が除去される可能性があり、適用効果は録音条件次第です。
必ずノイズ除去あり・なしの日本語CERやフィラー欠落率を比較してください。

Windowsネイティブの dist_isolator ビルドには録音用・ライブ用の2つのチェックポイントを
同梱するため、実行時にネットワークを利用しません。モデルは固定のSHA-256で検証します。
ソース環境から再ビルドするには以下を使用します。

        .venv\Scripts\python.exe -m pip install inworld-voice-isolation==1.0.0
    .venv\Scripts\python.exe scripts\fetch_voice_models.py
    set RUMBLE_DIST_DIR=dist_isolator
    set RUMBLE_BUILD_DIR=build_isolator
    set RUMBLE_BUNDLE_ISOLATOR=1
    packaging\build_lean.cmd
    .venv\Scripts\python.exe tests\integration\test_exe.py dist_isolator\RumbleJapanese\RumbleJapanese.exe --check-isolator
    .venv\Scripts\python.exe packaging\create_shortcut.py --variant isolator

不具合があるときは以下で直前のノイズ除去なし品質改善版へ戻せます。

    .venv\Scripts\python.exe packaging\create_shortcut.py --variant quality

Inworld Voice Isolator 1.0.0はApache-2.0。配布フォルダー内にLICENSE/NOTICEを収録しています。
開発元：https://huggingface.co/inworld/voice-isolator

### ライブ音声の終了処理と救済

Voice Isolatorの出力でSilero VADが発話を検出しなかった場合、原音声側で
検出した発話区間を使って認識する救済を行います（最初から最後まで
ノイズ除去後に検出区間が0だったケースのみ）。原音声で検出できなかった
発話まで復元できるわけではありません。確定処理は、InworldとSilero
両方のflushが完了し、すべての区間を推論キューへ投入してから終了します。

## Clear（Desert Ant Labs）による軽量ノイズ除去

UI「Inworld Voice Isolatorでノイズ除去」のチェック欄に加えて、モデルの
選択欄があり、Inworld Voice Isolator と Clear by Desert Ant Labs を切り替えられます。
**初期設定はノイズ除去OFF**です。既存のInworldとノイズ除去OFFは従来どおりです。

Clearは公式ブラウザSDK（@desert-ant-labs/clear 4.3.0）と
LiteRT.jsを使用し、ブラウザ/WebView2で音声を処理します。録音音声は処理のために
外部サーバーへ送られません。Clear-Studio v0.3.0の48kHzモデルは約49MBで、
ClearWeb.wasmやLiteRT WASMを含む配置容量は約128MBです。
録音・ファイルは認識前に変換し、16kHz WAVとして既存のRumbleへ渡します。
ライブ認識は約2秒ずつClear SDKに渡し、出力を1秒以下のWebSocketパケットに
分けてSilero VAD・Rumbleへ送ります（遅延・区間境界での音質劣化に注意）。
Clearの長い録音はブラウザのメモリを圧迫するため、ファイル前処理は10分以内・
150MB以内に制限しています。それ以上はInworldを使用してください。

### ライセンスと通信について

Clearは**Apache-2.0などのオープンソースライセンスではありません**。
[Desert Ant Labs Source-Available License](https://license.desertant.com/)
に従う必要があり、SDKには利用インストール数を記録する**必須の月次ライセンス確認**
があります。アプリ識別情報などが送信され、録音音声や認識結果は送信されません。
**この通信を無効化・迂回してはいけません。** 完全なエアギャップ／オフライン
運用には署名されたオフラインライセンスを開発元（licensing@desertant.com）
から入手してください。通常の利用ではGUIでモデル選択後に説明を確認し、
同意チェックをした場合だけClearを初期化します。

公式SDKをそのまま使用し、ライセンス確認の実装は変更していません。
「Powered by Desert Ant Labs」の表記と公式サイトへのリンクを画面に設置しています。
SDKとモデルのLICENSE/NOTICEは static/clear-assets/ に同梱します。
ライセンス条件（無償利用の上限、再配布、競合モデル学習の制限など）も
正式な利用前に確認してください。

### アセットの再取得・配布ビルド

ソースのGit管理には重み・WASM・node_modulesを含めません。
下記コマンドでライセンス条件に同意したうえで、固定バージョンの
公式SDK・モデルファイルを検証付きでダウンロードしてビルドします。

        .venv\Scripts\python.exe scripts\prepare_clear_runtime.py --accept-license
    set RUMBLE_DIST_DIR=dist_isolator
    set RUMBLE_BUILD_DIR=build_isolator
    set RUMBLE_BUNDLE_ISOLATOR=1
    set RUMBLE_BUNDLE_CLEAR=1
    packaging\build_lean.cmd

Clearに必要なモデル／JS／WASMアセットは配布版の _internal/static/clear-assets
に同梱され、初回実行時にも推論用重みをダウンロードしません。
ただし上記のライセンス確認の通信は別途必要です。
既存のInworldモデルも voice_models/ に同梱されます。

ノイズ除去によってCERが必ず改善する保証はありません。特に小声、短い助詞、
背景の複数話者を含む音声をClearあり・なし・Inworldで比較してください。

## Haas-ja-v1.0-dialogue（日本語会話向け）

「文字起こしモデル」から Rumble-2-Flash または Haas-ja-v1.0-dialogue を選択できます。
既定は従来のRumbleです。Haasは日本語専用で、Windows x64でCPU推論します。
ファイル、録音、ライブ認識、既存のSilero VAD・ローリング再認識・Inworld/Clearの
前処理に対応します。Rumble固有の専門用語ヒント、フィラー・表記制御、2ビーム確認は
Haasでは使用しません（ローリング再認識自体は有効です）。

DeNA公式の .nemo 版は Linux/NVIDIA GPU を必要とするため、Windowsでは
mikasa0231による非公式の量子化ONNX変換（Apache-2.0）を採用しました。
変換版は約481 MBで、特定のTDTデコーダ実装に依存するため、sherpa-onnx 2.0.1 と
モデルリビジョンを固定します。公式版と全く同一の認識結果は保証されません。
音声はローカルで処理し、モデル取得後はHaasの推論に通信は不要です。

    .venv\Scripts\python.exe -m pip install sherpa-onnx==2.0.1
    .venv\Scripts\python.exe scripts\fetch_haas_model.py

配布版は既存のdist_isolatorを上書きせず、以下で別フォルダに作成します。

    set RUMBLE_DIST_DIR=dist_haas
    set RUMBLE_BUILD_DIR=build_haas
    set RUMBLE_BUNDLE_ISOLATOR=1
    set RUMBLE_BUNDLE_CLEAR=1
    packaging\build_lean.cmd

Haasモデル・LICENSE・NOTICEは haas_model/ に同梱します。
Clearの利用条件は前節のとおりです。
モデル提供元: https://huggingface.co/dena-ai/Haas-ja-v1.0-dialogue
ONNX変換版: https://huggingface.co/mikasa0231/Haas-ja-v1.0-dialogue-onnx-quantized

### Windows実機検証（2026-12-02）

Windows 11 x64の配布EXEで、Rumble・Haasそれぞれのファイル認識、
ライブWebSocket、ローリング再認識、Inworld/Clearによるファイル・ライブ前処理を確認済みです。
HaasはCPU ONNX、Rumbleは従来の実行設定です。日本語サンプル2.0625秒の
認識結果はHaasが「今日はいい天気だ」、Rumbleが「今日はいい天気だ。」でした。
ClearのライブUIはEdgeのファイル入力による仮想マイクで検証しました。
物理マイクの権限や個別音源での精度は別途確認が必要です。
全回帰テスト66件合格（非推奨API警告3件）。検証の再実行:

```bat
set PYTHONUTF8=1
set RUMBLE_TEST_MODEL=haas
.venv\Scripts\python.exe tests\integration\test_exe.py dist_haas\RumbleJapanese\RumbleJapanese.exe --check-isolator --check-clear
set RUMBLE_TEST_MODEL=rumble
.venv\Scripts\python.exe tests\integration\test_exe.py dist_haas\RumbleJapanese\RumbleJapanese.exe --check-isolator --check-clear
.venv\Scripts\python.exe -m pytest tests -q
```

デスクトップショートカットの切替は `packaging\create_shortcut.py --variant haas`、
旧版への復帰は `packaging\create_shortcut.py --variant isolator` です。

## GitHub Actions による自動ビルド・リリース

`.github/workflows/release-windows.yml` により、`windows-latest` 上での単体テスト・PyInstallerビルド・配布EXE自身のASRランタイム読み込み検証（`--verify-runtime`、オフライン・モデル重み不要）・7-Zipアーカイブ作成（1900MiB超の場合は分割）・GitHub Release公開を自動化しています。

v0.1.2 の配布EXEでは、Transformers 5.25.0 が依存する `kernels` の `python_depends.json` が不足しており、モデル取得後の認識が失敗する問題がありました。v0.1.3 ではデータファイルを同梱し、公開前に実行ファイルで読み込みを確認します。公開EXEを用いたダウンロード・GPU認識の再検証は `.venv\Scripts\python.exe tests\integration\test_rumble_download_browser.py --exe path\to\RumbleJapanese.exe` で実施できます（モデル非同梱版、Playwright、psutil、ネット接続が必要）。

- **タグでリリース**: `git tag v0.1.0 && git push origin v0.1.0`
- **手動実行**: GitHub Actions の `Release Windows App` から `Run workflow` を実行（`tag`、`bundle_models`、`bundle_clear`、`draft` を指定可能）。対象タグは事前にGitHubに存在する必要があります。ワークフローは `main` などから起動でき、指定されたタグのソースコードをチェックアウトしてビルドします。タグとビルド対象コミットが一致しない場合はビルド前に停止します。
- **権限**: Release作成は既存タグを `gh release create --verify-tag` で使用するため、Actions内で新しいタグを作成する必要はありません。タグの作成とpushは権限のある開発者が行います。
- **公開失敗時の回収**: リリース公開前にアーカイブと `SHA256SUMS.txt` を Actions の成果物として7日間保存します。保存に成功していれば、Release API が403などで失敗した場合も該当実行の Artifacts から回収し、対象コミットとチェックサムを確認してから、公開権限のある利用者がリリースに登録できます。成果物の保存だけが失敗した場合も Release 公開は試行します。Actions の権限を一律に引き上げる必要はありません。

### Velopack インストーラー（開発中）

Issue #11 の実験用PR CIは、CPU/CUDAの凍結版とポータブル版の起動を確認し、Velopack 1.2.161 の Setup.exe と更新パッケージを生成します。2 GiB制限とダウンロード元の印（MOTW）の付与・読み戻しを確認しますが、ホスト型CIでは Setup.exe を起動しません。PR CIの成功はインストール成功・公開承認を意味しません。公開・自動更新はまだ有効にしていません。ローカルWindowsビルド前に `.venv\Scripts\python.exe -m pip install velopack==1.2.161` を実行してください。既存7z配布は維持します。

**Velopackを公開する前の実機確認（必須）**

1. PowerShell 7を使用します。公開対象の各バリアントについて、署名済み Setup.exe と最終の配布候補から確定したアプリ一式を用意します。承認済みリリース記録に、Setup・最終パッケージ・ランタイム台帳のSHA-256、署名証明書の拇印、対象コミット・版・CPU/CUDA種別をまとめます。既存アプリのないクリーンな対話可能Windowsを使い、SmartScreenなど既定の保護を有効にしたまま、配布時と同じダウンロード経路でMOTWの付いたファイルを取得します。
2. インストール前に、**最終配布候補のアプリ本体**から `./packaging/write_velopack_payload_inventory.ps1 -AppPath <候補フォルダ> -Variant <cpu|cu128> -Commit <完全SHA> -Version <x.y.z> -Output <新規JSON>` でランタイム台帳を作ります。対象はルートの実行関連ファイルと `_internal` 全体です。Velopackが別の位置に生成するメタデータや更新器は、このランタイム台帳の対象外です。台帳はインストール先から作らず、出力SHA-256を候補記録に固定します。
3. `./packaging/verify_velopack_installed.ps1 -SetupPath <Setup.exe> -ExpectedSha256 <SHA256> -ExpectedSignerThumbprint <拇印> -PayloadInventory <候補JSON> -ExpectedPayloadInventorySha256 <台帳のSHA256> -ExpectedVariant <cpu|cu128> -PreflightOnly` で署名・MOTW・候補記録を確認後、通常のWindowsシェルでインストールします。保護にブロックされた場合は失敗です。保護を無効にしません。
4. 同じWindowsユーザーで `-PreflightOnly` を外します。依存DLLを含むランタイム台帳、CLR DLLのMOTW、凍結ASR/GUI、PyTorchのCPU/CUDAビルド種別、SDKライフサイクルを照合します。通常起動の目視結果と検証出力を記録します。これは実機の文字起こしやCUDA推論の合格ではありません。署名・インストール・照合が未実施または失敗なら公開は保留です。

CUDA分離方針（Issue #11）：実験CIでCPU版とCUDA版の同一アプリを別々に生成し、容量はCI、インストール互換性は公開前の実機でそれぞれ比較します。CPU版はGPU実行環境の取得前にも動作するベース候補です。CUDA追加取得は下記の公開準備中の機能で、署名済み配布候補・Windows実機をまだ確認していません。既存CUDAポータブル版は維持します。

#### CUDA版の追加取得（公開準備中）

標準はCPU版です。CUDA版は既存の手動配布向け分割7zとは別に、アプリから取得する専用のZIP64パート（1個最大1,800 MiB）をCPU版と同じリリースに置きます。CPUのDLLや実行ファイルは置き換えません。

配布候補を作るときは、先に同じソースコミットからCUDA版を凍結して署名し、その最終ファイルを次のように包装します。ハッシュ作成後にファイルを変更しないでください。

```powershell
python packaging/pack_gpu_distribution.py --source <凍結CUDA版フォルダ> --output <新規出力フォルダ> --commit <CPU版と共通の完全コミットSHA> --tag <vX.Y.Z>
```

CPU版を凍結するときに `RUMBLE_GPU_MANIFEST` に生成済み `gpu-runtime.json` のパス、`RUMBLE_GPU_SIGNER_THUMBPRINT` に承認済みのCUDA版署名証明書の拇印を指定します。CPUの署名対象EXEにコミット・マニフェストのSHA-256・署名者を埋め込みます。別ファイルのマニフェストを取り替えても取得しません。コミットが一致しない場合やCUDA版自身に設定した場合はビルドが失敗します。これらはビルド時の入力です。通常のPRビルドには同梱せず、未設定のCPU版からは自動取得しません。

署名済みCPU配布物の **GPU → CUDA版を取得して起動…** を選ぶと、必要な通信量・容量の目安を表示します。同意後に同版の分割パートを取得・検証し、一時領域で展開します。署名者とCUDAの基本動作を確認してから、Windowsの通常の起動処理で別ウィンドウを開き、その試行のGPUプロセスからローカル画面の読込みが確認できた場合だけ起動成功と表示します。画面を確認できない場合は再起動を自動で繰り返さず、CPU版を維持します。準備前と起動直前に録音・認識の実行状況を確認します。起動との排他制御ではないため、CUDA版を準備している間は新しい録音・認識を開始しないでください。エラーや中止でもCPU版はそのまま使えます。「準備状況」では検証済みと受信済み・未検証を分けて表示します。「この版のダウンロードを削除」は確認後、現在の版の完成・途中パートだけを削除します。実行用コピー、CPU版、モデル・設定は残ります。「準備を中止」も同じメニューにあります。次回取得では検証済みのパートを再利用し、通信中断や取消で残ったパートは配布元がRangeをサポートする場合だけ続きから取得します。完全なサイズとSHA-256が一致するまで、途中のパートはインストールに使いません。展開済みDLLは再利用しません。初版では別途記録したGPU実行用コピーを自動削除しないため、繰り返し起動時の空き容量も確認してください。

GitHub Actionsの `CUDA package unit tests` は、少量の合成アーカイブを使いWindows上で分割・検証・展開・取消・失敗時のCPU維持を確認します。大容量の実パッケージやモデルの取得、インストーラー実行は行いません。

同ワークフローの別ジョブでは、PyInstallerのみを追加してモデルなしの合成実行ファイルを生成します。開発者はPyInstallerを導入した環境で `python tests/integration/gpu_pin_frozen_smoke.py` を実行すると、合成one-dirでピンの実行ファイル内収載・外部JSONの1バイト変更の拒否・ピンなしでGPU設定が無効になることを検証できます。通常のインストーラー検証とは別の軽量確認であり、Windows署名や本番ビルドの合格を意味しません。

**公開前に未確認の項目:** 署名済みのCPU/CUDA候補、配布元とライセンス、Windows 11の既定保護下での取得・起動、NVIDIA実機での音声認識とCPU回帰（#13）を確認してください。CUDAの自己診断はCUDAテンソルの演算とGUIランタイム読み込みまでで、HaasのGPU対応や文字起こし性能の合格を示すものではありません。既存Velopack自動更新の有効化・公開は本変更に含めません。

### 開発者向け：Haas-ja-v1.5 ONNX軽量プロファイルの試作

既存のWindows配布・既定エンジンは変更していません。ソースから起動する際に
`RUMBLE_PROFILE=haas-onnx` を指定すると、Haas-ja-v1.5によるファイル認識と
録音後の認識だけを選べます。ライブ認識、ノイズ除去、Rumble、Haas v1.0は
対象外です。プロファイルを指定しなければ従来どおりです。

`python tests/integration/haas_onnx_profile_smoke.py` は、Torch系のimportを
拒否した状態で実際のローカルAPI、FFmpeg変換、Haasエンジンの呼出しを確認します。
モデルは取得せず、ONNX推論は合成バックエンドで置き換えます。これは実モデル・
音声品質・Windowsパッケージの容量や動作の検証ではありません。既存の凍結specは
引き続きTorchを収載するため、プロファイルの指定だけで配布物は小さくなりません。

独立したWindows one-dir候補は、既存のCPU/Velopack配布と別名で検証します。
Haas Lite専用の[固定FFmpeg台帳](packaging/haas_lite_ffmpeg_manifest.json)に合う
`ffmpeg.exe` と上流 `COPYING.LGPLv2.1` 原文を `FFMPEG_LICENSE.txt` として置いた
フォルダーを `RUMBLE_HAAS_FFMPEG_DIR` に指定します。対応ソースZIPのローカル
パスは `RUMBLE_HAAS_FFMPEG_SOURCE_ZIP` に指定します。凍結前に3ファイルの
サイズとSHA-256を検査し、一致しなければ停止します。ネットから自動取得しません。
出力・作業フォルダーは既存候補と分けます。対応ソースZIPは凍結物に含めません。

この専用候補は[固定の公式FFmpegソース](https://github.com/FFmpeg/FFmpeg/commit/bd505dec27ddadfdee2ee870c7eec1660a6806ae)
から Windows x64 向けに自己ビルドしたものです。対応ソースZIP内の
`SOURCE-README.md`、`toolchain-plan.txt`、`build-ffmpeg-trace.sh` に従います。
GPL・version3・nonfree・ネットワークを無効にし、ファイル入力だけを有効にした
私的候補です。標準CPU/CUDAのFFmpeg取得経路は変更しません。凍結監査ではソース側の
台帳と、同梱台帳・EXE・ライセンスの一致を確認します。

```powershell
python -m PyInstaller --distpath dist_haas_onnx --workpath build_haas_onnx packaging/RumbleJapanese-HaasOnnx.spec
python packaging/audit_haas_onnx_bundle.py dist_haas_onnx/RumbleJapanese-HaasOnnx
$exe = (Resolve-Path -LiteralPath './dist_haas_onnx/RumbleJapanese-HaasOnnx/RumbleJapanese-HaasOnnx.exe').Path
$report = Join-Path (Get-Location).Path ("haas-onnx-runtime-" + [Guid]::NewGuid().ToString('N') + ".json")
if (Test-Path -LiteralPath $report) { throw "Probe report already exists" }
$p = Start-Process -FilePath $exe -ArgumentList @('--verify-onnx-candidate', ('"' + $report + '"')) -Wait -PassThru
if ($p.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report -PathType Leaf)) { throw "Candidate probe failed" }
$r = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
if ($r.ok -isnot [bool] -or -not $r.ok -or $r.frozen -ne $true -or
    $r.profile -cne 'haas-onnx' -or $r.haas_transcriber_import -ne $true -or
    $r.cpu_identity -ne $true -or $r.gui_import -ne $true) { throw "Candidate probe evidence is incomplete" }
```

台帳検査は外部ファイルと実行ファイル内のPYZを読み、Torch等の非対応依存を
検出します。起動プローブはGUIランタイムとHaas推論モジュールの読み込み、および実際のONNX Runtime CPUでの
小さな合成モデルを確認します。実Haasモデル、画面表示、実音声、Setup包装・署名、
サイズ削減率はいずれも別の検証です。この実験候補は既定配布や自動更新に含めません。

#### 互換WebViewの隔離準備と配布の分離

Haas候補では、既存のWindows CPUビルド環境（Python 3.13、CPU PyTorchを選ぶ
通常検証用venv、PyInstaller、ONNX Runtime、WinForms/WebView2、FFmpeg）を
**読み取り専用**で再利用できます。PyWebViewだけを暗黙に更新せず、検証済み
バージョンを別の空のオーバーレイに置きます。PyWebView 3.4のように
`private_mode` / `menu` がない版では、起動前に明示エラーとなります。
プライバシーモードを無効化する回避策は用意しません。

- [PyWebView 6.2.1](https://pypi.org/project/pywebview/6.2.1/#files) と
  [Bottle 0.13.4](https://pypi.org/project/bottle/0.13.4/#files) の公式wheelを
  ローカルwheelhouseへ用意し、`packaging/haas-webview-overlay.requirements.txt`
  のSHA-256と照合します。
- [proxy_tools 0.1.0](https://pypi.org/project/proxy-tools/0.1.0/#files) は
  公式sdistを使用します。原本SHA-256は
  `ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010`。
  原本を確認し、隔離済み作業環境の既存pip 26.3 / setuptools 84.2.1 / wheel
  0.48.0（Python 3.12）で、`SOURCE_DATE_EPOCH=1399248000` を設定して
  `python -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir wheelhouse ./proxy_tools-0.1.0.tar.gz`
  を実行します。生成wheelは固定ハッシュと、パッケージソースが原本と一致する
  ことを確認します。ハッシュが異なる場合は使わず、ロックを緩めません。
- Windowsでは、各作業パスを専用領域に置き、元のvenvへインストールしません。
  下記では `$Python` は既存venvの実行ファイル、`$Wheelhouse` と
  `$Overlay` は専用領域内の絶対パスです。既存overlayへの上書きはしません。

```powershell
if (Test-Path -LiteralPath $Overlay) { throw "Overlay already exists" }
& $Python -B -I -m pip install --no-index --no-deps --no-cache-dir --require-hashes `
  --find-links $Wheelhouse --target $Overlay -r packaging/haas-webview-overlay.requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Overlay preparation failed" }
$env:PYTHONPATH = $Overlay
& $Python -B -s -m pip check
if ($LASTEXITCODE -ne 0) { throw "Overlay dependencies are incomplete" }
# このシェルで上記の専用specを -B -s -m PyInstaller でビルドし、監査と起動確認を行う。
# -I は依存解決時に PYTHONPATH を無視するため、凍結時には指定しない。
```

専用exeは `RumbleJapanese-HaasOnnx.exe` です。Windowsの既定のログ・モデル・
キャッシュは `%LOCALAPPDATA%\RumbleJapaneseHaasLite` に分離し、初回モデルは
利用者が明示的に取得します。既存モデルを読む検証は、照合済みモデルを
`RUMBLE_MODEL_HOME` で明示した場合だけとし、自動移行は行いません。
標準版のexe・インストールID・自動更新は変更しません。

将来Setupを作る場合は専用ID `xmeta.RumbleJapanese.HaasLite`、専用exeとショート
カットを使用し、自動更新は無効のままとします。候補タグ案は `haas-v0.1.0`
（既存CUDA公開ワークフローの `v*` 対象外）、内部パッケージ版は `0.1.0` です。
現時点でこのタグ・Setup・Releaseは存在せず、専用包装・インストール検証は未実装です。
公開前には、`proxy_tools` の配布メタデータとソース表記のライセンス差異も含む
再配布権・通知の確認、候補ハッシュと署名の固定、Windows既定保護下での
インストール・起動・更新無効・標準版との共存・アンインストールを別途検証します。

### Haas Lite 専用のインストーラー候補（未公開）

ポータブル候補とインストーラー候補は同じ出力先を使いません。
インストーラー候補だけ、固定した既存 Velopack Python SDK
`velopack==1.2.161` を用意して `RUMBLE_HAAS_VELOPACK=1` で
同じ Haas spec を凍結し、`RumbleJapanese-HaasOnnx-InstallerPayload`
に対して監査に `--velopack` を付けます。アプリ本体は
`RumbleJapanese-HaasOnnx.exe`、専用パッケージ ID は
`xmeta.RumbleJapanese.HaasLite` です。標準版のパッケージ ID や更新フィードを
使わず、自動更新を適用しません。通常起動時のSDK失敗は専用データ先の
`last-error.log` に記録し、インストーラーのフックは画面を開きません。

`proxy_tools` 0.1.0 の PyPI パッケージメタデータは MIT 表記ですが、
収載実装は BSD 表記で、公式 sdist と
[固定上流コミットの実装](https://github.com/jtushman/proxy_tools/tree/db43f1e35d4f90a65c5a4d56d9e9af88212ec6e6)が一致します。
[上流のライセンス本文](https://github.com/jtushman/proxy_tools/blob/db43f1e35d4f90a65c5a4d56d9e9af88212ec6e6/LICENSE.txt)
を無改変で同梱し、凍結版の監査でも確認します。表記差異の法的な確定判断ではありません。

公開前に、対象コミットの凍結物を固定し、Windows の既定保護を有効にしたまま、
専用 ID の実インストール・文字起こし・標準版との共存・アンインストールを確認します。
未署名のプレビューを出す場合は、署名なしと配布ファイルの SHA-256 を明示します。
Windows の保護に阻まれた場合は検証失敗とし、保護を変更または回避しません。
標準版の `v*` 公開ワークフローを Haas Lite には使用しません。

#### Haas Lite のランタイム通知

Haas Lite の凍結には Windows CPython 3.13.12、PyInstaller 6.22.3、
pythonnet 3.2.1、ONNX Runtime 1.24.3 を使います。標準版の依存設定は変更しません。
[固定した通知・実バイナリの照合台帳](licenses/haas_lite_runtime/manifest.json) は、
Windows版CPythonの通知、PyInstallerのブートローダー例外を含むCOPYING、
pythonnet、WebView2 SDK NuGet 1.0.3856.49のLICENSEとNOTICE、
インストーラー版だけのVelopack SDKライセンスの原文・出典・ハッシュを保持します。
凍結後は、同梱通知に加えてWebView2の5 DLLとONNX Runtimeの通知も
信頼するソース側の台帳を基準に照合します。Edgeランタイム本体やモデル重みを
同梱しているという意味ではありません。

この台帳は列挙したファイルの確認であり、配布適格性の認定ではありません。
FFmpegの対応ソース一式と提供方法の独立照合、静的リンク依存・設定の確認、
同梱のMSVCの供給元・再配布条件、Velopackのネイティブ依存と
包装時に追加される更新器・スタブの通知は別途確認が必要です。未確認のまま
この候補を公開しません。
