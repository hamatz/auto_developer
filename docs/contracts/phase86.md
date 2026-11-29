# 契約書: Phase 86（v0.11.0）— ダッシュボードの時間の表示、小さな修正、テストの並列実行

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 85 完了時点 e184019 に対する分析）
範囲: 人間が、ダッシュボードの時間の表示（IDEA-061・059）、Phase 85 の後の小さな修正（AUD-1014・IDEA-060）に、テストの並列実行（IDEA-058 の最初の一歩）を加えると決めた。
-->

## 1. このフェーズの目的

1. **ダッシュボードが時間の使い方を正しく示すようにする（STAT-14、IDEA-061）。** Phase 85 の各ステップは、時間の約 8 割が検証（毎回約 15 分）で、Maker は 0.3〜7 分、検証の終わりから Checker の判定までは約 1 分だった（イベントの記録から計算）。ガントチャートは逆に、Checker の区間が支配的に見えた。原因は3つ: (1) 10 分を超える間を一律 3 秒に縮めるので、Maker の開始から検証の終わりまで（17〜23 分）が 3 秒になり、約 50 秒の Checker の区間はそのまま描かれる。(2) 縮めた帯がレビューの色で描かれる。(3) 検証のイベントの `duration_sec` がスナップショットに渡らず、検証は終わりの時刻の 0.15 秒の目印だけになる。
2. **再生の時刻の浮動小数点の誤差をなくす（STAT-13、IDEA-059）。** 続くイベントの間が `0.9999999999999982` のように 1 秒を下回り、`tests/test_dx10_demo_teams.py` が時刻の値によって失敗する。Phase 85 では、関係のないステップの検証が2回これで落ち、INV-4 の数え方で止まりうる。
3. **Phase 85 の後の小さな修正（TEAM-42・TEAM-43）。** AUD-1014（空のディレクトリのスキルの写し）と、IDEA-060（チームの検証のログが片付けで消える。ad-team-trial のシナリオ 5 の事前の確認で見つけた）。
4. **検証の待ち時間を縮める最初の一歩（DX-18、IDEA-058）。** 検証の時間の大半は、全テストを1つのプロセスで順に実行していること（macOS で約 15 分）。Linux の4コアの複製で、モジュールごとに別のプロセスで実行すると、順に約 207 秒、4並列で 83 秒、8並列で 97 秒だった（155 モジュールすべて通った）。

## 2. 要件の一覧

| ステップ | ID | 内容 | 種別 |
| --- | --- | --- | --- |
| 1 | STAT-13 | 再生の時刻をミリ秒の整数で持つ | 修正 |
| 2 | STAT-14 | ガントチャートで検証の区間を描き、縮め方と色と内訳を直す | 修正 |
| 3 | TEAM-42 | 空のディレクトリのスキルの写し | 修正 |
| 4 | TEAM-43 | チームの検証のログも `history/` に写す | 修正 |
| 5 | DX-18 | テストのモジュールを並列に実行するスクリプト | 新規 |

## 3. 設計の判断

### 3.1 STAT-13 を STAT-14 の前に

STAT-14 で区間の描き方を変える前に、時刻をミリ秒の整数で持つ形にしておく。STAT-14 の区間の長さ（`duration_sec` から求める始まり）も、ミリ秒の整数で扱える。

### 3.2 縮めるのは「どの区間にも当たらない間」だけ（STAT-14）

区間の中を縮めると、長い区間ほど短く見える（今の誤認の原因）。縮めてよいのは、夜の間の待ちなど、Maker・検証・Checker のどれにも当たらない間だけにする。区間の中を縮めるときは、区間の種類によって縮める割合を変えず、実際の長さを文字で示す。再生の全体が長くなりすぎる場合（1フェーズで数時間）は、再生の速さ（60×）で扱う。

### 3.3 並列の実行は、スクリプトを先に入れ、切り替えは人間が後で行う（DX-18）

