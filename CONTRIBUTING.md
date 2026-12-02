# 開発フロー（GitHub Flow）

本リポジトリでは **GitHub Flow** に従って開発します。`main` ブランチへの直接プッシュは原則行わず、以下の手順で進めてください。

1. **Issue を作成する**
   - バグ修正・機能追加・リファクタリングの前に、目的と完了条件をまとめた Issue を作成します。
2. **作業用ブランチを切る**
   - 最新の `main` から用途の分かるブランチを作成します（例：`feat/...`, `fix/...`, `refactor/...`, `ci/...`, `docs/...`）。
   ```bash
   git checkout main
   git pull origin main
   git checkout -b fix/your-topic
   ```
3. **変更とローカル確認を行う**
   - 軽量 CI 用の依存関係（仮想環境で実行）：
     ```bash
     python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
     python -m pip install -r requirements-ci.txt
     ```
   - Python 構文チェック（Windows PowerShell / CMD・Linux 両対応）：
     ```bash
     python -m compileall -q src packaging scripts tests
     ```
   - 軽量テスト（CI 相当・モデル資産不要）：
     ```bash
     pytest tests -q -k "not test_processor_template_uses_rumble_controls_without_internet"
     ```
   - フルテスト（`model/` またはアプリで取得済みの Rumble モデル資産・`transformers` 導入環境向け）：
     ```bash
     pytest tests -q
     ```
4. **Pull Request を作成する**
   - 本文に `Closes #<Issue番号>` を記載して PR を作成します。
5. **CI の通過を確認してマージする**
   - GitHub Actions の `CI / lint-and-test` がすべて合格していることを確認したうえで、`main` へマージし作業ブランチを削除します。
