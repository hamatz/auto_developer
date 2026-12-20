# PLAN.md

<!--
現在のタスク進捗と次の一手。会話ログではなく、ここに状態を残す。
実装エージェントは1回に1ステップだけを担当し、終わったらチェックを付けてコミットする。
セッションが切れても、SPEC.md・このファイル・git の履歴を読めば作業を再開できる状態に保つ。
前のフェーズの PLAN は git の履歴で参照する（Phase 119 は ddba32b 時点の PLAN.md）。
-->

## 現在の目標
- Phase 120: Lite モード（初回確認つきの 2 段階安全モード）（SPEC.md 5.1: INTAKE-9・LAND-8・RPT-23・PLUG-7）。
  - 3 段構え（Phase 120 Lite モード → Phase 121 ランナー非依存 Red-First → Phase 122 Day-2 受付）の第 1 段。
  - API キーがない環境でも、利用者の初回確認と保護ファイル `# auto-dev: checker=optional` の 2 重の守りのもとで、Lite モード（別 AI 査読なし、Red-First・自動検証・保護ファイル・2 回失敗時の隔離は有効）で受付〜着地まで完走できるようにする。API キーを置けば自動で Full モードへ昇格する。
  - 要件ごとの影響分析と設計の判断は docs/contracts/phase120.md を参照する。
- 主な使い方は、エージェントが auto-dev を呼ぶ経路。このフェーズでも、今までどおりの手順（下の作業手順）で開発する。
- このリポジトリの Red-First の確認は `enforce`（Phase 83 から）。検証スクリプトは、テストを `scripts/run_tests_parallel.py` で並列に実行する。
- スコープ外: ランナー非依存 Red-First（Phase 121）、Day-2 受付（Phase 122）、他社 API プロバイダ対応、旧コード削減（v0.12 の工場・表示系）。

## 作業手順（Phase 120・LESSONS.md に基づく）
- 各行の印: 【機械】はツールが守る（破れば止まる・拒否される）。【手順】はエージェントが読んで守る。【手順】の行を、フェーズごとに機械に移して減らしていく（v0.11-draft の 2.2）。
- 【機械: INV-6】 Maker と Checker は別系統のモデルにする（`commit-step` が終了コード 4 で強制する）。使うモデルを変えたときは、この節と「記録」に書く。
  - Maker: `gemini-4-hydrogen-medium`
  - Checker: `claude-sonnet-5-5`（Anthropic API 利用。環境変数 `ANTHROPIC_API_KEY` を利用）
