# 契約書: Phase 113（v0.13）— 着地の記録を集計する

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-09（Phase 112 の監査の記録 760a7ec の時点に対する分析）
範囲: v0.13（刷新）の 3 つ目の工場のフェーズ。方向は docs/contracts/v0.13-draft.md の 2.7（計測）と 6 章。
-->

## 1. このフェーズの目的

Phase 112 で、組み立てたプラグインだけ（pip install なし）で App の `/goal` が回った。次は、今の形（`/nightly-run`）と新しい形（プラグインの `land`）を比べる。その物差しとして、着地の記録を集計する（叩き台の 2.7）。あわせて、Phase 112 の監査の指摘と、小さな差分で毎回出る NOTE の確認の行を扱う。

1. **PLUG-3**: AUD-1033（`build_plugin.py --force` が入力と重なる出力先を消す）。
2. **GATE-40**: NOTE の確認の行を、指摘と分けて数えない（人間、2026-12-09）。
3. **LAND-6**: `land_finish` のイベントに査読の中身を残す。
4. **RPT-20**: `auto-dev land report`。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | PLUG-3 | 入力と重なる出力先を、`--force` でも終了コード 2 で拒む |
| 2 | GATE-40 | 確認の行を見分け、`checker_note_confirmations` に分けて、数えない |
| 3 | LAND-6 | `land_finish` のイベントに判定・来歴・トークン数・NOTE の数 |
| 4 | RPT-20 | `auto-dev land report`（タスクごとと全体、費用の目安、関門のハッシュ） |

準備のコミットで書いたもの:

- SPEC: Phase 112 の要件を、LAND-4・5 は 4.14 へ、PLUG-1・2 は新しい節 4.15 PLUG へ移す。5.1 に Phase 113。
- `tests/fixtures/checker_notes/labeled_notes.json`（新規）: これまでの NOTE 81 行と正解（3.2）。
- BACKLOG: AUD-1033 を `docs/history/BACKLOG-done.md` へ。使った番号の一覧に AUD-1033 を足した。
- PLAN: 確認の行の見分け方は、正解の集まりで確かめ、集まりは変えないこと。

## 3. 設計の判断

### 3.1 PLUG-3: 「重なる」の決め方

出力先が `plugin/` か `src/auto_developer` と同じかその中（自分の出力の中へ写し込む・入力を消す）、または `plugin/`・`src/auto_developer`・リポジトリの根を含む（消すと入力やリポジトリが消える）ときに拒む。監査の提案は「リポジトリの根の中も拒む」だったが、既定の出力先 `.dev/plugin/<name>` がリポジトリの中なので、それは拒まない（人間の判定のメモにも書いた）。準備の試しで、`.`・`plugin`・`plugin/sub`・`src`・`src/auto_developer/x`・`..`・リポジトリの親の親を拒み、既定の出力先は今までどおり組み立てた。

### 3.2 GATE-40: 指示は変えず、記録の側で分ける

v0.12 の評価（E）で、Checker への指示を変えると止める基準まで動くと分かった（叩き台の 0.5）。人間の判断（2026-12-09）どおり、指示は変えずに、記録の側で確認の行を分ける。

見分け方は文の言い方による規則で、決め方は次のとおり。

- このリポジトリの査読の記録（Phase 101〜112）の NOTE 71 行と、App の試し（Phase 110〜112）の NOTE 10 行を集め、Claude が正解を付けた（確認の行 29、指摘 39、どちらでもよい 13）。
- 規則: 最後の文が「問題ない・適切・SPEC どおり・確認済み」などで終わり、強い指摘の言い方がどこにもなく、最後の文より前に弱い指摘の言い方がないときだけ確認の行。
- 結果: 確認の行 29 のうち 23 を確認の行にし、指摘 39 のうち確認の行にしたものは 0。どちらでもよい 13 のうち 2 を確認の行にした。

本当の指摘を確認の行にしないことを優先した。見逃した確認の行（6 行）は今までどおり指摘として残るので、悪くなることはない。確認の行は捨てずに `checker_note_confirmations` に残す（後で規則を見直せる）。

規則は日本語の言い方による。Checker への指示（PROMPTS.md）は日本語なので、NOTE も日本語で返ってくる。英語の NOTE は、確認の行にならず、今までどおり指摘として残る。

### 3.3 失敗の台帳と評価は、このフェーズでは変えない

