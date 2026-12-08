# Phase 111 の試し（`auto-dev land` で着地する）

製品ではない。`experiments/p110/` の試しのプラグインの着地のスキルを、Phase 111 で入れた `auto-dev land begin`・`auto-dev land finish` を呼ぶだけの形にした（関門の本体は auto-dev の側。プラグインにスクリプトはない）。守りのフック（`scripts/guard.py`）と smoke は p110 のまま（smoke は auto-dev の版と `land` があるかも見る）。

- `install_global.sh`: `~/.gemini/config/plugins/auto-developer-p111` に入れる。
- `setup_goal_ws.sh`: `~/tmp/p111goal` に電卓の題材を作る。
- 試しの後は `~/.gemini/config/plugins/auto-developer-p111` を消す。

注意: この試しでは、auto-dev はリポジトリからの開発用のインストールなので、関門の本体（`src/auto_developer`）はフックで守っていない。書き換えれば `gate_sha256` が変わるので後から分かる。プラグインに同梱して守るのは Phase 112。
