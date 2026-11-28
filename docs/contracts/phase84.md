# 契約書: Phase 84（v0.11.0）— AUD-1012 の修正、テーマ T の続き: 作業の委任と役ごとのスキル

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-28（Phase 83 完了時点 61c88be に対する分析）
範囲: Phase 83 の後の監査の指摘（AUD-1012）を直し、T の続きとして、Phase 83 の後の検討（IDEA-046・IDEA-047）を入れる。
-->

## 1. このフェーズの目的

1. **AUD-1012 を直す。** GATE-22 で、Red-First の確認の一時クローンでの実行を `loadTestsFromName` に変えたため、`ImportError` 以外の読み込みの例外が、そのファイルのエラーとして数えられなくなった。`enforce` で、正しいステップを誤って止める向きである（GATE-23）。
2. **作業の委任を、INV-6 の検査の対象にする（IDEA-046）。** Maker がサブエージェントなどの別のモデルに作業を任せると、実際のコードを書いたモデルが Checker と同じ系統になりうる。今の検査（GATE-4・TEAM-33）は、渡された Maker のモデルの名前しか見ない。委任先を渡せるようにし、Checker の系統が委任先のどれとも違うことを機械で確かめる（TEAM-34）。チームごとに委任の扱いを宣言できるようにする（TEAM-35）。
3. **役ごとのスキルと、スキルの中身の記録（IDEA-047）。** Phase 83 の `skills` は Maker と Checker に共通の1つの一覧で、版は人間の書く文字列だけだった。役ごとに宣言できるようにし、リポジトリの中にあるスキルは中身の SHA-256 を残し（TEAM-36）、保護ファイルにする（TEAM-37）。
4. **検証の出力を試行ごとに残す（IDEA-045）。** Phase 82 のステップ 1 では、1回目の検証の失敗（約 29 分）の出力が2回目で上書きされ、原因が分からなくなった。作業手順で手で保存している出力を、`verify-step` が自分で試行ごとに残す（DX-17）。テーマ G の「手順を機械にする」の残り。

### 1.1 AUD-1012 の確認

手元（Python 3.10）で、モジュールの先頭でまだない属性（`prod.new_api`）を参照するテストのファイルを作った。`unittest` の `discover` は、そのファイルを「テスト1件、エラー1件」として数えた。`loadTestsFromName` は `AttributeError` を外に出した。今のランナーは、外に出た例外を `tests_run=0` として書くので、`verify_red_first_test` が `NO_TESTS_RAN` にし、ファイルは `NOT_RED` になる。

Phase 83 の6ステップと、ad-team-trial のシナリオ 3 の2ステップは、どれもこの形に当たらなかった（新しい名前をテストの中で使うか、`from ... import` で読み込んで `ImportError` になる形だった）。

### 1.2 委任の確認（ad-team-trial のシナリオ 3 と pstack）

- ad-team-trial のシナリオ 3 では、cli の Maker を `claude-opus-5-5`、Checker を `gemini-4-hydrogen-medium` と宣言し、`TEAM_PROFILE_MISMATCH` は0件だった。ただし、これは渡されたモデルの名前が宣言と一致したことしか示さない。
- pstack の Feature の手順 4 は、コードを書く作業を例外なくサブエージェントに任せることを求める（既定は Claude 系）。このようなスキルを Maker に渡すと、宣言の Maker が Gemini 系でも、実際のコードは Claude 系が書きうる（pstack v0.15.48 の `skills/poteto-mode/playbooks/feature.md`。調べた内容は、リポジトリの外の作業メモに残した）。

## 2. 要件の一覧

| ステップ | ID | 内容 | 種別 |
| --- | --- | --- | --- |
| 1 | GATE-23 | Red-First の確認で、テストのファイルの読み込みの例外を、種類を問わずエラーとして数える（AUD-1012） | 修正 |
| 2 | TEAM-34 | `record-review`・`commit-step` に、Maker が作業を任せたモデル（委任先）を渡せるようにし、Checker と委任先の系統の独立を確かめ、記録する | 新規 |
| 3 | TEAM-35 | `teams.json` の `maker` に、委任の扱い（`delegation`）を宣言できるようにし、チームの worktree の `commit-step` で確かめる | 新規 |
| 4 | TEAM-36 | `teams.json` の `maker`・`checker` に、役ごとのスキル（`skills`）を宣言でき、リポジトリの中にあるスキルの中身の SHA-256 を `team_profile` に残す | 新規 |
| 5 | TEAM-37 | 役ごとのスキルの `path` に書いたファイルを、保護ファイルの検査の対象にする | 新規 |
| 6 | DX-17 | `verify-step` が、検証の出力を試行ごとに `.dev/verify_logs/` に残す（IDEA-045） | 新規 |

