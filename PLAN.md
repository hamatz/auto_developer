# PLAN.md

<!--
現在のタスク進捗と次の一手。会話ログではなく、ここに状態を残す。
実装エージェントは1回に1ステップだけを担当し、終わったらチェックを付けてコミットする。
セッションが切れても、SPEC.md・このファイル・git の履歴を読めば作業を再開できる状態に保つ。
前のフェーズの PLAN は git の履歴で参照する（Phase 106 は 508e500 時点の PLAN.md）。
-->

## 現在の目標
- Phase 107: 不変条件を Checker に渡す（SPEC.md 5.1: GATE-38、GATE-39）。
  - 要件ごとの影響分析と設計の判断は docs/contracts/phase107.md を参照する。
  - T・S の3つ目（IDEA-054 の1段目）。Checker に渡す SPEC は 5.1 の節だけで、SPEC の不変条件（3章）は Checker の目に入っていない。`review-input` が不変条件の節を `invariants.md` に書き、Checker のクライアントに `--extra-file` で渡す。機械で守れる不変条件（読み込んでよいモジュールの宣言など）は次の段（Phase 108 の予定）。
- 主な使い方は、エージェントが auto-dev を呼ぶ経路。
- このリポジトリの Red-First の確認は `enforce`（Phase 83 から）。検証スクリプトは、テストを `scripts/run_tests_parallel.py` で並列に実行する。
- スコープ外: 不変条件を機械で確かめること（Phase 108 の予定）、Checker のプロンプト（PROMPTS.md の無記憶査読プロンプト）を変えること、`run`・`teams run` の経路、決定の記録（IDEA-051）、orchestrator・multi_team の分割。

## 作業手順（Phase 107・LESSONS.md に基づく）
- 各行の印: 【機械】はツールが守る（破れば止まる・拒否される）。【手順】はエージェントが読んで守る。【手順】の行を、フェーズごとに機械に移して減らしていく（v0.11-draft の 2.2）。
- 【機械: INV-6】 Maker と Checker は別系統のモデルにする（`commit-step` が終了コード 4 で強制する）。使うモデルを変えたときは、この節と「記録」に書く。
  - Maker: `gemini-4-hydrogen-medium`
  - Checker: `claude-sonnet-5-5`（Anthropic API 利用。環境変数 `ANTHROPIC_API_KEY` を利用）
