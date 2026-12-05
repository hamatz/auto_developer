# 契約書: Phase 103（v0.12）— 止めない指摘を記録する（E）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-04（Phase 102 の完了 774c198 と、Checker の評価の3つの実験の時点に対する分析）
範囲: E の3つ目。
-->

## 1. このフェーズの目的

Phase 102 の後に、Checker の評価で3つの実験をした（評価の集まり 35 件。詳しい数は `auto_developer_notes/phase102-checks.md`）。欠陥のある実行 22 回あたりに直した数:

| 指示 | 見つけた | 気づいたが承認 | 見逃し | 承認済み 13 件への REJECT | 費用 |
| --- | --- | --- | --- | --- | --- |
| 今の指示（Sonnet 5.5、2 回の平均） | 15.5 | 2.5 | 4 | 0.5 | 2.48 ドル（2 回分） |
| 今の指示（Opus 5.5） | 17 | 3 | 2 | 1 | 2.54 ドル |
| 決めごとを3行足した指示（B） | 19 | 1 | 0 | 8 | 1.35 ドル |
| 決めごとを外し、判定の結果の事実を渡す指示（C、Freehand 風） | 14 | 4 | 4 | 0 | 1.29 ドル |

- どの指示でも、Checker は問題の多くに気づいている。違うのは止める基準だけ。
- B は、もともと欠陥のあった差分（Python 3.10 の形など）を初めて止めたが、承認済みの 13 件のうち 8 件を、テストの弱さなどで差し戻した。中身は正当なものが多いが、工場にそのまま入れると、差し戻しと隔離（INV-4・GATE-15）が増える。
- C は、REJECT すると何が起きるか（やり直し、隔離）を知ると、気づいた問題を「細かい」「害はない」として承認した。
- 止める基準を一つの値で決める限り、見逃しを減らすと差し戻しが増え、差し戻しを減らすと見逃しが増える。

このフェーズでは、止める基準は今のまま変えず、止めるほどではない指摘を `NOTE:` の行で書いてもらい、機械で記録に残す。気づいたことが消えずに、台帳と `/nightly-learn` の材料になる。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-32 | Checker の指示に `NOTE:` の行。`record-review` が `checker_notes` に残す |
| 2 | RPT-18 | 台帳に `checker_notes`、`/nightly-learn` の材料に |
| 3 | EVAL-6 | 評価で `noted` を数える（`detected_or_noted_rate`） |

準備のコミットで書いたもの:

