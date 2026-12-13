# 契約書: Phase 118（v0.13）— 受付の採用と、プラグインへの組み込み

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-13（Phase 117 のコミット 9e5d4af の時点に対する分析）
範囲: 受付から App の `/goal` までを一周つなぐ。方向は docs/contracts/v0.13-draft.md の 2.1・2.1.1。
-->

## 1. このフェーズの目的

Phase 116・117 で、受付の始まり・承認・検査・査読と、最終の設計書からの入口を auto-dev の側に置いた。まだ、査読を通った下書きをワークスペースの SPEC.md・PLAN.md にする「採用」と、プラグイン（製品）への組み込みがない。このフェーズで、受付から App の `/goal` まで一周つなぐ（人間、2026-12-13）。

1. **INTAKE-6・INTAKE-7**: `intake adopt`（承認・検査・査読がそろったときだけ書いてコミット）と `intake goal`（`/goal` への文）。
2. **RPT-22**: `land report` に、受付の査読の回数・判定・費用と採用の数を出す（Phase 115 の試しで見つけた「受付の費用が集計に入らない」）。
3. **PLUG-4**: プラグインに `ad-intake` スキルと、承認の確認（`force_ask`）・受付の記録の守り（`deny`）を入れる。

追記からの入口（追加要望）は次のフェーズ以降。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | INTAKE-6・INTAKE-7 | `intake adopt`・`intake goal` |
| 2 | RPT-22 | `land report` の `intake` |
| 3 | PLUG-4 | `ad-intake` スキル、守りのフックの `force_ask` と受付の記録の `deny` |

準備のコミットで書いたもの:

- SPEC: INV-12 を改めた（下の 3.1）。Phase 117 の要件を 4 章へ（CMP-21 は 4.12、INTAKE-4・5 は 4.16）。5.1 に Phase 118。
- 叩き台: 9 章の進み具合。
- 記録の退避: Phase 117 の記録を `archive/phase117/` へ（Claude）。

## 3. 設計の判断

### 3.1 INV-12 の改め（人間、2026-12-10 の決定の実施）

今の INV-12 は「Spec Compiler は契約を書かない。下書きを契約にするのは人間がコミットしたときだけ」。受付の最初の版で、人間は「承認の後は受付のスキルが SPEC.md と PLAN.md を書く」と決めた（叩き台 2.1.1）。これを、`compile` には今のまま残し、受付には「利用者の承認の記録・決定的な検査・別系統の査読（APPROVE、来歴つき、今のファイルに対するもの）がそろったときだけ、まだ SPEC.md・PLAN.md のないワークスペースに書く」と改めた。人間のコミットの代わりが、承認の記録と査読の記録（`docs/intake/<名前>/` に残してコミットする）。

### 3.2 採用の条件

試し（Phase 115）の adopt と同じ考え方で、記録の形を Phase 116・117 のものに合わせた。

- 査読の後に、下書き・brief・設計書が変わっていない（ハッシュ）。査読の後に承認し直していない（承認の番号）。質問つきの REJECT の後は承認し直しが要るので、承認し直した後の査読でなければ採用できない。
- 査読の出力（`reviews/<番号>/review.txt`）が書き換えられていない。応答のモデルの系統が分かり、依頼と同じ（API が別のモデルで答えたときに止める）。
- 既存の SPEC.md・PLAN.md は書き換えない（受付は新しいプロジェクトのため。既存のリポジトリへの追加は、追記からの入口で扱う）。同じ中身ならやり直しとして続ける（コミットの途中で止まったときのため）。
- 書いたものだけをコミットする（試しの `git add -A` は、作業ツリーのほかのファイルまで入れてしまう）。

### 3.3 検証の雛形

`auto-dev init` の雛形（`scripts/verify_local.sh`・`tests/test_smoke.py`・`.gitignore` の行）を使い、Red-First の確認を `enforce` にする（試しと同じ）。`init` そのものは呼ばない（標準出力に文を出し、SPEC.md・PLAN.md の雛形も書くため）。

### 3.4 `land report` の受付

受付はフェーズの前に行うので、受付のイベントはフェーズで絞らない。着地の集計（`summary`）には混ぜず、`intake` として別に出す（比較のときに、受付と着地の費用を分けて見られるように）。

