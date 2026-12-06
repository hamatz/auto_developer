# 契約書: Phase 106（v0.12）— 応答のモデルの系統の照合（AUD-1031）と、来歴のある査読への切り替え（T）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-06（Phase 105 の完了 ed03728・監査 eb0d5a6 の時点に対する分析）
範囲: T・S の2つ目。
-->

## 1. このフェーズの目的

1. **AUD-1031 の修正（GATE-37）**: `record-review` の来歴の照合で、`response_model`（API が返したモデル）の系統を求めるときに、`--checker-family`（人が申告した系統）を明示の系統として渡している。組み込みの判定で系統の分からない名前では、申告の系統がそのまま使われ、必ず一致して `VERIFIED` になる（手元で `resolve_model_family_safe('mystery-model-9', 'claude')` → `('claude', 'explicit')`）。応答のモデルの系統は、名前だけで決め、分からなければ一致としない。
2. **来歴のある査読への切り替え（作業手順）**: Phase 105 の査読は、Maker が今までの方法で Checker を呼んだので、来歴は `ABSENT` だった。このフェーズから、作業手順で Checker を `scripts/checker_client.py` で呼ぶ。このフェーズの査読で、`checker_provenance` が `VERIFIED` になることを確かめる。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-37 | 応答のモデルの系統を `--checker-family` なしで決め、`unknown` を一致としない（AUD-1031） |

準備のコミットで書いたもの:

- SPEC の Phase 105 の要件（GATE-34〜36）を 4.2 へ移す。
- PLAN の作業手順: Checker の呼び方を `scripts/checker_client.py` に切り替え（【手順】の行。照合は GATE-35・GATE-37 で機械が行う）。Checker への追加の頼みごとの【手順】の行を外した（3.2）。
- v0.12-draft の T・S の中身と進み具合。

## 3. 設計の判断

### 3.1 応答のモデルは、申告で補わない

`--checker-family` は、組み込みの判定で系統の分からないモデルを使う人のための申告で、`--checker-model` の系統を決めるのに使う。来歴の `response_model` は、API が返した事実で、申告で補うと照合の意味がなくなる。このクライアントは Anthropic の API だけを呼ぶので、応答のモデルは `claude-…` で、組み込みの判定で `claude` になる。分からない名前が返るのは異常なので止める。

### 3.2 Checker への頼みごとを、依頼の文に一本化する

今までの作業手順には、Maker が Checker に追加で伝える【手順】の行があった（判定行を最後に書く・`max_tokens` は 16384、例外・異常系・境界値を差分とテストの両方で確かめる、後のステップの予定を REJECT の理由にしない、テストで本物の監査役を呼ばない、振る舞いを保つステップのブロックの比べ方）。クライアントの依頼の文は PROMPTS.md の Checker のプロンプトと同じで（EVAL-1 のテストが一致を確かめる）、追加の頼みごとを入れる場所がない。

- 判定行と `max_tokens` は、PROMPTS.md のプロンプトとクライアントの既定値に入っているので、そのまま守られる。
- そのほかの頼みごとの行は外した。Checker の評価（E）で、決めごとを足すと止める基準が動くことが分かった（決めごと3行で、承認済みの 13 件のうち 8 件を REJECT）。頼みごとは、Maker がその場で書き足すのではなく、評価で効果を確かめてから PROMPTS.md に入れる形にする。
- 外した頼みごとのうち、必要なものがあれば、PROMPTS.md への追加の候補として BACKLOG に書く（このフェーズでは書かない。査読の NOTE と REJECT の様子を見てから）。

### 3.3 クライアントが使えないときは止まる

鍵がない、API の誤りなどでクライアントが失敗したとき、Maker がほかの方法で Checker を呼ぶと、来歴が `ABSENT` に戻り、切り替えの確認にならない。作業手順で、止まって報告するよう書いた。

## 4. 影響分析

準備のときに、GATE-37 の試しの実装（`commands/review.py` で、`resolve_model_family_safe(response_model, None)` にし、`unknown` を一致としない）を複製に置き、全テストを実行した（Linux、Python 3.10、209 モジュール・1568 件）。ruff も通った。

- 失敗した既存テスト: なし（`tests/test_gate35_checker_provenance.py` を含む）。
- イベントの項目と記録の形は変えない（Phase 105 の STAT-4 のイベントの項目の一致のような影響はない）。

### 4.1 形式の違い

- GATE-37: `response_model` が既知の同じ系統（`claude-sonnet-5-5-20260101` など、日付の付いた名前を含む）・既知の別の系統・未知・null（照合しない。今のまま）。`--checker-family` を付けたときと付けないとき。`--checker-model` 自体が未知で `--checker-family` で系統を申告したとき（応答のモデルが既知の同じ系統なら一致）。
- 作業手順: `red_first.json` がない場合、振る舞いを保つステップ（このフェーズにはない）。

### 4.2 指紋

- GATE-37: `src/auto_developer/commands/review.py`（`_verify_checker_provenance`）。

## 5. 決めたこと（人間）

- Phase 106 は、AUD-1031 の修正と、来歴のある査読への切り替えの確認にする（2026-12-06）。

## 6. 確かめてほしいこと

- Checker への追加の頼みごとの【手順】の行を外すこと（3.2）。とくに「例外・異常系・境界値を確かめる」の行。
- Maker が Checker のクライアントを使える（`ANTHROPIC_API_KEY` が環境変数か `.env` にある）こと。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 105 の記録を `.git/nightly_evidence/archive/phase105/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- ステップ 1 の後: Linux での全テスト、CI、査読の記録の突き合わせ（`checker_provenance` が `VERIFIED` か）、独立監査（`--audit-baseline` は Phase 106 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
