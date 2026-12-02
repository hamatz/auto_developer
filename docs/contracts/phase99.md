# 契約書: Phase 99（v0.12）— 独立監査の指摘と人間の判定を、失敗の台帳に入れる（L）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-02（Phase 98 の完了 0de3401 の時点に対する分析）
範囲: v0.12 の後半の L の3つ目（IDEA-067）。
-->

## 1. このフェーズの目的

`/nightly-learn` の2回目（Phase 97 の後）で、台帳の材料（Checker の REJECT・検証の失敗・隔離）が Phase 89 以降ほとんど出ていないと分かった（REJECT は Phase 91 の1件）。今の欠陥は、フェーズの後の独立監査で見つかっている。AUD-1015〜1026 の 12 件で、うち AUD-1017・1019・1024 は誤検知、AUD-1025 → 1026 は準備の SPEC の書き漏らしだった。

ところが、台帳は監査の指摘を集めていない。人間の判定（本物か誤検知か、どこで直したか）も、メモと BACKLOG からの削除でしか残っていない。このフェーズでは次の3つを行う。

1. **判定を書くコマンド（AUDIT-13）**: `auto-dev audit-verdict`。
2. **台帳が指摘と判定を読む（RPT-14）**。
3. **スキルが指摘を扱う（RPT-15）**: 本物は失敗の材料、誤検知の繰り返しは監査役への依頼の案、判定のないものは人間に判定を求める。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | AUDIT-13 | `auto-dev audit-verdict <ID> --verdict {real,false_positive} [--fixed-in] [--note]`。`.dev/audit/verdicts.jsonl` に足す |
| 2 | RPT-14 | 台帳に `audit_stages`・`audit_findings`（フェーズと最後の判定）、`counts`・`recency`・要約の監査の分 |
| 3 | RPT-15 | `/nightly-learn` で `real`・`false_positive`・判定のない指摘を扱う |

準備のコミットで書いたもの:

- SPEC の Phase 98 の要件を 4 章へ移す（RPT-13 は 4.4、AUDIT-12 は 4.6）。
- BACKLOG: AUD-1026 を `docs/history/BACKLOG-done.md` へ（番号は BACKLOG.md の先頭のコメントに足した）。
- v0.12-draft の L の中身と進み具合。

## 3. 設計の判断

### 3.1 判定は、指摘の記録とは別のファイルに足していく

指摘の記録（`.dev/audit/findings/<ID>.json`）は、AuditStore が保存のたびに `AuditFinding` の項目だけで書き直す。そのため、記録に知らない項目を足しても、次の振り分けで消える。再現テストは不変として守られている（保存のたびにハッシュを照合し、違えば `CODE_HASH_TAMPERED` で拒む）。判定を指摘の記録に書き込むには、`AuditFinding` と保存の規則を変える必要があり、監査の仕組みに手が入る。

そこで、判定は別のファイル `.dev/audit/verdicts.jsonl` に1行ずつ足していく。

- 指摘の記録と監査の仕組みは変えない。
- 判定を直したときの履歴が残る（読む側は ID ごとに最後の行を使う）。
- 置き場所は指摘と同じ `.dev/audit/`（追跡しない）。台帳が読むほかの記録（`.git/nightly_evidence/`）も追跡しないので、扱いはそろう。

### 3.2 判定は2つ。直した場所と、原因は文字で残す

判定は `real`（本物）と `false_positive`（誤検知）の2つにした。「どこで直したか」は `--fixed-in`（例: `Phase 98 RPT-13`）、原因（たとえば準備の SPEC の書き漏らし）は `--note` に文字で書く。原因の分類を決めるのは、記録がたまってからにする。スキル（RPT-15）は文字を読んで、準備の側の失敗をまとめられる。

### 3.3 指摘のフェーズは、監査のイベントの `head` で決める

指摘の記録にはフェーズがない。`target_commit` があり、イベントの `audit_stage` は `phase` と `head`（監査の対象のコミット）を持つ。両者が一致するイベントのフェーズを指摘のフェーズにする。台帳は git を呼ばない（RPT-9）ので、コミットの履歴からは決めない。準備の試しで、このリポジトリの 28 件のうち 27 件のフェーズが決まった（残り1件、AUD-1001 は監査のイベントが記録される前のもの）。工場の外で行った分割の監査（AUD-1022・1023）は、そのときのイベントのとおり Phase 93 になる。

### 3.4 指摘が0件の監査も台帳に出す

「監査がどれだけ見つけたか」だけでなく「何も見つけなかったフェーズ」も材料になる（Phase 94・95・98 は0件）。`audit_stages` に、すべての `audit_stage` のイベントを出す。

### 3.5 判定は、まだ振り分けや Bundle には使わない

誤検知の判定で、監査の振り分け（AUDIT-3）を変えたり、Bundle の検証（BDL）で P1 の止まりを外したりすることは、このフェーズではしない。Phase 96 の AUD-1024（P1、誤検知）では、人間が PLAN の行を消した。この扱いを機械にするかは、判定の記録がたまってから決める。

## 4. 影響分析

