# 契約書: Phase 112（v0.13）— プラグインを組み立てる

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-08（Phase 112 の前準備のコミット 17fe9d0 の時点に対する分析）
範囲: v0.13（刷新）の 2 つ目の工場のフェーズ。方向は docs/contracts/v0.13-draft.md の 4 章・6 章。
-->

## 1. このフェーズの目的

製品は Antigravity のプラグインそのもので、残す中身（auto-dev のパッケージ）を同梱し、利用者に `pip install` を求めない（人間、2026-12-08）。置き場所はグローバル、守りはフック + 関門のハッシュ（Phase 110 の試し）。Phase 111 で着地を auto-dev の側に置いたので、このフェーズでプラグインの形に組み立てる。あわせて、Phase 111 の監査の指摘と Checker の NOTE を直す。

1. **LAND-4**: AUD-1032（やり直しの条件が `record-review` の文言に頼る）。
2. **LAND-5**: Phase 111 の Checker の NOTE から2つ（壊れた `teams.json`、止まった理由の文）。
3. **PLUG-1**: `plugin/` と `scripts/build_plugin.py`。
4. **PLUG-2**: 守りのフック。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | LAND-4 | `record-review` の `CHECKER_UNDECIDED:` の印と、`land finish` のやり直しの条件 |
| 2 | LAND-5 | 壊れた `teams.json` をチームの worktree にしない、止まった理由に失敗の種類 |
| 3 | PLUG-1 | `plugin/`（`plugin.json`・`README.md`・`ad-land`・`ad-smoke`）と `scripts/build_plugin.py` |
| 4 | PLUG-2 | `plugin/hooks.json`・`plugin/scripts/guard.py` |

準備のコミットで書いたもの:

- SPEC: Phase 111 の要件（LAND-1〜3）を新しい節 4.14 LAND へ移す。5.1 に Phase 112。
- BACKLOG: AUD-1032 を `docs/history/BACKLOG-done.md` へ（LAND-4 で対応）。使った番号の一覧に AUD-1031・1032 を足した。
- PLAN: 人間のホームに触れるテストの書き方、組み立てたプラグインのテストの書き方。

## 3. 設計の判断

### 3.1 LAND-4: 印の行を足し、文言は変えない

判定の読めない出力のとき、`record-review` は `CHECKER_UNDECIDED: <タスク>` の行を、今の `CHECKER_POLICY_VIOLATION:` の行の前に出す。終了コード（4）と今の行は変えない（スキル `/nightly-run` と PLAN の作業手順が、終了コード 4 で判断している）。新しい終了コードにする案は、既存の利用者の手順を変えるので採らなかった。来歴の食い違い（終了コード 4、印なし）とは、印のあるなしで分かれる。

### 3.2 LAND-5: 壊れた `teams.json` は、チームの worktree の印にしない

Phase 111 の実装は、チームの文脈を読むときの `ManifestValidationError` を「チームの worktree」とみなしていた。壊れた `teams.json` があるだけの普通のリポジトリでも着地できなくなる（Checker の NOTE）。`team/` で始まるブランチと、読めたチームの文脈だけを印にする。壊れた `teams.json` で困るのはチームの経路で、`pre-flight`・`verify-step` が自分で扱う。

### 3.3 PLUG-1: 組み立ては写すだけ

`plugin/` はリポジトリで保守する元（スキルの文、マニフェスト、フック）、`lib/auto_developer` は `src/auto_developer` の写し。組み立てで中身を書き換えるのは `plugin.json` の `name` と `version` だけ。組み立てた結果は追跡しない（既定の出力先 `.dev/plugin/` は無視されている）。

- スキルの `scripts/auto_dev.py` は、プラグインの `lib` を読み込み先の先頭に足して `auto_developer.cli.main` を動かす。着地の子のプロセスは、Phase 111 の実装で、パッケージの親（`lib`）を `PYTHONPATH` の先頭に足すので、同梱のパッケージが使われる。準備の試しで、auto-dev の入っていないシステムの Python から、同梱の `lib` だけで着地（検証・記録・コミット）できた。`land` の出力の `gate_sha256` は、組み立ての出力のものと一致した。
- `--install` は、古いものを `~/.gemini/<name>.old.<時刻>` へ移す。プラグインの置き場所に残すと、2 つ目のプラグインとして読み込まれるおそれがある（Phase 110）。消さずに移すのは、INV-3 の考え方（消さない）に合わせた。
- プラグインの名前の既定は `auto-developer`。リポジトリの直下の `plugin.json`（今の工場のスキル `/nightly-*`）の名前も `auto-developer` なので、両方を Antigravity に入れるとぶつかるおそれがある。試しのあいだは `--name` で変えられる。直下の `plugin.json` をどうするかは、切り替え（v0.13-draft の 6 章）で決める。

### 3.4 PLUG-2: 守りは文字の判定で、完全ではない

Phase 110 の試しの `guard.py` をそのまま正式にする。シェルのコマンドの判定は文字によるので、変数やエンコードで回り道ができる。Phase 110 の App の試しでは、エージェントは拒否されると回り込まずに止まった。回り込まれたときに後から分かるのは関門のハッシュ（`land` の出力とイベント）。