## 3. 設計の判断

### 3.1 GATE-23 は GATE-20 の約束に戻す

GATE-20 は「テストのファイルの読み込みの失敗はエラー（Red）」としている。GATE-22 の前（`discover`）は、読み込みの例外の種類を問わず、そのファイルのエラーとして数えていた。GATE-23 は、GATE-22 の「対象のファイルだけを実行する」を保ったまま、この扱いに戻す。`SyntaxError` も同じ扱いにする（チェックポイントでも今のコードでも失敗するので、今のコードでの実行で `NOT_GREEN` になり、誤って通ることはない）。

### 3.2 委任先は自己申告。機械が確かめるのは「申告した委任先の系統」

Auto Developer は、Maker の中で何が起きたかを見られない。委任先は Maker（を動かすエージェント）が申告する。機械が確かめるのは次の2つである。

- 申告した委任先のどれかが Checker と同じ系統（または系統不明）なら、承認として扱わない（INV-6 を委任先に広げる）。
- 査読の記録とコミットのときで、申告が食い違わない（`--maker-model` と同じ扱い）。

申告しなかった委任は見えない。これは TEAM-33 の「スキルは宣言したもの（`declared`）として残す」と同じ限界で、記録に「申告した委任先」として残し、後から確かめられるようにする。委任先を申告しない場合は、記録の形を今と変えない（`maker_delegates` の項目を書かない）。「委任しなかった」と「申告しなかった」を区別しないので、区別が要るチームは TEAM-35 で `delegation: "forbidden"` を宣言する。

### 3.3 委任の宣言（TEAM-35）は、チームの規則として機械で確かめる

- `forbidden`: 委任先を申告したら、チームの worktree の `commit-step` が `TEAM_PROFILE_MISMATCH:` で止める（Maker は自分で書く）。申告しない委任は防げないので、スキル（`/nightly-run`）で、Maker に委任しないことを伝える。
- `same-family`: 委任先はすべて、宣言した Maker と同じ系統でなければならない（委任しても、書いたモデルの系統が宣言と変わらない）。
- `any`: 委任先の系統は問わない（TEAM-34 の Checker との独立だけを確かめる）。
- 宣言しなければ、今と同じ（`any` と同じ挙動で、`profile` にも項目を出さない）。

### 3.4 役ごとのスキル（TEAM-36・37）

- 役ごとの `skills` は、`maker` と `checker` の項目の中に書く（`{"model": ..., "skills": [...]}`）。チームの `skills`（Phase 83）は残し、両方の役に渡すものとして扱う。
- スキルの要素に、任意の `path`（リポジトリの最上位からの相対パス。ファイルかディレクトリ。glob・絶対パス・`..` は誤り）を書ける。`path` があれば、中身の SHA-256 を `team_profile` に残す。ディレクトリの SHA-256 は、中のファイルを相対パスの順に並べ、各行を `<相対パス>\0<ファイルの SHA-256>\n` とした列の SHA-256 とする（決まった手順で、誰でも計算し直せる）。
- `path` を書いたスキルは保護ファイルにする（TEAM-37）。Maker がチームの Checker のスキル（査読の基準）を書き換えられないようにするため（TEAM-30 と同じ理由）。
- リポジトリの外にあるスキル（`~/.claude/plugins/` など）は、`path` を書けない。名前と版だけを残す（今と同じ）。外のスキルを使いたいチームは、リポジトリに写して `path` を書く。

### 3.5 検証の出力の置き場所（DX-17）

`.dev/`（無視されるディレクトリ）の下に書くので、作業ツリーの SHA や保護ファイルの検査には入らない。`VERIFY_LOG:` の行は標準エラーに出し、標準出力（`VERIFICATION PASSED (Evidence Token: ...)` など）の形は変えない。既存のテストに、`verify-step` の標準出力の最後の行や、標準エラーが空であることを確かめるものはない（61c88be で確かめた）。

### 3.6 宣言しなければ、形も挙動も今と同じ

TEAM-35・36 の新しい項目は、宣言したときだけ `profile`・`team_profile` に現れる。既存のテストは `profile["maker"]` を `{"model", "family"}` と完全な一致で確かめているが、宣言のない `teams.json` では形が変わらないので、変更しない。

## 4. 影響分析

### 4.1 GATE-23（ステップ 1）

