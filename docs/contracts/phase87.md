# 契約書: Phase 87（v0.11.0）— 独立監査の指摘と、init の雛形の小さな修正

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 86 完了と検証スクリプトの切り替えの時点 d20bce5 に対する分析）
範囲: 人間が、Phase 86 の後の独立監査の指摘（AUD-1015・AUD-1016）と IDEA-062 を Phase 87 にし、準備で SPEC.md の棚卸しをすると決めた。
-->

## 1. このフェーズの目的

1. **テストが0件のモジュールを失敗にしない（DX-19、AUD-1016）。** Phase 86 の後に、検証スクリプトのテストの実行を `scripts/run_tests_parallel.py` に切り替えた。Python 3.12 以降の `python -m unittest <モジュール>` は、テストが1件もないモジュールで終了コード 5 を返すので、補助だけの `test_*.py` を足した時点で、CI の Python 3.12 だけが落ちる。今のテストのモジュールには、そういうものはない。
2. **やり直しの Maker の時間をダッシュボードの区間に入れる（STAT-15、AUD-1015）。** 低い層のコマンドの経路では、検証の失敗や REJECT の後に新しい `task_start` が書かれないので、直しの時間が Maker の区間にならず、10 分を超えると縮めた帯になり、時間の内訳の Maker からも抜ける。
3. **init の `.gitignore` の雛形に `*.egg-info/`・`.venv/` を足す（DX-20、IDEA-062）。** このリポジトリで、テストの比較のための `pip install -e .` が `src/auto_developer.egg-info/` を作り、人間が `.gitignore` に足した。利用者のリポジトリでも、`verify-step` の `git add -A` を通って Maker のコミットに混ざりうる。

## 2. 要件の一覧

| ステップ | ID | 内容 | 種別 |
| --- | --- | --- | --- |
| 1 | DX-19 | テストが0件のモジュールを、終了コード 5 でも通ったものとして数える | 修正 |
| 2 | STAT-15 | 検証の失敗と査読の不承認の後を、Maker の区間として扱う | 修正 |
| 3 | DX-20 | init の `.gitignore` の雛形とサンプルに2つを足す | 修正 |

## 3. 設計の判断

### 3.1 DX-19 は `discover` に合わせる

`unittest discover` は、テストが0件のモジュールを失敗にしない。並列の実行は「`discover` と同じモジュールを、モジュールごとに実行する」ものなので、結果も `discover` に合わせる。全体でテストが1件も実行されないときは、今と同じく失敗にする（検証が何も確かめていないのに通ることを防ぐ）。

### 3.2 STAT-15 は「直しの時間」として Maker に数える

検証の失敗や REJECT の後の時間は、Maker が直している時間であり、STAT-14 の「どの区間にも当たらない間」ではない。`run` の経路のように、やり直しのときに `task_start` が書かれる場合は、今と同じく `task_start` から数える。

### 3.3 準備での SPEC.md の棚卸し

SPEC.md の 4 章に、5.1 から移したときの「今は〜」の説明（実装する前の状態）が15か所残っていた。4 章は「今の挙動の契約」として読めるよう、今の挙動を述べる文に直すか削った。経緯は、各フェーズの契約書と v0.11-draft にある。1・2 章は、ここ数フェーズの実装（チームの持ち物、Red-First、検証のログ、委任先、チームの検証スクリプト、チームが宣言した保護ファイル、`/nightly-compile`）に合わせた。冒頭の規則を「次のフェーズの準備で 4 章へ移し、そのとき今の挙動の文に直す」に改め、5 章の注釈を今のフェーズの1行にした。要件の中身（挙動）は変えていない。

## 4. 影響分析

準備のときに、3つの要件どおりの小さな試しの実装をリポジトリの複製に置き、全テスト（160 モジュール・1338 件）を実行した。失敗した既存テストは `tests/test_phase73_step1_stat8_dx12.py` の `test_examples_two_teams_gitignore_contains_all_core11_entries` の1つだけで、雛形の項目がサンプルの `.gitignore` にすべてあることを確かめるテスト。サンプルにも2つを足せば通る（テストは直さない）。

### 4.1 DX-19（ステップ 1）

- **指紋**: `scripts/run_tests_parallel.py` の `ModuleResult.passed` と `parse_unittest_output`（終了コードが 0 でなく失敗もエラーもないときに `errors=1` にする所）。
- **既存テスト**: 変更しない。

### 4.2 STAT-15（ステップ 2）

- **指紋**: `dashboard.py` の `_build_replay_payload`（`active_maker`・`open_maker_ms` の `verify_step` と `checker_review` の所）と、ガントチャートの JavaScript（`open[lane]` を、検証と査読の後に `null` にしている所）。
- **既存テスト**: 変更しない。

### 4.3 DX-20（ステップ 3）

- **指紋**: `cli.py` の `DEFAULT_GITIGNORE_ENTRIES`、`examples/two-teams/.gitignore`。
- **既存テスト**: 変更しない。

## 5. 決めたこと（2026-11-29、人間）

- Phase 87 は上の3件。準備で SPEC.md の棚卸しをする。

## 6. 人間が行うこと

- 準備のコミット: SPEC.md、PLAN.md、BACKLOG.md（AUD-1015・AUD-1016 の対応、IDEA-062）、docs/contracts/v0.11-draft.md（6 章）、この契約書。
- 準備のコミットの前に: Phase 86 の記録を `.git/nightly_evidence/archive/phase86/` に退かせる（済み）。
- ステップ 3 の後: Linux での全テスト、CI（DX-19 は Python 3.12 で確かめられる）、査読の記録の突き合わせ、Bundle の検証。
