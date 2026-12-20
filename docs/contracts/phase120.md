# 契約書: Phase 120（v0.13）— Lite モード（初回確認つきの 2 段階安全モード）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-20（Phase 119 完了・独立監査 SUCCESS `ddba32b` の時点に対する設計）
範囲: 3 段構えの第 1 段。API キーがない環境でも、初回確認を経て Lite モードで受付〜着地まで完走できるようにする。
-->

## 1. このフェーズの目的

2026-12-20 の方針整理で、製品の勝ち筋を「壊れないアプリ開発のオートマ車」に据え、テストベッドとして `security_radar` を使いながら **Phase 120（Lite モード）→ Phase 121（ランナー非依存 Red-First）→ Phase 122（Day-2 受付）** の 3 段構えで進めることを決めた。

このフェーズ（第 1 段）の目的は、2 つ目の API キー（Anthropic）の壁を下げることである。

- API キーがない環境では、受付の承認時に利用者へ初回確認を入れ、明示的な承諾があるときだけ **Lite モード**（別 AI 査読なし。Red-First・自動検証・保護ファイル・機密検査・2 回失敗時の隔離は有効）で進められるようにする。
- 同系統モデルによる偽承認（INV-6 違反）は絶対に許さず、Lite モードで通した記録には `checker_mode: "lite"` / `decision: "SKIPPED"` / `provenance: "NONE"` を正直に残す。
- 既存の `full` モードの挙動と免疫テスト（`tests/immunity/test_immunity_checker_policy.py`）は一切変えない。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | INTAKE-9 | `intake approve --mode full\|lite`、Lite モード採用（`# auto-dev: checker=optional` 書き込みと `adopted.json`）、`intake goal` の Lite 対応 |
| 2 | LAND-8 | `resolve_checker_mode`、`commit-step --checker-mode full\|lite`（チェックポイントと作業ツリーの両方を確認）、`land begin` / `land finish` の Lite 実行と API キー配置時の自動 Full 昇格 |
| 3 | RPT-23 | `land report` に `checker_modes`・`lite_commits`・`adopted_lite` を追加（0 件時の文字出力は後方互換） |
| 4 | PLUG-7 | `guard.py` の `--mode lite` 時の `force_ask` 理由明記、`ad-intake`・`ad-land` スキルの Lite モード案内 |

準備のコミットで書くもの:

- SPEC.md: INV-12 更新、Phase 119 の要件を 4 章へ（PLUG-5・6 は 4.15、INTAKE-8 は 4.16）、5.1 に Phase 120（INTAKE-9・LAND-8・RPT-23・PLUG-7）。
- PLAN.md: Phase 120 の目標・作業手順・4 ステップ・人間が行うこと・記録。
- docs/contracts/v0.13-draft.md: 6 章（Phase 120〜122）、8 章（2026-12-20 の決定）、9 章（Phase 119 完了・Phase 120 準備）。
- docs/contracts/phase120.md（本書）。

## 3. 設計の判断

### 3.1 エージェントが勝手に Lite モードへ逃げられない 2 重の守り

1. **受付の承認時（`intake approve --mode lite`）**: 既存の `guard.py` の `force_ask` によって App が必ず利用者に確認を出す。`--mode lite` のときは確認理由にも「別 AI 査読を行わない Lite モード」であることを明記する。
2. **着地の関門（`commit-step --checker-mode lite`）**: 保護ファイル `scripts/verify_local.sh` が、**チェックポイント `chk_ref` のコミットの中**と**今の作業ツリー**の両方で `# auto-dev: checker=optional` を宣言しているときだけ許可する。作業ツリーだけの書き換えでは通過できないため、Maker が自分で Lite モードを有効にすることはできない。チームの worktree でも許可しない。

### 3.2 API キーを置けば自動で Full モードへ昇格

`scripts/verify_local.sh` に `# auto-dev: checker=optional` がある状態でも、`land finish` 実行時に API キーが見つかれば自動で Full モード（異系統 Checker 呼び出し＋来歴 `VERIFIED`）で動く。利用者はキーを置くだけで、設定ファイルを編集し直す必要がない。

### 3.3 `docs/intake/<名前>/adopted.json` の追加

従来 `intake goal` は `docs/intake/<名前>/review.json` から `spec_sha256` を読んでいたが、Lite モード採用時は `review.json` が存在しない。そのため Full・Lite 共通の採用記録として `docs/intake/<名前>/adopted.json`（`name`・`mode`・`approval_seq`・`spec_sha256`・`plan_sha256`・`brief_sha256`）を書き出す。既存の `review.json` しかない採用済みリポジトリ向けの後方互換も残す。

### 3.4 しないこと

- ランナー非依存の Red-First（`pytest` / `.venv` 対応、editable install の優先順対策）→ Phase 121。
- 既存リポジトリへの途中導入・既存 `SPEC.md` への安全な追記採用（Day-2 受付）→ Phase 122。
- Anthropic 以外の Checker API プロバイダ対応、旧コード（v0.12 の工場・表示系）の削減。

## 4. 影響分析

### 4.1 既存テストへの影響

既存テストは変更しない想定。注意すべき既存テストと静的検査:

