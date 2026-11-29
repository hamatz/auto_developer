# 契約書: Phase 85（v0.11.0）— 記録と表示の穴を埋める（小さな修正）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 84 完了時点 0b62a8c に対する分析）
範囲: Phase 84 で延期した DX-17 と、Phase 84 の後の確認・ad-team-trial のシナリオ 3・4 で見つかった、記録と表示の穴。人間が「小さな修正を中心とした小さいフェーズ」にすると決めた。
-->

## 1. このフェーズの目的

1. **DX-17 を、置き場所を直して入れ直す（AUD-1013）。** Phase 84 のステップ 6 は、検証のログを `.dev/verify_logs/` に書いたため、`.dev/` を無視していないリポジトリで作業ツリーにファイルが増え、ログが Evidence の作業ツリー（`tree_sha`）とコミットに入ることが分かり（`tests/test_gate9_temp_index.py` が失敗）、隔離して延期した。既存のしくみ（`EvidenceStore`・`MetricsLog`）は、通常のリポジトリでは `.git/nightly_evidence/` に書き、`.dev/` は `.git` がファイルの worktree だけで使う。DX-17 もこれに合わせる。
2. **チームのタスクの経過を、片付けた後も確かめられるようにする（TEAM-38、IDEA-055）。** シナリオ 4 では、core の1回目の査読が REJECT だったが、確認の前に `teams cleanup` が worktree を消していて、その事実がどの記録にも残っていなかった（エージェントの報告で分かった）。
3. **Checker に渡す情報の穴を埋める（TEAM-39・40、IDEA-057・056）。** 機械の担当範囲の検査はチームの計画ファイルを自動で担当範囲に加えるが、Checker には伝わらず、シナリオ 4 の core の Checker は完了の印を範囲の外と見て REJECT した（シナリオ 3 の cli の Checker は範囲の中と見た）。Checker のスキルの文書は、エージェントが渡すかどうかに任されている。
4. **チームの検証の設定を見えるようにする（TEAM-41、IDEA-053）。** シナリオ 3・4 で、core は `warn`、cli は `enforce` で動いたが、`teams status` からは分からなかった。
5. **`REPO_MODIFIED` のメッセージを読みやすくする（GATE-24、IDEA-044）。**

## 2. 要件の一覧

| ステップ | ID | 内容 | 種別 |
| --- | --- | --- | --- |
| 1 | DX-17 | 検証の出力を試行ごとに、Evidence の記録と同じ場所に残す。作業ツリーを変えない | 修正（Phase 84 から延期） |
| 2 | TEAM-38 | チームのイベントの記録と査読の記録・履歴を、統合と片付けのときに本体のジョブの記録に写す | 新規 |
| 3 | TEAM-39 | `team_profile` に、機械が使う担当範囲（計画ファイルを含む）を示す | 新規 |
| 4 | TEAM-40 | `review-input` が、Checker のスキルの写しを `team_skills/` に書く | 新規 |
| 5 | TEAM-41 | `profile` に、チームが使う検証スクリプト・Red-First の設定・制限時間を示す | 新規 |
| 6 | GATE-24 | `REPO_MODIFIED` の `reason_detail` を、変わったパスと変わり方だけにする | 修正 |

## 3. 設計の判断

### 3.1 ログの置き場所は Evidence と同じ（DX-17）

`EvidenceStore` の `evidence_dir`（通常のリポジトリでは `.git/nightly_evidence/`、`.git` がファイルの worktree では `.dev/evidence/`）の下の `verify_logs/` に書く。`.git` の下は作業ツリーではないので、`git status` にも `tree_sha` にも入らない。チームの worktree の `.dev/` は、本体の `.gitignore`（`teams prepare` の前提）で無視されている前提を、Evidence と同じく引き継ぐ。フェーズの準備で Evidence と査読の記録を `archive/phaseNN/` に退かせるときは、`verify_logs/` も一緒に退かせる。

### 3.2 経過の記録は Bundle の外に写す（TEAM-38）

チームの Evidence Bundle の形式（`bundle_manifest.json`、REL-1 の形式の版）を変えずに済むよう、本体の `.dev/integration_jobs/<job_id>/history/<team_id>/` に写す。このディレクトリはジョブの記録（`job.json`）と同じ場所にあり、`teams cleanup` の後も残る（今も `job.json` と `evidence/<team>.zip` は残っている）。写したファイルの SHA-256 を `job.json` に残し、後から書き換えられていないかを確かめられるようにする。

### 3.3 担当範囲は「機械が使うもの」を示す（TEAM-39）

