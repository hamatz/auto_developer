# Phase 109 の試し（v0.13 の刷新の確かめ）

製品ではない。v0.13 の刷新（`docs/contracts/v0.13-draft.md`）で、「Antigravity の App のプラグインとして、異系統の Checker と着地の関門が働くか」を確かめるために作った試しのプラグイン。結果と分かったことは、叩き台の 6.1 にまとめた。

- `auto-developer-p109/`: 試しのプラグイン。
  - `ad-p109-smoke`: スクリプトが動くか、Claude の API の鍵の場所（鍵は出さない）、API に届くか、フックが動いたか。
  - `ad-p109-review`: いまの変更を Claude に1回だけ査読させ、来歴を照らし合わせる。
  - `ad-p109-land`: 着地の関門（`land.py begin`／`finish`）。今の `auto-dev` のコマンド（`pre-flight`・`verify-step`・`review-input`・`record-review`・`commit-step`・`rollback-step`）をまとめたもの。
  - `hooks.json`: PostToolUse で、時刻とツール名だけを `$TMPDIR/auto_developer_p109_hooks.log` に書く。
- `setup_goal_ws.sh`: App の `/goal` で着地を試すワークスペース（電卓の題材、3 ステップ）を作る。`auto-dev` が要る。

App での結果（2026-12-07〜08）: ワークスペースの `.agents/plugins/` に置くだけで、スキル・スクリプト・フックが動いた。Claude の査読は REJECT と来歴 VERIFIED。`/goal` で 3 ステップが着地の関門だけで回った（すべて APPROVE）。
