# 契約書: Phase 111（v0.13）— 着地を `auto-dev` のコマンドにする

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-08（Phase 110 のコミット 431e8aa の時点に対する分析）
範囲: v0.13（刷新）の最初の工場のフェーズ。方向は docs/contracts/v0.13-draft.md。
-->

## 1. このフェーズの目的

Phase 109・110（工場の外の試し）で、Antigravity の App のプラグインとして、着地の関門（`experiments/p110/.../land.py` の `begin`・`finish`）が `/goal` の中で働くことを確かめた。ただ、試しの関門はプラグインのスクリプトで、Maker が中身を読め、ワークスペースに置けば書き換えもできた（Phase 109 で、エージェントは始める前に `land.py` を全部読んだ）。

このフェーズでは、関門の本体を auto-dev の側に置く。

1. **LAND-1**: Checker のクライアントを `auto_developer` のパッケージに入れる（プラグインに同梱するとき、`scripts/` は持っていかない）。
2. **LAND-2**: `auto-dev land begin`・`land status`。
3. **LAND-3**: `auto-dev land finish`。

プラグインの組み立て（パッケージの同梱、スキル、守りのフック）は Phase 112、計測の集計は Phase 113 の予定。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | LAND-1 | Checker のクライアントをパッケージに、`python -m auto_developer` |
| 2 | LAND-2 | `land begin`・`land status`（状態、関門のハッシュ、イベント） |
| 3 | LAND-3 | `land finish`（検証 → Checker → 記録 → コミット、INV-4） |

準備のコミットで書いたもの:

- SPEC: Phase 108 の要件（REL-8）を 4.9 へ移す。5 章を v0.13.0 に、5.1 に LAND-1〜3。
- PLAN: 作業手順のパスを `p111` に。ステップ 1 の査読も変更後の `scripts/checker_client.py` で呼ぶこと、鍵がないときのテストの書き方。
- v0.13-draft の進み具合。

## 3. 設計の判断

### 3.1 既存のコマンドを、子のプロセスとして呼ぶ

`land finish` は、`verify-step`・`review-input`・`record-review`・`commit-step`・`rollback-step` を `python -m auto_developer --work-dir <W> ...` で呼ぶ。判定・記録・確定の規則（GATE-5〜7・13・15、Red-First、来歴の照合、INV-2）は、既存のコマンドのまま変えない。中で関数を直接呼ぶ形にすると、標準出力と終了コードの扱いを作り直すことになり、関門の規則が二重になる。子のプロセスにした分の時間（1 回 1 秒未満）は、検証の時間に比べて小さい。

Checker の呼び出しだけは同じプロセスの中（`auto_developer.checker_client.run_checker`）で行う。テストで差し替えられ、ネットワークを使わずに済む。

### 3.2 状態は Git のディレクトリの中に置く

`<git のディレクトリ>/nightly_evidence/land_state.json`。作業ツリーの外なので、差分にも Evidence の Tree SHA にも入らない。Phase 110 の守りのフックは `nightly_evidence` への書き込みを拒むので、プラグインに組み立てた後も Maker は直接書き換えられない（Phase 112）。

### 3.3 失敗の数え方

`land finish` は、検証の失敗と REJECT を合わせて、状態の中で数える（INV-4、GATE-15 と同じ数え方）。`verify-step` が `INV4_FAIL_FAST` を出したときも止まる。判定の読めない出力の1回目のやり直しは数えない（今の作業手順と同じ）。止まった後は、人間が `--after-human-decision` を付けたときだけ次へ進む（Phase 109 で、止まった後の `begin` が次のタスクへ進めてしまう形だったのを直した）。

### 3.4 関門のハッシュ

`auto_developer` パッケージの `.py` ファイルから求める。`begin` で覚え、`finish` の結果とイベントに `begin` のときと今のハッシュを並べる。止めるものではなく、後から分かるためのもの（Phase 110 の二つ目の守り）。Phase 112 で、プラグインに同梱したパッケージにも同じ関数が働く。

### 3.5 鍵の読み方は `land` の側にだけ足す

`~/.config/auto-developer/.env`（Phase 109 で決めた置き場所）は、`land finish` の鍵の読み方にだけ足す。`checker_client.resolve_api_key`（EVAL-1）は変えない。変えると、人間の Mac（そのファイルがある）で、EVAL-1 の「鍵がない」のテストが通らなくなる。

### 3.6 `scripts/checker_client.py` は入口として残す

今の作業手順（PLAN の Checker の呼び方）と、`scripts/checker_client.py` を読み込む既存のテストのため。来歴の `client` は、入口から呼べば今までどおり `scripts/checker_client.py`、`land finish` からは `auto-dev land finish`。

### 3.7 このフェーズでは、このリポジトリを `land` で開発しない

v0.13-draft の 6 章の方針（比較が終わるまで今の工場で開発する）。ステップ 3 の後に、App の `/goal` で電卓の題材を `land` で回して確かめる。