- 検証スクリプト（`scripts/verify_local.sh`）は保護ファイルなので、Maker は変えられない。スクリプトを加え、macOS と CI で所要時間と結果を確かめてから、人間が切り替える。
- モジュールごとに別のプロセスにするのは、テストの間で状態（環境変数、作業ディレクトリ、モジュールの読み込み）を共有しないため。Linux の複製での試しでは、並列にして失敗するモジュールはなかった。
- CI の Ubuntu では、Phase 69 で、スレッドを数える `RLIMIT_NPROC` の上限に当たり、サンドボックスのテストが落ちた。並列にすればスレッドの数も増えるので、並列の数を `AUTO_DEV_TEST_JOBS` で下げられるようにする。
- コアの数を超えて並べると遅くなった（4コアで8並列は 97 秒）。既定は CPU の数にする。
- Red-First の確認（対象のテストのファイルだけを、一時クローンで実行する）は変えない。

## 4. 影響分析

### 4.1 STAT-13（ステップ 1）

- **指紋**: `dashboard.py` の `_build_replay_payload`（`replay_t` の足し合わせ、`_MIN_EVENT_GAP_SEC`、`round(replay_t, 3)`）と、再生の画面の JavaScript（`e.t` を使う所）。
- **既存テスト**: `tests/test_dx10_demo_teams.py` の、続くイベントの間を秒の浮動小数点の差で比べている箇所は、`t_ms` で比べるように直してよい。

### 4.2 STAT-14（ステップ 2）

- **指紋**: `dashboard.py` の `_build_replay_payload`（区間の縮め方、`_GAP_THRESHOLD_SEC`・`_COMPRESSED_GAP_SEC`、イベントに渡す項目）と、ガントチャートの JavaScript（`segs` の組み立て、`renderGantt`、縮めた帯の色 `--review-bg`・`--review`、凡例）。
- **既存テスト**: `tests/test_stat2_dashboard.py` の `test_gap_boundary_600_vs_601_labels_and_missing_ts` と、`tests/test_stat10_dashboard_details.py` の `test_gap_markers_include_hover_title_and_overlap_guard` は、Maker の開始から検証の終わりまでの間（区間の中）を縮める前提で `gaps`・`duration` を期待している。新しい縮め方に合わせて直してよい（10 分の境目、ラベルの書き方、ツールチップと重なりの防止を確かめる趣旨は保つ）。

### 4.3 TEAM-42（ステップ 3）

- **指紋**: `manifest.py` の `collect_checker_skill_copies`・`verify_copied_checker_skills_sha256`・`_hash_skill_path`、`cli.py` の `review-input`（`team_skills/` を書く所）。
- **既存テスト**: 変更しない。

### 4.4 TEAM-43（ステップ 4）

- **指紋**: `multi_team.py` の `_preserve_team_history`・`_is_team_history_already_preserved`・`_record_team_history_files`。
- **既存テスト**: `tests/test_team38_history_preservation.py` で、写したファイルの集合を完全な一致で確かめているものは、検証のログを期待に加えてよい。

### 4.5 DX-18（ステップ 5）

- **指紋**: 新しい `scripts/run_tests_parallel.py`。`scripts/verify_local.sh` の `[4/4]`（`"$PYTHON" -m unittest discover -s tests -p "test_*.py"`）は変えない。`mypy src scripts` と `ruff` の対象になる。
- **既存テスト**: 変更しない。

## 5. 決めたこと（2026-11-29、人間）

- Phase 86 は上の5件。テストの並列実行は、スクリプトを加えるところまでとし、検証スクリプトの切り替えはフェーズの後に人間が行う。

## 6. 人間が行うこと

- 準備のコミット: SPEC.md（Phase 85 の要件を 4 章へ移す。5.1 に Phase 86 の要件）、PLAN.md、BACKLOG.md（AUD-1014・IDEA-058 の対応、IDEA-059〜061）、docs/contracts/v0.11-draft.md（6 章）、この契約書。
- 準備のコミットの前に: Phase 85 の Evidence の記録・査読の記録・検証のログを `.git/nightly_evidence/archive/phase85/` に退かせる（済み）。
- ステップ 5 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証。ダッシュボードのガントチャートの確認。macOS での並列実行と今の実行の比較と、通れば `scripts/verify_local.sh` の切り替え（CI の所要時間と結果も確かめる）。
