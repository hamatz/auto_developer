# 契約書: Phase 117（v0.13）— 最終の設計書から始める受付と、受付の手直し

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-13（Phase 116 の独立監査のコミット 1792f37 の時点に対する分析）
範囲: 受付の入口に EGM の最終の設計書を足す、1 つ目のフェーズ。方向は docs/contracts/v0.13-draft.md の 2.1（2026-12-13 に直した）。
-->

## 1. このフェーズの目的

Spec Compiler（`auto-dev compile`、Phase 75〜76）は、EGM の出力を入力にする前提で作った。ところが v0.13 の叩き台（2.1）は受付の入口を「対話だけ」としていて、この経緯を落としていた（人間の指摘、2026-12-13）。このフェーズで、レビューを経た最終の設計書を受付の入口に足す。

1. **INTAKE-4**: Phase 116 の監査の指摘（AUD-1034・AUD-1035）と、Checker の NOTE（壊れた承認の記録で番号が 1 に戻り、質問の縛りが外れる）を直す。
2. **CMP-21**: `compile --outline` が、EGM の最終の設計書の節（Open Questions・Non-Functional Requirements・Rollout & Acceptance Criteria）と追記の節（日付つきの Notes）を読み、`design_draft.md` を下書きとして拒む。
3. **INTAKE-5**: `intake start --design <最終の設計書>` で、設計書を受付に結びつける（記録、検査での照合、査読への同梱）。

追記だけを取り出して既存の SPEC への影響を調べること、採用・`/goal` への指示書・プラグインへの組み込みは後のフェーズ。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | INTAKE-4 | 読めない文字は検査の誤り、`git rev-parse` で判定、壊れた承認の記録を拒む |
| 2 | CMP-21 | 節の対応の追加、追記の節、下書きの見分け（終了コード 3） |
| 3 | INTAKE-5 | `intake start --design`、検査での照合、査読への同梱 |

準備のコミットで書いたもの:

- SPEC: Phase 116 の要件（INTAKE-1〜3）を新しい 4.16 INTAKE へ。5.1 に Phase 117。
- 叩き台: 2.1 の入口を 3 つに（EGM の最終の設計書・設計書への追記・対話）。6 章に 117〜 の行、8 章に決まったこと、9 章の進み具合。
- 記録の退避: Phase 116 の記録を `archive/phase116/` へ（Claude）。

## 3. 設計の判断

### 3.1 正とする入力は最終の設計書（人間、2026-12-13）

EGM の流れでは、`/egm-draft` の第 1 生成物が `design_draft.md` で、そのあとのレビューのループで補正されたものが、プロダクト名の最終の設計書になる。その後の更新（追加要望）も、最終の設計書のほうに足されていく。下書きを入力にすると、レビューで補正された設計が元に戻る。

このリポジトリでも同じで、EGM の過程の物（`design_draft.md`・レビューの報告）は `.dev/egm_reports/`、最終の設計書は `docs/designs/autonomous_pipeline_orchestrator.md`。

### 3.2 下書きの見分け方

- ファイル名が `design_draft` で始まる。
- 最初の深さ 2 の見出しより前（設計書の頭書き）で、`Status` の値が `Draft`。EGM の頭書きは、箇条書き（`*   **Status:** Draft`）と表（`| **Status** | Proposed |`）の両方がある。
- 末尾の `*Drafted with EGM*` の印は、最終の設計書（このリポジトリの `autonomous_pipeline_orchestrator.md` も）にも残るので使わない。
- 見分けは頭書きと名前だけで、本文に「draft」という語があっても下書きとしない。名前を変えた下書きで `Status` も書き換えたものは見分けられない。受付のスキル（後のフェーズ）で、利用者に「レビューを終えた最終の設計書か」を確かめる。

### 3.3 追記の節

実際の設計書（人間の `security_intelligence_radar.md`）では、追加要望は `## v1.1 Revision Notes (2026-12-09): …`・`## Phase 3 Step A Notes (2026-12-12): …` の形で末尾に足され、別の設計書（`phase3_step_a.md`）へのリンクが付く。

- 見出しの深さ 2 で、題名に `Notes (YYYY-MM-DD)` を含むものを追記とする。IR の要素には対応させない（追記の中身は、もとの節の要件を変えることがあるので、Goals などと同じ扱いにしない）。
- このフェーズでは、追記の節を見分けて、日付・行の範囲・ハッシュ・リンクを記録するところまで。追記だけを取り出して、既存の SPEC（4 章）・不変条件・既存テストへの影響を出すのは後のフェーズ（叩き台 2.1 の入口 2）。

### 3.4 節の対応の追加

- `Open Questions` → `open_questions`（L-9 の検査の入力になる）。
- `Non-Functional Requirements` → `requirements`。セキュリティ・性能・後方互換などの要件で、落とすと一番困る部分。IR に新しい要素は足さず、要件として扱う。
- `Rollout & Acceptance Criteria`・`Acceptance Criteria` → `acceptance`。`Rollout, Backward Compatibility & Rollback`（非機能要件の下の小見出し）は受け入れ条件ではないので、`rollout` だけでは対応させない。
- `Risks & Mitigations`・`Future Improvements`・`Additional Resources` は対応させない（今までどおり）。