- 【手順（委任先の系統の検査は、commit-step が機械で行う）】 Maker は、別のモデル（サブエージェントなど）にコードやテストを書かせない。書かせた場合は、`record-review` と `commit-step` に `--maker-delegate-model <モデル>` で申告する（TEAM-34。Checker と同じ系統の委任先は終了コード 4 で拒否される）。
- 【機械: GATE-16・GATE-17】 **Red-First の確認**: 題名に `Red-First` か `Red:` を含むステップでは、`verify-step` が、そのステップで変えたテストがチェックポイントのコードでは失敗し、今のコードでは通ることを、一時クローンの中で確かめる。このリポジトリは `enforce` なので、確かめられなければ `RED_FIRST_NOT_CONFIRMED:` で検証の失敗になる（INV-4 の回数に数える）。結果は `red_first.json` のファイルごとの理由を見て、テストが本当にチェックポイントで失敗しないなら、テストを直す。
- 【機械: DX-13】 **検証の制限時間**: 検証スクリプトの先頭の行（`# auto-dev: verify-timeout=1200`）で決まる（DX-13）。`auto-dev verify-step --checkpoint <SHA> --task-id <n>` でよい。打ち切られた場合は、出力の案内に従う。
- 【機械: GATE-5】 **Checker の完了の通知だけでは、次に進まない。** Checker のプロセスが終わり、出力ファイルから判定が1つに決まること（GATE-5 の判定の読み取りの規則）を確かめてから記録する。
- 【手順（来歴の照合は、record-review が機械で行う。GATE-35・GATE-37）】 **Checker は `scripts/checker_client.py` で呼ぶ**（Phase 106 から）: `python scripts/checker_client.py --model claude-sonnet-5-5 --spec-file .dev/checker/p120_task<n>/spec_excerpt.md --diff-file .dev/checker/p120_task<n>/diff.patch --extra-file .dev/checker/p120_task<n>/red_first.json --extra-file .dev/checker/p120_task<n>/invariants.md --out .dev/checker/review_p120_task<n>.txt`（`red_first.json`・`invariants.md` がなければ、その `--extra-file` を付けない。振る舞いを保つステップでは `--extra-file .dev/checker/p120_task<n>/refactor.json` も付ける。やり直したときは出力の名前に `_v2` などを付ける）。依頼の文は PROMPTS.md の Checker のプロンプト（判定行・`NOTE:`・`REPRODUCE:` の書き方を含む）で、`max_tokens` は 16384。クライアントが出力の横に `.usage.json` を書き、`record-review` がそれを照らし合わせて `checker_provenance` を `VERIFIED` にする。食い違い（終了コード 4）やクライアントの誤り（鍵がない、API の誤り）のときは、ほかの方法で Checker を呼ばずに、止まって報告する。
- 【手順】 **Lite モードのテスト**では、`HOME` を一時ディレクトリに差し替え、環境変数 `ANTHROPIC_API_KEY` を外す（人間の Mac の `~/.config/auto-developer/.env` を読ませない）。
- 【手順】 **`commit-step --checker-mode lite` のテスト**では、`checker=optional` がないリポジトリ・作業ツリーだけ改ざんしたケース・チーム worktree のすべてが終了コード 4（`CHECKER_POLICY_VIOLATION`）で拒否されることを確かめる。
- 【手順】 **`ad-intake/SKILL.md` には禁止語（`APPROVED`・`REJECTED`・`<plugin-root>`）を書かない**（`tests/test_plug6_intake_skill.py`）。
- 【手順】 **人間のホームに触れるテスト**（`build_plugin.py --install`、smoke の鍵の場所、守りのフックの鍵のファイル、着地の `NO_API_KEY`）は、`HOME` を一時ディレクトリに差し替え、環境変数 `ANTHROPIC_API_KEY` を外して書く（人間の Mac には `~/.config/auto-developer/.env` があり、`~/.gemini/config/plugins/` に本物を作ってはいけない）。Checker の呼び出しは `auto_developer.land` の名前（`run_checker`）を差し替える（DX-22）。
- 【手順】 **受付の査読のテストは、API の呼び出しを `auto_developer.intake` の名前（`call_anthropic_messages`）で差し替える（DX-22）。** `intake start` のテストは一時ディレクトリの中で、Git のリポジトリでない場所と、ある場所（そのサブフォルダを含む）の両方で書く。
- 【手順】 **設計書を使うテストは、テストの中で小さな設計書を書く。** 実在のプロダクトの設計書をリポジトリ（`tests/fixtures/` を含む）に置かない。下書きの見分けのテストには、`design_draft.md` という名前と、`Status` が `Draft` の書き方（表・箇条書き・`Status: Draft`）の両方を使い、最終の設計書（`Status` が `Proposed`・`In Review`・`Approved`、末尾に `*Drafted with EGM*`）を下書きと見なさないことも確かめる。
- 【手順】 **採用のテストは、一時ディレクトリの中の Git のリポジトリで書く**。コミットの作者は環境変数（`GIT_AUTHOR_NAME` など）で与え、人間の Git の設定に頼らない。査読は `auto_developer.intake` の `call_anthropic_messages` を差し替えて記録を作る（採用の条件は、本物の査読の記録の形で確かめる）。
- 【手順】 **守りのフックのテスト**は、`plugin/scripts/guard.py` を子のプロセスで動かし、`HOME` と `TMPDIR` を一時ディレクトリに差し替える（PLUG-2 のテストと同じ）。`force_ask` は `intake approve` だけに出ることと、受付の記録以外（brief.md・draft/）への書き込みは `allow` のままであることも確かめる。
- 【手順】 **SKILL.md の型のテスト**は、SKILL.md から型を読み出して埋め、一時ディレクトリの受付で `intake check` を動かす（型の文をテストに書き写さない。写すと、スキルの文と検査のずれを見逃す）。
- 【手順】 **採用のやり直しのテスト**は、1 回目のコミットを失敗させるのに、環境変数の Git の作者を空にする（`GIT_AUTHOR_NAME` などを空の文字にする）。人間の Git の設定を変えない。
- 【手順】 **組み立てたプラグインのテスト**は、組み立てを一時ディレクトリに出し（`--out`）、`scripts/auto_dev.py` を `auto_developer` の入っていない状態で動かす（子のプロセスの環境から `PYTHONPATH` を外す。開発用に入れた auto-dev ではなく、同梱の `lib` が使われることを、`land` の出力の `gate_sha256` が組み立ての出力のものと一致することで確かめる）。
- 【機械: GATE-27・GATE-28】 **振る舞いを保つステップ**: 題名に `Refactor:` を含むステップでは（このフェーズにはない。ステップ 1 は処理を移すが、`scripts/checker_client.py` の中身が変わり新しいモジュールを足すので Red-First のステップにする）、`verify-step` が検証スクリプトの前に、テストのファイルの追加・削除・意味の変更、`.py` でないファイル（PLAN.md と LESSONS.md を除く）の変更を `REFACTOR_CHECK_FAILED:` で止める。テストで変えてよいのは、製品のモジュールをどこから引くか（import と、差し替え先のモジュールの部分）だけ（GATE-29）。`review-input` の出力の `refactor.json` を Checker に渡す。
- 【機械: DX-22】 テストの `mock.patch` の差し替え先は、処理を移した先のモジュールに向け直す。`python scripts/check_patch_targets.py` が `NOT_LOOKED_UP` を出したら、その差し替え先を直す（全テストの中でも確かめる）。
- 【手順】 **設計の指針**: 新しいモジュール・クラス・関数を書くとき、大きな関数に書き足すときは、`skills/agent-friendly-python/SKILL.md` に従う（入口を薄く保つ、分岐はすべての道で値を返す、環境ごとの処理は関数に分ける、テストの差し替えは名前を引く場所に向ける、など）。Checker には、このスキルの最後のチェックリストでも差分を見るよう求める。指針から外れる書き方が要るときは、理由を「止まっていること・判断待ち」に書く。
- 【機械: GATE-13・GATE-31】 Checker への入力は、要約・再構成しない。SPEC の節は `review-input` が書く `spec_excerpt.md`（5.1 の全体）をそのまま渡す（`record-review` が、それか SPEC.md の全体でなければ拒む）。
  1. SPEC の該当節: 下の 2 の `review-input` が出力先に書く `spec_excerpt.md`（Checker と `record-review` の `--spec-file` に、変えずに渡す）。
  2. 差分: `auto-dev review-input --task-id <n> --out-dir .dev/checker/p120_task<n>`（やり直したときは `_v2` などを付ける）
  3. Checker の出力: `scripts/checker_client.py` の `--out` で `.dev/checker/review_p120_task<n>.txt` に書く（やり直したときは `_v2` などを付け、上書きしない）。