`plugin/scripts/guard.py` は、このフェーズのステップ 4 で Maker が書くので、保護ファイルにはしない。保護ファイルに加えるか（検証スクリプトの保護の一覧は人間が変える）は、切り替えのときに決める。

### 3.5 しないこと

- 受付（Spec Compiler の対話）のスキル。114〜。
- 計測の集計。113。
- リポジトリの直下の `plugin.json` と `skills/`（今の工場）を変えること。
- `experiments/` を変えること。
- Checker の NOTE の確認の行（小さな差分で出やすい。Phase 111 の App の試し）。

## 4. 影響分析

準備のときに、4 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、215 モジュール・1607 件、失敗 0）。差分はノートの `trial/phase112_trial.diff`。ruff（`plugin/` を含む）、`mypy --platform linux`・`darwin`（`scripts/build_plugin.py` を含む）、`check_patch_targets.py`、`check_doc_commands.py` も通った。

- 失敗した既存テスト: なし。
  - LAND-4: 判定の読めない出力のテストは、`CHECKER_POLICY_VIOLATION:` の行と終了コード 4 を確かめていて、前に行が増えても通った。`tests/test_land3_finish.py` のやり直しのテストも通った（本物の `record-review` を呼ぶため、印が出る）。
  - LAND-5: 既存のテストは、止まった理由の文と、壊れた `teams.json` の扱いを確かめていなかった。
- 組み立ての試し: 出力は 79 ファイル（`plugin/` の 8 と `lib/auto_developer`）。`--install` を `HOME` を一時ディレクトリにして2回実行し、2回目で古いものが `~/.gemini/auto-developer.old.<時刻>` に移った。
- 組み立てたプラグインで: auto-dev の入っていない Python（`/usr/bin/python3`）から `scripts/auto_dev.py land begin` が動き、Checker を差し替えて `land finish` がコミットまで進んだ。`guard.py` は、同梱の `lib` への `edit_file`・`sed -i`（`~/.gemini/config/plugins/...` の書き方）と `land_state.json` への書き込みを拒み、`land finish ... 2>&1` と `lib` の読み取りを通した。smoke は同梱の版と `gate_sha256` を出した。

### 4.1 形式の違い

- LAND-4: 判定の読めない出力（1 回目・2 回目）、来歴の食い違い（終了コード 4、印なし）、判定の読める出力（印なし）。
- LAND-5: 壊れた `teams.json`（JSON が壊れている・項目が足りない）、`team/` のブランチ、読めるチームの文脈、普通のリポジトリ。失敗の種類の組み合わせ（verify→verify、verify→reject、reject→verify、reject→reject）、`INV4_FAIL_FAST`。
- PLUG-1: `--out` の有無、出力先がある（`--force` の有無）、`--install`（初回・2回目）、`--install` と `--out`、不正な名前。`__pycache__`・`.DS_Store`・`.pyc` が元にあるとき。スキルの `auto_dev.py` を auto-dev の入っていない状態で動かす。smoke のホーム（`HOME` の差し替え）。
- PLUG-2: パスの書き方（絶対・相対・`~`）、`write_file`・`edit_file`・`read_file`・`run_command`・ほかのツール、`2>&1`・`>/dev/null`、壊れた入力、ログが書けないとき。
- Python の版による違い: 試しの実装は 3.11 以降の機能を使っていない。smoke の `Path.is_relative_to` は 3.9 から。3.12 は手元にないので CI で確かめる。

### 4.2 指紋

- LAND-4: `src/auto_developer/commands/review.py`（`run_record_review`）、`src/auto_developer/land.py`（`_run_review_stage`）。
- LAND-5: `src/auto_developer/land.py`（`_is_team_worktree`、失敗を数える処理、`_halt_land` の理由）。
- PLUG-1: `plugin/plugin.json`・`plugin/README.md`・`plugin/skills/ad-land/`・`plugin/skills/ad-smoke/`（新規）、`scripts/build_plugin.py`（新規）。
- PLUG-2: `plugin/hooks.json`・`plugin/scripts/guard.py`（新規）。

## 5. 決めたこと（人間）

- 製品はプラグインそのもので、残す中身を同梱し `pip install` を求めない。置き場所はグローバル（2026-12-08）。
- AUD-1032 は real で、直し方は「`record-review` が決まった印を出し、`land` はそれを見る」（2026-12-08）。
- Phase 112 の範囲（2026-12-08）。

## 6. 確かめてほしいこと

- `CHECKER_UNDECIDED:` の行を足し、終了コードは変えないこと（3.1）。
- プラグインの名前の既定 `auto-developer` が、リポジトリの直下の `plugin.json` とぶつかりうること（3.3）。
- `guard.py` を保護ファイルにしないこと（3.4）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。その前に Phase 111 の記録を退かせる。
- ステップ 4 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 112 の準備のコミット）、Bundle の検証。そのあと、`python scripts/build_plugin.py --install` で入れたプラグインで、App の `/goal` を試す。
