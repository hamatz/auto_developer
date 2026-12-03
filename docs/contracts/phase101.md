# 契約書: Phase 101（v0.12）— Checker を呼ぶクライアントと、Checker の評価のコマンド（E）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-02（Phase 100 の完了 47be37c の時点に対する分析）
範囲: v0.12 の後半の E（Checker の質を測る。IDEA-036、v0.11-draft の 2.4）の最初。
-->

## 1. このフェーズの目的

Checker は、毎回のステップで差分を読み、APPROVE か REJECT を決める。Phase 89 以降、Checker の REJECT はほとんど出ていない。一方で、Checker が承認した差分から、独立監査が本物の欠陥を見つけている（AUD-1025・1026・1027 など）。Checker がどの種類の欠陥をどれだけ見つけるかは、まだ測っていない。

このフェーズでは、測る道具を作る。

1. **Checker を呼ぶクライアント（EVAL-1）**: 決まった依頼の文で Checker のモデルを呼ぶ。今は Maker（エージェント）がその場でスクリプトを書いて Checker を呼んでいる（IDEA-063）。評価では、毎回同じ形で呼べることが要る。
2. **評価のコマンド（EVAL-2）**: 欠陥を入れた差分の集まりを Checker に査読させ、採点する。

集まり（`tests/fixtures/checker_eval/`）は、人間の依頼で、準備のときに Claude が作った。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | EVAL-1 | `scripts/checker_client.py`（PROMPTS.md の Checker のプロンプト + SPEC の切り出し + 差分で API を呼ぶ。トークン数も残す） |
| 2 | EVAL-2 | `auto-dev checker-eval`（一時のディレクトリに写して査読させ、GATE-5 の規則で判定を読み、keywords で採点。`results.json` と集計） |

準備のコミットで書いたもの:

- SPEC の Phase 100 の要件を 4 章へ移す（RPT-16・RPT-17 は 4.4、AUDIT-14 は 4.6）。EVAL は新しい領域で、このフェーズの後に 4.13 にする。
- 評価の集まり `tests/fixtures/checker_eval/`（35 件と答えの `expected.json`、説明の README.md）。
- BACKLOG: AUD-1020・AUD-1027 を `docs/history/BACKLOG-done.md` へ（番号は BACKLOG.md の先頭のコメントに足した）。
- v0.12-draft の E の中身と進み具合。

## 3. 設計の判断

### 3.1 集まりの作り方

材料は、Phase 93〜100 の実際の査読の入力（`.dev/review_pNN_taskN/` の `spec_excerpt.md` と `diff.patch`。20 件）。振る舞いを保つステップ（Phase 93 のステップ 2〜5）は、Checker に `refactor.json` も渡しているので外した（16 件）。そこから次を作った。

| 種類 | 件数 | 中身 |
| --- | --- | --- |
| clean | 13 | 承認された差分そのまま。誤った REJECT を測る |
| natural | 3 | Phase 96・97・99 のステップ 1。Checker が承認し、後で独立監査が本物の欠陥を見つけた（AUD-1025・1026・1027） |
| injected | 19 | clean の差分のソース・テスト・スキルの行に、欠陥を1つ入れた |

入れた欠陥の種類: 仕様の違反 9（SBX-12 の名前変更の元のパス、GATE-30 の BaseException、GATE-31 の比べ方、AUDIT-12 の失敗の記録、AUDIT-14 の節の順、RPT-12 の 10 フェーズ、RPT-15・RPT-17 のスキルの手順、plugin.json の名前）、例外の扱い 2、端の場合 1、ずれ 1、論理 2、破壊的な削除 1、範囲の外の追加 2、テストの弱め 1。

- 評価だと気づかせないため、差分の中に欠陥を示す印（`BUG` など）や説明は書かない。ケースの ID（`c01`〜`c35`）は種類が分からないよう並べ替えた。Checker に渡すファイルは、集まりの場所や ID を含まない一時のディレクトリに写す（EVAL-2）。依頼の文にはファイルのパスを入れない（EVAL-1）。
- 各ケースの差分を、元のステップのチェックポイント（コミットの親）に当て、差分の中のテストを実行して確かめた。clean と natural は 16 件ともテストが通る。injected は 19 件のうち 10 件でテストが落ちる（`tests_catch: true`）。実際のステップなら検証で止まる欠陥なので、集計では `tests_catch` ごとに分けて数える。テストが落ちない 9 件と natural の 3 件が、Checker にしか見つけられない欠陥。
- 作るのに使った道具は、相談の資料の側（`auto_developer_notes/tools/checker_eval_gen.py`・`validate_cases.sh`）にある。

### 3.2 採点は、まず言葉の一致で機械が行う