- 【手順】 verify-step の前に `git status --porcelain` を確認し、意図しないファイルがないことを確かめる。実験は `mktemp -d` の中で行う。
- 【機械: DX-9】 `--checkpoint` にはコミットの SHA を渡す（`git rev-parse HEAD`）。
- 【機械: GATE-13（同じ入力で Checker を2回実行しないことだけは手順）】 査読記録の順序（**この順番を崩さない**）:
  1. `auto-dev verify-step --checkpoint <SHA> --task-id <n>`
  2. 検証が通った後に、`review-input` で差分を作る。**検証の後に作業ツリーを変えたら、1 からやり直す。** 検証の前に `review-input` や Checker を実行しない（Phase 73 のタスク 5 では、検証の前に査読を行い、その出力を記録しなかった）。
  3. Checker の査読。**1回の verify-step に対して、Checker は1回だけ実行する。** 出力が途中で切れて判定が読み取れない場合だけ、その出力ファイルを残したまま（上書きしない）、1回だけ実行し直してよい。そのことを「記録」に書く。
  4. Checker の出力は、判定が APPROVE でも REJECT でも、判定が読み取れなくても、必ず `auto-dev record-review --task-id <n> --checker-output <出力> --diff-file <diff.patch> --spec-file <spec の切り出し> --maker-model <maker> --checker-model <checker> --reason "<理由>"` に渡す（判定が読み取れない場合は終了コード 4 になり、それも履歴に残る）。記録しない Checker の出力を作らない。
  5. REJECT なら commit-step を呼ばず、手直しして 1 からやり直す。
  6. APPROVE なら `auto-dev commit-step --task-id <n> --checkpoint <SHA> --maker-model <maker> --checker-model <checker> --checker-reason "<reason>"`
  7. commit-step が終了コード 3 で拒否されたら、verify-step からやり直す。再検証した後も、査読と record-review をやり直す。
  8. commit-step が終了コード 4 で拒否されたら、原因を「止まっていること・判断待ち」に書いて止まる。引数を変えて再実行しない。
