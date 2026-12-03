### 5.1 Phase 99 — 独立監査の指摘と人間の判定を、失敗の台帳に入れる（L）

<!-- /nightly-learn の2回目（Phase 97 の後）で、Phase 89 以降の欠陥は主にフェーズの後の独立監査で見つかり、台帳がそれを集めていないと分かった（IDEA-067）。
     人間の判定（本物か誤検知か、どこで直したか）は、今はメモと BACKLOG からの削除でしか残っていない。判定を書くコマンドを加え、台帳とスキルが指摘と判定を読む。影響分析と設計の判断は docs/contracts/phase99.md を参照。 -->

- [ ] **AUDIT-13 監査の指摘への人間の判定**: `auto-dev audit-verdict <指摘の ID> --verdict {real,false_positive} [--fixed-in <文字列>] [--note <文字列>]` を加える。
  - 指摘の記録（`.dev/audit/findings/<指摘の ID>.json`。監査の振り分け（AUDIT-3）で AuditStore が書く）があることを確かめ、`.dev/audit/verdicts.jsonl` の末尾に1行（JSON。`finding_id`・`verdict`・`fixed_in`・`note`・`recorded_at`（UTC の ISO 8601））を足す。ファイルやディレクトリがなければ作る。書いた行を標準出力に出し、終了コード 0。
  - 指摘の記録がない ID、`real`・`false_positive` のほかの判定は、何も書かずに理由を標準エラーに出し、終了コード 1（判定の値は引数の解析でも拒んでよい）。
  - 指摘の記録と再現テスト（AuditStore が不変として扱うもの）は変えない。同じ ID に何度でも書け、読む側は最後の行をその ID の判定とする。
  - 処理は `src/auto_developer/audit/verdicts.py` に置き（判定を書く関数と、ID ごとの最後の判定を読む関数）、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。`docs/cli.md` を作り直す（DX-4）。
- [ ] **RPT-14 台帳に監査の指摘と判定を入れる**: `auto-dev failures`（RPT-9）の台帳に、次を加える。記録のファイルを読むだけで git を呼ばないこと、終了コードが 0 であることは変えない。
  - `audit_stages`: イベント（RPT-3）の `audit_stage` ごとに、フェーズ・`head`・`status`・`findings_by_severity`。指摘が0件の監査も挙がる。
  - `audit_findings`: `.dev/audit/findings/*.json` の指摘ごとに、`finding_id`・`severity`・`status`・`location`・`spec_reference`・`description`（先頭の 500 文字まで）と、フェーズ（指摘の `target_commit` と `head` が一致する `audit_stage` のイベントのフェーズ。なければ `unknown`）と、AUDIT-13 の最後の判定（`verdict`・`fixed_in`・`note`。判定がなければ null）。
  - `counts` に `audit_findings`・`audit_real`・`audit_false_positive`・`audit_unjudged`（判定のないもの）を、`recency`（RPT-11）に `audit_finding` を加える。
  - `--phase` を指定したときは、`audit_stages` と `audit_findings` もそのフェーズに絞る。
  - 人が読む要約に、監査の節（判定ごとの数と、判定のない指摘の ID とフェーズ。最大 10 件）を加える。
- [ ] **RPT-15 `/nightly-learn` で監査の指摘を扱う**: `skills/nightly-learn/SKILL.md` の手順に、次を加える。
  - 台帳の `audit_findings` のうち、判定が `real` のものを、ほかの失敗と同じようにまとめの材料にする（最後に起きたフェーズは指摘のフェーズ）。`fixed_in` が、準備（SPEC・計画・契約書）の書き漏らしを示すものは、準備の側の失敗としてまとめる。
  - 判定が `false_positive` のものが2つ以上の別のフェーズで同じ種類なら、監査役への依頼（監査の範囲・依頼の文）への対策の案として、同じ優先順位で案を出す。
  - 判定のない指摘は、案の材料にせず、`.dev/learn/proposals.md` の「判定のない監査の指摘」の節に1行ずつ（ID、フェーズ、場所）挙げ、`auto-dev audit-verdict` で判定を記録するよう人間に求める。
  - 上の要点（`audit_findings`、`real`・`false_positive` の扱い、「判定のない監査の指摘」の節、`auto-dev audit-verdict`）をテストで確かめる。

## 6. スコープ外
