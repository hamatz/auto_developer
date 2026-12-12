# Phase 115 の試し（受付）

製品ではない。v0.13 の受付（叩き台の 2.1.1）を、工場の外で、スキルと小さなスクリプトで試す。

- `auto-developer-intake-p115/`: 試しのプラグイン。スキル `ad-intake`（対話の手順と、brief・SPEC・PLAN の型）、`scripts/intake.py`（start・approve・check・review・adopt・goal）、フック `scripts/intake_guard.py`（`intake.py approve` に `force_ask` を返して App に利用者の確認を出させる。承認・査読の記録への書き込みを拒む）。
- 着地は、別に `--install --name auto-developer-next` で入れたプラグインの `ad-land` を使う。査読は、そのプラグインに同梱の `auto_developer.checker_client` で Claude を呼ぶ。
- `install.sh`: `~/.gemini/config/plugins/auto-developer-intake-p115` に入れる。