### 3.5 `intake start --design` の形

- 設計書は作業ディレクトリの中に置く（相対パスで記録し、検査と査読で読み直す）。
- 受付を始めた後に設計書が変わったら、検査の誤りにする。設計書が変われば、要件が変わりうるので、別の名前で受付を始め直す。後のフェーズの「追記からの入口」は、この記録（節ごとのハッシュ）と今の設計書を比べて、変わった節を出す形にする。
- 査読（別系統）には、brief・SPEC・PLAN と一緒に設計書の全体を渡し、「設計書が正。設計書の判断を元に戻していないか」を確かめさせる。設計書のない受付の依頼の文は変えない。
- 設計書があっても、`brief.md`（利用者が判断できる形）とその承認は今までどおり要る。設計書は EGM のレビューを経たものだが、受付の SPEC・PLAN がそれを正しく写しているかを、利用者は brief で確かめる。

### 3.6 壊れた承認の記録（Checker の NOTE、Phase 116 のステップ 1）

今は、`approval.json` が壊れていると番号が 0 と読まれ、次の承認で 1 に戻る。最新の査読の承認の番号（例: 2）と食い違うので、質問の縛りが外れる。壊れた記録は書き換えずに拒む（終了コード 2）。プラグインのフック（後のフェーズ）でも、このファイルへの書き込みを止める。

### 3.7 しないこと

- 追記だけを取り出す処理、IR の形の変更、採用・指示書・プラグイン（後のフェーズ）。
- 実在のプロダクトの設計書をテストの材料としてリポジトリに置くこと（テストの中で小さな設計書を書く）。

## 4. 影響分析

準備のときに、3 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、232 モジュール・1693 件、失敗 0、鍵のない環境）。差分はノートの `trial/phase117_trial.diff`。ruff、`mypy --platform linux`・`darwin`、`check_patch_targets.py`（73）、`check_doc_commands.py` も通った。

- 失敗した既存テスト: なし。`compile --outline` の JSON は `revisions` と `draft` を足すだけで、CMP-2・CMP-8（このリポジトリの本物の設計書）・CMP-13 のテストはそのまま通る。`docs/cli.md` はステップ 3 で 1 行増える。
- 人間の設計書で試した（ノートの `egm_samples/`）:
  - `security_intelligence_radar.md`（最終）: 終了コード 0。Non-Functional Requirements → requirements、Rollout & Acceptance Criteria → acceptance。追記 5 つ（2026-12-09〜12）、うち 3 つに `phase3_step_a〜c.md` のリンク。`intake start --design` で 59 節と追記 5 つを記録した。
  - `design_draft.md`（第 1 生成物）: 終了コード 3（名前と `Status: Draft` の両方）。`intake start --design` は `DESIGN_IS_DRAFT` で拒み、受付の場所を作らない。
  - `concepts_brief.md`: 終了コード 1（CUJ・Verification Plan・Technical Plan が欠ける）。
- Red-First: 試しの実装で、3 つのテストファイルとも、前のコードで失敗した（INTAKE-4: 11 件、CMP-21: 12 件、INTAKE-5: 11 件）。

### 4.1 形式の違い

- INTAKE-4: 読めないバイトが brief・SPEC・PLAN のどれにあるか、Git のリポジトリのサブフォルダ・リポジトリでない場所、壊れた記録の形（JSON でない、配列、`seq` がない・0・真偽値・文字列、`brief_sha256` がない）。
- CMP-21: `Status` の書き方（箇条書き・表・`Status: DRAFT`）、`In Review`・`Approved`・`Proposed`、本文の「draft」、最初の H2 より後の `Status: Draft`、日付のない `Notes`、深さ 3 の `Notes (日付)`、リンクの `#` と外のリンク（`.md` でない）。
- INTAKE-5: 相対・絶対のパス、作業ディレクトリの外、ない・読めない設計書、節の欠け、同じ設計書での再開、別の設計書・変わった設計書での再開、`--design` なしの再開、検査の後の設計書の変更と削除、壊れた `design.json`。

### 4.2 指紋

- `src/auto_developer/intake.py`、`src/auto_developer/compiler/outline.py`、`src/auto_developer/commands/intake.py`、`src/auto_developer/cli.py`（`intake start` の `--design`）、`docs/cli.md`。

## 5. 決めたこと（人間）

- 受付の売りは、仕様をやり切った後の追加要望を厳密に入れること（2026-12-12）。
- Spec Compiler は EGM の出力を入力にする前提だった。その変換を受付に入れる（2026-12-13）。
- 正とする入力は最終の設計書。`design_draft.md` は入力にしない（2026-12-13）。

## 6. 確かめてほしいこと

- 下書きの見分け方（3.2）。名前と頭書きの `Status` だけで足りるか。EGM の最終の設計書の頭書きで、`Status` に `Draft` が残ることはないか。
- 追記の節の見分け方（3.3）。`Notes (YYYY-MM-DD)` の形で、EGM や人間の書き方を拾えているか。
- 受付を始めた後に設計書が変わったら、別の名前で始め直す（3.5）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 117 の準備のコミット）、Bundle の検証。
