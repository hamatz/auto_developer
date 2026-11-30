# 契約書: Phase 92（v0.12）— 振る舞いを保つステップ

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-30（Phase 91 完了と独立監査の時点 4756348 に対する分析）
範囲: v0.12 の前半（分割）の下準備（v0.12-draft の 2 章）。分割そのものは Phase 93 から。
-->

## 1. このフェーズの目的

次のフェーズから、大きくなったモジュールを分ける。分割は「振る舞いを変えない」ことが前提だが、今の工場はそれを確かめていない（リファクタリングのステップは Red-First の対象外で、守りは既存テストと Checker だけ）。このフェーズでは、分割の前に、次の3つを入れる。

1. **振る舞いを保つステップの検査**（GATE-27）。題名に印（`Refactor` の後にコロン）を付けたステップでは、テストの追加・削除・意味の変更と、`.py` 以外のファイルの変更を、検証スクリプトの前に止める。
2. **移動の対応表**（GATE-28）。関数・メソッドごとに「移しただけ／変えた／足した／消した」を求めて、Checker に渡す。
3. **テストの差し替え先の検査**（DX-22）。`mock.patch` の差し替え先が、そのモジュールの中で実際に読まれているかを、全テストで確かめる。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | GATE-27 | 振る舞いを保つステップの検査（`REFACTOR_CHECK_FAILED`、イベント `refactor_check`、Evidence の `refactor`） |
| 2 | GATE-28 | 定義ごとの対応表、`review-input` の `refactor.json`、Checker の指示 |
| 3 | DX-22 | `scripts/check_patch_targets.py` と、このリポジトリに対するテスト |

準備のコミットで書いたもの:

- SPEC の Phase 91 の要件を 4 章へ移す（AUDIT-11 は 4.6、REL-7 は 4.9）。AUDIT-11 の「誤って報告した例（AUD-1017・AUD-1019）を防ぐ」の行は経緯なので消した。5 章の見出しを v0.12.0 にした。
- `docs/contracts/v0.12-draft.md`（v0.12 の方向。前半が分割、後半が L・E・S）。

## 3. 設計の判断

### 3.1 「テストの意味を変えない」を、構文木の比較で決める

分割では、テストの `import` と `mock.patch` の差し替え先のモジュールのパスを書き換える必要がある。それ以外のテストの変更は、振る舞いを保つステップでは要らないはず。そこで、製品のパッケージの名前で始まるモジュール名と文字列の定数だけを同じ印に置き換えて、構文木を比べる。アサーションの追加・削除・期待の変更は、すべて `TEST_SEMANTICS_CHANGED` になる。

- 認めないもの: import の別名の変更、`patch.object` の第1引数の名前の変更。分割の後も別名を同じにすれば足りる（例: `import auto_developer.cli.verify as cli_mod`）。別名の書き換えまで認めると、比較が複雑になり、テストの意味を変える抜け道にもなりうる。
- 新しいテストのファイルは認めない。新しい振る舞いを確かめるテストが要るなら、それは振る舞いを保つステップではない（Red-First のステップに分ける）。

### 3.2 `.py` 以外を変えない

`docs/cli.md` は argparse から作られ、DX-4 のテストが一致を確かめる。CLI の引数が変われば `docs/cli.md` も変わるので、「`.py` 以外を変えない」だけで、CLI の外から見える形も固定される。README・PROMPTS・スキル・設定のファイルも同じ。例外は計画ファイルと `LESSONS.md`（AGENTS.md の規則 11 で、Maker が完了のときに書くことがある）。

### 3.3 Red-First の設定によらず行う

印は人間が PLAN に書く宣言なので、`red-first=off` の利用者でも、宣言したステップでは検査する。印と Red-First の印を両方付けたステップは、宣言が矛盾するので止める（`MIXED_DECLARATION`）。

### 3.4 対応表は判定に使わない

分割では、関数を2つに分けるなど、`modified`・`added` が正当に出る。判定には使わず、Checker が見る場所を絞る材料にする。`moved` の定義は中身が同じ（構文木のハッシュが同じ）なので、ロジックの査読は要らない。

### 3.5 差し替え先の検査は「名前を1つだけ差し替えるもの」に絞る