- `tests/immunity/test_immunity_checker_policy.py`: `commit-step` の既定値 `--checker-mode full` と `--checker-model` 未指定時の終了コード 2、全ポリシー拒否（終了コード 4）を維持するため影響なし。
- `tests/test_plug6_intake_skill.py`: `ad-intake/SKILL.md` の `<!-- template: brief/spec/plan -->` 型、必須トークン、禁止語（`APPROVED`・`REJECTED`・`<plugin-root>`）を維持すること。
- `tests/test_plug4_intake_plugin.py`・`tests/test_plug5_guard_order.py`: `guard.py` の判定順（すべての `deny` が先、最後に `force_ask`）と、既存の `intake approve` の `force_ask` 判定を変えないこと。
- `tests/test_rpt20_land_report.py`・`tests/test_rpt22_land_report_intake.py`: `lite_commits == 0` / `adopted_lite == 0` のときは文字出力を変えないため影響なし。
- `tests/test_dx4_cli_reference.py`: CLI オプション追加（`intake approve --mode`、`commit-step --checker-mode`）のため、ステップ 1・2 で `python scripts/gen_cli_reference.py` を実行して `docs/cli.md` を作り直す。
- `tests/test_dx14_check_doc_commands.py`: スキルや文書に書いた `auto-dev` コマンドが CLI 定義と一致すること。
- GATE-19 の静的テスト: ファイル名を並べる Git コマンドには `-z` を付けること（チェックポイントからの単一ファイル取得 `git show <chk_ref>:<rel_path>` は対象外）。

### 4.2 形式の違い

- `INTAKE-9`: `approval.json` の `mode` 省略（既存記録 → `"full"`）、不正値（非文字列・`"foo"` → 壊れた記録）、`intake approve --mode` の不正値（終了コード 2）、`intake goal` の `adopted.json` あり / `review.json` のみの後方互換。
- `LAND-8`: `# auto-dev: checker=` の欠如（`"required"`）・不正値（終了コード 2）、`commit-step --checker-mode lite` でチェックポイントにない／作業ツリーだけ変更／チーム worktree（すべて終了コード 4）、`land finish` で `checker=optional` × キーあり（Full 昇格）・キーなし（Lite）・`checker=required` × キーなし（`NO_API_KEY`）。
- `RPT-23`: 過去イベント（`checker_mode` なし）、Lite コミット後に Full で再記録されないケース、文字出力の 0 件時 / 1 件以上時。
- `PLUG-7`: `--mode lite` / `--mode=lite` の `force_ask` 理由、`--mode lite` に `deny` 対象コマンドをつないだ場合は `deny` が勝つこと。

### 4.3 指紋

- `src/auto_developer/intake.py`、`src/auto_developer/intake_adopt.py`
- `src/auto_developer/verifier/config.py`
- `src/auto_developer/cli.py`、`src/auto_developer/commands/commit_step.py`、`src/auto_developer/land.py`
- `src/auto_developer/land_report.py`
- `plugin/scripts/guard.py`、`plugin/skills/ad-intake/SKILL.md`、`plugin/skills/ad-land/SKILL.md`
- `docs/cli.md`

## 5. 決めたこと（人間、2026-12-20）

- 製品の方向を「壊れないアプリ開発のオートマ車」に据え、2 つ目の API キーの壁は **案 B（Lite / Full の 2 段階安全モード）** で解く。
- Lite モードでは、最初に利用者へ確認を入れて承諾を得たときだけ査読なしで進む。
- 保護ファイル `# auto-dev: checker=optional` の状態でも、API キーが置かれたら自動で Full モードへ昇格する挙動を採用する。
- Phase 120 の仕様（`INTAKE-9`・`LAND-8`・`RPT-23`・`PLUG-7`）について微調整なし。

## 6. 確かめてほしいこと

- `commit-step --checker-mode lite` の検証スクリプト相対パス判定: リポジトリ外の `--verify-script` を渡した場合はチェックポイントのコミット内に存在しないため拒否する（意図どおり）。
- `land begin` の戻り値 `checker_mode`: API キーがなく `checker=optional` のとき `"lite"`、それ以外は `"full"`（`checker=required` でキーがないときに `land finish` が `NO_API_KEY` を返す仕様は変えない）。

## 7. 人間が行うこと

- [ ] Phase 119 の記録を `.git/nightly_evidence/archive/phase119/` へ退避する（守りのフックが `.git/nightly_evidence/` への書き込みを止めるため人間が実行）。
  ```bash
  mkdir -p .git/nightly_evidence/archive/phase119 && mv .git/nightly_evidence/records/task_*.json .git/nightly_evidence/reviews .git/nightly_evidence/verify_logs .git/nightly_evidence/archive/phase119/ && mkdir -p .git/nightly_evidence/reviews .git/nightly_evidence/verify_logs
  ```
- [ ] Phase 120 の準備コミット（SPEC.md・PLAN.md・docs/contracts/phase120.md・docs/contracts/v0.13-draft.md）。
- [ ] ステップ 4 の完了後: Linux 全テスト・CI、査読記録の突き合わせ、独立監査（`--audit-baseline <Phase 120 準備コミット>`）、Bundle 検証、App でキーなし環境から Lite モードの `ad-intake` → `/goal` 試し。