失敗の台帳（RPT-18）は記録の `checker_notes` を読むので、GATE-40 の後に記録したものは、自然に指摘だけになる。Checker の評価（EVAL-6 の `noted`）は出力そのものを読むので変わらない。評価で確認の行を除くかは、比較のときに決める。

### 3.4 LAND-6・RPT-20: 集計はイベントだけから

集計は `events.jsonl` の `land_begin`・`land_finish` だけから作る（INV-11 の「表示は記録から」）。トークン数や判定を、査読の記録のファイルまで読みに行かずに済むよう、LAND-6 でイベントに足す。費用の目安は、叩き台の料金（Sonnet 5.5 は 100 万トークンあたり入力 2・出力 10 ドル、Opus 5.5 は 4・20 ドル）で計算し、表にないモデルは null にする。今の `auto-dev metrics`（`/nightly-run` の経路の集計）は変えない。比較では両方を並べる。

### 3.5 しないこと

- Checker への指示を変えること。
- 失敗の台帳と評価の数え方を変えること。
- 受付（114〜）。

## 4. 影響分析

準備のときに、4 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、219 モジュール・1622 件、失敗 0）。差分はノートの `trial/phase113_trial.diff`。ruff、`mypy --platform linux`・`darwin`、`check_patch_targets.py`（51 件）、`check_doc_commands.py` も通った。

- 失敗した既存テスト: なし。
- 試しの実装で組み立てたプラグインを、auto-dev の入っていない Python で動かし、Checker を差し替えて（確認の行 1・指摘 1、トークン 1000/200）2 ステップ着地させた。記録は `checker_notes` に指摘、`checker_note_confirmations` に確認の行。`land report` は、タスクごとに notes=1・confirmations=1・tokens=1000/200・cost=$0.0040・gate=ok、全体で committed=2・first_pass=2 を出した。

### 4.1 形式の違い

- PLUG-3: 出力先が `plugin/`・`src/auto_developer` と同じ・その中・その祖先、リポジトリの根・その祖先、リポジトリの中のほかの場所、シンボリックリンクで重なるとき、`--force` の有無、出力先がまだないとき。
- GATE-40: 正解の集まりの全行、文の区切り（「。」がない・最後に「。」がない）、空の NOTE、確認の行だけ・指摘だけ・混ざったとき、REJECT のとき、判定の読めないとき。
- LAND-6: COMMITTED・REJECTED・査読の後の HALTED・査読の前の HALTED と VERIFY_FAILED（査読の項目なし）、使い方のファイルがないとき（ABSENT、トークン数なし）。
- RPT-20: 記録がない、フェーズの絞り込み（既定・名前・`all`）、`finish` が複数回のタスク、止まったタスク、途中のタスク（`finish` なし）、表にないモデル、関門のハッシュが変わったとき、壊れたイベントの行。
- Python の版による違い: 試しの実装は `Path.is_relative_to`（3.9 から）を使う。3.11 以降の機能は使っていない。3.12 は CI で確かめる。

### 4.2 指紋

- PLUG-3: `scripts/build_plugin.py`（`build_plugin`）。
- GATE-40: `src/auto_developer/runner.py`（新しい関数）、`src/auto_developer/commands/review.py`（`run_record_review`）、`src/auto_developer/evidence.py`（`record_review`）、`src/auto_developer/land.py`（`_run_review_stage`）。
- LAND-6: `src/auto_developer/land.py`（`_record_land_finish_event` と呼び出し）。
- RPT-20: `src/auto_developer/land_report.py`（新規）、`src/auto_developer/commands/land.py`、`src/auto_developer/cli.py`、`docs/cli.md`。

## 5. 決めたこと（人間）

- AUD-1033 は real、直し方は提案のとおり（2026-12-09）。
- NOTE の確認の行は、NOTE として数えない形で試す（2026-12-09）。
- Phase 113 の範囲（2026-12-09）。

## 6. 確かめてほしいこと

- PLUG-3 で、リポジトリの中のほかの場所は拒まないこと（3.1）。
- 確認の行の見分け方と、正解の付け方（3.2、`tests/fixtures/checker_notes/labeled_notes.json`）。
- 費用の目安の料金を、コードの中の表で持つこと（3.4）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。その前に Phase 112 の記録を退かせる。
- ステップ 4 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 113 の準備のコミット）、Bundle の検証。そのあと、App の `/goal` と `land report`。
