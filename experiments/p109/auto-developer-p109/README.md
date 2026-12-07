# Auto Developer — Phase 109 trial plugin

Phase 109（v0.13 の刷新の確かめ）のための最小のプラグイン。製品ではない。

- `ad-p109-smoke`: App がスキルとスクリプトを動かせるか、Claude の API の鍵の場所（鍵そのものは出さない）、API に届くか、フックが動いたか。
- `ad-p109-review`: いまの変更を、別系統の Checker（Claude）に査読させ、来歴（依頼と応答のモデル、入力と出力のハッシュ）を照らし合わせる。
- `hooks.json`: PostToolUse のフックが動いたら、`$TMPDIR/auto_developer_p109_hooks.log` に時刻とツール名だけを書く。

鍵は `~/.config/auto-developer/.env` に `ANTHROPIC_API_KEY=...` の1行で置く（ワークスペースの外なので、差分や Bundle に入らない）。