- 【機械: GATE-15】 同じタスクで、検証の失敗（`verify-step` の失敗）と査読の不承認（REJECT、または実行し直しても判定が読み取れない）を合わせて、2回続けて失敗したら、INV-4 に従って隔離して止まる。たとえば「REJECT → 手直し → 検証の失敗」も2回続けての失敗に数える（Phase 77 のステップ 2 では、これを数えずに3回目の検証に進んだ）。
- 【手順】 隔離したときは、`rollback-step` の案内（RCV-6・RCV-7）に従い、隔離ブランチの差分だけでなく、スナップショットにだけある新しいファイルと、Git のオブジェクトとして残したファイル（取り出し方つき）も報告に書く。
- 【手順（ステップの途中の変更は、commit-step が検知する）】 人間の承認を PLAN.md に記録するコミットは、`git commit -m "docs(plan): ..." -- PLAN.md` の形にする。**ステップの途中（verify-step の後、commit-step の前）には PLAN.md を変えない**（Evidence の Tree SHA と合わなくなる）。
- 【機械: DX-4】 CLI の引数を変えるステップでは、同じステップで `python scripts/gen_cli_reference.py` を実行して `docs/cli.md` を作り直す（DX-4 のテストが一致を確かめる）。
- 【手順】 コミットした後に欠陥が見つかった場合は、`git reset` などで正規の経路の外から巻き戻さない。「止まっていること・判断待ち」に書いて止まり、修正は新しいステップとして行う。
- 【手順】 テストを書く途中で製品の欠陥に気づいた場合（Red-First の確認が、正しいテストを誤って判定したと思われる場合を含む）は、テスト側で回避しない。「止まっていること・判断待ち」に書いて止まる（AGENTS.md Rule 4）。
- 【手順】 「既存テスト変更の理由」に書いていない既存テストが失敗した場合は、変更せずに止まって報告する。
- 【手順】 E2E テストで作る一時リポジトリ・worktree は、必ず `tempfile` の中に作る。
- 【機械: GATE-21（GATE-21 の静的なテスト）】 テストの書き方の3つの規則: `git init` には必ず `-b <ブランチ名>` を付ける。Python 3.10 にないモジュール（`tomllib` など）は、`ImportError` を捕まえる `try` の中でだけ読み込む（CI は 3.10 と 3.12 で動く）。秘密鍵などに見える目印（`-----BEGIN PRIVATE KEY-----` など）は、1つの文字列にそのまま書かず、実行時に組み立てる（CI の gitleaks が本物の秘密として検知する）。
- 【手順】 サブプロセスを起動するテストでは、`PYTHONDONTWRITEBYTECODE` と `PYTHONPYCACHEPREFIX` を環境から外して実行する。
- 【機械: REL-4】 `sys.platform` で分岐する処理を書くときは、分岐の前で変数の型を宣言する。
- 【手順】 各ステップの検証は手元の macOS で行う。Linux での確認は人間が行う。
- 【機械: INV-1】 SPEC.md はフェーズの途中で変えない。SPEC にあいまいさや矛盾を見つけたら、止まって報告する。
- 【手順】 Bundle を生成した後に、SPEC.md や追跡ファイルを変更しない。
- 【手順】 各ステップは `auto-dev pre-flight` で始める（`task_start` のイベントが書かれ、ダッシュボードの時系列に Maker の開始が出る。Phase 76 のステップ 2〜5 では呼ばれていなかった）。