準備のときに、AUDIT-13 と RPT-14 の試しの実装（`audit/verdicts.py`、`commands/audit_verdict.py`、`cli.py` のサブコマンド、`learning.py` の `_collect_audit_findings`）を複製に置き、全テストを実行した（Linux、Python 3.10、190 モジュール・1478 件）。ruff（import の並びの規則 I001 を含む）と mypy も通った。

- 失敗した既存テスト: なし。`docs/cli.md` の作り直し（DX-4）と、文書のコマンドの検査（DX-14）も通った（README に `audit-verdict` がないことは参考の表示だけ）。
- このリポジトリの記録での試し: 指摘 28 件（AUD-001・002、AUD-1001〜1026）。`audit_stage` のイベントは 30 件。
- RPT-15 は SKILL.md の文章だけ。既存のスキルのテスト（RPT-10・RPT-12）は決まった文字が含まれることを確かめるので、文章を足しても通る。

### 4.1 指紋

- AUDIT-13: 新しい `src/auto_developer/audit/verdicts.py`、`src/auto_developer/commands/audit_verdict.py`、`src/auto_developer/cli.py` の `build_parser` と `main` の振り分け、`docs/cli.md`。
- RPT-14: `src/auto_developer/learning.py`（`collect_failures`、`format_failures_summary`、新しい監査の指摘を集める関数）。
- RPT-15: `skills/nightly-learn/SKILL.md`。

## 5. 決めたこと（人間）

- 判定は、判定を書く小さなコマンドで残す（b 案。2026-12-02）。

## 6. 確かめてほしいこと

- 判定を別のファイル `.dev/audit/verdicts.jsonl` に足すこと（3.1）。指摘の記録には書き込まない。
- 判定を `real`・`false_positive` の2つにし、直した場所と原因は文字で残すこと（3.2）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 98 の記録を `.git/nightly_evidence/archive/phase98/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json` は残す）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 99 の準備のコミット）、その後に Bundle の検証。
- その後、これまでの指摘に判定を記録する（確認のメモと BACKLOG-done から。AUD-001・002・1001〜1003・1008 は確かめていないので、判定しない）。

```bash
auto-dev audit-verdict AUD-1004 --verdict real --fixed-in "Phase 72 GATE-11"
auto-dev audit-verdict AUD-1005 --verdict real --fixed-in "Phase 72 GATE-11"
auto-dev audit-verdict AUD-1006 --verdict real --fixed-in "Phase 80 AUDIT-8"
auto-dev audit-verdict AUD-1007 --verdict real --fixed-in "Phase 80 AUDIT-9"
auto-dev audit-verdict AUD-1009 --verdict real --fixed-in "Phase 81 AUDIT-10"
auto-dev audit-verdict AUD-1010 --verdict real --fixed-in "Phase 82 SBX-11"
auto-dev audit-verdict AUD-1011 --verdict real --fixed-in "Phase 83 GATE-22"
auto-dev audit-verdict AUD-1012 --verdict real --fixed-in "Phase 84 GATE-23"
auto-dev audit-verdict AUD-1013 --verdict real --fixed-in "Phase 85 DX-17" --note "Phase 84 のステップ 6 を隔離して延期したため未実装だった"
auto-dev audit-verdict AUD-1014 --verdict real --fixed-in "Phase 86 TEAM-42" --note "実際の重さは P3 程度"
auto-dev audit-verdict AUD-1015 --verdict real --fixed-in "Phase 87 STAT-15"
auto-dev audit-verdict AUD-1016 --verdict real --fixed-in "Phase 87 DX-19" --note "今のテストのモジュールには該当なし（潜在）"
auto-dev audit-verdict AUD-1017 --verdict false_positive
auto-dev audit-verdict AUD-1018 --verdict real --fixed-in "Phase 90 CMP-20"
auto-dev audit-verdict AUD-1019 --verdict false_positive
auto-dev audit-verdict AUD-1020 --verdict real --note "未着手（BACKLOG）"
auto-dev audit-verdict AUD-1021 --verdict real --fixed-in "Phase 93 GATE-29"
auto-dev audit-verdict AUD-1022 --verdict real --fixed-in "Phase 94 GATE-30" --note "工場の外の分割の監査"
auto-dev audit-verdict AUD-1023 --verdict real --fixed-in "Phase 94 SBX-12" --note "工場の外の分割の監査"
auto-dev audit-verdict AUD-1024 --verdict false_positive --note "通常のリポジトリのイベントは .git/nightly_evidence/events.jsonl で、書く側と同じ分け方"
auto-dev audit-verdict AUD-1025 --verdict real --fixed-in "Phase 97 RPT-11"
auto-dev audit-verdict AUD-1026 --verdict real --fixed-in "Phase 98 RPT-13" --note "準備の書き漏らし: SPEC の RPT-11 に Python 3.11 以降の形だけを書いた"
auto-dev audit-verdict AUD-1027 --verdict real --note "verdicts.jsonl の読み込みで UnicodeDecodeError を捕まえていない"
```

- 判定を記録した後に `/nightly-learn` を実行する。