### 3.5 守りのフック

- `intake approve` を含むコマンドは `force_ask`（Phase 115 の試しで、App が確認を出すことを確かめた）。確認の文は「利用者が要約を正しいと言ったときだけ確認する」。
- 受付の記録（`approval.json`・`review.json`・`design.json`・`reviews/`）への書き込みは `deny`。brief.md と `draft/` はエージェントが書くので `allow`。
- 判定の順は、鍵のファイル → 受付の記録への書き込み → `intake approve` の確認 → プラグイン・Evidence への書き込み。受付の記録に書き込む `intake approve > approval.json` のようなコマンドは `deny`。
- シェルのコマンドの判定は文字によるもので、回り道は防ぎきれない（PLUG-2 と同じ）。後から分かる守りは、承認の記録と査読の記録のハッシュの照合（採用の条件）。

### 3.6 スキルの書き方

Phase 115 の試しのスキルに、最終の設計書からの入口（Phase 117）と、Phase 116 の結果（`QUESTIONS_PENDING`、題名の 60 文字）を足した。説明（`description`）は、利用者が受付を頼んだとき・設計書や考えを SPEC.md・PLAN.md にしてほしいと言ったときだけ使う、と絞る。

## 4. 影響分析

準備のときに、3 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、235 モジュール・1696 件、失敗 0、鍵のない環境）。差分はノートの `trial/phase118_trial.diff`。ruff、`mypy --platform linux`・`darwin`、`check_patch_targets.py`（73）、`check_doc_commands.py`、`gen_cli_reference.py --check` も通った。

- 失敗した既存テスト: なし。`land report` の JSON は `intake` を足すだけ、文字の出力は受付の記録があるときだけ 1 行増える。PLUG-1（組み立て）・PLUG-2（守り）のテストもそのまま通る。
- Red-First: 試しの実装で、3 つのテストファイルとも前のコードで失敗した。

### 4.1 形式の違い

- INTAKE-6: 査読がない・REJECT・査読の後の下書きの変更・査読の後の承認し直し・出力の書き換え・応答のモデルの系統の違い・検査の失敗、設計書のある受付とない受付、既存の SPEC.md（違う中身・同じ中身）、既存の `scripts/verify_local.sh` と `tests/`、名前の誤り・始めていない受付、git の作者がない（誤り）。
- INTAKE-7: 採用の前、採用の後、ステップを 1 つ終えた後、SPEC.md の変更。
- RPT-22: 判定（APPROVE・REJECT・ほか）、ほかのフェーズの受付のイベント、分からないモデル、数でないトークン、受付のイベントがない・記録のファイルがない。
- PLUG-4: `intake approve` の書き方（`auto-dev`・同梱のスクリプト・空白・`2>&1`）、ほかの `intake` のコマンド、受付の記録の各ファイル（相対・絶対）、`read_file`、brief.md・`draft/`、書き込みに見えるコマンドと読むだけのコマンド。組み立てたプラグインの `ad-intake` の `auto_dev.py` が、同梱の `lib` だけで `intake start` を動かす。

### 4.2 指紋

- 新規: `src/auto_developer/intake_adopt.py`、`plugin/skills/ad-intake/`。
- 変更: `src/auto_developer/commands/intake.py`、`src/auto_developer/cli.py`（`intake adopt`・`intake goal`）、`src/auto_developer/land_report.py`、`plugin/scripts/guard.py`、`plugin/plugin.json`、`plugin/README.md`、`docs/cli.md`。

## 5. 決めたこと（人間）

- 受付は承認の後に SPEC.md・PLAN.md を書く（2026-12-10）。INV-12 はそれに合わせて改める。
- 採用とプラグインへの組み込みを、追記からの入口より先にする（2026-12-13）。

## 6. 確かめてほしいこと

- INV-12 の改めの文（3.1）。
- 既存の SPEC.md・PLAN.md があるワークスペースでは採用しない（3.2）。既存のリポジトリへの追加は、追記からの入口で扱う。
- `/goal` に渡す文（SPEC の INTAKE-7）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 118 の準備のコミット）、Bundle の検証、App での試し（`--name auto-developer-next`）。