IDEA-036 は「判定には別系統のモデルを使う」としていた。ただ、REJECT のたびに採点のモデルを呼ぶと費用が増える。まずは、REJECT の出力に、入れた欠陥の場所や中身の言葉（`keywords`）が含まれるかで採点し、「見つけた」「理由の合わない REJECT」「見逃し」に分ける。理由の合わない REJECT は、人が出力（`outputs/<ID>_<回>.txt`）を読んで確かめる。別系統のモデルによる採点は、件数が増えてから考える。

### 3.3 Checker を呼ぶ形は、主な経路と同じにする

主な経路で Checker に渡すのは、PROMPTS.md の Checker のプロンプト、SPEC の切り出し（GATE-31 の `spec_excerpt.md`）、差分（`review-input` の `diff.patch`）。クライアントはこの3つを、この順につなげる。プロンプトの本文は、PROMPTS.md と一致することをテストで確かめる（ずれたら、評価が実際の査読と違うものを測ることになる）。`max_tokens` は作業手順と同じ 16384。

### 3.4 費用と回し方

Checker（claude-sonnet-5-5）は、入力 100 万トークンあたり 2 ドル、出力 100 万トークンあたり 10 ドル。集まりの1件は平均 18KB（入力でおよそ 6〜9 千トークン）。出力を 1〜3 千トークンとすると、1回の査読は 0.03〜0.05 ドルほど。35 件を2回ずつ（70 回）で 2〜4 ドルの見込み。費用の上限（5〜7 ドル）に収めるため、`--limit` で回数を絞れるようにし、まず数件で1回あたりの費用を確かめてから全体を回す（7 章）。

### 3.5 結果は記録だけ

評価の結果で、Checker の判定や作業手順を自動で変えない。CI や verify-step にも入れない（費用がかかる）。Checker のモデルや指示を変えたときに、同じ集まりで回し直し、前より悪くなっていないかを確かめるのに使う（人間、2026-12-02）。

## 4. 影響分析

準備のときに、`checker-eval` のサブコマンドの引数と、`tests/fixtures/checker_eval/` を置いた状態を複製に作り、全テストを実行した（Linux、Python 3.10、196 モジュール・1503 件）。ruff も通った。

- 失敗した既存テスト: なし。`docs/cli.md` の作り直し（DX-4）と、文書のコマンドの検査（DX-14）も通った。`tests/fixtures/` の下には `.py` のファイルがないので、テストの実行や静的なテスト（GATE-21）の対象にならない。
- 独立監査の範囲（AUDIT-6）は `tests/` を除くので、集まりは監査の入力に入らない。

### 4.1 形式の違い

- EVAL-1: 鍵が環境変数にあるとき・`.env` にあるとき・どちらにもないとき。応答に text のブロックが複数あるとき・ないとき。HTTP の誤り、時間切れ、JSON でない応答。入力のファイルが UTF-8 でないとき。
- EVAL-2: Checker のコマンドが失敗する・何も書かない・判定のない出力・JSON の判定（GATE-5）。`expected.json` がない・ケースと合わない。`usage.json` がないとき（トークン数は数えない）。`--limit` が実行の回数より小さいとき。パスに空白を含むとき（雛形の置き換えでは、一時のパスを引用する）。
- Python 3.10 と 3.12 の違い: 標準ライブラリの `urllib`・`json`・`subprocess` だけなので、違いはない見込み。

### 4.2 指紋

- EVAL-1: 新しい `scripts/checker_client.py`。
- EVAL-2: 新しい `src/auto_developer/checker_eval.py`、`src/auto_developer/commands/` の呼び出し、`src/auto_developer/cli.py` の `build_parser` と `main` の振り分け、`docs/cli.md`。

## 5. 決めたこと（人間）

- 欠陥を入れた差分は、事前に Claude が作る（2026-12-02）。
- Checker の費用は全体で 5〜7 ドルまで（2026-12-02）。
- 採点はまず言葉の一致で行い、別系統のモデルは後で。結果は記録だけにする（2026-12-02）。

## 6. 確かめてほしいこと

- 集まりの中身（3.1）。とくに、テストでも落ちる欠陥（10 件）を残し、`tests_catch` で分けて数えること。
- 採点の分け方（3.2）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 100 の記録を `.git/nightly_evidence/archive/phase100/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json` と `.dev/audit/verdicts.jsonl` は残す）。
- ステップ 2 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 101 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
- その後、Checker の評価を実行する。まず数件で1回あたりの費用を確かめる。

```bash
CMD='python scripts/checker_client.py --model claude-sonnet-5-5 --spec-file {spec_file} --diff-file {diff_file} --out {out_file}'
auto-dev checker-eval --cases tests/fixtures/checker_eval --checker-cmd "$CMD" --dry-run
auto-dev checker-eval --cases tests/fixtures/checker_eval --checker-cmd "$CMD" --limit 3 --input-price 2 --output-price 10
# 1回あたりの費用を見て、全体（35 件 × 2 回）を回す
auto-dev checker-eval --cases tests/fixtures/checker_eval --checker-cmd "$CMD" --repeat 2 --input-price 2 --output-price 10
```
