# 契約書: Phase 108（v0.12）— v0.12.0 のリリース

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-07（Phase 107 の完了 605b1a3 と、IDEA-054 の試しの時点に対する分析）
範囲: v0.12.0 のリリース。
-->

## 1. このフェーズの目的

v0.12 を区切り、v0.12.0 としてリリースする（人間、2026-12-07。決定の記録 IDEA-051 は v0.13 へ）。

v0.12 で行ったこと（詳しくは `docs/contracts/v0.12-draft.md`）:

| テーマ | フェーズ | 主な要件 |
| --- | --- | --- |
| 分割（前半） | 92〜93、工場の外、94 | GATE-27〜30、DX-22・DX-23、SBX-12、パッケージへの分割、スキル `agent-friendly-python` |
| G | 95、README | GATE-31、macOS で検証を速くする設定 |
| L | 96〜100 | RPT-9〜17、AUDIT-12〜14 |
| E | 101〜104 | EVAL-1〜6、GATE-32・33、RPT-18・19、SBX-13、DX-24 |
| T・S | 105〜107 | GATE-34〜39 |

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | REL-8 | 版の表記を 0.12.0 に。`test_version_consistency.py` の期待（REL-7 と同じ確かめ方） |

準備のコミットで書いたもの:

- SPEC の Phase 107 の要件（GATE-38・39）を 4.2 へ移す。
- `docs/releases/v0.12.0.md`（日本語のリリースノート）と、`CHANGELOG.md` の `[0.12.0]`（英語）。
- README（日本語・英語）: 方法 A に Checker のクライアントと来歴の1文、「5. 失敗から学ぶ」の節（`failures`、`audit-verdict`、`/nightly-learn`、`checker-eval`）。
- BACKLOG: IDEA-054 を `docs/history/BACKLOG-done.md` へ（試しの結論を添えて）。IDEA-063 を「一部だけ対応したもの」へ（Checker の側は対応、Maker の側と `run` の経路が残る）。
- v0.12-draft: 進み具合と、5 章「区切りと、v0.13 へ回すもの」。

## 3. 設計の判断

### 3.1 リリースは版の表記だけを工場で

v0.11.0（Phase 91）と同じく、文書（リリースノート・CHANGELOG・README）は準備で書き、工場は版の表記と、その確かめ（`test_version_consistency.py`）だけを行う。

### 3.2 工場の外の分割をリリースノートに書く

v0.12-draft の 2.5 のとおり、工場の外で行った分割は、`scripts/refactor_gate.py` で確かめ、全範囲を独立監査にかけたこと、その範囲のコミットにはステップごとの Evidence と査読の記録がないことを、リリースノートに書いた。

### 3.3 移行の注意

利用者に影響するのは、`record-review --spec-file` の制限（GATE-31）、Checker の来歴の照合（GATE-35・37。`usage.json` があるときだけ）、モジュールのパスの変更（パッケージへの分割。CLI は変わらない）、監査の記録の置き場所（AUDIT-12）。リリースノートの「以前の版からの移行」と CHANGELOG の Breaking changes に書いた。

## 4. 影響分析

準備のときに、版の表記（`pyproject.toml`・`plugin.json`・`__init__.py`・`cli.py`）と `tests/test_version_consistency.py` の期待を 0.12.0 にし、CHANGELOG の節とリリースノートを置いた試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、212 モジュール・1584 件）。

- 失敗した既存テスト: なし（`test_version_consistency.py` は期待を変えた）。ほかに 0.11.0 を期待するテストはない（`test_phase90_step2_gate25.py` の資料の中の「v0.11.0」は、SPEC の見出しの例で、版の確かめではない）。
- README の追記は、コードのブロックを `readme-test: skip` にし、文書のコマンドの検査（DX-14）で `failures`・`audit-verdict` の引数が CLI の定義と合うことを確かめた。
- `scripts/checker_client.py` の User-Agent はすでに `auto_developer/0.12.0`。

### 4.1 形式の違い

- 版の表記の4か所と、CHANGELOG の見出しの形（`## [0.12.0] - 2026-12-07`）。

### 4.2 指紋

- REL-8: `pyproject.toml`、`plugin.json`、`src/auto_developer/__init__.py`、`src/auto_developer/cli.py`、`tests/test_version_consistency.py`。

## 5. 決めたこと（人間）

- IDEA-051 は v0.13 へ回し、v0.12.0 のリリースに進む（2026-12-07）。

## 6. 確かめてほしいこと

- リリースノートと CHANGELOG の中身（とくに「以前の版からの移行」と Breaking changes）。
- README の「5. 失敗から学ぶ」の節。
- v0.12-draft の 5 章（v0.13 へ回すもの）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 107 の記録を `.git/nightly_evidence/archive/phase107/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- ステップ 1 の後: Linux での全テスト、CI、査読の記録の突き合わせ（来歴 `VERIFIED`）、独立監査（`--audit-baseline` は Phase 108 の準備のコミット）、その後に Bundle の検証。
- main への取り込み、タグ `v0.12.0`、GitHub のリリース（本文は `docs/releases/v0.12.0.md`）。