## 既存テスト変更の理由 (AGENTS.md Rule 2 に準拠)
<!-- docs/contracts/phase120.md の 4 章の影響分析から作成。ここに書いていない既存テストは変更しない。 -->
- 既存テストは変更しない（`tests/immunity/` を含む）。
  - `tests/immunity/test_immunity_checker_policy.py` は既定の `--checker-mode full` を維持するため影響なし。
  - `tests/test_plug6_intake_skill.py` は `ad-intake/SKILL.md` の型・必須トークン・禁止語を維持すること。
  - `tests/test_plug4_intake_plugin.py`・`tests/test_plug5_guard_order.py` は `guard.py` の判定順を維持すること。
  - `tests/test_rpt20_land_report.py`・`tests/test_rpt22_land_report_intake.py` は 0 件時の文字出力を変えないため影響なし。
  - `tests/test_rpt22_land_report_intake.py`（`test_no_intake_events_returns_zero_intake_and_omits_text_line`）: 人間承認（2026-12-20）。`report["intake"]` の辞書完全一致を検査しているため、`RPT-23` で追加する `"adopted_lite": 0` の 1 行を期待辞書へ追加する。
  - CLI 引数を変えるステップ（1・2）では `python scripts/gen_cli_reference.py` で `docs/cli.md` を作り直す（DX-4）。
- 失敗した既存テストがあれば、変えずに止まって報告する。
- `tests/fixtures/checker_eval/` と `tests/fixtures/checker_notes/` の下は変えない（評価の集まり）。
- 免疫テスト（`tests/immunity/**`）は変更しない。

## ステップ
- [x] 1. 受付の Lite モード承認・採用・/goal 指示書を足す（Red: intake approve --mode lite が存在しない）（INTAKE-9）
- [x] 2. 保護設定に基づく着地の Lite モードを足す（Red: checker=optional でも API キーなしで NO_API_KEY になる）（LAND-8）
- [x] 3. land report に Lite モードの件数を出す（Red: land report の JSON に lite_commits と adopted_lite がない）（RPT-23）
- [x] 4. プラグインの守りとスキルを Lite モードに対応させる（Red: guard.py の force_ask 理由に Lite モードの案内がない）（PLUG-7）


## 止まっていること・判断待ち
- なし。

## 人間が行うこと（Maker は実行しない）
- [ ] Phase 119 の記録を `.git/nightly_evidence/archive/phase119/` へ退避する（守りのフックが `.git/nightly_evidence` への書き込みを止めるため人間が実行）。
- [ ] Phase 120 の準備コミット: SPEC.md（Phase 119 の要件を 4 章へ: PLUG-5・6 は 4.15、INTAKE-8 は 4.16。INV-12 更新。5.1 に INTAKE-9・LAND-8・RPT-23・PLUG-7）、PLAN.md、docs/contracts/phase120.md、docs/contracts/v0.13-draft.md。
- [ ] ステップ 4 の完了後:
  - Linux で、全テストを `AUTO_DEV_REQUIRE_SANDBOX=1` 付きで実行する（鍵のない環境）。CI（macOS・Ubuntu × Python 3.10・3.12、gitleaks）が通ることを確かめる。
  - 査読の記録と Checker の出力ファイルを突き合わせ、記録されていない出力が0件であることを確かめる。`checker_provenance` が `VERIFIED` であることを確かめる。
  - 独立監査は `--audit-baseline <Phase 120 の準備のコミット>` で行う。その後に Bundle を作り、`verify-bundle` が VERIFIED になることを確かめる。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
  - App での試し: プラグインを `--name auto-developer-next` で組み立てて置き、キーなし環境で Lite モードの `ad-intake` → `/goal` を通す（題材は人間が選ぶ）。

