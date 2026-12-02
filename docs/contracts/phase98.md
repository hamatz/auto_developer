# 契約書: Phase 98（v0.12）— Python 3.10 の読み込みの失敗の行と、監査の記録の置き場所

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-02（Phase 97 の完了と、その監査 1e02977・`/nightly-learn` の2回目の時点に対する分析）
範囲: Phase 97 の後に見つかった2つの小さな欠陥の修正。
-->

## 1. このフェーズの目的

1. **AUD-1026（RPT-13）**: Phase 97 の RPT-11 は、モジュールを読み込めなかったテストの行を、Python 3.11 以降の形（`ERROR: test_foo (unittest.loader._FailedTest.test_foo)`）でしか直していなかった。Python 3.10（CI の対象）の形 `ERROR: test_foo (unittest.loader._FailedTest)` では、今も `unittest` を記録する（Python 3.10.12 で再現）。原因は準備の側で、SPEC の RPT-11 に 3.11 以降の形だけを書き、試しの実装も 3.10 の形を確かめなかった。
2. **監査の記録の置き場所（AUDIT-12）**: Phase 97 の完了後、Evidence の記録を `archive/phase97/` に退かせた後で独立監査を実行した。`.git/nightly_evidence/records/` がなかったため、監査は記録を `.dev/evidence/records/audit_stage.json` に書いた。Bundle は `resolve_evidence_records_dir`（通常のリポジトリでは `.git/nightly_evidence/records/`）を読むので、監査の記録が Bundle に入らなかった（記録を戻して作り直し、VERIFIED）。書く側の `orchestrator.py` だけが、ディレクトリの有無で置き場所を変えていた。

L の次（独立監査の指摘と人間の判定を台帳に入れる、IDEA-067）は、設計の判断が多いので Phase 99 に分けた。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | RPT-13 | Python 3.10 の形の読み込みの失敗の行から、括弧の前の名前を記録する（AUD-1026） |
| 2 | AUDIT-12 | 監査の記録を `resolve_evidence_records_dir` に書く（成功・失敗の両方） |

準備のコミットで書いたもの:

- SPEC の Phase 97 の要件（RPT-11・RPT-12）を 4.4 へ移す。
- BACKLOG: AUD-1025 を `docs/history/BACKLOG-done.md` へ（番号は BACKLOG.md の先頭のコメントに足した）。IDEA-066 に見送りの印。IDEA-067（Phase 99 の予定）。
- PLAN の「人間が行うこと」に、記録の退避は次のフェーズの準備のコミットの直前まで行わないこと、Bundle は監査の後に作ることを明記した。
- v0.12-draft の L の中身と進み具合。

## 3. 設計の判断

### 3.1 3.10 の形は「括弧の中が `unittest.loader._FailedTest` だけ」で見分ける

3.10 の行は、括弧の前がテストの名前（読み込めなかったモジュールの名前）、括弧の中がクラスの名前だけ。括弧の中がちょうど `unittest.loader._FailedTest` のときに括弧の前の名前を使い、3.11 以降の形（4 要素以上）は RPT-11 のとおり最後の要素を使う。ほかの行の読み方は変えない。

### 3.2 置き場所は Evidence の記録と同じ関数で決める

BDL-5 で、Evidence の記録の置き場所は `resolve_evidence_records_dir` の1つの関数で決めることにした。監査の記録だけが別の決め方をしていた。worktree（`.git` がファイル）では、この関数は `.dev/evidence/` を返す（Bundle もそこを読む）。今の書き方では worktree で `.dev/evidence/records/` に書いていたので、worktree の Bundle にも監査の記録は入っていなかったと思われる。読む側（レポート・`brief`）は古い置き場所も探しているので、そのまま残す（過去の記録を読める）。

### 3.3 記録の退避の時期

コードの修正とは別に、人間の手順として、記録の退避は「次のフェーズの準備のコミットの直前」に行い、Bundle は監査の後に作ることを PLAN に書いた。

## 4. 影響分析

準備のときに、2 つの要件の試しの実装（`learning.py` の正規表現にテストの名前の組を加えて 3.10 の形を見分ける、`orchestrator.py` の2か所を `resolve_evidence_records_dir` にする）を複製に置き、全テストを実行した（Linux、Python 3.10、188 モジュール・1474 件）。ruff・mypy も通った。

- 失敗した既存テスト: なし。監査の記録を読む既存テスト（test_audit6_scope・test_audit7_chunking・test_audit9_failed_audit_record・test_phase91_step1_audit11）は、`.git/nightly_evidence/records/` を先に、なければ `.dev/evidence/records/` を読むので、どちらでも通る。
- 試しの実装での読み取り: 3.10 の形 → `test_foo`、3.11 の形 → `test_bar`、`tests.test_baz...` → `test_baz`、`test_q...` → `test_q`。

### 4.1 指紋

- RPT-13: `src/auto_developer/learning.py`（`_UNITTEST_FAIL_RE`、`_extract_failing_modules_from_log`）。
- AUDIT-12: `src/auto_developer/orchestrator.py`（`run_audit_stage` の成功と失敗の記録の2か所）。

## 5. 決めたこと（人間）

- Phase 98 は AUD-1026 と監査の記録の置き場所だけにし、監査の指摘を台帳に入れることは Phase 99 に分ける（2026-12-02）。
- IDEA-066（既存テストの変更の範囲の機械の検査）は見送る（2026-12-02）。

## 6. 確かめてほしいこと

- worktree での監査の記録の置き場所が `.dev/evidence/records/` から `.dev/evidence/` に変わること（3.2）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 97 の記録を `.git/nightly_evidence/archive/phase97/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json` は残す）。
- ステップ 2 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 98 の準備のコミット）、その後に Bundle の検証。記録の退避は、Phase 99 の準備のコミットの直前に行う。