- **指紋**: `verifier.py` の `_RED_FIRST_CLONE_RUNNER_CODE`（`loader.loadTestsFromName(module_name)` と、その `except` の枝）、`verify_red_first_test` の結果の分類（`tests_run == 0` → `NO_TESTS_RAN`）。
- **既存テスト**: 変更しない。GATE-22 のテスト（`tests/test_gate22_red_first_single_file.py`）は、そのまま通ること。

### 4.2 TEAM-34（ステップ 2）

- **指紋**: `cli.py` の `record-review` と `commit-step` の引数（`--maker-model` の近く）、`commit-step` の `verify_model_independence` の呼び出し（`CHECKER_POLICY_VIOLATION` の所）、査読の記録と `commit-step` の引数の照合（`maker_model` を照合している所）、`evidence.py` の記録。`audit.py` の `verify_model_independence`・`resolve_model_family`。スキル `/nightly-run`。
- **既存テスト**: 変更しない（査読の記録の項目の集合を完全な一致で確かめるテストはない）。CLI の引数を変えるので `docs/cli.md` を作り直す。

### 4.3 TEAM-35（ステップ 3）

- **指紋**: `manifest.py` の `_parse_team_model`（`maker` の項目の検査）、`TeamConfig`・`TeamContext`、`cli.py` の `_check_team_declared_models`（TEAM-33）。
- **既存テスト**: 変更しない（宣言しなければ `profile` の形は今と同じ）。

### 4.4 TEAM-36（ステップ 4）

- **指紋**: `manifest.py` の `_parse_team_skills`・`_parse_team_model`・`build_team_profile_payload`（`team_profile.json` の内容）、`teams status --json`・`teams prepare --json` の `profile`。
- **既存テスト**: 変更しない（同上）。

### 4.5 TEAM-37（ステップ 5）

- **指紋**: `guard.py` の `_get_team_protected_paths`（TEAM-30）。
- **既存テスト**: 変更しない。

### 4.6 DX-17（ステップ 6）

- **指紋**: `cli.py` の `verify-step`（`verifier.run_verification` の呼び出しと、その後の出力・Evidence の発行）、`verifier.py` の `run_verification`（打ち切りの扱い、DX-13）。
- **既存テスト**: 変更しない。

## 5. 決めたこと（2026-11-28、人間）

1. **委任先の引数の名前と形。** 案のとおりにする。 `--maker-delegate-model <モデル>`（何回でも書ける）と、系統を明示する `--maker-delegate-family`（`--maker-family` と同じ扱い。省略時は名前から判定）。系統の明示は、委任先ごとに対応づける必要があるので、案では `--maker-delegate-model <モデル>[=<系統>]` の1つにまとめる。
2. **このリポジトリの作業手順。** 案のとおりにする。このリポジトリの Maker（Antigravity）は、委任するかが分からない。 PLAN の作業手順に【手順】の行を1つ足す（「Maker は別のモデルに作業を任せない。任せた場合は `--maker-delegate-model` で申告する」）。【手順】は 13 行から 14 行に増える。委任先の系統の検査そのものは【機械】。
3. **IDEA-045 は 6 番目のステップ（DX-17）に入れる。** 入れなかったもの: IDEA-048（スキル集と組み合わせるときの指針。文書だけ）・IDEA-049〜051（E・L・決定の記録）・IDEA-052（DESIGN.md の試し）は、次のフェーズ以降にする。IDEA-053（チームごとの Red-First の強さの表示）と IDEA-054（文書だけの不変条件の違反を Checker が見落とす）は BACKLOG に入れる。

## 6. 人間が行うこと

- 準備のコミット: SPEC.md（Phase 83 の要件を 4 章へ移す。INV-6 の文言を委任先に広げる。5.1 に Phase 84 の要件）、PLAN.md、BACKLOG.md（IDEA-046〜052 を足し、AUD-1012・IDEA-046・IDEA-047 に対応のステップを書く）、docs/contracts/v0.11-draft.md（1.2.1・2.3〜2.5・3 章・6 章）、この契約書。
- 準備のコミットの前に: Phase 83 の Evidence の記録と査読の記録を `.git/nightly_evidence/archive/phase83/` に退かせる（`audit_stage.json` は残す。済み）。
- ステップ 6 の後:
  - Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証。
  - ad-team-trial で、cli チームに `delegation: "forbidden"`、core チームに `delegation: "same-family"` を宣言し、委任先を申告した `commit-step` が止まること、Checker と同じ系統の委任先が `CHECKER_POLICY_VIOLATION` で止まることを確かめる。cli の Checker のスキルを `path` つきで宣言し、その変更が拒否されることを確かめる。