`teams.json` の `owns` ではなく、BoundaryGuard が使う担当範囲（`TeamContext.owns_patterns`。計画ファイルを自動で加えたもの）を示す。Checker の判断の根拠と、機械の検査の根拠を揃えるため。

### 3.4 スキルの写しは中身を確かめる（TEAM-40）

`team_skills/` に写したファイルが、`team_profile.json` の `sha256`（TEAM-36）と一致することを、`review-input` が確かめる。Checker が読む文書と、記録に残る SHA-256 が同じものであることを保証するため。

### 3.5 表示は読めなくても止めない（TEAM-41）

チームの検証スクリプトの設定の行が読めない場合でも、`teams status` を誤りにしない（状態を見るコマンドが、設定の誤りで使えなくなるのを避ける）。誤りは `verify-step` が今までどおり `CONFIG ERROR` で止める。

## 4. 影響分析

### 4.1 DX-17（ステップ 1）

- **指紋**: `cli.py` の `verify-step`（`verifier.run_verification` の呼び出しと、その後の `tree_sha` の計算・Evidence の発行）、`evidence.py` の `EvidenceStore.__init__`（`evidence_dir` の決め方）と `resolve_evidence_records_dir`。Phase 84 の隔離ブランチ `quarantine/6-1795884650` の `_write_verify_attempt_log` と、スナップショット `.dev/quarantines/snapshot_task_6_1795884650.tar.gz` の `tests/test_dx17_verify_logs.py`（置き場所を変えれば使える）。
- **既存テスト**: 変更しない。`tests/test_gate9_temp_index.py` がそのまま通ること（Phase 84 で、この要件の誤りを捕まえたテスト）。

### 4.2 TEAM-38（ステップ 2）

- **指紋**: `multi_team.py` の `preserve_team_bundles`、`_check_cleanup_preconditions` と `teams cleanup` の worktree の削除、ジョブの記録（`job.json`）の書き込み。チームの worktree の `.dev/metrics/events.jsonl`（`metrics.py`）と `.dev/evidence/reviews/`（`evidence.py`）。
- **既存テスト**: `job.json` の各チームの項目の集合を完全な一致で確かめているテストは、`history_files` を期待に加えてよい。

### 4.3 TEAM-39（ステップ 3）

- **指紋**: `manifest.py` の `resolve_team_context` の `effective_owns`、`build_team_profile_payload`。スキル `/nightly-run`。
- **既存テスト**: 変更しない（`team_profile` は項目ごとに確かめられていて、項目を足しても壊れない。`profile["maker"]` の完全な一致には触れない）。

### 4.4 TEAM-40（ステップ 4）

- **指紋**: `cli.py` の `review-input`（`team_review_docs` を書いている所）、`manifest.py` の `_enrich_skills_with_sha256`。スキル `/nightly-run`。
- **既存テスト**: 変更しない（`path` のあるスキルがないチームでは出力の形が変わらない）。

### 4.5 TEAM-41（ステップ 5）

- **指紋**: `multi_team.py` の `teams status`・`teams prepare` の `profile` の出力（`team.to_profile_dict()`）、`verifier.py` の `resolve_red_first_mode`・`resolve_verify_timeout`。
- **既存テスト**: `profile` の項目の集合を完全な一致で確かめているテストは、`verification` を期待に加えてよい。

### 4.6 GATE-24（ステップ 6）

- **指紋**: `verifier.py` の `_compare_repo_snapshots` の結果の整形。
- **既存テスト**: 変更しない（`tests/test_gate20_red_first_clone.py` は、`reason_detail` に変わったパスが含まれることを確かめている。パスは残る）。

## 5. 決めたこと（2026-11-29、人間）

- Phase 85 は、記録と表示の穴を埋める小さなフェーズにする（上の6件）。
- `verify-step` の待ち時間の短縮（IDEA-058）は、規模が大きいので入れない。まず DX-17 の試行ごとのログで、制限時間を超えて通った理由を調べる。

## 6. 人間が行うこと

- 準備のコミット: SPEC.md（Phase 84 の要件を 4 章へ移す。5.1 に Phase 85 の要件）、PLAN.md、BACKLOG.md（AUD-1013・IDEA-044・045・053 の対応、IDEA-055〜058）、docs/contracts/v0.11-draft.md（6 章）、この契約書。
- 準備のコミットの前に: Phase 84 の Evidence の記録と査読の記録を `.git/nightly_evidence/archive/phase84/` に退かせる（済み）。
- ステップ 6 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証。このリポジトリの検証のログが試行ごとに残っていること。ad-team-trial で1回 `/nightly-run` を実行し、片付けの後にチームのタスクの経過が読めること、`teams status --json` に `verification` が出ること、cli の Checker に `team_skills/` が渡ることを確かめる。
