# 契約書: Phase 93（v0.12）— 比べ方の修正と、`cli.py` の分割（前半）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-30（Phase 92 完了と独立監査の時点 b404fad に対する分析）
範囲: v0.12 の前半（分割）の最初のフェーズ（v0.12-draft の 2 章）。
-->

## 1. このフェーズの目的

1. **Phase 92 の監査の指摘 AUD-1021 を直す**（GATE-29）。GATE-27 は、`pkg.` で始まる文字列をまるごと印に置き換えて比べていたので、`mock.patch` の差し替え先の名前を変える変更を見逃した。原因は、Phase 92 の準備で書いた SPEC の決め方。
2. **`cli.main` のコマンドの処理を分け始める**（DX-23）。status・dashboard・metrics・report・brief・pre-flight・rollback-step・verify-step を、新しいパッケージ `src/auto_developer/commands/` の関数に移す。どれも振る舞いを保つステップ（`Refactor:`）で行い、Phase 92 で入れた検査（GATE-27・28、DX-22）を初めて実際に使う。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-29 | テストの比べ方: 製品のモジュールをどこから引くかだけを書き換えとして認める |
| 2 | DX-23 | `CommandContext`、status・dashboard → `commands/reporting.py` |
| 3 | DX-23 | metrics・report・brief → `commands/reporting.py` |
| 4 | DX-23 | pre-flight・rollback-step → `commands/step.py` |
| 5 | DX-23 | verify-step → `commands/verify_step.py`（テストの差し替え先を2つ向け直す） |

準備のコミットで書いたもの:

- SPEC の Phase 92 の要件を 4 章へ移す（GATE-27・28 は 4.2、DX-22 は 4.10）。GATE-27 の「検査の処理は新しいモジュールに置き、`cli.py` からは呼ぶだけにする」は、今の事実（処理は `refactor_check.py` にある）に直した。
- BACKLOG: AUD-1021 を消す（GATE-29 で直す）。IDEA-064 を足す（関数の中のブロックから新しい関数への移動を、対応表で示す）。
- PLAN の作業手順: GATE-27・28 と DX-22 の【機械】の行、分割の書き方と Checker への頼み方の【手順】の行、Checker に 5.1 の全体を渡すことの念押し。

## 3. 設計の判断

### 3.1 GATE-29: 「どこから引くか」は比べず、「何を使うか」は比べる

Phase 92 の GATE-27 は「モジュールのパスの書き換えだけを認め、import の別名や `patch.object` の第1引数の名前の変更は含めない」とした。準備の試しの分割で、これでは verify-step を移せないことが分かった。`tests/test_gate16_red_first_config.py` は同じ名前 `cli` を、`cli.main()` の呼び出しと、`patch.object(cli, "find_changed_test_files")` の両方に使っている。差し替え先だけを移した先のモジュールに向けるには、import を1つ足し、`patch.object` の第1引数をその名前にするしかない。

そこで、比べる前に、製品のモジュールを名前に束ねる import を取り除き、その名前を同じ印に置き換える。モジュールの場所は比べないが、使う関数やクラスの名前、差し替え先の最後の名前、期待の文字列は比べる。文字列は、先頭のモジュールに当たる部分だけを印にする（AUD-1021 の直し方）。

- 認めるようになるもの: 製品のモジュールを指す別名の変更（`as calc_mod` を `as ops_mod` に）、製品のモジュールの import の追加。どちらも「どのモジュールから引くか」の変更で、テストの手順や期待は変わらない。
- 新たに止めるもの: 差し替え先の名前の変更（`pkg.mod.func_a` → `pkg.mod.func_b`）、`pkg.` で始まる期待の文字列の残りの部分の変更（AUD-1021）。
- 残る隙: あるモジュールの名前を、まったく別の製品のモジュールに向け直すこと（`as m` の向き先を `pkg.calc` から `pkg.other` に）は、印に置き換えると区別できない。ただし、テストの手順と期待は同じままなので、向け直した先で同じ名前・同じ振る舞いのものがなければ、テストが落ちる。

### 3.2 処理の関数は、main のブロックをそのまま移す

各ブロックは、main の前半で作った変数（`work_dir`・`git_guard` など）を使う。これを `CommandContext` にまとめて渡し、関数の先頭で、使う名前だけを取り出す。こうすると、本体はインデントのほかに変わらず、Checker が差分で突き合わせやすい。`ctx.work_dir` のように本体を書き換える形にすると、移動と変更が混ざる。