- 【手順（委任先の系統の検査は、commit-step が機械で行う）】 Maker は、別のモデル（サブエージェントなど）にコードやテストを書かせない。書かせた場合は、`record-review` と `commit-step` に `--maker-delegate-model <モデル>` で申告する（TEAM-34。Checker と同じ系統の委任先は終了コード 4 で拒否される）。
- 【機械: GATE-16・GATE-17】 **Red-First の確認**: 題名に `Red-First` か `Red:` を含むステップでは、`verify-step` が、そのステップで変えたテストがチェックポイントのコードでは失敗し、今のコードでは通ることを、一時クローンの中で確かめる。このリポジトリは `enforce` なので、確かめられなければ `RED_FIRST_NOT_CONFIRMED:` で検証の失敗になる（INV-4 の回数に数える）。結果は `red_first.json` のファイルごとの理由を見て、テストが本当にチェックポイントで失敗しないなら、テストを直す。
- 【機械: DX-13】 **検証の制限時間**: 検証スクリプトの先頭の行（`# auto-dev: verify-timeout=1200`）で決まる（DX-13）。`auto-dev verify-step --checkpoint <SHA> --task-id <n>` でよい。打ち切られた場合は、出力の案内に従う。
- 【機械: GATE-5】 **Checker の完了の通知だけでは、次に進まない。** Checker のプロセスが終わり、出力ファイルから判定が1つに決まること（GATE-5 の判定の読み取りの規則）を確かめてから記録する。
- 【手順（来歴の照合は、record-review が機械で行う。GATE-35・GATE-37）】 **Checker は `scripts/checker_client.py` で呼ぶ**（Phase 106 から）: `python scripts/checker_client.py --model claude-sonnet-5-5 --spec-file .dev/checker/p107_task<n>/spec_excerpt.md --diff-file .dev/checker/p107_task<n>/diff.patch --extra-file .dev/checker/p107_task<n>/red_first.json --extra-file .dev/checker/p107_task<n>/invariants.md --out .dev/checker/review_p107_task<n>.txt`（`red_first.json`・`invariants.md` がなければ、その `--extra-file` を付けない。`invariants.md` はステップ 1 の後の `review-input` から書かれる。振る舞いを保つステップでは `--extra-file .dev/checker/p107_task<n>/refactor.json` も付ける。やり直したときは出力の名前に `_v2` などを付ける）。依頼の文は PROMPTS.md の Checker のプロンプト（判定行・`NOTE:`・`REPRODUCE:` の書き方を含む）で、`max_tokens` は 16384。クライアントが出力の横に `.usage.json` を書き、`record-review` がそれを照らし合わせて `checker_provenance` を `VERIFIED` にする。食い違い（終了コード 4）やクライアントの誤り（鍵がない、API の誤り）のときは、ほかの方法で Checker を呼ばずに、止まって報告する。
- 【機械: GATE-27・GATE-28】 **振る舞いを保つステップ**: 題名に `Refactor:` を含むステップでは（このフェーズにはない）、`verify-step` が検証スクリプトの前に、テストのファイルの追加・削除・意味の変更、`.py` でないファイル（PLAN.md と LESSONS.md を除く）の変更を `REFACTOR_CHECK_FAILED:` で止める。テストで変えてよいのは、製品のモジュールをどこから引くか（import と、差し替え先のモジュールの部分）だけ（GATE-29）。`review-input` の出力の `refactor.json` を Checker に渡す。
- 【機械: DX-22】 テストの `mock.patch` の差し替え先は、処理を移した先のモジュールに向け直す。`python scripts/check_patch_targets.py` が `NOT_LOOKED_UP` を出したら、その差し替え先を直す（全テストの中でも確かめる）。
- 【手順】 **設計の指針**: 新しいモジュール・クラス・関数を書くとき、大きな関数に書き足すときは、`skills/agent-friendly-python/SKILL.md` に従う（入口を薄く保つ、分岐はすべての道で値を返す、環境ごとの処理は関数に分ける、テストの差し替えは名前を引く場所に向ける、など）。Checker には、このスキルの最後のチェックリストでも差分を見るよう求める。指針から外れる書き方が要るときは、理由を「止まっていること・判断待ち」に書く。
- 【機械: GATE-13・GATE-31】 Checker への入力は、要約・再構成しない。SPEC の節は `review-input` が書く `spec_excerpt.md`（5.1 の全体）をそのまま渡す（`record-review` が、それか SPEC.md の全体でなければ拒む）。
  1. SPEC の該当節: 下の 2 の `review-input` が出力先に書く `spec_excerpt.md`（Checker と `record-review` の `--spec-file` に、変えずに渡す）。
  2. 差分: `auto-dev review-input --task-id <n> --out-dir .dev/checker/p107_task<n>`（やり直したときは `_v2` などを付ける）
  3. Checker の出力: `scripts/checker_client.py` の `--out` で `.dev/checker/review_p107_task<n>.txt` に書く（やり直したときは `_v2` などを付け、上書きしない）。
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
<!-- docs/contracts/phase107.md の 4 章の影響分析から作成。ここに書いていない既存テストは変更しない。 -->
- このフェーズで前のステップが作ったテストの資料は、後のステップの検査や出力に合わせて直してよい。アサーションの趣旨は変えない。
- 準備の試しの実装（GATE-38: `review-input` が `invariants.md` を書く）では、既存テストの変更は要らなかった。GATE-39 は文書だけで、試しに文を足して、文書を確かめる既存のテスト（GATE-26・28・32・33・36、checker_client）が通ることを確かめた。新しい要件のテストは新しいファイルに書く。失敗した既存テストがあれば、変えずに止まって報告する。
- `tests/fixtures/checker_eval/` の下は変えない（評価の集まり）。
- 免疫テスト（`tests/immunity/**`）は変更しない。

## ステップ
- [x] 1. `review-input` が SPEC の不変条件の節を出力先の `invariants.md` に書く（見出しに「不変条件」か「invariant」を含む `## ` の節。なければ書かない）（Red: `review-input` が `invariants.md` を書かない）（GATE-38）
- [x] 2. スキル `/nightly-run` と PROMPTS.md・PROMPTS.en.md の Checker のクライアントの使い方に、`invariants.md` があれば `--extra-file` で渡すことを書く（Red: スキルに `invariants.md` がない）（GATE-39）


## 止まっていること・判断待ち
- なし。

## 人間が行うこと（Maker は実行しない）
- [ ] Phase 107 の準備コミット: SPEC.md（Phase 106 の要件を 4.2 へ移す。5.1 に Phase 107 の要件）、PLAN.md、docs/contracts/v0.12-draft.md、docs/contracts/phase107.md。
- [ ] 準備のコミットの前に: Phase 106 の Evidence の記録（`records/task_*.json`）・査読の記録・検証のログを `.git/nightly_evidence/archive/phase106/` に退かせる（監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- [ ] ステップ 2 の完了後（**記録の退避は、次のフェーズの準備のコミットの直前まで行わない**）:
  - Linux で、全テストを `AUTO_DEV_REQUIRE_SANDBOX=1` 付きで実行する。CI（macOS・Ubuntu × Python 3.10・3.12、gitleaks）が通ることを確かめる。
  - 査読の記録と Checker の出力ファイルを突き合わせ、記録されていない出力が0件であることを確かめる。査読の記録の `checker_provenance` が `VERIFIED` で、`extra_files` に `invariants.md` があることを確かめる。
  - 独立監査は `--audit-baseline <Phase 107 の準備のコミット>` で行う。その後に Bundle を作り、`verify-bundle` が VERIFIED になることを確かめる。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。

## 記録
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
