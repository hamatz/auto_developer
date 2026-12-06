# 契約書: Phase 107（v0.12）— 不変条件を Checker に渡す（S）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-06（Phase 106 の完了 508e500 の時点に対する分析）
範囲: T・S の3つ目。IDEA-054 の1段目。
-->

## 1. このフェーズの目的

IDEA-054: ad-team-trial（Phase 83 の後の試し）で、Checker は、SPEC の不変条件のうち文書だけで守られているもの（「`cli` は `core` の公開関数だけを使う」）の違反を、2回とも指摘しなかった。

今の査読で Checker に渡す SPEC は、`review-input` が書く 5.1 の節（GATE-31）だけで、SPEC の「不変条件」の節（このリポジトリでは 3 章の INV-1〜12、ad-team-trial では 3 章）は渡っていない。Checker の評価（E）で、Checker は SPEC の文に沿って判断し、SPEC に書かれていないことは承認しがちだと分かった（Python 3.10 の形の漏れを「SPEC の例は 3.11 なので範囲内」と承認した）。守るべき文を見せることが、まず効く見込みがある。

1. **GATE-38**: `review-input` が、SPEC の不変条件の節を `invariants.md` に書く。
2. **GATE-39**: Checker のクライアント（GATE-36 の手順）で、`--extra-file` として渡す。

機械で守れる不変条件（チームごとの読み込んでよいモジュールの宣言など）は、次の段（Phase 108 の予定）で扱う。ad-team-trial で、元の違反が止まるかで確かめる。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-38 | `review-input` が不変条件の節を `invariants.md` に書く |
| 2 | GATE-39 | スキルと PROMPTS に、`invariants.md` を `--extra-file` で渡すことを書く |

準備のコミットで書いたもの:

- SPEC の Phase 106 の要件（GATE-37）を 4.2 へ移す。
- PLAN の作業手順の Checker の呼び方に、`--extra-file .dev/checker/p107_task<n>/invariants.md` を足した（ステップ 1 の後の `review-input` から書かれる）。
- v0.12-draft の T・S の中身と進み具合。

## 3. 設計の判断

### 3.1 不変条件は SPEC の中身として渡し、プロンプトは変えない

E で、Checker のプロンプトに決めごとを足すと止める基準が動くことが分かった。不変条件は SPEC の中身で、プロンプトの決めごとではない。Checker への依頼の文（PROMPTS.md の Checker のプロンプト）は変えず、入力に SPEC の別の節を足すだけにする。来歴（GATE-34）の `extra_files` に名前とハッシュが残るので、渡したかどうかを記録で確かめられる。

### 3.2 節の見つけ方は見出しで決める

`auto-dev init` の SPEC の雛形は「## 3. 厳格な不変条件 (System Invariants)」、このリポジトリと ad-team-trial は「## 3. 不変条件」。番号ではなく、`## ` の見出しに「不変条件」か「invariant」を含むかで見つける。見つからなければ書かない（不変条件の節のない SPEC はそのまま動く）。

### 3.3 5.1 の節がないときも書く

5.1 の節がない SPEC では、`spec_excerpt.md` は SPEC の全体で、不変条件も含む。そのときも `invariants.md` は書く（Checker には同じ文が2回渡るが、手順を分けずに済む）。

### 3.4 効いたかどうかの確かめ

このリポジトリの査読では、不変条件の違反はほとんど起きない（INV は機械で守っているものが多い）。効いたかは、次の段で ad-team-trial の元の違反を使って確かめる。このフェーズでは、`invariants.md` が書かれ、来歴の `extra_files` に入ることを確かめる。

## 4. 影響分析

準備のときに、GATE-38 の試しの実装（`commands/review.py` に、不変条件の節を切り出す関数と、`invariants.md` を書く処理）を複製に置き、全テストを実行した（Linux、Python 3.10、210 モジュール・1575 件）。ruff も通った。

- 失敗した既存テスト: なし。`review-input` の出力のファイルの一覧を完全に一致で確かめているテストはなかった。
- 切り出しの試し: このリポジトリの SPEC.md では「## 3. 不変条件」から INV-12 まで（4 章の見出しの前まで）。ad-team-trial の SPEC.md では「## 3. 不変条件」の2行。
- GATE-39 は文書だけ。試しに PROMPTS.md・PROMPTS.en.md・スキルに文を足し、文書を確かめる既存のテスト（GATE-26・28・32・33・36、checker_client）が通ることを確かめた。

### 4.1 形式の違い

- GATE-38: 見出しが日本語（不変条件）・英語（Invariants、大文字と小文字）・両方、`### ` の見出し（節にしない）、不変条件の節が最後の節、見出しがない SPEC、5.1 の節がない SPEC、チームの worktree の SPEC。
- GATE-39: 単一チームとチームの両方の手順、日本語と英語。
- Python の版による違い: なし。

### 4.2 指紋

- GATE-38: `src/auto_developer/commands/review.py`（`run_review_input` と、新しい切り出しの関数）。
- GATE-39: `skills/nightly-run/SKILL.md`、`PROMPTS.md`、`PROMPTS.en.md`。

## 5. 決めたこと（人間）

- T・S の残りは IDEA-054 を先に（2026-12-06）。不変条件を Checker に渡す段と、機械で守る段の2段階で進める（2026-12-06）。

## 6. 確かめてほしいこと

- 不変条件の節の見つけ方（3.2）。
- 5.1 の節がないときも書くこと（3.3）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 106 の記録を `.git/nightly_evidence/archive/phase106/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- ステップ 2 の後: Linux での全テスト、CI、査読の記録の突き合わせ（`checker_provenance` が `VERIFIED` で `extra_files` に `invariants.md`）、独立監査（`--audit-baseline` は Phase 107 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