## 記録
- 2026-12-20: Phase 120（Lite モード: 初回確認つきの 2 段階安全モード）の準備。Phase 119（ddba32b）は 3 ステップとも完了し、独立監査 SUCCESS・指摘 0（Auditor `claude-opus-5-5`、`msg_011ChyVwQoGDMViW3so2oMcj`、Bundle `.dev/bundles/bundle_job-1797154625.zip`）。同日、製品の方向を「壊れないアプリ開発のオートマ車」に据え、`security_radar` をテストベッドに Phase 120（Lite モード）→ Phase 121（ランナー非依存 Red-First）→ Phase 122（Day-2 受付）の 3 段構えで進める方針を決定。Phase 119 の記録の退避は守りのフックで停止したため、「人間が行うこと」に記載。
- 2026-12-13: Phase 119（受付の守りの順と、スキルの型）の準備。Phase 118 はステップ 1 が 1 回 REJECT（コミットを書いたものだけに絞っていなかった）の後に APPROVE、ほかは 1 回で通過、来歴 VERIFIED。監査の指摘 AUD-1036（real、このフェーズのステップ 1）。準備の試しの実装で、既存テストの変更なし、全テスト 1700 件が通った。
- 2026-12-13: Phase 118（受付の採用とプラグインへの組み込み）の準備。Phase 117 は3ステップとも1回で通り、来歴 VERIFIED、監査の指摘 0。人間の設計書（security_intelligence_radar.md）で `intake start --design` が節 59・追記 5 を記録し、design_draft.md を拒んだ。準備の試しの実装で、既存テストの変更なし、全テスト 1696 件が通った。
- 2026-12-13: Phase 117（最終の設計書から始める受付）の準備。Phase 116 は3ステップとも1回で通り、来歴 VERIFIED。監査の指摘は AUD-1034・AUD-1035（どちらも real、このフェーズのステップ 1 で直す）。人間の指摘（2026-12-12〜13）: 受付の売りは仕様をやり切った後の追加要望の厳密さ。Spec Compiler は EGM の出力を入力にする前提だった。`design_draft.md` は第 1 生成物で入力にしない。準備の試しの実装で、既存テストの変更なし、全テスト 1693 件が通った。
- 2026-12-12: Phase 116（受付の中核）の準備。Phase 114 は3ステップとも1回で通り、来歴 VERIFIED、監査の指摘 0。Phase 115（工場の外、受付の試し、7d314e6）で、App の受付（質問 → 承認 → 査読の質問 → 承認し直し → 査読 → 採用）から `/goal` で 19 ステップのアプリまで作れた（約 20 分、$0.63。承認のとき App が確認を出した。アプリはブラウザで動いた）。準備の試しの実装で、既存テストの変更なし、全テスト 1652 件が通った。
- 2026-12-09: Phase 114（着地と集計の手直し）の準備。Phase 113 は4ステップとも1回で通り、来歴 VERIFIED、監査の指摘 0。確認で、鍵のない環境で落ちるテスト（工場の外で直した、60aa796）と、GATE-40 の規則が本当の指摘を確認の行にした1件を見つけた。Phase 112 の記録の退避が抜けていた（Bundle などから `archive/phase112/` を組み立て直した）。記録の退避は今後 Claude が行う（人間）。準備の試しの実装で、既存テストの変更は RPT-21 の1件（資料のモデル名だけ）、全テスト 1641 件が通った。
- 2026-12-09: Phase 113（着地の記録を集計する）の準備。Phase 112 は4ステップとも1回で通り、来歴 VERIFIED。監査の指摘 AUD-1033（real。複製で再現: `--out . --force` で複製が消えた）。App で、組み立てたプラグインだけ（pip install なし）で `/goal` の3ステップが回った（71 秒）。NOTE の確認の行は、記録の NOTE 81 行に Claude が正解を付けて規則を決めた（確認の行 29 のうち 23 を捕まえ、指摘を確認の行にしたのは 0）。準備の試しの実装で、既存テストの変更なし、全テスト 1622 件が通った。
- 2026-12-08: Phase 112（プラグインを組み立てる）の準備。Phase 111 は3ステップとも1回で通り、来歴 VERIFIED、NOTE に確認の行なし。監査の指摘 AUD-1032（real、潜在的）。App の `/goal` で `auto-dev land` だけで電卓の3ステップが回った（115 秒）。準備の試しの実装で、同梱の `lib` だけ（auto-dev の入っていない Python）で着地できた。既存テストの変更なし、全テスト 1607 件が通った。
- 2026-12-08: Phase 111（着地を `auto-dev` のコマンドにする）の準備。v0.13 は刷新の版（人間、2026-12-07）。Phase 109・110 は工場の外の試し（1816b92・431e8aa）: App のプラグインとして、異系統の Checker（来歴 VERIFIED）と着地の関門が `/goal` の中で働き、グローバルの置き場所でフックが関門の書き換えを拒否した。準備の試しの実装で、既存テストの変更は LAND-1 の2件（読む先のパスだけ）、全テスト 1584 件が通った。
- 2026-12-07: Phase 108（v0.12.0 のリリース）の準備。Phase 107 は2ステップとも1回で通り、監査は指摘0件、来歴 VERIFIED で invariants.md も渡った。ad-team-trial の元の差分の試しで、IDEA-054 の「見落とし」は SPEC の食い違いと分かり、区切った。IDEA-051 は v0.13 へ（人間）。リリースノート・CHANGELOG・README の追記を準備で書いた。
- 2026-12-06: Phase 107（不変条件を Checker に渡す）の準備。Phase 106 は1回で通り、監査は指摘0件。Checker の来歴が初めて VERIFIED になった（checker_client で呼んだ）。T・S の残りは IDEA-054 を先に（人間）。1段目は不変条件の節を Checker に渡し、2段目（Phase 108 の予定）で機械で守れるものを機械で守る。
- 2026-12-06: Phase 106（応答のモデルの系統の照合と、来歴のある査読への切り替え）の準備。Phase 105 は完走（ステップ 1 で一度止まり、ステップ 2 の検証が1回落ちた。どちらも準備の試しの漏れ）。監査の指摘 AUD-1031（本物）。作業手順で、Checker を `scripts/checker_client.py` で呼ぶように切り替えた。Checker への追加の頼みごと（例外・異常系・境界値を確かめる、後のステップの予定を理由にしない、振る舞いを保つステップのブロックの比べ方）の【手順】の行は、依頼の文を PROMPTS.md の Checker のプロンプトに一本化するため外した。
- 2026-12-06: Phase 105（Checker の来歴）の準備。Phase 104 は4ステップとも1回で通り、監査は指摘0件。E はここで区切り、T・S に進む（人間が 2 = IDEA-063 の関連から選んだ）。GATE-33 の後の査読の NOTE は、確認の行がなくなり問題の指摘だけになった（件数はまだ少ない）。
- 2026-12-06: Phase 104（評価と監査で見つかったものの修正）の準備。Phase 103 は3ステップとも1回で通った。ステップ 2 の Checker の NOTE が、後の監査の AUD-1030 と同じ欠陥を先に記録していた。NOTE つきの指示での評価: 見つけた 15/22、記録した 2、気づいたが承認 0、承認済みへの REJECT 0（見つけたか記録した 77%）。E はここで区切る（評価の費用は計 8.79 ドル）。NOTE を問題だけに絞る効果は、実際のフェーズの NOTE の行数で見る（人間、2026-12-06）。
- 2026-12-04: Phase 103（止めない指摘を記録する）の準備。Phase 102 は3ステップとも1回で通り、監査は指摘0件。その後の Checker の評価: Opus 5.5（見つけた 17/22、費用 2.2 倍）、決めごとを3行足した指示（見逃し 0 だが承認済み 13 件のうち 8 件を REJECT）、Freehand 風の指示（承認済みへの REJECT 0 だが、気づいたが承認 4・見逃し 4）。どの指示でも Checker は多くに気づいており、違うのは止める基準だけ。評価の費用は計 7.66 ドル。
- 2026-12-03: Phase 102（Checker の評価の道具の手直し）の準備。Phase 101 は2ステップとも1回で通り、Bundle は VERIFIED。監査の指摘 AUD-1028（本物）・AUD-1029（誤検知。POSIX の subprocess.run は時間切れの後 communicate() をやり直さない）。Checker の評価の1回目: 欠陥の検出 70%（仕様の違反 100%、テストで落ちない欠陥 72%、もともと欠陥 0%）、誤った REJECT 1/26、2.48 ドル。
- 2026-12-02: Phase 101（Checker を呼ぶクライアントと、Checker の評価のコマンド）の準備。Phase 100 は3ステップとも1回で通り、監査は指摘0件、Bundle は VERIFIED。L（Phase 96〜100）はここで区切り、E に進む。評価の集まり（35 件: 欠陥なし 13、もともと欠陥があった 3（AUD-1025・1026・1027）、欠陥を入れた 19）は、Phase 93〜100 の実際の査読の入力から Claude が作った。
- 2026-12-02: Phase 100（読むだけの処理の読み込み、監査の依頼の置き換え、見送った案の扱い）の準備。Phase 99 は3ステップとも1回で通り、Bundle は VERIFIED。監査の指摘 AUD-1027（P2、本物）。過去の指摘 23 件に判定を記録し（本物 20・誤検知 3）、`/nightly-learn` で監査の指摘を材料にした最初の案が出た。そこから3つを選んだ。準備の書き漏らし（AUD-1018・1025・1026）は、準備の側の手順（影響分析で形式の違いを確かめる）で受ける。
- 2026-12-02: Phase 99（独立監査の指摘と人間の判定を、失敗の台帳に入れる）の準備。Phase 98 は2ステップとも1回で通り、監査は指摘0件、Bundle は VERIFIED。判定の置き場所は、指摘の記録（AuditStore が不変として扱う）を変えない別のファイル `.dev/audit/verdicts.jsonl` にした（人間が b 案「判定を書くコマンド」を選んだ）。
- 2026-12-02: Phase 98（Python 3.10 の読み込みの失敗の行と、監査の記録の置き場所）の準備。Phase 97 は2ステップとも1回で通った。監査の指摘 AUD-1026（P2、本物）は準備の側の漏れ（RPT-11 に Python 3.11 以降の形だけを書いた）。完了後に記録を早く退かせたため、監査の記録が `.dev/evidence/records/` に書かれ、Bundle が INTEGRITY_ONLY になった（記録を戻して VERIFIED）。`/nightly-learn` の2回目で、Phase 89 以降の欠陥は主に独立監査で見つかり、台帳がそれを集めていないと分かった（Phase 99 で IDEA-067）。
- 2026-12-02: Phase 97（台帳の精度と、解決済みの失敗の扱い）の準備。Phase 96 は2ステップとも1回で通った。監査の指摘は AUD-1024（P1、誤検知。通常のリポジトリのイベントは `.git/nightly_evidence/events.jsonl` で、書く側の metrics.py と同じ分け方。PLAN から消した）と AUD-1025（P2、本物。このフェーズの RPT-11 で直す）。`/nightly-learn` の1回目は決まりを守ったが、案の多くは古い失敗か、対策がすでにあるものだった。その前に、PLAN.md・LESSONS.md・BACKLOG.md を棚卸しした（abfb6fc）。
- 2026-12-01: Phase 96（失敗の台帳と、規則の案を出すスキル）の準備。Phase 95 は1回で通り、Checker に 5.1 の全体が渡るようになった（GATE-31）。G の検証の待ち時間は、Mac での計測で原因が分かり（`/usr/bin/git` の中継、新しい実行ファイルの初回の検査）、コードを変えずに README の設定で終えた（全テストが 193 → 119 秒）。L の材料は、REJECT 53 件（Checker の出力の全文が残るもの 34 件）、検証の失敗 35 件、隔離 11 件。準備の試しの実装で、このリポジトリの記録から台帳が作れ、既存テストの変更は要らなかった。作業手順の「5.1 の全体を渡す」の【手順】の行を、GATE-31 で【機械】に移した。
- 2026-12-01: Phase 95（Checker に渡す SPEC の節をツールが書く）の準備。Phase 94 は2ステップとも1回で通り、監査は指摘0件。ただ Maker は Phase 92〜94 の3回とも、Checker に SPEC の 5.1 の一部だけを渡していた。スキル `/nightly-run` の「関係する節を切り出す」と、PLAN の「5.1 の全体」が食い違い、`record-review` も一部分を受け付けていたため。v0.12 の後半の順を G → L → E → T・S と人間が決め、その G の最初として GATE-31 を入れる。準備の試しの実装で、テストのデータの書き換え（7 ファイル 8 か所。アサーションは変えない）で全テストが通った。SPEC の不一致のときだけ終了コードを変える試しで、データを直さないと Checker の出力の検査を確かめなくなるテストが1つあると分かった（gate5）。
- 2026-11-30: Phase 94（Red-First の確認の一時クローンの修正）の準備。Phase 93 の後、`cli.py` の残りと、audit・verifier・compiler のパッケージへの分割、reporter の長いメソッドの分割を、工場の外で行った（`scripts/refactor_gate.py` で確かめ、全範囲 83d0fa5..28d02f4 の独立監査は SUCCESS）。その監査の指摘 AUD-1022・AUD-1023 を直す。準備の試しの実装で、直す前は2つとも再現し（一時クローンに消したファイルが残る、`SystemExit` で `NOT_RED`）、直した後は正しく、全テスト（1445 件）が既存テストの変更なしで通った。分割で得た設計の指針をスキル `skills/agent-friendly-python` にし（46d8f44）、作業手順に、それに従う行を足した。
- それより前の記録（Phase 65〜93 の準備と確認）は `docs/history/PLAN-records-phase65-93.md` に移した（2026-12-02、v0.12 の棚卸し）。
