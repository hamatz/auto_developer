# 契約書: Phase 105（v0.12）— Checker の来歴（T）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-06（Phase 104 の完了 591bf50 の時点に対する分析）
範囲: v0.12 の後半の T・S の最初（IDEA-063 の関連）。
-->

## 1. このフェーズの目的

査読の記録には Checker のモデル（`record-review --checker-model`）が残り、`commit-step` は Maker と Checker の系統が違うこと（INV-6）を確かめる。ただ、そのモデルの名前はエージェントの申告で、実際にどのモデルが査読したかの証拠はない。このリポジトリでも、Maker（Antigravity のエージェント）がその場の方法で Checker を呼んでおり、出力のファイル（`.dev/checker/review_pNN_taskN.txt`）のほかに手がかりは残っていない。

E で作った Checker のクライアント（`scripts/checker_client.py`、EVAL-1）は、API を直接呼ぶので、応答のモデル、応答の ID、入力と出力が分かる。このフェーズでは、クライアントがそれを来歴として残し（GATE-34）、`record-review` が申告と照らし合わせ（GATE-35）、主な経路の手順でクライアントを使うよう書く（GATE-36）。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-34 | クライアントの `--extra-file` と、`usage.json` の来歴（モデル、応答の ID、入力・出力の SHA-256） |
| 2 | GATE-35 | `record-review` の照合（合えば `VERIFIED`、合わなければ終了コード 4、なければ `ABSENT`） |
| 3 | GATE-36 | スキル `/nightly-run` と PROMPTS にクライアントの使い方 |

準備のコミットで書いたもの:

- SPEC の Phase 104 の要件を 4 章へ移す（GATE-33 は 4.2、RPT-19 は 4.4、SBX-13 は 4.7、DX-24 は 4.10）。
- BACKLOG: AUD-1028（Phase 102 の EVAL-3 で対応済み）・AUD-1030・IDEA-068・IDEA-069 を `docs/history/BACKLOG-done.md` へ（AUD の番号は BACKLOG.md の先頭のコメントに足した）。
- v0.12-draft の T・S の中身と進み具合。

## 3. 設計の判断

### 3.1 来歴は「申告と食い違う証拠」を見つけるためのもの

来歴のファイルは、エージェントが書き換えようと思えば書き換えられる。API の応答に署名はなく、応答の ID を後から Anthropic に問い合わせて確かめる方法もない。だから来歴は、悪意のある偽装を防ぐものではない。防げるのは、次のような、申告と記録が食い違う間違い。

- 申告のモデルと、実際に呼んだモデルが違う（たとえば Maker と同じ系統のモデルで査読した）。
- 前の差分に対する Checker の出力を、新しい差分の査読として記録する（出力・差分のハッシュが合わない）。
- 出力のファイルを後から書き換える（出力のハッシュが合わない）。

これは Evidence の Tree SHA・SPEC SHA の拘束（GATE-5）と同じ考え方で、証跡を入力と出力に結びつける。

### 3.2 食い違いは止め、来歴がないのは止めない

来歴が申告と食い違うのは、記録が事実と違うということなので、`commit-step` の INV-6 の拒否と同じく終了コード 4 で止める。一方、来歴がない（クライアントを使わずに Checker を呼んだ）ことは、今の呼び方をすぐには止めない。`ABSENT` として記録に残し、来歴のない査読がどれだけあるかを見てから、止めるかを決める（GATE-26 の再現のコマンド、GATE-32 の NOTE と同じく、まず記録から）。

### 3.3 依頼の文にほかの入力を足せるようにする

主な経路の Checker には、SPEC の切り出しと差分のほかに、`red_first.json`、振る舞いを保つステップの `refactor.json`、チームの `team_profile.json` なども渡している（スキル `/nightly-run`）。クライアントで同じ入力を渡せるよう、`--extra-file` を加える。依頼の文の先頭（PROMPTS.md と一致する Checker のプロンプト）は変えないので、EVAL の評価の比べ方も変わらない。

### 3.4 Maker の来歴は扱わない

Maker は、主な経路ではエージェント自身（このリポジトリでは Antigravity の Gemini）で、auto-dev からは呼べない。Maker がほかのモデルに作業を任せたときは、TEAM-34・TEAM-35（委任先の申告と系統の検査）で扱っている。このフェーズは Checker だけにする。

## 4. 影響分析

準備のときに、査読の記録（`evidence.py` の `record_review`）とその呼び出し（`commands/review.py` の2か所）に `checker_provenance`（`ABSENT`）を加える試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、206 モジュール・1552 件）。

- 失敗した既存テスト: なし。査読の記録の項目の数や形を、完全に一致で確かめているテストはなかった。
- 今の Checker の出力のファイル（`.dev/checker/review_pNN_taskN.txt`）の横には `.usage.json` がないので、GATE-35 の後も、今までの呼び方の査読は `ABSENT` で通る。
- `checker-eval`（EVAL-2）は `<出力>.usage.json` から `input_tokens`・`output_tokens` だけを読むので、項目を足しても変わらない。

### 4.1 形式の違い

- GATE-34: `--extra-file` なし・1つ・複数、同じ名前のファイル、UTF-8 でないファイル（今の `--spec-file` と同じく誤り）。応答に `model`・`id`・`stop_reason` がないとき（null）。
- GATE-35: 来歴のファイルがない・`--checker-usage` で別の場所を指定・JSON でない・項目が足りない・各ハッシュの1つだけが違う・`request_model` が違う・`response_model` の系統が違う・`response_model` がない。判定が読めない出力（GATE-5 の記録の経路）でも照合する。改行の違い（ハッシュはバイト列で比べる）。
- GATE-36: 単一チームとチームの両方の手順、日本語と英語。
- Python の版による違い: なし（`hashlib`・`json` だけ）。

### 4.2 指紋

- GATE-34: `scripts/checker_client.py`。
- GATE-35: `src/auto_developer/commands/review.py`、`src/auto_developer/evidence.py`、`src/auto_developer/cli.py`（`--checker-usage`）、`docs/cli.md`。
- GATE-36: `skills/nightly-run/SKILL.md`、`PROMPTS.md`、`PROMPTS.en.md`。

## 5. 決めたこと（人間）

- T・S は 2（Checker・Maker のスクリプトが申告どおりのモデルで動いたかの確かめ方）から始める（2026-12-06）。

## 6. 確かめてほしいこと

- 来歴は偽装を防ぐものではなく、申告との食い違いを見つけるものであること（3.1）。
- 食い違いは止め（終了コード 4）、来歴がないのは止めないこと（3.2）。
- 次のフェーズから、このリポジトリの作業手順で Checker をクライアントで呼ぶこと（このフェーズの途中では、今の呼び方のまま）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 104 の記録を `.git/nightly_evidence/archive/phase104/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 105 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
