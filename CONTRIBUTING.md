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
   ```bash
   python -m py_compile src/*.py packaging/*.py scripts/*.py tests/*.py tests/integration/*.py
   pytest tests -q
   ```
4. **Pull Request を作成する**
   - 本文に `Closes #<Issue番号>` を記載して PR を作成します。
5. **CI の通過を確認してマージする**
   - GitHub Actions の `CI / lint-and-test` がすべて合格していることを確認したうえで、`main` へマージし作業ブランチを削除します。