### 3.3 置き場所と粒度

コマンドの性質でまとめる（表示と記録: reporting、ステップの始めと巻き戻し: step、検証: verify_step）。verify-step は約 380 行で、補助の関数もあるので、1つのモジュールにする。Phase 94 では、commit-step（約 490 行）、review、teams、run なども同じ形で移す。

`DEFAULT_VERIFY_SH` などの `init` の雛形と `VERSION` は `cli.py` に残す。GATE-19 のテストの許可の一覧が `cli.py` の `DEFAULT_VERIFY_SH` を指し、テストが `from auto_developer.cli import DEFAULT_VERIFY_SH` などで読むため。

### 3.4 ブロックからの抜け落ちがないこと

main のブロックの最後が `return` で終わらないと、関数に移した後は `None` を返し、元の動き（後ろの run の処理に進む）と変わる。準備で、移すブロックがどれも、すべての道で `return` することを構文木で確かめた（brief・recover・verify-bundle は最後が `if` だが、どの枝も `return` する）。

### 3.5 Checker への SPEC の切り出し

Phase 92 で、Maker は Checker に SPEC の 5.1 の一部（そのステップの要件）だけを渡し、入出力を PLAN の場所ではない `.dev/review_task<n>/` に置いた。要約ではないが、Checker はほかのステップの要件を知らずに査読した。今回は作業手順で念を押した。機械で確かめるかは、v0.12 の後半（L）の候補にする。

## 4. 影響分析

準備のときに、GATE-29 の試しの実装と、ステップ 2〜5 の試しの分割（ブロックを関数に移す小さなスクリプトで、8 つのブロックを移した）を複製に置き、全テストを実行した（Linux、180 モジュール・1440 件）。

- 失敗した既存テスト:
  - `tests/test_phase92_step1_gate27.py` の `test_import_alias_change_and_syntax_error_rejected`（GATE-29 で別名の変更を認めるため。ステップ 1）。
  - verify-step を移した後の `tests/test_dx17_verify_logs.py`（`cli._write_verify_attempt_log` の差し替え）と `tests/test_gate16_red_first_config.py`（`patch.object(cli, "find_changed_test_files")`）。どちらも DX-22 の検査が `NOT_LOOKED_UP` として先に指した。向け直すと通り、GATE-29 の比べ方で `PRESERVED` になった（ステップ 5）。
  - ステップ 2〜4 の分の移動では、失敗した既存テストはなかった。
- 差し替え先の名前を、存在して読まれている別の名前に変えると、GATE-29 の比べ方で `TEST_SEMANTICS_CHANGED` になった（AUD-1021 が直ることの確かめ）。
- GATE-28 の対応表（verify-step と status の分）: 移した補助の関数は `moved`（4つ）、`main` は `modified`、新しい `run_<名前>` と `CommandContext` は `added`。関数の中のブロックから新しい関数への移動は、対応表に出ない（IDEA-064。今回は Checker への手順で補う）。
- ruff・mypy（Linux・darwin）・GATE-19 の静的な検査は通った。`cli.py` は 3,474 行から 2,677 行になった。

### 4.1 指紋

- GATE-29: `src/auto_developer/refactor_check.py` の `_TestAstNormalizer`・`_normalized_ast_dump` と、`run_refactor_check` の中の呼び出し（チェックポイントの側と今の側で、製品のモジュールの一覧を別に求める）。
- DX-23: `src/auto_developer/cli.py` の `main`（前半の変数を作った直後に `CommandContext` を作る）、新しい `src/auto_developer/commands/`。

## 5. 決めたこと（人間）

- Phase 93 で AUD-1021 を直してから分割に入る（2026-11-30）。
- Maker は `gemini-4-hydrogen-medium`、Checker は `claude-sonnet-5-5`（Phase 92 の記録に `gemini-4-hydrogen` とあったのは書き方の揺れ）。

## 6. 確かめてほしいこと

- GATE-29 で認める範囲（3.1）。とくに「製品のモジュールの import を足すこと」を認めること。
- パッケージの名前 `commands` と、モジュールの分け方（3.3）。
- ステップの数（5）。1つのフェーズで分割の4ステップを行う。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 92 の記録を `.git/nightly_evidence/archive/phase92/` に退かせる。
- ステップ 5 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証、独立監査（`--audit-baseline` は Phase 93 の準備のコミット）。
