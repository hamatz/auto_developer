# 契約書: Phase 116（v0.13）— 受付の中核（`auto-dev intake`）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-12（Phase 115 のコミット 7d314e6 の時点に対する分析）
範囲: 受付を auto-dev の側に置く 1 つ目のフェーズ。方向は docs/contracts/v0.13-draft.md の 2.1.1 と 6.6。
-->

## 1. このフェーズの目的

Phase 115（工場の外の試し）で、App の受付から `/goal` で 19 ステップのアプリまで作れた。受付の本体（`experiments/p115` の `intake.py`）を、着地と同じく Maker が触れない auto-dev の側に置く。あわせて、試しで見つけたことを入れる。

1. **INTAKE-1**: `intake start`・`intake approve`（承認の番号を足す）。
2. **INTAKE-2**: `intake check`（ステップの題名の長さを足す。試しでは題名にテストの中身が全部書かれ、300 文字近くになった）。
3. **INTAKE-3**: `intake review`（査読の履歴を回ごとに残す。質問つきの REJECT の後は承認し直すまで次の査読に進めない）。

採用（`intake adopt`）・`/goal` への指示書・プラグインのスキルとフック・`land report` への受付の費用・INV-12 の改めは Phase 117。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | INTAKE-1 | `intake start`・`intake approve`（承認の番号 `seq`） |
| 2 | INTAKE-2 | `intake check`（試しの検査 + 題名の長さ） |
| 3 | INTAKE-3 | `intake review`（履歴、質問の縛り、イベント） |

準備のコミットで書いたもの:

- SPEC: Phase 114 の要件を 4 章へ（GATE-41 は 4.2、RPT-21 は 4.4、LAND-7 は 4.14）。5.1 に Phase 116。
- 記録の退避: Phase 114 の記録を `archive/phase114/` へ（Claude）。

## 3. 設計の判断

### 3.1 質問の縛りは承認の番号で決める（人間、2026-12-12）

Phase 115 の試しでは、査読の 2 回目以降に REJECT が 4 回続き、エージェントは利用者に聞かずに下書きを直して 5 回目で APPROVE にした。REJECT に利用者への質問があったかは、`review.txt` が最後のものしか残らず確かめられなかった。

- 承認の記録に番号（`seq`）を持たせ、査読の記録にそのときの承認の番号を残す。
- 最新の査読が「REJECT で質問がある」で、そのあと承認し直していない（承認の番号が同じ）なら、次の査読を断る（`QUESTIONS_PENDING`、終了コード 5）。
- 時刻で比べないのは、時計のずれと、同じ秒の中の操作で取り違えないため。
- 質問のない REJECT（NOTE だけ・下書きの直しで済むもの）は、承認し直さずに次の査読に進める。下書き（SPEC・PLAN）は利用者の承認の対象ではない（利用者が判断するのは brief）。

### 3.2 査読の履歴

回ごとに `reviews/<番号>/` に応答の文字と記録を残し、前の回は書き換えない。直下の `review.json` は最新の写し（Phase 117 の採用が読む）。`intake_review` のイベントにトークン数を残し、Phase 117 で `land report` に受付の費用を入れる。

### 3.3 題名の長さ

本文 60 文字・`（Red: …）` の中 60 文字。試しの PLAN の題名は、本文も Red の説明もテストの中身を全部書いていた（`land report` の 1 行が 300 文字を超えた）。題名はコミットの題名にもなるので、詳しいことは SPEC の受け入れ基準に寄せる。60 文字は、これまでのこのリポジトリの PLAN の題名（本文）がほぼ収まる長さ。

### 3.4 鍵の読み方と API の呼び方は着地と同じ

鍵は `land finish` と同じ（環境変数 → `~/.config/auto-developer/.env` → リポジトリの `.env`）。API は `checker_client.call_anthropic_messages`（標準ライブラリだけ）。来歴の照らし合わせ（依頼と応答のモデル、ハッシュ）は、査読の記録に残し、Phase 117 の採用で確かめる。

### 3.5 しないこと

- 採用・指示書・プラグイン（117）。
- brief・SPEC・PLAN の型（スキルの文）を auto-dev の側で作ること（エージェントが書き、検査で確かめる）。
- 既存のリポジトリへの機能の追加（受付の最初の版は新しい小さなプロジェクトだけ。人間、2026-12-10）。

## 4. 影響分析

準備のときに、3 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、226 モジュール・1652 件、失敗 0、鍵のない環境）。差分はノートの `trial/phase116_trial.diff`。ruff、`mypy --platform linux`・`darwin`、`check_patch_targets.py`、`check_doc_commands.py` も通った。

- 失敗した既存テスト: なし（新しいサブコマンドだけ）。`docs/cli.md` は各ステップで作り直す。
- 試しの実装を、使い捨てのフォルダで動かした（査読は差し替え）: `start` → 承認なしの `check` は NG → `approve`（seq 1）→ `check` OK → 査読 REJECT（質問 1）→ 承認し直さずに査読 → `QUESTIONS_PENDING`（5）→ `approve`（seq 2）→ 査読 REJECT（質問なし）→ 査読 APPROVE（番号 3）。`reviews/1〜3` が残り、イベント `intake_start` 1・`intake_approve` 2・`intake_review` 3。本文 98 文字の題名は「too long」で止まった。

### 4.1 形式の違い

- INTAKE-1: Git のリポジトリでないフォルダ・あるフォルダ、`.gitignore` がない・`.dev/` がある・ない、名前の誤り（大文字、`/`、空、長すぎ）、`brief.md` がないときの承認、承認の繰り返し（番号が増える）。
- INTAKE-2: 試しの検査のすべての誤り、シナリオの表の書き方（`| S-1 |` の前後の空白）、要件の ID の形、題名の長さの境界（60・61 文字）、`（Red: …）` の長さ、要件の ID が複数のステップ。
- INTAKE-3: 検査の不合格、鍵がない（`HOME` を差し替える）、質問つきの REJECT の後（承認し直す・し直さない）、質問のない REJECT の後、APPROVE、判定の読めない応答、`QUESTION:` が 5 つより多い、API の誤り、履歴の番号（抜けがあるとき）。
- Python の版による違い: なし。

### 4.2 指紋

- `src/auto_developer/intake.py`（新規）、`src/auto_developer/commands/intake.py`（新規）、`src/auto_developer/cli.py`（`build_parser`・`main`）、`docs/cli.md`。

## 5. 決めたこと（人間）

- 受付の最初の版: 新しい小さなプロジェクト、受付のスキルが SPEC・PLAN を書く、最初から別系統の査読、`/goal` だけ（2026-12-10）。
- 質問つきの REJECT の後は、承認し直すまで次の査読に進めない（2026-12-12）。
- 受付を 2 つのフェーズ（中核 116・採用とプラグイン 117）で auto-dev の側に置く（2026-12-12）。

## 6. 確かめてほしいこと

- 質問のない REJECT は承認し直さずに進めること（3.1）。
- 題名の長さ 60 文字（3.3）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 116 の準備のコミット）、Bundle の検証。
