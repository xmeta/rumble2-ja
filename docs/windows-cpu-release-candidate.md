# Windows CPU標準版：公開前の候補作成と検証

これは社内・手元での候補作成手順です。GitHubへの公開操作は含みません。現行の [7z公開ワークフロー](../.github/workflows/release-windows.yml) は CUDA 12.8 版の PyTorch を使い、`v*` タグで公開が起動します。CPU標準の候補を作るためにタグをpushしたり、既存タグで再実行したりしないでください。

## 1. CPU候補を別のWindows環境で作る

- Windows 11 x64 / PowerShell 7 の隔離作業環境で、対象のコミットを固定する。未使用の出力先と作業領域に加え、[包装スクリプト](../packaging/pack_velopack.ps1) 用の新しい `RUNNER_TEMP` を使う。
- [Velopack検証のCPUジョブ](../.github/workflows/velopack-validation.yml) の依存と凍結ビルド設定を使用する。`torch` はCPU用インデックスから取得する。モデル・Clear・GPUパックのピンは埋め込まない。FFmpegの配布物とライセンスを含め、実際に取得した依存の版・出典・ハッシュを候補記録に残す。既存CIには `latest` や未固定依存があり、手順の一致はバイト単位の再現を保証しない。
- 凍結した実行ファイルで `--verify-runtime` と `--verify-lifecycle` の両方を確認する。`--verify-runtime` の `torch_cuda_version` はキーが存在して値が `null` であることを確認する。ASR依存・Windows GUI・ポータブル動作の検査に通ること。これらはSetupの実インストールや音声認識品質の証明ではない。
- `packaging/pack_velopack.ps1` を候補のバージョンと新規出力先で実行する。公開基準を検証する場合は `-ValidationOnly` を付けない。このスイッチは容量超過を警告にとどめるため。Setup、fullパッケージ、配布メタデータとチェックサムを確認し、各配布ファイルは正のサイズかつ2 GiB未満とする。候補はアクセスを限定した場所へ保管し、公開リポジトリのActions成果物を非公開保管の代わりにしない。

## 2. 最終候補を固定する

署名済み**最終**Setup/fullパッケージのサイズ・SHA-256を記録する。署名などによりバイトが変わったら旧チェックサムは使用しない。[台帳生成スクリプト](../packaging/write_velopack_payload_inventory.ps1) で、最終fullパッケージに対応するアプリ一式から、`-Variant cpu`・コミット・バージョン・新規の絶対出力パスを指定してファイル台帳を生成する。インストール先を元に台帳を作らない。台帳のSHA-256と、承認済み署名者の指紋を候補記録に結び付ける。未署名候補は包装リハーサル用であり、公開可と判定しない。

## 3. 保護を有効にしたWindowsで検証する

クリーンな対話型Windowsで、SmartScreen等の既定保護を有効に保つ。**Setupを実行する前に**、インターネットゾーン情報付きの署名済みSetupを[実機検証スクリプト](../packaging/verify_velopack_installed.ps1) の `-PreflightOnly` で確認する。Setupのハッシュ・承認済み署名者・ゾーン情報と、固定した台帳が合格した場合に限り、通常の手順でインストールする。その後 `-PreflightOnly` を外して実行し、依存ファイルを含むインストール結果を台帳と照合する。GUI起動とCPUでの基本動作も確認する。包装CIでの成功はこの工程を代替しない。

**公開の前提:** 同じ候補について上記の証跡が揃ってから公開経路を選ぶ。任意CUDAパックの配布と取得失敗時にCPUを維持する確認（[#11](https://github.com/xmeta/rumble2-ja/issues/11)・[#15](https://github.com/xmeta/rumble2-ja/pull/15)）、NVIDIA実機の推論確認（[#13](https://github.com/xmeta/rumble2-ja/issues/13)）は別で、このCPU手順では合格にならない。