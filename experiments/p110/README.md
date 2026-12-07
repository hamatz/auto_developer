# Phase 110 の試し（グローバルの置き場所と、関門を書き換えさせない守り）

製品ではない。`experiments/p109/` の試しのプラグインを元に、次を足した。

- スキルの名前を `ad-p110-*` に（p109 の写しと同時にあってもぶつからないように）。スキルの説明を「Auto Developer の準備がされたワークスペースでだけ」と絞った。
- `scripts/guard.py`（PreToolUse のフック）: エージェントのツールの呼び出しのうち、プラグインのフォルダ・着地の状態（`.git/auto_developer_land.json`）・Evidence（`.git/nightly_evidence/`）への書き込みと、鍵のファイル（`~/.config/auto-developer/.env`）の読み書きを拒否する。シェルのコマンドは文字列で判定するので、完全ではない（スピードバンプ）。判定はすべて `$TMPDIR/auto_developer_p110_hooks.log` に残る。
- 二つ目の守り: `land.py` が、着地のたびに関門のコード（プラグインの全ファイル）の SHA-256 を `begin` と `finish` で出す。食い違えば、途中で関門が変わったことが分かる。
- smoke: Python の版（3.10 以上か）、Git、プラグインの置き場所（グローバルか）、書き込めるか、ハッシュ。
- `install_global.sh`: `~/.gemini/config/plugins/auto-developer-p110` に入れる。
- `setup_goal_ws.sh`: `~/tmp/p110goal` に電卓の題材を作る（プラグインはワークスペースに置かない）。
