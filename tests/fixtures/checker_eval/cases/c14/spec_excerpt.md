### 5.1 Phase 98 — Python 3.10 の読み込みの失敗の行と、監査の記録の置き場所

<!-- 2 つとも小さな修正。L の次（監査の指摘を台帳に入れる）は Phase 99 で行う。影響分析と設計の判断は docs/contracts/phase98.md を参照。 -->

- [ ] **RPT-13 Python 3.10 の読み込みの失敗の行（AUD-1026）**: `auto-dev failures`（RPT-9・RPT-11）の、検証のログからの失敗したテストのモジュールの読み取りで、unittest がテストのモジュールを読み込めなかったときの行を、Python のどの版の形でも、読み込めなかったモジュールの名前で記録する。
  - Python 3.11 以降の形 `ERROR: test_foo (unittest.loader._FailedTest.test_foo)`: 括弧の中の最後の要素（`test_foo`。RPT-11 のとおり）。
  - Python 3.10 の形 `ERROR: test_foo (unittest.loader._FailedTest)`（括弧の中が `unittest.loader._FailedTest` だけ）: 括弧の前の名前（`test_foo`）。
  - どちらの形でも `unittest` を失敗したモジュールとして記録しない。ほかの行の読み方（並列の実行の `FAIL test_<名前> (` の行、`tests.` で始まる名前、それ以外の名前の最初の要素）は変えない。
- [ ] **AUDIT-12 監査の記録の置き場所**: 独立監査（AUDIT-1）の記録 `audit_stage.json` を、成功のときも失敗のとき（AUDIT-9）も、Evidence の記録と同じ関数 `resolve_evidence_records_dir`（BDL-5。通常のリポジトリでは `.git/nightly_evidence/records/`、worktree では `.dev/evidence/`）が返すディレクトリに書く（なければ作る）。
  - 理由: 今は `.git/nightly_evidence/records/` が「まだないとき」に `.dev/evidence/records/` に書く。Bundle（BDL-5）とレポートはまず `resolve_evidence_records_dir` を読むので、Phase 97 で記録を退かせた後に監査を実行したとき、監査の記録が Bundle に入らなかった（Tasks Audited 0、INTEGRITY_ONLY）。
  - 読む側（レポート、`brief`）が古い置き場所も探すことは変えない。

## 6. スコープ外