- SPEC の Phase 102 の要件（EVAL-3〜5）を 4.13 へ移す。
- `tests/fixtures/checker_eval/expected.json` を version 3 に（M18 の言葉に「`encoding:」「encoding: str」などを足した。Opus の出力が「引数 `encoding: str = "utf-8"`」と書き、version 2 の「`encoding`」に一致しなかった）。README.md に説明を足した。
- BACKLOG: 評価で見つかった本物の指摘を IDEA-068（SBX-12 の同期で、衝突中の `DU`・`UD` を消す）と IDEA-069（スキルのテストが部分一致で弱い）として加えた。
- v0.12-draft の E の中身と進み具合。

## 3. 設計の判断

### 3.1 止める基準は変えない

決めごとを足す（B）と、正しくても工場の流れを止める差し戻しが増える。結果の事実を渡す（C）と、止めるべきものも通す。今の指示は、その間でおおむね釣り合っている（承認済みへの REJECT は 26 回中 1 回で、それも本物の欠陥だった）。このフェーズでは基準に触れず、記録の道だけを足す。指示に加えるのは `NOTE:` の行の書き方の1文だけにする。

### 3.2 指摘は記録するだけ

指摘を自動で BACKLOG に書くことはしない。1つのステップで何行も出ることがあり、BACKLOG が指摘で埋まる。査読の記録と台帳に残し、`/nightly-learn` が同じ種類の指摘の繰り返しを見つけて案にする（決めるのは人間）。指摘が多すぎるか少なすぎるかは、記録がたまってから見る。

### 3.3 記録の形は、指摘があるときだけ変える

`NOTE:` の行がない出力の査読の記録には、項目を加えない。今の記録と Bundle の形、記録を読む既存の処理は変わらない。

### 3.4 指示の文の置き場所をそろえる

Checker の指示は、PROMPTS.md の無記憶査読プロンプト、PROMPTS.md・PROMPTS.en.md の「差分を査読する」の節、スキル `/nightly-run`、`scripts/checker_client.py` にある。GATE-26 の `REPRODUCE:` の行と同じく、全部に同じ意味の1文を足す。`scripts/checker_client.py` の依頼の文は PROMPTS.md と一致することをテストが確かめている（EVAL-1）。

### 3.5 評価での採点

`NOTE:` の行の中に欠陥の言葉があれば `noted`（記録した）とする。外にだけあれば、今までどおり `noticed_but_approved`。「見つけた割合」は変えず、「見つけたか記録した割合」を別に出す。指示に1文を足すと、止めるべきものまで `NOTE:` に回して、見つけた割合が下がるおそれもある。それも評価で見る（7 章）。

## 4. 影響分析

準備のときに、指示の1文（PROMPTS.md と `scripts/checker_client.py`）と、`record-review` での `NOTE:` の行の記録（`runner.py` の読み取りの関数、`evidence.py` の `record_review` の引数、`commands/review.py`）の試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、199 モジュール・1524 件）。ruff・mypy も通った。

- 失敗した既存テスト: なし。`tests/test_checker_client.py` は、指示の文が PROMPTS.md と一致することを確かめるので、両方を同じに変えれば通る。PROMPTS.md・PROMPTS.en.md・スキルに `REPRODUCE:` があることを確かめるテスト（GATE-26・GATE-28）は、文を足しても通る。
- 査読の記録は、`NOTE:` の行がなければ変わらない。

### 4.1 形式の違い

- GATE-32: `NOTE:` の前に空白、`note:` の小文字（拾わない）、11 行以上、500 文字を超える行、判定行の後の `NOTE:`、REJECT の出力の `NOTE:`（判定にかかわらず残す）、JSON の判定（GATE-5）の出力。
- RPT-18: `checker_notes` のない記録、archive の下の記録、`--phase`。
- EVAL-6: `NOTE:` の行と行の外の両方に言葉があるとき（`noted`）、`REJECT` の出力の `NOTE:`（`detected` か `wrong_reason_reject` のまま）。
- Python の版による違い: なし。

### 4.2 指紋

- GATE-32: `PROMPTS.md`、`PROMPTS.en.md`、`skills/nightly-run/SKILL.md`、`scripts/checker_client.py`、`src/auto_developer/runner.py`、`src/auto_developer/evidence.py`、`src/auto_developer/commands/review.py`。
- RPT-18: `src/auto_developer/learning.py`、`skills/nightly-learn/SKILL.md`。
- EVAL-6: `src/auto_developer/checker_eval.py`。

## 5. 決めたこと（人間）

- Checker のモデルは Sonnet のまま（Opus は費用 2.2 倍に対して差が小さい）。
- 止める基準は変えず、止めない指摘を記録する方向で進める（2026-12-04）。
- 評価の予算の少しの超過を認めた（実験 C、計 7.66 ドル）。

## 6. 確かめてほしいこと

- 指摘を自動で BACKLOG に書かず、記録と台帳だけにすること（3.2）。
- 指示に足す1文の書き方（SPEC の GATE-32）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 102 の記録を `.git/nightly_evidence/archive/phase102/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/`、`.dev/experiments/` は残す）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 103 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
- その後、Checker の評価を新しい指示で1回実行する（約 1.3 ドル）。これまでの結果も version 3 で採点し直す（費用はかからない）。

```bash
CMD='python scripts/checker_client.py --model claude-sonnet-5-5 --spec-file {spec_file} --diff-file {diff_file} --out {out_file}'
auto-dev checker-eval --cases tests/fixtures/checker_eval --checker-cmd "$CMD" --input-price 2 --output-price 10
for d in .dev/checker_eval/20261203_214307 .dev/checker_eval/20261204_000958 .dev/checker_eval/20261204_002641 .dev/checker_eval/20261204_004257; do
  auto-dev checker-eval --cases tests/fixtures/checker_eval --regrade "$d"
done
```
