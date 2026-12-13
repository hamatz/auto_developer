# Auto Developer Plugin

Antigravity 向けの自己完結型プラグインです。`auto_developer` パッケージを `lib/auto_developer` に同梱しているため、利用者の環境に `pip install` を行わずに動作します。

## 同梱スキル

- `ad-intake`: 設計書や対話から `brief.md` の承認・下書き作成・検査・異系統査読・採用・`intake goal` までを行い、`SPEC.md`・`PLAN.md` を整えます。
- `ad-land`: `SPEC.md`・`PLAN.md`・`scripts/verify_local.sh` が揃ったワークスペースで、1 ステップずつ `land begin` → 実装 → `land finish` の着地関門を回します。
- `ad-smoke`: Python・Git・同梱ランタイム（`gate_sha256`）・ワークスペースの準備状態・API キーの配置場所（値は表示しません）・Anthropic API 疎通・フックのログを確認します。

## API キーの置き場所

ワークスペース外（`~/.config/auto-developer/.env`）に 1 行だけ記述する構成を推奨します（差分やバンドルに混入しません）。

```text
ANTHROPIC_API_KEY=sk-ant-...
```