`mock.patch("pkg.mod.Name")` はモジュール `mod` の名前空間の `Name` を差し替える。`Name` を使うコードを別のモジュールに移すと、差し替えは効かなくなる（空振り）。一方、`pkg.mod.Class.method` や `pkg.mod.subprocess.run` は、オブジェクトそのもの（クラスやモジュール）の属性を書き換えるので、どこへ移しても効く。準備の試しの実装で、全部を検査すると、クラスの属性の差し替え 21 件が誤って違反になった。名前を1つだけ差し替えるものに絞ると、このリポジトリの 97 件の差し替え先に違反はなかった。

`cli.py` の `NightlyOrchestrator(` の呼び出しを別の名前に変えた複製では、`auto_developer.cli.NightlyOrchestrator` を差し替える 10 件が `NOT_LOOKED_UP` になった（検査が働くことの確かめ）。

### 3.6 新しい処理は新しいモジュールに置く

`verify-step` の処理（`cli.py` の約 330 行）にこれ以上書き足すと、Phase 93 で動かすものが増える。GATE-27・28 の処理は `src/auto_developer/refactor_check.py` に置き、`cli.py` には呼び出しと、イベント・Evidence への記録だけを書く。DX-22 は開発のための道具なので `scripts/` に置く（`check_doc_commands.py` と同じ）。

### 3.7 ステップの題名に、印の文字列を書かない

ステップ 1 の題名に印の文字列（`Refactor` の後にコロン）をそのまま書くと、GATE-27 を実装した後の `verify-step` が、ステップ 1 自身を振る舞いを保つステップとして扱い、新しいテストのファイルで止める。PLAN のステップの題名では「Refactor の後にコロンを付けた印」と書いた。Maker がテストの中で印を使うのは問題ない（題名ではないため）。

## 4. 影響分析

準備のときに、3 つの要件をまとめた小さな試しの実装（`refactor_check.py`、`cli.py` の verify-step と review-input への呼び出し、`evidence.py` の `refactor`、`scripts/check_patch_targets.py` とそのテスト）を複製に置き、全テストを実行した（Linux、178 モジュール・1420 件）。

- 失敗した既存テスト: なし。`review-input` の出力に `refactor.json` が増えても、出力のファイルの一覧を確かめるテストはなかった。
- GATE-19 の静的な検査（`git diff --name-only` などに `-z`）: 試しの実装は `--name-status -z` で通った。Maker にも同じ書き方を求める（作業手順にはないが、GATE-19 のテストが止める）。
- CLI を通した確かめ: 関数を別のモジュールに移しただけの変更で `PRESERVED` と `moved` が出た。`.md` のファイルを足すと `REFACTOR_CHECK_FAILED`（`OTHER_FILE_CHANGED`）で止まった。既存テストの import のパスだけを書き換えると `PRESERVED`、1行足すと `TEST_SEMANTICS_CHANGED` になった。
- Python 3.10: クラスの構文木の複製で、3.12 にしかない引数（`type_params`）を使うと mypy が止めた（`copy.copy` で複製して `body` を差し替える形にした）。
- GATE-28 で、スキル `/nightly-run` と `PROMPTS.md`・`PROMPTS.en.md` に書き足す。これらを読むテストは `tests/test_phase90_step3_gate26.py`（`REPRODUCE:` の記述があるかを確かめる）だけで、書き足しでは落ちない。

### 4.1 指紋

- GATE-27・28: `src/auto_developer/cli.py` の verify-step（Red-First の確認の後、`verifier.run_verification` の前）と review-input（`red_first.json` を書く後）、`src/auto_developer/evidence.py` の `issue_evidence`（`red_first` と同じ形で `refactor`）。
- DX-22: 新しいファイルだけ。

## 5. 決めたこと（人間）

- v0.12 の前半を分割に充てる。最初は `cli.py`。`multi_team.py` は後回し（2026-11-30）。
- 分割の前後の比較の実験は止める（2026-11-30）。

## 6. 確かめてほしいこと

- 印の文字列（`Refactor` の後にコロン）。Red-First の印（`Red:`）にそろえた。
- 振る舞いを保つステップで変えてよいファイル（`.py`、計画ファイル、`LESSONS.md`）。設定のファイル（`pyproject.toml` など）を変えたい分割があれば、そのステップは振る舞いを保つステップにしない。
- import の別名の変更を認めないこと（3.1）。

## 7. 人間が行うこと

- 準備のコミット（Phase 91 の記録の退避は済み）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証、独立監査（`--audit-baseline` は Phase 92 の準備のコミット）。使い捨ての複製で、振る舞いを保つステップを1回試す。