### 3.8 しないこと

- Red-First がタスクの題名の `Red:` に頼っていること（Phase 109 で分かった）は変えない。`begin` の出力の `red_first` で見えるようにするだけ。既定を変えるのは受付（114〜）。
- チームの worktree での着地（`NOT_SUPPORTED`）。`/swarm` は後回し（人間、2026-12-08）。
- Checker の NOTE の確認の行（Phase 110 で毎回のように出た）。別のフェーズで扱う。

## 4. 影響分析

準備のときに、3 ステップすべての試しの実装を複製に置き、全テストを実行した（Linux、Python 3.10、212 モジュール・1584 件、失敗 0）。差分はノートの `trial/phase111_trial.diff`。ruff、`mypy --platform linux`・`darwin`、`check_patch_targets.py`（32 件）、`check_doc_commands.py` も通った。

- 失敗した既存テスト: ステップ 1 で2件（`test_gate32_checker_notes` の `test_docs_include_note_instructions`、`test_gate33_note_problem_only` の `test_checker_client_note_instruction_is_problem_only`）。Checker の依頼の文を `scripts/checker_client.py` の中から読んで確かめているため。読む先を `src/auto_developer/checker_client.py` にすると通った。
- `tests/test_checker_client.py`・`tests/test_gate34_checker_client_provenance.py` は、入口の `scripts/checker_client.py` で変えずに通った（どちらも `urllib.request.urlopen` と環境変数だけを差し替え、モジュールの名前は差し替えていない）。
- `docs/cli.md` は、ステップ 2・3 で作り直す（DX-4）。
- 試しの実装を、使い捨てのリポジトリ（電卓の題材）で、Checker を差し替えて動かした: ステップ 1 は承認 → コミットと PLAN の `[x]`。ステップ 2 は検証の失敗（`VERIFY_FAILED`、10）→ 直して REJECT → 隔離して `HALTED`（5）。止まった後の `begin` は 5、`--after-human-decision` で同じタスクから始まった（隔離で PLAN が基点に戻るため）。イベント `land_begin`・`land_finish` が書かれた。

### 4.1 形式の違い

- LAND-1: パッケージが入っているときと、入っていないとき（`src` から読む）の `scripts/checker_client.py`。来歴の `client` の値（入口・`land`）。`api_key` を渡したときと渡さないとき。
- LAND-2: 作業ツリーがきれいでない、次のタスクがない、覚えているタスクがある、止まっている（`--after-human-decision` の有無）、チームの worktree、状態のファイルが空・壊れている。題名に `Red:` があるか。
- LAND-3: 覚えているタスクがない、止まっている、鍵（環境変数・`~/.config/auto-developer/.env`・リポジトリの `.env`・どれもない）、検証の失敗の1回目と2回目、`INV4_FAIL_FAST`、REJECT の1回目と2回目、「検証の失敗 → REJECT」の組み合わせ、判定の読めない出力（1回・2回）、来歴の食い違い、`commit-step` の拒否、題名が `Refactor:` のときの `refactor.json`、`invariants.md` のあるなし、明示した系統、Checker のクライアントの誤り。
- Python の版による違い: 試しの実装は 3.11 以降の機能を使っていない（`tomllib`・`Path.is_relative_to` などなし）。3.12 は手元にないので CI で確かめる。

### 4.2 指紋

- LAND-1: `src/auto_developer/checker_client.py`（新規）、`scripts/checker_client.py`、`src/auto_developer/__main__.py`（新規）。
- LAND-2: `src/auto_developer/land.py`（新規）、`src/auto_developer/commands/land.py`（新規）、`src/auto_developer/cli.py`（`build_parser`・`main`）、`docs/cli.md`。
- LAND-3: `src/auto_developer/land.py`、`src/auto_developer/commands/land.py`、`src/auto_developer/cli.py`、`docs/cli.md`。

## 5. 決めたこと（人間）

- v0.13 は刷新の版。製品はプラグインそのもので、残す中身を同梱し `pip install` を求めない。置き場所はグローバル（2026-12-07〜08）。
- 新しい形が比較で劣らないと分かるまで、このリポジトリは今の工場で開発する（2026-12-07）。

## 6. 確かめてほしいこと

- 既存のコマンドを子のプロセスとして呼ぶこと（3.1）。
- 終了コード（10 = 検証の失敗、11 = REJECT、5 = 止まった、2 = 使い方・鍵がない）。
- `~/.config/auto-developer/.env` を `land` の側にだけ足すこと（3.5）。

## 7. 人間が行うこと

- 準備のコミット（PLAN の「人間が行うこと」）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ（`checker_provenance` が `VERIFIED`）、独立監査（`--audit-baseline` は Phase 111 の準備のコミット）、Bundle の検証。そのあと、App の `/goal` で `land` を試す。
