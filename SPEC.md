# SPEC.md — Auto Developer 仕様と不変条件

<!--
この SPEC は v0.9.0 で書き直した「現在の挙動の契約」です。
v0.8.0 までの開発ログ形式の SPEC（機能A〜YYY）は docs/history/SPEC-v0.8.md に凍結しています。
旧機能IDと新IDの対応は docs/history/README.md を参照してください。

書き方の規則
- 要件は「領域」ごとにまとめ、ID は <領域>-<番号>（例: CORE-3, TEAM-2）とする。番号は欠番にしてよいが再利用しない。
- [x] は実装済みでテストがあるもの、[ ] は未実装（現在のフェーズの対象）を表す。
- 新しいフェーズの要件は「## 5. 次のリリースで追加する要件」の 5.1 に書き、次のフェーズの準備で 4 章の該当領域へ移す。
  移すときは、追加したときの「今は〜」の説明（実装する前の状態）を、今の挙動を述べる文に直すか削る。4 章は「今の挙動の契約」として読めるようにする。
  開発の経緯（なぜそうしたか、どのフェーズで何が起きたか）はここに書かず、docs/contracts/（フェーズの契約書と v0.NN-draft.md）・LESSONS.md・CHANGELOG.md・git 履歴に残す。
- Checker への入力は、現在のフェーズの節を機械的に切り出した原文とする（要約しない）。例（Phase 83）:
    awk '/^### 5\.1/,/^## 6\./' SPEC.md > .dev/checker/spec_current.md
- この SPEC は Elephant（人間と設計セッション）が書き、人間が承認する。Maker は変更できない（保護ファイル）。
-->

## 1. 概要

- **名称**: Auto Developer
- **目的**: 人間が不在の間も、合意された仕様（SPEC.md）と客観的な検証条件（検証スクリプト）に従ってタスクを1つずつ進め、成功も失敗も検証可能な形で人間に引き渡す。
- **利用形態**:
  - CLI `auto-dev`（Python パッケージ。外部依存なし）
  - エージェント向けスキル（`skills/` 配下の `/nightly-setup`, `/nightly-run`, `/nightly-bundle`, `/nightly-verify`, `/nightly-compile`）。エージェント自身が Maker を務め、低レベルサブコマンドで検証・コミットする。
  - 単一の計画（`PLAN.md`）でも、担当範囲を分けた複数のチーム（`teams.json`。チームごとの持ち物を宣言できる）でも動かせる。
- **想定環境**: ローカルの Git リポジトリ、Python 3.10 以上、macOS または Linux。

## 2. 用語

- **Maker**: タスクを実装するエージェント。
- **Checker**: 実装時の会話を持たず、SPEC と差分だけを読んで APPROVE / REJECT を返す査読エージェント。Maker と異なる系統のモデルを使う。
- **Auditor**: リリース前などにリポジトリ全体を監査する独立 LLM。Maker と異なる系統のモデルを使う。
- **検証スクリプト**: `scripts/verify_local.sh`（チームの worktree では、そのチームが宣言した検証スクリプト。TEAM-31）。リンター・型検査・テストを実行し、終了コード 0 のときだけ合格とする。先頭の設定の行で、制限時間（DX-13）と Red-First の強さ（GATE-16）を決める。
- **Red-First の確認**: 題名に `Red-First` か `Red:` を含むステップで、`verify-step` が、そのステップで変えたテストが、チェックポイントのコードでは失敗し、今のコードでは通ることを、一時クローンの中で確かめること（GATE-16〜18・GATE-20・GATE-22〜24）。強さは `off`・`warn`・`enforce`。
- **振る舞いを保つステップ**: 計画ファイルのステップの題名に `Refactor:` を含むステップ。リファクタリングのように、外から見える動きを変えないステップで、`verify-step` が、テストの追加・削除・意味の変更と、`.py` でないファイルの変更を止め、関数・クラスごとの移動の対応表を Checker に渡す（GATE-27〜29）。Red-First の対象にしない。
- **検証のログ**: `verify-step` が試行ごとに残す、検証スクリプトの出力（DX-17）。Evidence の記録と同じ場所（通常のリポジトリでは `.git/nightly_evidence/`）に書き、作業ツリーを変えない。
- **Evidence（証跡）**: 検証合格時に発行され、作業ツリーの Git Tree SHA と SPEC.md のハッシュに拘束された一回限りの記録。コミット時に照合・消費され、監査レコードとして残る。
- **Quarantine（隔離）**: 失敗した作業を捨てずに `quarantine/*` ブランチへ退避し、本線を直前の正常状態に戻すこと。
- **保護ファイル**: Maker が作成・変更・削除してはならないファイル。`.github/**`, `SPEC.md`, `scripts/verify_local.sh`, `tests/immunity/**`, `teams.json`、承認した IR（`docs/designs/` の直下の `*.ir.json`。GATE-14）、どれかのチームが宣言した査読の文書・検証スクリプト・スキルの `path`（TEAM-30・TEAM-37）。
- **免疫テスト**: 過去の重大な失敗の再発を防ぐテスト（`tests/immunity/`）。人間だけが追加・変更する。
- **チーム**: 担当範囲（`owns`）と計画ファイルを持つ作業単位。チームごとに専用の Git worktree とブランチで作業する。
- **チームの持ち物（profile）**: `teams.json` でチームごとに宣言する、スキル・Maker と Checker のモデル・委任の扱い・役ごとのスキル・査読の文書・検証スクリプト（TEAM-29〜41）。人間が決め、Maker は変えられない。使った持ち物は `team_profile` として Evidence と査読の記録に残る。
- **委任先**: Maker が、サブエージェントなどの別のモデルに作業を任せたときの、そのモデル。`--maker-delegate-model` で申告し、Checker と同じ系統であってはならない（INV-6、TEAM-34）。

## 3. 不変条件

破れば即座に REJECT する。

- **INV-1 保護ファイル不変**: 保護ファイルの無断変更は、未追跡ファイルを含めて検証スクリプトの実行前に検知し、作業を隔離する。
- **INV-2 未検証コードを確定しない**: 有効な Evidence を照合・消費しないコミットは行わない。コミットの Tree SHA と SPEC ハッシュは Evidence の値と一致しなければならない。
- **INV-3 失敗した作業を消さない**: 退避が完了したことを確認するまで、`git reset --hard` や `git clean` などの破壊的操作を行わない。退避に失敗したら操作を止める。
- **INV-4 Strict Fail-Fast**: 同一タスクで検証または査読の失敗が2回続いたら、推測で後続タスクに進まず停止して記録する。
- **INV-5 機密を外に出さない**: `.env*`, `*.pem`, `*.key` など機密に当たるファイルは、隔離ブランチ・スナップショット・Evidence Bundle に含めない。
- **INV-6 異系統の査読**: Maker と Checker（および Auditor）が同一モデル・同一系統・系統不明のいずれかなら、承認として扱わない。Maker が作業を任せたモデル（委任先。TEAM-34 で申告したもの）も Maker に含める。
- **INV-7 監査ループは終わる**: 監査役が指摘を返し続けても、P2 以下は実行タスクにならず、同一モジュールへの P0/P1 自動登録は上限で止まり人間に渡される。
- **INV-8 計測はゲートに影響しない**: 計測（イベントログ・集計）の成否は、検証・査読・コミット・隔離の結果を変えない。
- **INV-9 担当範囲を越えない**: チームとして作業するとき、担当範囲（`owns`）外のファイルを変更した作業は確定させず隔離する。
- **INV-10 判定は申告ではなく出力から**: 査読の判定は、Checker の出力そのものから機械的に読み取り、記録の後に出力・差分が変わっていないことを確定の直前に確かめる。エージェントが申告した判定だけでは、確定させない（GATE-5〜7）。
- **INV-11 表示は記録から**: 状態の表示（`status`、ダッシュボード）は、Auto Developer 自身が書いた記録（イベントログ、Evidence と査読の記録、ジョブとチームの状態、Git）と計画ファイルから作る。エージェントが進み具合を自己申告で書いたファイルを、表示の元にしない。計画ファイルの完了の印は、記録と照らし合わせて示す。
- **INV-12 Spec Compiler は契約を書かない。受付は、承認・検査・査読がそろったときだけ書く**: Spec Compiler（`auto-dev compile`）は、SPEC.md・PLAN.md・`teams.json`・保護ファイルを作成・変更・削除しない。出力は標準出力と `.dev/compile/` の下の下書きだけとする。下書きを契約にするのは、人間が読んで承認し、人間がコミットしたときだけである。受付（`auto-dev intake`）は、利用者の承認の記録（承認した要約のハッシュ）・決定的な検査・別系統のモデルの査読（APPROVE、来歴つき、今のファイルに対するもの）がそろったときだけ、`intake adopt` で、まだ SPEC.md・PLAN.md のないワークスペースに SPEC.md・PLAN.md を書いてコミットする（INTAKE-6）。すでにあるものは書き換えない。

## 4. 機能要件（実装済み）

### 4.1 CORE — 直列パイプライン

- [x] **CORE-1 タスクの取得と状態更新**: `PLAN.md` の「## ステップ」から未完了タスク（`- [ ]`）を上から1件ずつ取得する。完了したら `- [x]`、失敗したら `**[FAILED]**` を付ける。
- [x] **CORE-2 クリーンツリーの事前検査**: 起動時に `git status --porcelain` が空でなければ、終了コード 2 で起動を拒否する。
- [x] **CORE-3 1タスクの手順**: 各タスクを [Maker 実装 → 保護ファイル検査 → 検証スクリプト → Checker 査読 → 証跡つきコミット] の順で処理する。Maker 実行後に差分がなければ、タスク未達成として扱う。
- [x] **CORE-4 再試行**: 検証または査読に失敗したら、失敗内容を Maker に渡して1回だけ再試行する。2回目も失敗したら隔離して停止する（INV-4）。各試行の番号・段階・終了コード・出力要約を記録する。
- [x] **CORE-5 実行方式**: `auto-dev run` は Maker / Checker を外部コマンドのテンプレート（`--maker-cmd`, `--checker-cmd`）で起動する。どちらかが未設定なら、`--mock` を付けない限り終了コード 2 で起動を拒否する。`--dry-run` は Git と状態ファイルを変更しない。
- [x] **CORE-6 Checker の判定の読み取り**: JSON の `{"decision": "APPROVE" | "REJECT"}`、または行全体が `APPROVE` / `REJECT`（`DECISION:` 前置可）の判定行がちょうど1種類あるときだけ、その判定に従う。判定行がない、または両方がある場合は不承認とする。
- [x] **CORE-7 低レベルサブコマンド**: エージェントが自分で Maker を務めるために、`pre-flight`, `verify-step`, `record-review`, `commit-step`, `rollback-step` を提供する。
- [x] **CORE-8 教訓の注入**: Maker 起動時に `LESSONS.md` の「## 恒久教訓インデックス」から関連する教訓を探し、コンテキストファイルまたは標準入力で渡す。
- [x] **CORE-9 初期化**: `auto-dev init` は `PLAN.md`, `SPEC.md`, `scripts/verify_local.sh`, `tests/immunity/` の雛形と `.gitignore` の追記を行う。既存ファイルは上書きしない。雛形の検証スクリプトは、テストが未構成なら失敗する（`|| true` などで失敗を握りつぶさない）。
- [x] **CORE-10 計画ファイルの読み取り範囲**: タスクの取得（CORE-1）は次の規則に従う。`teams status` などの進捗表示や、完了・失敗の書き込みも同じ規則で対象行を決める。
  - HTML コメント（`<!--` から `-->` まで。複数行にまたがるものを含む）の中の行は、タスクとして扱わない。
  - 「## ステップ」見出しがある場合は、その見出しから次の `## ` 見出しまでの中のタスクだけを読む。見出しがない場合は、従来どおりファイル全体から読む。
  - 状態を書き込むときは対象のタスク行だけを書き換え、コメントや他の節は変更しない。
- [x] **CORE-11 生成物の無視**: `auto-dev init` と `auto-dev teams init` は、`.gitignore` に次を追記する。既にある行は重複させない。
  - Auto Developer の生成物: `.dev/`, `logs/`, `NIGHTLY_REPORT.md`
  - Python の一般的な生成物: `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`
- [x] **CORE-12 スキルの査読の手順**: `skills/nightly-run/SKILL.md` の単一チームとチームの両方の経路を、次の手順にする。
  1. `review-input` で差分を作る。
  2. SPEC の該当節を原文のまま切り出す。
  3. Checker のプロセスが終わり、出力ファイルから GATE-5 の判定の読み取りの規則で判定が1つに決まることを確かめる。完了の通知だけでは次に進まない。
  4. `record-review` に3つのファイルを渡す。
  5. `commit-step` を実行する。

### 4.2 GATE — 保護と証跡

- [x] **GATE-1 保護ファイル検査**: チェックポイントからの差分と `git status --porcelain` の両方で保護ファイルを検査する（INV-1）。`verify-step` は違反を検知したら Evidence を発行しない。
- [x] **GATE-2 Evidence の発行**: `verify-step` は検証スクリプトが成功したときだけ、PLAN.md の完了反映を含む作業ツリーの Tree SHA、SPEC ハッシュ、検証の結果を拘束した Evidence を発行する。
- [x] **GATE-3 証跡つきコミット**: `commit-step` は Tree SHA と SPEC ハッシュを再計算し、Evidence と一致しなければ終了コード 3 で拒否する。成功したら Evidence を消費し、監査レコード（`.git/nightly_evidence/`、worktree では `.dev/evidence/`）として保存する。
- [x] **GATE-4 Checker 方針の検査**: `commit-step` は `--maker-model`, `--checker-model`, `--checker-decision` を必須とする。判定が APPROVE 以外の場合、または INV-6 に反する場合は、`CHECKER_POLICY_VIOLATION:` を出して終了コード 4 で拒否する。このとき Evidence は消費せず、HEAD と PLAN.md も変更しない。監査レコードには判定・理由・両モデル名・系統を残す。
- [x] **GATE-5 査読の入力と記録**: 次の2つのサブコマンドを用意する。
  - `auto-dev review-input --task-id N --out-dir DIR`: Checker に渡す差分を `DIR/diff.patch` に書き出す。
    - 対象のタスクに、検証を通った Evidence がない場合は、終了コード 3 とする。
    - 差分は「その Evidence のチェックポイントから、未追跡ファイル（無視ファイルを除く）を含む作業ツリー全体まで」とする。
    - 作業ツリーのインデックスは変更しない。
    - 色・外部の diff ツール・リネームの検出に依存しない、決まった形式で書く（以下「正規の差分」）。
  - `auto-dev record-review --task-id N --checker-output FILE --diff-file FILE --spec-file FILE --maker-model M --checker-model M [--maker-family F] [--checker-family F] [--decision D] [--reason R]`: 3つのファイルを照合し、査読を記録する。
    - 判定は、Checker の出力ファイルから、次の規則（CORE-6 を明確にしたもの。以下「判定の読み取りの規則」）で読み取る。`run` の経路（GATE-7）と `verify-bundle`（BDL-4）も同じ規則を使う。
      - 出力全体（前後の空白を除く）が1つの JSON オブジェクトとして読め、`decision` が `APPROVE` または `REJECT` のときは、その判定とする。
      - それ以外の出力では、判定行（行全体が `APPROVE` / `REJECT`。`DECISION:` の前置可）がちょうど1種類あるときに、その判定とする。
      - 出力の一部に含まれる JSON（差分やコードの引用など）は、判定に使わない。
    - 判定が1つに決まらない場合（判定行がない、APPROVE と REJECT が両方ある、など）は、`CHECKER_POLICY_VIOLATION:` を出して終了コード 4 とし、査読を記録しない。
    - `--decision` を指定した場合、出力から読み取った判定と食い違えば、終了コード 4 とする。
    - 対象のタスクに、検証を通った Evidence がない場合は、終了コード 3 とする。
    - `--diff-file` が、記録する時点の正規の差分と1バイトでも違う場合は、終了コード 3 とする。
    - `--spec-file` が空の場合、または今の `SPEC.md` の連続した一部（要約ではない原文）でない場合は、終了コード 4 とする。
    - 系統の独立性の検査（GATE-4、INV-6）はここでは行わず、記録だけする（GATE-6 でコミットのときに行う）。明示した系統の入力の検査（DX-7: 空・`unknown`・組み込みの判定との食い違いは終了コード 2）は、ここでも行う。
    - 正規の差分に含まれる機密に当たるファイル（INV-5）の扱いは、この要件では変えない（GATE-8 で決める）。
    - 記録が成功したら（REJECT の判定を含む）、終了コード 0 とする。記録するのは、その Evidence（検証）との対応、3つのファイルのパスと SHA-256、読み取った判定、モデルと系統、記録した時刻である。3つのファイルの写しは Evidence の保存先に置く。
    - 査読の記録は Evidence を消費しない。計測のイベント（`checker_review`）の書き込みに失敗しても、記録の結果は変わらない（INV-8）。
  - 旧来の、`--checker-output` を指定しない `record-review` は、終了コード 2 で拒否し、新しい使い方を示す。
- [x] **GATE-6 コミット時の査読の照合**: `commit-step` は、Evidence の照合・消費より前に、次のすべてを確かめる。満たさない場合は、HEAD・計画ファイル・Evidence を変えずに拒否する。
  - そのタスクの最新の Evidence（検証）に対応する査読の記録がある。ない場合、または古い検証に対応する記録しかない場合は、`CHECKER_POLICY_VIOLATION:` を出して終了コード 4 とする。
  - 記録された判定が APPROVE である。そうでなければ終了コード 4 とする。
  - 記録したときのパスにある Checker の出力ファイルを読み直し、SHA-256 が記録と一致する。記録した後に出力が書き換わった場合は、終了コード 4 とする。
  - `--maker-model` / `--checker-model`（と系統の明示）が、査読の記録と一致する。そのうえで GATE-4 の系統の検査を行う。一致しない場合は終了コード 4 とする。
  - `--checker-decision` は省略できる。指定した場合は、記録された判定と一致しなければ終了コード 4 とする。
  - 今の正規の差分の SHA-256 が、査読の記録と一致する。一致しない場合は終了コード 3 とする。
  - 成功時は、Evidence の記録の `checker.review` に、`output_sha256`, `diff_sha256`, `spec_sha256`, `recorded_at` と、判定の出所（`decision_source: "checker_output"`）を残す。
- [x] **GATE-7 `run` の経路の査読の証跡**: `auto-dev run`（`teams run` と `demo` を含む）が Checker のコマンドを起動するときは、次を GATE-5 と同じ形式で Evidence の保存先に記録し、GATE-6 と同じ項目を Evidence の記録に残す。
  - Checker に渡した正規の差分と SPEC
  - Checker の出力
  - それぞれの SHA-256
  - 判定は、GATE-5 の判定の読み取りの規則で、Checker の出力から読み取る。どのアダプタ（外部コマンド・組み込みのモック・Python で書いたアダプタ）でも同じとし、`run_checker` の返り値の真偽値は、偽のときに不承認とするためだけに使う。
  - 承認の場合: 3つのファイルと記録を GATE-5 と同じ場所・形式で保存し、発行する Evidence の記録の `checker.review` に GATE-6 と同じ項目を残す。検証の Evidence はまだないため、対応は査読した作業ツリーの Tree SHA と SPEC の SHA で示し、発行する Evidence と一致することを確かめる。
  - 不承認の場合（判定が読み取れない場合を含む）: 3つのファイルと、GATE-5 と同じ形式の記録（各ファイルの SHA-256、判定、モデルと系統、記録した時刻）を `reviews/rejected/<job_id>/task_<id>/` に保存する。上書きしない。Evidence との対応は空とする。保存の成否は、タスクの失敗・隔離の結果を変えない。不承認の査読は Bundle に入れない。
- [x] **GATE-8 正規の差分の機密（INV-5）**: `review-input` と `record-review` が作る正規の差分（GATE-5）で、次のように機密を出さない。
  - 内容が INV-5 の機密の内容の規則（秘密鍵・API キーなどの形。隔離ブランチの作成と同じ規則）に当たる行は、行ごと `[auto-dev: INV-5 の規則により省略]` に置き換える。ファイルのほかの行は変えない。
  - ファイル名が `.env*`、鍵ファイル（`*.key` / `*.pem` / `*.pkcs12` / `*.pfx`）、SSH の鍵の名前（`id_rsa` / `id_ed25519` / `id_ecdsa`）に当たるファイルは、内容を出さず、変更があったことだけを1行で示す。ハッシュは書かない。
  - 名前に `secret` / `token` / `credential` を含むことだけを理由に、ファイルの内容を省略しない（Checker から隠せる抜け穴にしない）。
  - 置き換えは決まった規則で行う。`record-review` と `commit-step` の照合（1バイトの一致、SHA-256 の一致）は変えない。
- [x] **GATE-9 検証で本物のインデックスを変えない**: `verify-step`（`run` の経路の検証を含む）は、作業ツリーの Tree SHA を、一時的なインデックス（`GIT_INDEX_FILE`）で求め、本物のインデックスを変更しない。`verify-step` の前後で、計画ファイルの完了の印を除き、`git status --porcelain` の出力が変わらないことを、テストで確かめる（`.env` などの未追跡ファイルが、`verify-step` によってステージされないこと）。
  - `commit-step` は、これまでどおり「検証した Tree SHA と一致するツリー」だけをコミットする。コミットの直前に求めた Tree SHA のツリーを、そのままコミットする（`read-tree` してからコミットするなど）。コミットしたツリーと検証したツリーの照合（一致しなければ致命的な誤りとして止める）は変えない。
  - 検証した後に作業ツリーに加わったファイルを、コミットに含めない挙動は変えない（`tests/test_nightly_orchestrator.py` の `commit_task must NOT restage unverified files` の検査）。
  - 隔離（`rollback-step` と失敗時の隔離）が、退避のためにステージする挙動は変えない。
- [x] **GATE-10 機密のファイルをコミットしない（INV-5）**: 次の3点を変える。
  - `auto-dev init` と `auto-dev teams init` は、CORE-11 の行に加えて、`.gitignore` に `.env`、`.env.*`、`!.env.example` を追記する（既にある行は重複させない。CORE-11 と同じ規則）。
  - `verify-step` と `commit-step`（`run` / `teams run` の経路を含む）は、コミットするツリーに、チェックポイントから追加または変更された次のファイルが含まれる場合、`SECRET_FILE_IN_COMMIT:` とそのパスを出して拒否する。`.gitignore` に加えるよう案内も出す。
    - ファイル名が `.env` または `.env.*`（`.env.example`, `.env.sample`, `.env.template` を除く）
    - 鍵ファイル（`*.key`, `*.pem`, `*.pkcs12`, `*.pfx`）と、SSH の鍵の名前（`id_rsa`, `id_ed25519`, `id_ecdsa`）
  - 拒否のときの扱い: `verify-step` は検証の失敗（終了コード 1）とし、Evidence を発行しない。`commit-step` は終了コード 4 とし、HEAD・計画ファイル・Evidence を変えない。`run` の経路では、そのタスクの失敗として隔離する（隔離ブランチには、INV-5 のとおり機密を入れない）。
  - 名前に `secret` / `token` / `credential` を含むことだけを理由に拒否しない（GATE-8 と同じ）。チェックポイントの時点で既に追跡されていて、変更されていないファイルは対象にしない。
- [x] **GATE-11 機密の検査のファイル名の扱い（GATE-10 の修正）**: 次の3点を直す。
  - `SECRET_FILE_IN_COMMIT` の検査（GATE-10）は、ファイル名を引用符で囲まれない形（`-z` による NUL 区切り、または `core.quotePath=false`）で読み、日本語などを含むファイル名（例: `鍵.pem`）も名前の規則で判定する（BACKLOG AUD-1004）。
  - 正規の差分の機密の省略（GATE-8）は、日本語などを含むファイル名の中身を、今も正しく省略している。ただし省略の表示のファイル名が8進数の形（`\351\215\265.pem`）になるので、同じ読み方にそろえて、元のファイル名で表示する。省略の規則は変えない。
  - `SECRET_FILE_IN_COMMIT` の検査は、チェックポイントからの追加・変更に加えて、種類の変更（`T`。シンボリックリンクから通常のファイルへ、など）も対象にする（BACKLOG AUD-1005）。
- [x] **GATE-12 査読の記録の履歴**: `record-review` は、記録するたびに、3つのファイルの写しと記録（各ファイルの SHA-256・判定・モデル・時刻）を `reviews/task_<id>/history/<連番>/` にも残し、上書きしない（REJECT を含む）。最新の記録（GATE-6 が照合するもの）と、Bundle に入れるもの（BDL-4）は変えない。Checker の出力をどこに置いた場合でも、やり直しの履歴が残るようにするためである。
- [x] **GATE-13 査読の入力と記録の厳格化**: GATE-5 の `review-input` と `record-review` を、次のように変える。`run` の経路（GATE-7）は変えない。
  - **検証の後の作業ツリー**: `review-input` と `record-review` は、そのタスクの最新の Evidence の Tree SHA が、今の作業ツリーの Tree SHA（`verify-step` と同じ求め方。GATE-9）と一致しない場合は、終了コード 3 とし、`verify-step` を先に実行するよう案内する。検証の後に作業ツリーを変えたまま、査読の入力を作らず、記録もしない。
  - **1回の検証に1回の査読**: `record-review` は、同じ Evidence（検証）に対して、判定の決まった査読を1回だけ記録する。すでに記録がある場合は、`CHECKER_POLICY_VIOLATION:` を出して終了コード 4 とし、記録しない。REJECT を記録した後に、検証をやり直さずに査読だけをやり直して APPROVE を記録することを防ぐ（INV-4）。
  - **判定の決まらない出力も残す**: 判定が1つに決まらない出力（GATE-5 の終了コード 4）も、3つのファイルの写しと記録（判定は空）を GATE-12 の履歴に残す。最新の記録は変えない。このあと、同じ Evidence に対して、判定の決まった査読を1回記録できる（出力が途中で切れた場合の実行し直しのため）。
  - **入力の記録**: `review-input` は、イベント `review_input`（タスク・チェックポイント・差分の SHA-256）を書く。`status` は、最新の Evidence について、`review_input` の回数が査読の履歴（判定の決まらないものを含む）の件数より多い場合に、`attention[]` に `REVIEW_NOT_RECORDED` として入れる。イベントの書き込みに失敗しても、結果は変えない（INV-8）。
  - スキル（`/nightly-run`）に、「1回の `review-input` に対して Checker は1回。Checker の出力は、判定が決まらない場合も含めて、必ず `record-review` に渡す」ことを書く。
- [x] **GATE-14 承認した IR の保護**: `docs/designs/` の直下の `*.ir.json`（人間が承認した IR）を、保護ファイル（INV-1）に加える。
  - `verify-step` と `commit-step` の保護ファイルの検査（GATE-1。追跡・未追跡の両方）で、作成・変更・削除を検知する。
  - `auto-dev init` が作る検証スクリプトの保護ファイルの検査にも加える。
  - スキル `/nightly-compile` に、承認した IR は人間が `docs/designs/<name>.ir.json` としてコミットすること（エージェントは書かないこと）を書く。
- [x] **GATE-15 低レベルのコマンドの経路での Fail-Fast（INV-4）**: `verify-step` と `commit-step` は、対象のタスクの失敗の回数を、イベントの記録から数える。
  - 数える範囲: 同じフェーズ・同じタスク（チームの worktree では同じチーム）のイベントのうち、そのタスクの最後の `commit_step`（`COMMITTED`）か `rollback_step` より後のもの。`task_start`（`pre-flight`）では数え直さない。
  - 失敗として数えるもの: `verify_step` の結果が `PASSED` 以外のもの（検証の失敗、打ち切り、保護ファイルの違反など）と、`checker_review` の判定が `REJECT` のもの。判定の決まらない査読（GATE-13）は数えない。
  - 失敗が2回以上あるとき、`verify-step` は検証スクリプトを実行せず、Evidence も発行せず、`INV4_FAIL_FAST:` で始まるメッセージ（失敗の内訳と、`rollback-step` で隔離するよう案内）を出して終了コード 1 とする。このときの `verify_step` のイベントの結果は `FAIL_FAST_STOPPED` とし、失敗の数には入れない。
  - 同じ条件のとき、`commit-step` は、HEAD・計画ファイル・Evidence を変えずに、`INV4_FAIL_FAST:` を出して終了コード 4 とする。
  - イベントの記録が読めない場合は、この検査を行わず、警告を出して従来どおりに進める（INV-8: 計測は関門の結果を変えない。記録が読めないことを理由に止めない）。
  - `run` / `teams run` の経路（CORE-4 の再試行の上限）は変えない。
  - スキル（`/nightly-run`）に、`INV4_FAIL_FAST:` が出たら `rollback-step` で隔離して止まることを書く。
- [x] **GATE-16 Red-First の確認の設定と対象**: `verify-step` が、そのステップの「先に失敗するテストを書く」（Red-First）を、ツールで確かめられるようにする。このステップでは、設定と対象の決め方と記録までを行い、テストの実行は GATE-17 で行う。
  - **設定**: 検証スクリプトの先頭の 20 行の中の `# auto-dev: red-first=<off|warn|enforce>` の行で決める（DX-13 と同じく、保護ファイルなので人間が書く）。行がなければ `warn` とする。値が3つのどれでもなければ、終了コード 2 とする。
  - **対象のタスク**: 計画ファイルのタスクの題名に `Red-First` または `Red:` を含むタスクだけを対象にする（題名で Red-First を宣言したタスク）。対象でないタスクは、発行する Evidence の記録に `SKIPPED`（対象外）と残すだけにし、イベントは書かない。
  - **対象のテストのファイル**: チェックポイントから今の作業ツリーまでに、追加または変更された Python のテストのファイル（`tests/` の下の `test_*.py`、または `test_*.py`・`*_test.py`。`tests/immunity/` を除く）。
  - **記録**: 対象のタスクの結果（この時点では `NO_TEST_CHANGES`、または GATE-17 の結果）を、イベント `red_first`（タスク・チェックポイント・設定・結果・対象のファイル）と、発行する Evidence の記録（`red_first`）に残す。イベントの書き込みに失敗しても、結果は変えない（INV-8）。
  - 設定が `off` のときは、何も調べず、`SKIPPED` も記録しない。
- [x] **GATE-17 Red-First の確認の実行**: GATE-16 の対象のタスクで、対象のテストのファイルが1つ以上ある場合は、検証スクリプトの前に、それぞれのテストのファイルを、**チェックポイントの時点のコード**に対して、候補テストの隔離実行の仕組み（SBX。監査の再現テストと同じサンドボックス）で実行する。
  - 結果の分け方: どれか1つのファイルで、テストが失敗する（アサーションの失敗、例外、まだない機能の import の失敗）なら `CONFIRMED`。すべてのファイルが通るなら `NOT_RED`（チェックポイントの時点でも通るテストは、そのステップの変更を確かめていない）。構文の誤りだけで失敗する、または自明な Red（`assert False` などだけのテスト。既存の判定 `TRIVIAL_RED` を使う）なら `NOT_RED`。サンドボックスが使えない場合は `SANDBOX_UNAVAILABLE`。
  - 1つのファイルの実行の制限時間は 120 秒とする。打ち切られた場合は、そのファイルを `TIMEOUT` として扱い、`CONFIRMED` には数えない。
  - **`warn` のとき**: 結果が `CONFIRMED` 以外なら、警告（`RED_FIRST_WARNING:` で始まり、結果とファイルを示す）を出し、検証はそのまま続ける。
  - **`enforce` のとき**: 結果が `CONFIRMED` 以外（`NO_TEST_CHANGES`・`NOT_RED`・`SANDBOX_UNAVAILABLE`・`TIMEOUT` を含む）なら、検証スクリプトを実行せず、Evidence も発行せず、`RED_FIRST_NOT_CONFIRMED:` で始まるメッセージを出して終了コード 1 とする。これは検証の失敗として数える（GATE-15 の INV-4 の数え方の対象）。
  - `review-input`（GATE-5）は、出力先に `red_first.json`（設定・結果・ファイルごとの結果）を書く。スキル（`/nightly-run`）に、Checker にこのファイルも渡し、`NOT_RED` などのときは、テストがそのステップの変更を本当に確かめているかを重点的に見るよう伝えることを書く。
  - `run` / `teams run` の経路では、この確認を行わない（低レベルのコマンドの経路だけ）。
  - イベント `red_first` は、確認の最終の結果だけを書く（途中の状態は書かない）。
- [x] **GATE-18 Red-First の確認での、今のコードでの成功の確認**: GATE-17 の確認で、対象のテストのファイルを、チェックポイントの時点のコードだけでなく、**今の作業ツリーのコード**に対しても、同じサンドボックスで実行する。
  - ファイルの結果の分け方: チェックポイントで失敗し（GATE-17 の Red の判定）、かつ今のコードで通るときだけ `CONFIRMED` とする。チェックポイントで失敗し、今のコードでも失敗するときは `NOT_GREEN`（サンドボックスの中だけで起きる失敗、または壊れたテスト。そのステップの変更による Red とはみなさない）。チェックポイントで通るときは、これまでどおり `NOT_RED`（今のコードでの実行は省いてよい）。どちらかの実行がサンドボックスを使えなければ `SANDBOX_UNAVAILABLE`、打ち切られれば `TIMEOUT`。
  - 全体の結果: どれか1つのファイルが `CONFIRMED` なら `CONFIRMED`。そうでなければ、`SANDBOX_UNAVAILABLE`、`TIMEOUT`、`NOT_GREEN`、`NOT_RED` の順に、最初に当たるものとする。`enforce` では、`NOT_GREEN` も `CONFIRMED` 以外として、検証の失敗にする（GATE-17）。
  - 制限時間は、1つのファイルの1回の実行ごとに 120 秒とする。
  - 記録: Evidence の `red_first`、イベント `red_first`、`review-input` の `red_first.json` のファイルごとの結果に、チェックポイントでの理由（今の `reason`、`reason_detail`）に加えて、今のコードでの結果（`current_result`: `PASSED` / `FAILED` / `TIMEOUT` / `SANDBOX_UNAVAILABLE` / `SKIPPED`）とその理由（`current_reason`）を残す。`RED_FIRST_WARNING:` と `RED_FIRST_NOT_CONFIRMED:` のメッセージにも、両方を示す。
  - スキル（`/nightly-run`）に、`NOT_GREEN` の意味（サンドボックスの中で、今のコードでもテストが失敗する。検証スクリプトでは通っているなら、テストがサンドボックスの環境に依存している）と、そのときに見る点を書く。
- [x] **GATE-19 git の出力からファイル名を読むときの規則**: 製品のコード（`src/auto_developer/`）が git の出力からファイル名の一覧を読むときは、ファイル名が引用符で囲まれない形で読む。同じ種類の不具合（AUD-1004・AUD-1006・RCV-9）が繰り返されたので、規則をテストで機械にする。
  - `git diff`・`git ls-files`・`git ls-tree` の `--name-only` / `--name-status` と、`git status --porcelain` のうち、出力の中のファイル名を使うものは、`-z` を付けて読む（`git status --porcelain` を、変更があるかないかだけに使う場合は対象外）。
  - テスト: `src/auto_developer/` の Python のコードを静的に調べ、`--name-only`・`--name-status` を含む git の呼び出しで、同じ呼び出しに `-z` がないものを見つけたら失敗する。対象外にする呼び出しは、テストの中の許可の一覧に、理由とともに書く（検証スクリプトの雛形の文字列の中の `git diff --name-only` など）。
  - 今そうなっていない読み方（保護ファイルの検査、担当範囲の検査、Bundle の `AUDIT_OUTDATED` の判定、統合の関門、Red-First の対象のテストのファイルなど）を直す。日本語の名前のファイルが、メッセージや記録に、引用符と8進数の形ではなく、そのままの名前で示される。
- [x] **GATE-20 Red-First の確認の実行の場所と判定**: GATE-17・GATE-18 の確認を、OS のサンドボックス（SBX）ではなく、**一時クローンの中で、検証スクリプトと同じ扱い**で実行する。同じテストは、検証スクリプトがサンドボックスなしで手元で実行するので、安全の水準は変わらない。サンドボックスとの環境の違いによる誤った判定と、macOS でサンドボックスを入れ子にできない問題（IDEA-043）をなくすためである。監査の再現テスト（AUDIT-2・SBX-1）は、これまでどおりサンドボックスで実行する。
  - **実行の場所**: 元のリポジトリの外の一時ディレクトリに、クローンを作る。チェックポイントでの実行は、チェックポイントのコードに、対象のテストのファイルを今の作業ツリーから写したもの。今のコードでの実行は、今の作業ツリー（未コミットの変更と、SBX-11 の未追跡のファイルを含む）。どちらも、実行が終われば一時ディレクトリを消す。
  - **環境**: `verify-step` が検証スクリプトに渡すのと同じ環境変数を渡す。違いは、作業ディレクトリをクローンにすることと、`PYTHONPATH` の先頭にクローンの `src` と最上位を置くことだけとする。
  - **元のリポジトリを変えないことの確認**: 実行の前後で、元のリポジトリの HEAD・インデックス・作業ツリー（未追跡と無視しているファイルを含む）の状態を比べる。変わっていれば、その確認の結果を `REPO_MODIFIED` とし、変わったパスを示す。
  - **判定**（ファイルごと。監査の再現テストのための自明な Red の判定 `TRIVIAL_RED` は使わない。IDEA-042）:
    - チェックポイントでの実行で、実行したテストが1件以上あり、失敗かエラー（テストのファイルの読み込みの失敗を含む）が1件以上あれば Red とする。すべて通れば `NOT_RED`（`ALREADY_GREEN`）。実行したテストが0件、すべてスキップ、構文の誤りなら `NOT_RED`（それぞれの理由を示す）。
    - Red のとき、今のコードでの実行で、実行したテストが1件以上あり、失敗もエラーもなければ `CONFIRMED`。そうでなければ `NOT_GREEN`（すべてスキップを含む）。
    - どちらかの実行が 120 秒で打ち切られれば `TIMEOUT`（プロセスのグループごと止める）。
  - **全体の結果**: どれか1つの確認で `REPO_MODIFIED` があれば `REPO_MODIFIED`。そうでなければ、これまでどおり、どれか1つのファイルが `CONFIRMED` なら `CONFIRMED`、そうでなければ `TIMEOUT`・`NOT_GREEN`・`NOT_RED` の順に最初に当たるもの。Red-First の確認は `SANDBOX_UNAVAILABLE` を出さなくなる（過去の記録の値としては、読めるままにする）。
  - `warn` と `enforce` の扱いは GATE-17 のまま（`enforce` では `CONFIRMED` 以外を検証の失敗にする。`REPO_MODIFIED` も含む）。
  - **記録**: Evidence の `red_first`、イベント `red_first`、`red_first.json` に、実行の方法（`runner`: `clone`）を残す。ファイルごとの結果の項目（`reason`・`reason_detail`・`current_result`・`current_reason`）は変えない。
  - スキル（`/nightly-run`）の Red-First の説明を、この実行の方法と結果に合わせて直す。
- [x] **GATE-21 テストの書き方の規則を、静的なテストにする**: PLAN の作業手順で【手順】として守ってきた、テストの書き方の規則のうち、次の3つを、このリポジトリのテスト（`tests/` の下。保護ファイルの `tests/immunity/` を除く）を静的に調べるテストにする。テーマ G の「手順だけの行を減らす」（v0.11-draft の 2.2）。
  - `git init` を呼ぶときは、ブランチの名前を指定する（`-b <名前>` か `--initial-branch=<名前>`）。リストの形（`["git", "init", ...]`）と、文字列のコマンド（`"git init ..."`）の両方を調べる。名前を指定しないと、既定のブランチの名前が環境の設定（`init.defaultBranch`）で変わり、テストの結果が環境によって変わる。
  - Python 3.10 にない標準ライブラリのモジュール（`tomllib` など。テストの中の一覧に書く）を読み込むときは、`ImportError`（`ModuleNotFoundError` を含む）を捕まえる `try` の中で読み込む（CI は Python 3.10 と 3.12 で動く）。
  - 秘密鍵などに見える目印（`-----BEGIN` と `PRIVATE KEY-----` がそろったもの）を、1つの文字列の定数にそのまま書かない（実行時に組み立てる。CI の gitleaks が本物の秘密として検知する）。
  - 規則に合わない今のテストを直す（`git init` は約 55 か所、目印は2か所）。どうしても対象外にするものは、テストの中の許可の一覧に、理由とともに書く。
- [x] **GATE-22 Red-First の確認で、対象のファイルだけを実行する（AUD-1011）**（不具合は GATE-23 で修正）: GATE-20 の一時クローンでの実行で、対象のテストのファイルそのものだけを読み込んで実行する。下のディレクトリにある同じ名前の別のファイル（例: 対象が `tests/test_a.py` のときの `tests/sub/test_a.py`）は実行せず、その結果を対象のファイルの結果として数えない（中身のない変更しかしていない対象のファイルが、別のファイルの失敗で `CONFIRMED` になるのを防ぐ）。
  - 対象のファイルが、パッケージの中（`__init__.py` のあるディレクトリ）にある場合も、ない場合も、そのファイルだけを実行する。
- [x] **GATE-23 Red-First の確認で、読み込みの例外をエラーとして数える（AUD-1012）**: GATE-20 の一時クローンでの実行で、対象のテストのファイルを読み込むときに起きた例外は、種類を問わず（`ImportError` に加え、`AttributeError`・`NameError`・`SyntaxError`・製品のモジュールが送出する例外など）、そのファイルのエラーとして数える。読み込みの例外で、実行したテストが0件として扱われ、`NO_TESTS_RAN` で `NOT_RED` になること（`enforce` で正しいステップを誤って止めること）はない。
  - 結果の理由は、`ImportError` のときは今と同じ `IMPORT_ERROR`、それ以外は `UNHANDLED_EXCEPTION` とする。`reason_detail` に例外の型の名前を含める。
  - GATE-22（対象のファイルそのものだけを読み込む）は変えない。
- [x] **GATE-24 `REPO_MODIFIED` の示し方（IDEA-044）**: Red-First の確認が `REPO_MODIFIED`（GATE-20）になったときの `reason_detail` に、実行の前後で状態が変わったパスだけを、重ねずに、パスの順に、変わり方（`added`・`modified`・`deleted`）とあわせて示す。前後の状態の行をそのままつないだ形にはしない。
  - 判定（`REPO_MODIFIED` になる条件）は変えない。
- [x] **GATE-25 【機械】の行と、守らせている要件の対応**: PLAN.md の作業手順の、`【機械` で始まる印のある行は、印の中に、その行を守らせている要件の ID を1つ以上書く（`【機械: GATE-13】`。注記は ID の後に全角の括弧で書く。例: `【機械: GATE-13（同じ入力で Checker を2回実行しないことだけは手順）】`）。
  - 静的なテスト（GATE-21 と同じく `tests/` の下）で、PLAN.md の印のある行がすべて ID を持ち、各 ID が SPEC.md にあることを確かめる。ID は、3 章の不変条件（`- **INV-<番号>`）か、4 章の実装済みの要件（`- [x] **<ID>`）でなければならない（まだない要件や、書き誤りを見つける）。
  - 印の自己申告をなくし、【機械】と書いた行の守り手がリポジトリにあることを、テストで確かめる（v0.11-draft の 2.3、IDEA-050）。【手順】から【機械】に移すときは、その要件を先に 4 章に置く。
- [x] **GATE-26 REJECT の再現のコマンドの記録（記録だけ）**: `record-review` は、判定が `REJECT` の Checker の出力に、`REPRODUCE: <コマンド>` で始まる行があれば、そのコマンド（先頭から3つまで）を、Red-First の確認の「今のコードでの成功の確認」（GATE-18・GATE-22）と同じ一時クローン（チェックポイントに、今の作業ツリーの変更を加えたもの）の中で、同じ環境で、1つずつ実行して、結果を査読の記録に残す（v0.11-draft の 2.4、IDEA-049）。
  - 結果: 終了コードが 0 以外なら `PROVEN`（欠陥を示した）、0 なら `UNPROVEN`、120 秒で打ち切ったら `TIMEOUT`、実行の前後で元のリポジトリが変わったら `REPO_MODIFIED`、一時クローンを作れなかったら `UNAVAILABLE`。
  - 査読の記録と、その履歴（GATE-12）に `reproduction`（各要素は `command`・`result`・`exit_code`・出力の末尾の 4000 文字）を残す。イベント `checker_review` に、結果の一覧（`reproduction_results`）を加える。`record-review` は、コマンドごとに `REPRODUCTION: <結果> <コマンド>` の1行を表示する。
  - 判定と終了コードは変えない（REJECT は REJECT のまま。まずは記録だけ）。判定が `APPROVE` か、判定が1つに決まらない出力では、`REPRODUCE:` の行を実行せず、記録もしない。`REPRODUCE:` の行がない REJECT の記録には、`reproduction` を加えない。
  - スキル `/nightly-run` と `PROMPTS.md`・`PROMPTS.en.md` の Checker の指示に、REJECT のときは、欠陥がある間は失敗するコマンド（失敗するテストの実行など）を `REPRODUCE: <コマンド>` の行で3つまで書くこと、そのコマンドはネットワークを使わず、リポジトリの外のファイルを変えないことを書く。
- [x] **GATE-27 振る舞いを保つステップの検査**: `verify-step` は、計画ファイルのステップの題名に `Refactor:` を含むステップ（振る舞いを保つステップ）では、検証スクリプトの前に、チェックポイントから今の作業ツリーまでの変更（追跡されていない新しいファイルを含み、`.gitignore` で無視されたものは含まない）が、次の規則を守っているかを確かめる。Red-First の設定（GATE-16）によらず、`off` のときも行う。
  - テストのファイル（GATE-16 の対象のテストのファイルの判定と同じ）を追加したら `NEW_TEST_FILE`、削除したら `DELETED_TEST_FILE`。
  - 変更したテストのファイルは、チェックポイントの内容と今の内容を、それぞれ Python の構文木にして比べる。製品のパッケージ（`src/` の直下の、`__init__.py` のあるディレクトリの名前。`src/` がなければ、リポジトリの最上位の同じもの）の名前で始まる `import`・`from … import` のモジュール名と、製品のパッケージの名前に `.` を付けたもので始まる文字列の定数（`mock.patch` の差し替え先など）を、同じ印に置き換えてから比べ（行番号などの位置は比べない）、違えば `TEST_SEMANTICS_CHANGED`。どちらかが構文の誤りで読めないときも `TEST_SEMANTICS_CHANGED`。比べる前の置き換えの細かい規則（製品のモジュールをどこから引くかだけを書き換えとして認める）は GATE-29 による。
  - 計画ファイルとリポジトリの最上位の `LESSONS.md` のほかに、拡張子が `.py` でないファイルを追加・変更・削除したら `OTHER_FILE_CHANGED`。`docs/cli.md`・README なども変えない（CLI の引数を変えると DX-4 で `docs/cli.md` も変わるので、CLI の外から見える形も固定される）。
  - 題名に `Red-First` か `Red:` も含むときは `MIXED_DECLARATION`（振る舞いを保つステップは、Red-First の対象にしない）。
  - 結果は、違反が1つもなければ `PRESERVED`、あれば `VIOLATION`。イベント `refactor_check`（タスク・チェックポイント・結果・違反の一覧（各要素は `file` と `kind`）・GATE-28 の数）と、発行する Evidence の記録（`refactor`。結果・違反の一覧・変えたテストのファイル・GATE-28 の対応表）に残す。イベントの書き込みに失敗しても、結果は変えない（INV-8）。
  - `VIOLATION` なら、検証スクリプトを実行せず、Evidence も発行せず、`REFACTOR_CHECK_FAILED:` で始まるメッセージ（違反ごとの `file` と `kind`）を標準エラーに出して終了コード 1 とする。イベント `verify_step` の結果は `REFACTOR_CHECK_FAILED` とし、検証の失敗として数える（GATE-15 の INV-4 の数え方の対象）。
  - 題名に `Refactor:` を含まないステップの動きは変えない。`run` / `teams run` の経路では、この検査を行わない（Red-First と同じ）。
  - 検査の処理は `src/auto_developer/refactor_check.py` にある。
- [x] **GATE-28 移動の対応表を Checker に渡す**: 振る舞いを保つステップ（GATE-27）では、チェックポイントから変わった `.py` のファイルのうち、`tests/` の下にないものについて、定義ごとの対応表を作る。
  - 定義: モジュールの最上位の関数とクラス、クラスの直下のメソッド。名前は `<パス>::<関数名>`・`<パス>::<クラス名>`・`<パス>::<クラス名>.<メソッド名>`。中身は、構文木（行番号などの位置を除く）のハッシュで比べる。クラスは、メソッドを除いた部分（基底クラス・デコレーター・クラスの属性など）を比べる。
  - 分け方: 同じ名前で同じハッシュのもの（数だけ。`unchanged`）、同じ名前でハッシュが変わったもの（`modified`）、ある場所から消えて、別の場所に同じ定義の名前（関数・クラス・メソッドそのものの名前）と同じハッシュで現れたもの（`moved`。`from` と `to`）、それ以外に新しく現れたもの（`added`）と消えたもの（`removed`）。定義でない最上位の文（import・定数など）が変わったファイルは `module_level_changed` に挙げる。
  - 対応表（数の `counts` と各一覧）を、GATE-27 の Evidence の記録に入れ、数をイベント `refactor_check` に入れる。`review-input` は、出力先に `refactor.json`（Evidence の `refactor`。振る舞いを保つステップでないときは `{"result": "SKIPPED"}`）を書く。
  - スキル `/nightly-run` と `PROMPTS.md`・`PROMPTS.en.md` の Checker の指示に、振る舞いを保つステップでは `refactor.json` も渡すこと、`moved` の定義は中身が変わっていないのでロジックの査読は要らないこと、`modified`・`added`・`removed`・`module_level_changed` を重点的に見ること、振る舞いが変わる変更（例外の型、出力の文言、呼び出しの順序、既定値など）を見つけたら REJECT することを書く。
  - 対応表は判定に使わない（記録と査読の材料だけ）。
- [x] **GATE-29 振る舞いを保つステップのテストの比べ方（AUD-1021）**: GATE-27 で、変更したテストのファイルを比べるときは、「製品のモジュールをどこから引くか」だけを書き換えとして認め、「何を使うか」は比べる。次のように置き換えてから構文木を比べる。
  - 製品のモジュール: 製品のパッケージの下の `.py` のファイルから求めたモジュールとパッケージの名前（`src/auto_developer/commands/verify_step.py` は `auto_developer.commands.verify_step`、`__init__.py` はそのパッケージの名前）。チェックポイントの側はチェックポイントのコミットのファイルから、今の側は今の作業ツリーのファイルから求める。
  - 製品のモジュールを名前に束ねる import（`import <製品のモジュール>`。`as` の有無によらない。`from <製品のパッケージ> import <製品のモジュール>`）は取り除き、そのファイルの中でその名前を読み書きするところ（構文木の `Name`）を、すべて同じ印に置き換える。
  - 製品のモジュールから、モジュールでないもの（関数・クラス・定数）を引く `from … import` は、モジュール名だけを同じ印に置き換える。引く名前と `as` の名前は比べる。
  - 製品のパッケージの名前に `.` を付けたもので始まる文字列の定数は、先頭から、製品のモジュールに当たる最も長い部分だけを同じ印に置き換え、残り（`.NightlyOrchestrator` など）は比べる。どのモジュールにも当たらない文字列は、そのまま比べる。
  - これにより、`mock.patch` の差し替え先の名前を変える変更（`pkg.mod.func_a` を `pkg.mod.func_b` に）と、`pkg.` で始まる期待の文字列の変更は、`TEST_SEMANTICS_CHANGED` になる（AUD-1021）。一方、処理を移したモジュールへ差し替え先を向け直すために、製品のモジュールの import を足したり、`patch.object` の第1引数を、別の製品のモジュールを束ねた名前に変えたりする変更は、書き換えとして認める。
  - GATE-27 のほかの規則と、GATE-28 の対応表は変えない。
- [x] **GATE-30 Red-First の確認で、読み込みのときの BaseException もエラーとして数える（AUD-1022）**: GATE-20 の一時クローンでの実行で、対象のテストのファイルを読み込むときに起きた `BaseException`（`SystemExit`・`KeyboardInterrupt` など、`Exception` の下にないもの）も、GATE-23 と同じく、そのファイルのエラーとして数え、結果の印（`===AUTO_DEV_TEST_RESULT===`）を出してから終わる。読み込みのときの `SystemExit` で、結果の印がないまま `EXECUTION_ERROR` になり、`NOT_RED` と判定されること（`enforce` で正しいステップを誤って止めること）はない。
  - テストの実行の中で起きた例外の扱い（unittest が数えるもの）は変えない。
- [x] **GATE-31 Checker に渡す SPEC の節をツールが書く**: `review-input` は、出力先に `spec_excerpt.md` を書く。中身は SPEC.md の、`### 5.1` で始まる最初の行から、その後の最初の `## 6.` で始まる行まで（両端を含む。`awk '/^### 5\.1/,/^## 6\./' SPEC.md` と同じ）。`### 5.1` で始まる行がなければ SPEC.md の全体、`## 6.` で始まる行がなければ最後まで。
  - `record-review` は、`--spec-file` の中身が、今の SPEC.md から同じ規則で切り出したもの、または SPEC.md の全体と同じであること（前後の空白は比べない）を確かめ、違えば、`CHECKER_POLICY_VIOLATION:` で始まり `spec_excerpt.md` に触れるメッセージを出して終了コード 4 とする。これまでの「SPEC.md の中の、空でない連続した一部分であればよい」を置き換える。要約や書き換えを拒むこと（GATE-13）は変えない。
  - チームの worktree でも同じ（その worktree の SPEC.md から切り出す）。`run` の経路（GATE-7）は変えない。
  - スキル `/nightly-run` の手順（単一チームとチームの両方）の「`SPEC.md` の関係する節を、そのまま `<review_dir>/spec_excerpt.md` に書き出す」を、「`review-input` が書いた `<review_dir>/spec_excerpt.md` を、変えずに Checker と `record-review` に渡す」に直す。`review-input` が書くファイルの一覧にも `spec_excerpt.md` を加える。
- [x] **GATE-32 Checker の止めない指摘の記録**: Checker が、止めるほどではないが気づいた点を、判定とは別に書けるようにし、`record-review` が記録に残す。
  - 指示: `PROMPTS.md` の Checker 無記憶査読プロンプト（と、それに合わせた `scripts/checker_client.py` の依頼の文。EVAL-1）、`PROMPTS.md`・`PROMPTS.en.md` の「差分を査読する」の節、スキル `/nightly-run` の Checker の指示に、「止めるほどではないが気づいた点があれば、判定にかかわらず `NOTE: <内容>` の行で10行まで書く（判定行より前。NOTE は判定を変えない）」ことを加える。ほかの指示の文は変えない。
  - `record-review` は、Checker の出力から `NOTE:` で始まる行（前の空白は無視）を、出てきた順に最大 10 行、それぞれ 500 文字まで読み、査読の記録（GATE-5）と履歴（GATE-12）に `checker_notes`（文字列の一覧）として残す。`NOTE:` の行がなければ、記録にこの項目を加えない（今の記録の形を変えない）。イベント `checker_review`（RPT-3）には、`NOTE:` の行があるときだけ `notes_count` を加える。
  - 判定の読み取り（GATE-5）、終了コード、REJECT の再現（GATE-26）は変えない。
- [x] **GATE-33 止めない指摘は問題だけにする**: GATE-32 の指示の文（PROMPTS.md の無記憶査読プロンプトと「差分を査読する」の節、PROMPTS.en.md、スキル `/nightly-run`、`scripts/checker_client.py`）を、「止めるほどではないが問題だと思う点があれば、判定にかかわらず `NOTE: <内容>` の行で10行まで書く（判定行より前。NOTE は判定を変えない。SPEC どおりであることの確認など、問題でないことは NOTE に書かない）」に変える。`record-review` の読み方（GATE-32）は変えない。
- [x] **GATE-34 Checker のクライアントの来歴**: `scripts/checker_client.py`（EVAL-1）を、次のように直す。
  - `--extra-file <パス>`（何度でも指定できる）を加える。依頼の文は、今の `--- SPEC.md ---` と `--- GIT DIFF ---` の後に、指定した順に `--- <ファイルの名前（パスの最後の部分）> ---`（改行の後に中身）を続けたもの（振る舞いを保つステップの `refactor.json`、Red-First の `red_first.json` などを渡すため）。指定しなければ、依頼の文は今と同じ。
  - 使ったトークン数のファイル（`<--out>.usage.json`）に、今の項目（`model`・`input_tokens`・`output_tokens`）に加えて、`request_model`（依頼に使ったモデルの名前）、`response_model`（API の応答の `model`。なければ null）、`response_id`（応答の `id`。なければ null）、`stop_reason`（応答の `stop_reason`。なければ null）、`spec_sha256`・`diff_sha256`（読んだ SPEC の切り出しと差分のファイルのバイト列の SHA-256）、`extra_files`（`--extra-file` ごとの `name` と `sha256`）、`output_sha256`（`--out` に書いたバイト列の SHA-256）、`client`（`"scripts/checker_client.py"`）を書く。
- [x] **GATE-35 record-review での Checker の来歴の照合**: `record-review` に `--checker-usage <ファイル>` を加える。指定しなければ、`--checker-output` のファイルの名前に `.usage.json` を足したファイルがあれば、それを使う。
  - 来歴のファイルがあれば、次をすべて確かめる: `output_sha256` が `--checker-output` のファイルのバイト列の SHA-256 と一致する、`spec_sha256` が `--spec-file` の、`diff_sha256` が `--diff-file` のバイト列の SHA-256 と一致する、`request_model` が `--checker-model` と同じ、`response_model` があればその系統（INV-6 の系統の判定）が `--checker-model` の系統と同じ。
  - すべて合えば、査読の記録と履歴（GATE-5・GATE-12）に `checker_provenance`（`status: "VERIFIED"` と、`request_model`・`response_model`・`response_id`・`stop_reason`・`extra_files`）を残す。
  - 1つでも合わなければ、記録を書かずに、合わなかった項目を `CHECKER_POLICY_VIOLATION:` で標準エラーに出し、終了コード 4（commit-step の INV-6 の拒否と同じ扱い）。来歴のファイルが読めない・JSON でない・項目が足りないときも同じ。
  - 来歴のファイルがなければ、`checker_provenance` に `status: "ABSENT"` を残して、今までどおり記録する（クライアントを使わない Checker の呼び方を止めない）。
  - イベント `checker_review`（RPT-3）に `checker_provenance`（`VERIFIED` か `ABSENT`）を加える。判定の読み取り（GATE-5）、NOTE（GATE-32）、REJECT の再現（GATE-26）は変えない。
- [x] **GATE-36 主な経路での Checker のクライアントの使い方**: スキル `/nightly-run` の Checker を呼ぶ手順（単一チームとチームの両方）に、`python scripts/checker_client.py --model <Checker のモデル> --spec-file <review_dir>/spec_excerpt.md --diff-file <review_dir>/diff.patch --extra-file <review_dir>/red_first.json [--extra-file <review_dir>/refactor.json ...] --out <Checker の出力>` で Checker を呼ぶこと（クライアントの使えない Checker の呼び方では来歴が `ABSENT` になること）を書く。PROMPTS.md・PROMPTS.en.md の「差分を査読する」の節にも同じことを1文で書く。要点をテストで確かめる。
- [x] **GATE-37 応答のモデルの系統は、組み込みの判定だけで決める（AUD-1031）**: `record-review` の来歴の照合（GATE-35）で、`response_model` の系統は、`--checker-family`（明示の系統）を使わずに、モデルの名前からの組み込みの判定（INV-6）だけで決める。系統が分からない（`unknown`）ときは、一致としない（記録を書かずに `CHECKER_POLICY_VIOLATION:` で終了コード 4）。`request_model` と `--checker-model` の比べ方、ハッシュの照合、来歴がないときの `ABSENT` は変えない。
- [x] **GATE-38 不変条件の節の書き出し**: `review-input` は、`spec_excerpt.md`（GATE-31）に加えて、SPEC の不変条件の節を出力先の `invariants.md` に書く。
  - 不変条件の節は、`## ` で始まり、見出しに「不変条件」か「invariant」（大文字と小文字を区別しない）を含む最初の行から、次の `## ` で始まる行の前まで（なければ最後まで）。そのような見出しがなければ、`invariants.md` を書かない。
  - チームの worktree の中で実行したときは、`spec_excerpt.md` と同じく、その worktree の SPEC.md から切り出す。
  - `spec_excerpt.md`・`diff.patch` など、ほかの出力と `record-review` の照合（GATE-31・GATE-35）は変えない。
- [x] **GATE-39 不変条件を Checker に渡す手順**: スキル `/nightly-run` の Checker を呼ぶ手順（単一チームとチームの両方）と、PROMPTS.md・PROMPTS.en.md の「差分を査読する」の節の Checker のクライアントの使い方（GATE-36）に、`<review_dir>/invariants.md` があれば `--extra-file <review_dir>/invariants.md` で Checker に渡すことを書く。要点をテストで確かめる。
- [x] **GATE-40 確認の行を NOTE として数えない**: Checker の `NOTE:` の行（GATE-32）のうち、問題がないと確かめただけの行（確認の行）を、指摘と分けて扱う。
  - 見分け方（`auto_developer.runner` の `is_confirmation_note`・`split_checker_notes`）: NOTE を「。」で文に分け、最後の文が問題のないことを述べる言い方（「問題ありません」「問題ない」「適切です」「妥当です」「SPEC どおり」「範囲内」「確認済み」「改ざんや無効化はなく」など）を含み、NOTE のどこにも強い指摘の言い方（「おそれ」「確認したい」「望ましい」「してください」「SPEC にない」「実害は小さい」「分からない」「なりうる」など）がなく、最後の文より前に弱い指摘の言い方（「外れ」「弱い」「ずれ」「合わない」「壊れ」「不要」「ただし」など）がないときだけ、確認の行とする。本当の指摘を確認の行にしないことを優先する（見逃した確認の行は、今までどおり指摘として残る）。
  - 正解付きの集まり `tests/fixtures/checker_notes/labeled_notes.json`（`confirmation`・`problem`・`borderline`。Claude が正解を付けた評価の資料）で、`problem` の行を確認の行にしないこと（0 件）と、`confirmation` の行を 23 行以上、確認の行にすることを確かめる。
  - `record-review` は、指摘を今までどおり `checker_notes` に、確認の行を `checker_note_confirmations`（あれば）に記録する。`checker_review` のイベントの `notes_count` は指摘の数だけにし、確認の行があれば `note_confirmations_count` を足す。
  - `land finish`（LAND-3）の出力の `review` の `notes` は指摘だけにし、確認の行は `note_confirmations` に出す。
  - 失敗の台帳（RPT-18）は記録の `checker_notes` を、Checker の評価（EVAL-6）は出力をそのまま読む。
- [x] **GATE-41 確認の行の見分け方の手直し**: GATE-40 の見分け方で、最後の文に逆接（「が、」「けど、」「けれど、」「けれども、」「ものの、」「一方で、」「一方、」「とはいえ、」）があるときは、最後の逆接より後ろの部分だけで「問題のない言い方」を見る（「Aとして許容するが、Bは否めない」は B で判断する。「弱い確認だが、確認としては足りる」は確認の行のまま）。強い指摘の言い方に「否めない」を足す。
  - 実際の査読で取り違えた行は `tests/fixtures/checker_notes/regressions.json` に足していく（`labeled_notes.json` は変えない）。`labeled_notes.json`（変えない）と `regressions.json` の両方で、`problem` の行を確認の行にしないこと（0 件。R001 を含む）と、`labeled_notes.json` の `confirmation` の行を 23 行以上、確認の行にすることを確かめる。

### 4.3 RCV — 失敗時の保全と復旧

- [x] **RCV-1 隔離**: 失敗したら、追跡しているファイルの変更を隔離ブランチ（`quarantine/<id>-<時刻>`。チームでは TEAM-23 の名前）にコミットし、未追跡ファイルと無視ファイル（機密を除く。INV-5）を含む作業ツリー全体を、スナップショット（`.dev/quarantines/snapshot_task_<id>_<時刻>.tar.gz`）と照合用の一覧（`manifest_task_<id>_<時刻>.json`）に退避する。新しく作った未追跡のファイルは、隔離ブランチには入らず、スナップショットにだけある（RCV-6 で案内する）。そのうえで本線をチェックポイントに完全に戻し（`git status --porcelain` が空）、`logs/nightly/task_<id>_failure.log` に各試行のログを残して終了コード 1 で停止する。
- [x] **RCV-2 状態の永続化**: ジョブの状態（`QUEUED` / `RUNNING` / `SUSPENDED` / `COMPLETED` / `FAILED`）と段階を `.dev/job_state.json` に原子的に書き込む。
- [x] **RCV-3 再開**: `run --resume` は、再開可能な状態で、HEAD がチェックポイントと一致するときだけ再開する。コミット済みのタスクを二重にコミットしない。
- [x] **RCV-4 クラッシュ復旧**: `auto-dev recover inspect | plan | apply` は、中断したジョブの状態を診断し、修復の計画を示し、冪等に適用する。オーケストレーターが動作中なら適用を拒否する。
- [x] **RCV-5 失敗ログの原因**: `logs/nightly/task_<id>_failure.log` の先頭に、次の2行を書く。
  - 失敗した段階（`Failure Phase:`。例: `PROTECTED_FILES`, `MAKER_NO_DIFF`, `VERIFY`, `CHECKER_REJECT`, `BOUNDARY`）
  - 原因（`Reason:`。保護ファイルの違反なら、そのファイルの一覧）
- [x] **RCV-6 隔離の案内**: 隔離（RCV-1。`rollback-step`、`run`、`teams run` の経路）のあと、隔離ブランチにはなくスナップショットにだけある新しいファイル（隔離の直前に `git ls-files --others --exclude-standard` で求めた、Git が追跡しておらず `.gitignore` でも無視されていないファイル。機密を除く。INV-5）の一覧と、それを取り出すコマンド（`tar xzf <スナップショット> <パス>...`）を表示し、失敗ログ（RCV-5）にも書く。該当するファイルがない場合は、その旨を1行で示す。今の出力の1行目（`rollback-step` の `ROLLED BACK TO ...`）は変えない。
  - 一覧と案内を求める処理が失敗しても、本線の復元（RCV-1）は最後まで行い、一覧を作れなかったことと理由を1行で示す。
- [x] **RCV-7 隔離で消えるファイルをなくす（INV-3）**: 隔離（RCV-1。`rollback-step`、`run`、`teams run` の経路）を、次のように変える。
  - 隔離の前に、Git が追跡しておらず `.gitignore` でも無視されていないファイル（`git ls-files --others --exclude-standard`）のうち、機密の規則（INV-5。名前と中身）でスナップショットから除外されるものを求める。
  - それらのファイルは、`git clean` の前に `git hash-object -w` で Git のオブジェクトとして書く。隔離ブランチ・スナップショット・Bundle には入れない（INV-5 は変えない）。スナップショットの照合用の一覧（manifest）に、パスとオブジェクトの SHA を記録する（中身は書かない）。
  - 保全の段階で失敗した場合（残すべきファイルを決めるための `git ls-files --others --exclude-standard`、機密の判定のためのファイルの読み取り、`git hash-object -w` のどれかの失敗。オブジェクトを1つでも書けなかった場合を含む）は、隔離ブランチの作成・本線の復元・`git clean` のどれも行わず、作業ツリーをそのままにして終了コード 1 とし、書けなかったファイルと理由を示す（INV-3: 退避が終わる前に消さない）。
  - RCV-6 の案内を直す。「スナップショットにだけある新しいファイル」の一覧と `tar xzf` のコマンドには、実際にスナップショットに入ったファイルだけを並べる。Git のオブジェクトとして残したファイルは、別の見出しで、ファイルごとに `git cat-file -p <SHA> > <パス>` の形の取り出し方を示す。失敗ログ（RCV-5）にも同じものを書く。ファイルの中身は表示しない。
  - 今の出力の1行目（`rollback-step` の `ROLLED BACK TO ...`）と、失敗ログの先頭の2行（RCV-5）は変えない。
  - 保全が終わった後の、RCV-6 の一覧と案内を作る処理の失敗は、RCV-6 のとおり、一覧を作れなかったことを示して本線の復元を最後まで行う。
- [x] **RCV-8 取り出し方の案内のディレクトリ**: RCV-7 の `git cat-file -p <SHA> > <パス>` の案内で、パスにディレクトリが含まれる場合は、`mkdir -p '<ディレクトリ>' && git cat-file -p <SHA> > '<パス>'` の形で示す（隔離の `git clean -fd` で、新しいディレクトリごと消えているため）。パスは、シェルの引用符で正しく囲む。
- [x] **RCV-9 隔離のときの秘密の検査のファイル名**: 隔離ブランチへのコミットの前の秘密の検査（`sanitize_staged_changes`。GATE-10・RCV-1 の経路）は、ステージしたファイルの一覧を、ファイル名が引用符で囲まれない形（`-z`）で読む。日本語などを含むファイル名も、検査をされずに隔離ブランチにコミットされることはない。
  - ファイルを読めない場合（消えた・ディレクトリなど）は、今までどおり検査の対象にしない。ただし、名前の読み方の誤りで対象から外れることはなくす。

### 4.4 RPT — レポートと計測

- [x] **RPT-1 Morning Brief**: `NIGHTLY_REPORT.md` には、成果の要約、確認コマンド（検証用と利用用を分けて示す）、初期チェックポイントと最終コミット、隔離ブランチと失敗理由、人間が判断すべきこと、監査の結果を記載する。失敗時の案内は、実行できる手順（隔離ブランチの確認・引き継ぎ・破棄）に限る。
- [x] **RPT-2 単独でのレポート生成**: `auto-dev report` は、ジョブ状態ファイルがなくても、Git・PLAN.md・監査レコード・監査結果からレポートを生成する。`brief` と `bundle` の実行時にもレポートを最新化する。
- [x] **RPT-3 イベントログ**: `verify_step`, `commit_step`, `rollback_step`, `checker_review`, `audit_stage` のイベントを `events.jsonl` に追記だけで記録する。書き込みに失敗しても `METRICS_WARNING:` を出すのみとする（INV-8）。
- [x] **RPT-4 フェーズ集計**: `auto-dev metrics [--phase N] [--json] [--append-to PATH]` は、フェーズごとの指標と直前のフェーズとの差を出力する。指標ごとに、イベントログ由来か Git 由来かを示す。算出できない指標は推定値で埋めずに null とする。指標の定義は METRICS.md に書く。
- [x] **RPT-5 判断待ちの表示**: チームのジョブがあるときの `brief` と `NIGHTLY_REPORT.md` で、「判断待ちの事項」節には、そのジョブで人間が判断すべきことだけを表示する。判断すべきことがなければ「なし」とし、単一チーム用の文言を出さない。
- [x] **RPT-6 レポートと Bundle の順序**: `auto-dev run` は、成功時・失敗時とも、Bundle の出力先を先に決め、そのパスを含むレポートを書いてから Bundle を作る。Bundle に入る `NIGHTLY_REPORT.md` は、その実行の結果を表す。
- [x] **RPT-7 チームのジョブのレポート**（不具合は RPT-8 で修正）: チームのジョブを実行した後の `NIGHTLY_REPORT.md` と `brief` に、チームごとに次を表示する。
  - 完了したタスク
  - 各タスクの Checker の判定とモデル名（保全済みの Bundle、または worktree の Evidence の記録から読む）
  - `NO_CHANGES` のチームはその旨
  - 「最新コミット (HEAD)」の代わりに RC コミットを示し、main（基点）が変更されていないことがわかる表示にする。単一チームのレポートは変えない。
- [x] **RPT-8 チームのジョブのレポートの修正（RPT-7 の欠陥）**: 次の4点を直す。
  - 「main（基点）は変更されていない」と表示するのは、記録された基点のコミットと、今の基点の ref が指すコミットの両方が取れて、一致する場合に限る。どちらかが取れなければ「不明」と表示する。値がないときの既定を「未変更」にしない。
  - Checker・Maker のモデル名は、そのタスクの Evidence の記録（保全済みの Bundle、または worktree）からだけ読む。記録がなければ「記録なし」と表示し、ジョブの設定やイベントログから補わない。
  - 単一チームの要約の集計の挙動は、1de845d の時点に戻す。
  - パスの先頭の `./` は、接頭辞としてだけ取り除く。
- [x] **RPT-8 監査の報告**: `NIGHTLY_REPORT.md` と `brief` の監査の節を、次のように直す。
  - **監査だけの実行**: その実行で新しく完了したタスクがなく、監査を行った場合は、「0 / N 件のタスクが正常に完了」ではなく、「監査だけの実行（計画のタスクは N 件すべて完了済み）」と示す。「すべての予定タスクがコミットされた」「`git log --oneline -n 0`」の案内は出さない。
  - **監査の深さ**: 監査の範囲（AUDIT-6）、組の数（AUDIT-7）、組ごとの入力と出力（うち考えた部分）のトークン数を示す。出力のうち考えた部分が、入力 1 万トークンあたり 100 トークンに満たない組があれば、「監査役の考えた量が入力に比べて少ない（弱い保証）」と注意を出す（判定は変えない）。
- [x] **RPT-9 失敗の台帳**: `auto-dev failures` を加える。フェーズをまたいで、次のものを、記録のファイルを読むだけで集める（git を呼ばず、`--out` を指定したときのほかは何も書かない）。
  - イベント（RPT-3）から: Checker の REJECT（`checker_review` の判定が `REJECT` のもの。理由と、あれば再現の結果の一覧 `reproduction_results`）、`PASSED` でない検証（`verify_step` の結果が `FAILED`・`RED_FIRST_NOT_CONFIRMED`・`REFACTOR_CHECK_FAILED`・`CIRCUIT_BREAKER` などのもの。試行の回数と終了コード）、隔離（`rollback_step`。理由）。どれも、フェーズ・タスク・時刻を持つ。
  - 査読の履歴（GATE-12）から: 判定が `REJECT` の記録ごとに、記録の場所、タスク、理由、Checker の出力のうち最後の判定の行より前の部分（末尾の 1500 文字まで）。Evidence の場所（通常のリポジトリでは `.git/nightly_evidence/`）の直下と、その `archive/` の下のディレクトリの両方を読む。
  - 検証のログ（DX-17）から: 終了コードが 0 でない試行のログに出る、失敗したテストのモジュール（並列の実行の `FAIL test_<名前> (` の行と、unittest の `FAIL:`・`ERROR:` の行から読む）と、そのログの場所。2つ以上の別のタスク（ディレクトリとタスクの組）で失敗したモジュールを `repeated_failing_test_modules` に挙げる。
  - 計画ファイルの `## 作業手順` の節の、`【機械` で始まる印の行と `【手順` で始まる印の行の数（`procedure_lines`。【手順】の行を減らしていく目安）。
  - 出力: 既定は人が読む要約（種類ごとの数、フェーズごとの数、繰り返し失敗したテストのモジュール、最近の REJECT の理由 10 件、作業手順の行の数）。`--json` で全部を JSON で出す。`--out <ファイル>` で JSON をそのファイルに書く（親のディレクトリがなければ作る）。`--phase <N>` で、そのフェーズに絞る（イベントはフェーズ、査読の履歴と検証のログは `archive/phase<N>` と、N が計画ファイルの今のフェーズなら直下）。
  - 記録がない、または読めないファイルは飛ばす（誤りにしない）。終了コードは 0。処理は `src/auto_developer/learning.py` に置き、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。
- [x] **RPT-10 規則の案を出すスキル `/nightly-learn`**: `skills/nightly-learn/SKILL.md` を置き、`plugin.json` の `suggestedPrompts` と、README.md・README.en.md のスキルの表に加える。スキルに書く手順:
  - `auto-dev failures --json --out .dev/learn/failures.json` で台帳を作り、LESSONS.md、計画ファイルの作業手順（とくに【手順】の行）、BACKLOG.md と合わせて読む。
  - 同じ種類の失敗が、2つ以上の別のタスクかフェーズで起きているものをまとめる。根拠として、フェーズ・タスク・記録の場所を挙げる。
  - まとめごとに、対策の案を1つ、次の優先順位で選ぶ: 構造（設計で起きなくする）→ 型 → 機械の検査（lint・静的なテスト・検証スクリプト・auto-dev の検査）→ テスト（免疫テストの案）→ 文書（LESSONS.md・計画ファイルの【手順】）。文書は、判断が要って機械にできないものだけにする。【手順】の行を【機械】に移す案のときは、その行を挙げ、記録にある実際の逸脱でその検査が失敗することの確かめ方を書く。
  - 結果を `.dev/learn/proposals.md` に書く。SPEC.md・計画ファイル・LESSONS.md・BACKLOG.md・保護ファイル・テストは変えない（案を出すだけ。決めるのは人間で、採った案は後のフェーズの準備で要件にする）。
  - スキルの存在と、上の手順の要点（コマンド、出力の場所、優先順位、変えないもの）をテストで確かめる。
- [x] **RPT-11 台帳の精度**: `auto-dev failures`（RPT-9）を、次のように直す。
  - 失敗したテストのモジュールの読み取り（AUD-1025）: unittest がテストのモジュールを読み込めなかったときの行（`ERROR: test_foo (unittest.loader._FailedTest.test_foo)`）からは、`unittest` ではなく、括弧の中の最後の要素（`test_foo`）を失敗したモジュールとして記録する。
  - 検証のログの失敗の場所: 終了コードが 0 でない試行のログ（`verify_log_failures` の各項目）に、`failed_section` と `kind` を加える。`failed_section` は、ログの本文で最後に出た、検証スクリプトの段の見出しの行（`=== [<k>/<n>] <名前> ===` の形）の、`[<k>/<n>] <名前>` の部分（見出しがなければ null）。`auto-dev init` の検証スクリプトの雛形と、このリポジトリの検証スクリプトは、この形の見出しを出す。テストの出力に出る、ほかの形の `=== ... ===` の行は見出しとしない。`kind` は、失敗したテストのモジュールが1つ以上あれば `tests`、なければ `other`。
  - 最後に起きたフェーズ: 台帳に `recency` を加える。種類（`checker_reject`・`verify_failure`・`rollback`・`review_history_reject`・`failing_verify_log`）ごとに、記録があるいちばん大きいフェーズの番号を `last_phase`（`Phase <N>` の形。記録がなければ null）、計画ファイルの今のフェーズの番号との差を `phases_since_last`（どちらかが分からなければ null）とする。`--phase` を指定したときは、絞った後の記録で数える。
  - `by_phase` は、フェーズの番号の小さい順に並べる（番号のないものは最後）。人が読む要約のフェーズごとの数も同じ順にし、種類ごとの最後に起きたフェーズ（と今のフェーズとの差）の行を加える。
  - 記録のファイルを読むだけで git を呼ばないこと、終了コードが 0 であること、処理を `learning.py` に置くこと（RPT-9）は変えない。
- [x] **RPT-12 解決済みの失敗の扱い（`/nightly-learn`）**: `skills/nightly-learn/SKILL.md` の手順を、次のように直す。
  - 読むものに、`docs/history/LESSONS-mechanized.md`（機械が守るようになった教訓）と `docs/history/BACKLOG-done.md`（対応が済んだ項目）を加える（ファイルがなければ飛ばす）。
  - まとめごとに、最後に起きたフェーズ（台帳の各記録の `phase` のいちばん新しいもの）と、すでにある対策（SPEC.md の [x] の要件、計画ファイルの【機械】の行、上の2つのファイルの項目）を書く。
  - すでに対策があり、かつ最後に起きたのが今のフェーズより 10 フェーズ以上前のまとめには、案を出さない。`.dev/learn/proposals.md` の「解決済みと見られるもの」の節に、1行ずつ（まとめの名前、最後に起きたフェーズ、対策）挙げる。
  - 案は、最後に起きたフェーズの新しい順に並べる。
  - 変えないもの（RPT-10）に、`docs/history/` の下のファイルを加える。
  - 上の要点（読む2つのファイル、10 フェーズ、「解決済みと見られるもの」の節、並べ方、`docs/history/` を変えないこと）をテストで確かめる。
- [x] **RPT-13 Python 3.10 の読み込みの失敗の行（AUD-1026）**: `auto-dev failures`（RPT-9・RPT-11）の、検証のログからの失敗したテストのモジュールの読み取りで、unittest がテストのモジュールを読み込めなかったときの行を、Python のどの版の形でも、読み込めなかったモジュールの名前で記録する。
  - Python 3.11 以降の形 `ERROR: test_foo (unittest.loader._FailedTest.test_foo)`: 括弧の中の最後の要素（`test_foo`。RPT-11 のとおり）。
  - Python 3.10 の形 `ERROR: test_foo (unittest.loader._FailedTest)`（括弧の中が `unittest.loader._FailedTest` だけ）: 括弧の前の名前（`test_foo`）。
  - どちらの形でも `unittest` を失敗したモジュールとして記録しない。ほかの行の読み方（並列の実行の `FAIL test_<名前> (` の行、`tests.` で始まる名前、それ以外の名前の最初の要素）は変えない。
- [x] **RPT-14 台帳に監査の指摘と判定を入れる**: `auto-dev failures`（RPT-9）の台帳に、次を加える。記録のファイルを読むだけで git を呼ばないこと、終了コードが 0 であることは変えない。
  - `audit_stages`: イベント（RPT-3）の `audit_stage` ごとに、フェーズ・`head`・`status`・`findings_by_severity`。指摘が0件の監査も挙がる。
  - `audit_findings`: `.dev/audit/findings/*.json` の指摘ごとに、`finding_id`・`severity`・`status`・`location`・`spec_reference`・`description`（先頭の 500 文字まで）と、フェーズ（指摘の `target_commit` と `head` が一致する `audit_stage` のイベントのフェーズ。なければ `unknown`）と、AUDIT-13 の最後の判定（`verdict`・`fixed_in`・`note`。判定がなければ null）。
  - `counts` に `audit_findings`・`audit_real`・`audit_false_positive`・`audit_unjudged`（判定のないもの）を、`recency`（RPT-11）に `audit_finding` を加える。
  - `--phase` を指定したときは、`audit_stages` と `audit_findings` もそのフェーズに絞る。
  - 人が読む要約に、監査の節（判定ごとの数と、判定のない指摘の ID とフェーズ。最大 10 件）を加える。
- [x] **RPT-15 `/nightly-learn` で監査の指摘を扱う**: `skills/nightly-learn/SKILL.md` の手順に、次を加える。
  - 台帳の `audit_findings` のうち、判定が `real` のものを、ほかの失敗と同じようにまとめの材料にする（最後に起きたフェーズは指摘のフェーズ）。`fixed_in` が、準備（SPEC・計画・契約書）の書き漏らしを示すものは、準備の側の失敗としてまとめる。
  - 判定が `false_positive` のものが2つ以上の別のフェーズで同じ種類なら、監査役への依頼（監査の範囲・依頼の文）への対策の案として、同じ優先順位で案を出す。
  - 判定のない指摘は、案の材料にせず、`.dev/learn/proposals.md` の「判定のない監査の指摘」の節に1行ずつ（ID、フェーズ、場所）挙げ、`auto-dev audit-verdict` で判定を記録するよう人間に求める。
  - 上の要点（`audit_findings`、`real`・`false_positive` の扱い、「判定のない監査の指摘」の節、`auto-dev audit-verdict`）をテストで確かめる。
- [x] **RPT-16 読むだけの処理の、記録のファイルの読み込み（AUD-1027）**: 新しい `src/auto_developer/record_io.py` に、記録のファイルを読む関数 `read_text_lenient(path)` を置く。
  - ファイルがない、または読めない（`OSError`）ときは `None` を返す。UTF-8 として読み、UTF-8 でないバイトは置き換える（例外にしない）。
  - 失敗の台帳（`src/auto_developer/learning.py`）と、判定の読み込み（`src/auto_developer/audit/verdicts.py` の ID ごとの最後の判定を読む関数）は、記録のファイルをすべてこの関数で読む。この2つのファイルでは、ほかの方法（`read_text`・`read_bytes`・`open`）で読まない（判定を書くための追記の `open` は除く）。これを静的なテスト（構文木）で確かめる。
  - `.dev/audit/verdicts.jsonl` に UTF-8 でないバイトや JSON でない行があっても、`auto-dev failures` は終了コード 0 で、読める行の判定は使う（RPT-9 の「読めないファイルは飛ばす」）。
  - 台帳の出力（項目と値）は変えない。
- [x] **RPT-17 見送った案の扱い（`/nightly-learn`）**: `skills/nightly-learn/SKILL.md` の手順に、次を加える。
  - BACKLOG.md の項目のうち、先頭の（）に「見送り」と書いたもの（人間が見送った案）を読む。
  - まとめの対策が、見送った項目と同じものなら、案を出さず、`.dev/learn/proposals.md` の「人間が見送ったもの」の節に1行ずつ（まとめの名前、BACKLOG の ID、最後に起きたフェーズ）挙げる。見送りの理由の後に新しい記録があるときは、その行にそう書く（案にはしない。決めるのは人間）。
  - 上の要点（「見送り」の印、「人間が見送ったもの」の節）をテストで確かめる。
- [x] **RPT-18 台帳に止めない指摘を入れる**: `auto-dev failures`（RPT-9）の台帳に、査読の記録と履歴（GATE-12。Evidence の場所の直下と `archive/` の下）の `checker_notes` を、記録ごとに（フェーズ・タスク・判定・記録の場所と、指摘の一覧）`checker_notes` として加え、`counts` に `checker_notes`（指摘の行の合計）を加える。人が読む要約に、新しいものから 10 行までの指摘（フェーズ・タスクつき）を出す。`--phase` で絞れる。読むだけ・終了コード 0（RPT-9）は変えない。
  - スキル `/nightly-learn`（RPT-10）の読むものに、台帳の `checker_notes` を加える（同じ種類の指摘が2つ以上のタスクで出ていれば、ほかの失敗と同じようにまとめの材料にする）。
- [x] **RPT-19 台帳で同じ査読を二度数えない（AUD-1030）**: `auto-dev failures` の `checker_notes`（RPT-18）は、査読の記録の履歴（`reviews/task_*/history/*/review.json`。GATE-12）があるタスクでは履歴だけを読み、最新の記録（`reviews/task_*.json`）は読まない。履歴のないタスクだけ、最新の記録を読む（GATE-12 より前の記録のため）。Evidence の場所の直下と `archive/` の下の両方で同じ。`counts` の `checker_notes` と要約もこの一覧から数える。
- [x] **RPT-20 着地の集計（`auto-dev land report`）**: `auto-dev land report [--phase <名前>|all] [--json]`。イベントの記録の `land_begin`・`land_finish` を、フェーズ（既定は PLAN.md の今のフェーズ。`all` ならすべて）で絞り、タスクごとに集計する。
  - タスクごと: 題名、`finish` の回数、状態の並び、最後の状態、最初の `land_begin` から最後のイベントまでの秒数、`finish` の秒数の合計、失敗の回数、判定の並び、来歴の状態の並び、指摘の数、確認の行の数、トークン数、費用の目安、関門のハッシュ（すべて同じなら `gate_consistent` が真）。
  - 全体: タスクの数、コミットした数、止まった数、1回で通った数（`finish` が1回でコミット）、`finish` の回数、最初から最後までの秒数、指摘と確認の行の数、トークン数、費用の目安、関門のハッシュがすべて同じか。
  - 費用の目安: 100 万トークンあたりの米ドルを、`claude-sonnet-5-5` は入力 2・出力 10、`claude-opus-5-5` は入力 4・出力 20 として計算する。表にないモデルの費用は null（合計も null）。
  - `--json` なら JSON、なければ人が読む形で標準出力に出し、終了コード 0（記録がなくても 0）。記録は書かない。
  - 処理は `src/auto_developer/land_report.py` に置き、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。`docs/cli.md` を作り直す（DX-4）。
- [x] **RPT-21 費用の表は名前の完全一致**: `land report`（RPT-20）の費用の目安は、Checker のモデルの名前（前後の空白を除き、小文字にしたもの）が表の名前と完全に一致するときだけ計算し、ほかは null にする（日付などが付いた名前、`claude-opus-5-5-20260101` なども null）。
- [x] **RPT-22 `land report` に受付を出す**: `land report`（RPT-20）は、イベントの記録の `intake_review`・`intake_adopt` を、フェーズで絞らずに（受付はフェーズの前のため）集計し、JSON の `intake`（`reviews`・`approve`・`reject`・`undecided`（どちらでもない判定）・`adopted`・`names`（受付の名前を重ねず並べる）・`input_tokens`・`output_tokens`・`cost_usd`（RPT-21 の単価。分からないモデルが 1 つでもあれば空））に出す。文字の出力では、査読か採用が 1 つ以上あるときだけ、`Intake: reviews=… approve=… reject=… undecided=… adopted=… tokens=…/… cost=…` の行を足す。着地の集計（`summary`）は変えない。

### 4.5 BDL — 提出パッケージ（Evidence Bundle）

- [x] **BDL-1 生成**: `auto-dev bundle` は、Git 履歴、ソースのスナップショット、監査レコード、ジョブ状態、ログ、`NIGHTLY_REPORT.md`, `PLAN.md`, `SPEC.md`, `BACKLOG.md`、監査結果を1つの ZIP にまとめる。機密と OS の不要ファイルは除外し、`bundle_manifest.json` に全ファイルの SHA-256 を記録する。ジョブが完了したときにも自動で生成する。
- [x] **BDL-2 検証**: `auto-dev verify-bundle <zip> [--json]` は、ファイルのハッシュ、Evidence とコミットの Tree SHA の一致、SPEC の不変性、Checker の承認を検証して、終了コード 0 / 1 で判定する。監査後に実装が変わっていれば `AUDIT_OUTDATED`、未解決の P0/P1 またはエスカレーションがあれば `RELEASE_BLOCKED` とする。
- [x] **BDL-3 Bundle とレポートに入れる記録の選択**（不具合は BDL-5 で修正）: `auto-dev bundle` と `NIGHTLY_REPORT.md` の生成で、次の規則に従って記録を選ぶ。
  - 対象の計画ファイル（単一チームでは `PLAN.md`、チームの worktree ではそのチームの計画ファイル）で完了（`- [x]`）しているタスクの Evidence の記録だけを対象にする（CORE-10 の読み取り範囲に従う）。
  - 対象外とした記録は Bundle に入れず、manifest の `excluded_records` にタスク ID と理由を記録する。
  - 計画ファイルにタスクとして読める行が1つもない場合は、従来どおりすべての記録を対象にする。
  - `verify-bundle` の検査（BDL-2）は弱めない。
- [x] **BDL-4 Bundle の査読の証跡**: 次の3点を変える。
  - Bundle には、収録するタスクごとに、査読の3つのファイルの写しを入れる。
  - `bundle_manifest.json` の `format_version` は 3 とする。
  - `verify-bundle` は、各タスクについて次の3つを確かめ、満たさなければ INVALID とする。`format_version` が 3 未満の Bundle は、v0.9 の開発版までの形式として、REL-1 と同じように案内を出して拒否する。
    - 査読の記録があること
    - Bundle 内のファイルの SHA-256 が記録と一致すること
    - Bundle 内の Checker の出力から CORE-6 の規則で読み取った判定が APPROVE であること
  - 査読の記録がない Evidence の記録（GATE-6 より前にコミットしたタスク）は、Bundle に入れず、`excluded_records` に理由 `NO_REVIEW_EVIDENCE` で記録する。この理由の除外があるときは、ほかの検査をすべて満たしても、`verify-bundle` の結果を VERIFIED ではなく INTEGRITY_ONLY とし、対象のタスク ID を示す。Bundle に入っている記録に査読の証跡が欠けている場合は、これまでどおり INVALID とする。
- [x] **BDL-5 記録の読み取り場所の修正（BDL-3 の欠陥）**: 次の4点を直す。
  - Evidence の記録をどこから読むかは、`EvidenceStore` が保存先を決める規則と同じ規則（1つの関数）で決める。ディレクトリの列挙と、中身から記録かどうかを推測する判定（`token` の有無など）をやめる。
  - 計画ファイルにタスクとして読める行がなく、すべての記録を対象にする場合でも、レポートの「今回の成果」には状態が `COMPLETED` の記録だけを載せ、件数と一覧を一致させる。
  - 対象の計画ファイルを指定する経路は1つにする。
  - `teams.json` が不正なときの扱いは、`report` / `brief` / `bundle` で揃える（`TEAMS_CONFIG_ERROR:` と終了コード 2）。

### 4.6 AUDIT — 独立監査と自己改善ループ

- [x] **AUDIT-1 独立監査**: `run --enable-audit --auditor-cmd ...` は、対象コミットの SPEC.md と差分だけを入力に、Maker と異なる系統の Auditor（INV-6）に監査させる。設定したモデル名と実際に起動したモデル名が一致しなければ拒否する。出力が途中で切れていたり形式が不正だったりする場合は、監査失敗として扱う（Fail-Closed）。
- [x] **AUDIT-2 重要度の定義**: P0 はデータ消失・機密漏洩・証跡偽装の見逃し・保護ファイル防壁の迂回、P1 は安全ゲートが Fail-Open になる経路や主経路の仕様違反、P2 は限定条件下の誤判定や精度不足、INFO は改善提案とする。迷ったら低い方を付ける。
- [x] **AUDIT-3 振り分け**: 指摘を次のように振り分ける。
  - P0/P1: 再現テストが本物の Red（GENUINE_RED、SBX-2）であるものだけを、PLAN.md に `AUD-<id>` タスクとして登録する。
  - P2: `BACKLOG.md` に1行で追記する。
  - INFO: 監査ストアにだけ記録する。
  - 偽の Red や改ざんを伴う指摘: REJECTED とする。
  - 再報告: DUPLICATE とし、REJECTED とは分けて数える。
  - 修正済みの指摘が再び出た場合（回帰）: 新しい ID で登録し直す。
- [x] **AUDIT-4 修正予算**: 同じモジュールへの P0/P1 自動登録が `max_consecutive_cycles`（既定 5）サイクル続いたら、以後の指摘は ESCALATED として人間の判断待ちに回す。この状態は、人間が台帳（`.dev/audit/budget.json`）のエントリを消すまで解除しない（INV-7）。
- [x] **AUDIT-5 解決の証明と学習**: 指摘を解決とするには、実在する修正前後の2つのコミットで、同じ再現テストが修正前は Red、修正後は Green になることを示す必要がある。再現テストとそのハッシュは変更できない。解決したら教訓を LESSONS.md に記録し、記録に失敗したら解決としない。
- [x] **AUDIT-6 監査の入力の範囲**: 独立監査（AUDIT-1）に渡す差分の範囲を、次のように決める。
  - 全体のオプション `--audit-paths <pathspec>`（カンマで区切って複数）を加える。指定した場合は、その Git の pathspec に当たるファイルの差分だけを渡す。
  - 指定しない場合は、起点から対象までの差分から、`tests/`、`docs/`、`examples/` の下のファイルと、拡張子が `.md` のファイルを除いたものを渡す（SPEC.md は、これまでどおり別に渡す）。テストとドキュメントは、実装の欠陥を探す監査の主な対象ではなく、入力を大きくするため。
  - 範囲に当たる差分が空の場合は、監査役を呼ばずに `SUCCESS`（指摘0件）とし、範囲が空だったことを記録と報告に示す。
  - 監査の記録（`audit_stage.json`）と報告に、使った範囲（pathspec の一覧）、差分のファイルの数とバイト数を残す。
  - `diff_sha256` は、範囲で絞った後の差分の SHA-256 とする（Bundle の照合はこれを使う）。
- [x] **AUDIT-7 監査の入力の分割**: 範囲で絞った差分が、全体のオプション `--audit-max-diff-bytes`（既定 200000）より大きい場合は、ファイルの単位で分けて、それぞれを別の監査の依頼にする。
  - 分け方: ファイルのパスの順に並べ、各組の差分の合計が上限を超えないように前から詰める。1つのファイルだけで上限を超える場合は、そのファイルだけで1組とし、上限を超えたことを示す（ファイルの途中では分けない）。
  - 各組の依頼には、SPEC.md の全体と、その組の差分だけを渡す。依頼の文に、全体のうち何組目かと、ほかの組に入っているファイルの一覧（パスだけ）を書く。
  - 指摘は、すべての組の指摘をまとめて、これまでと同じく振り分ける（AUDIT-3）。
  - すべての組が `SUCCESS` のときだけ、全体を `SUCCESS` とする。1組でも途中で切れた・形式が不正・失敗の場合は、全体を `AUDIT_PENDING` とし、どの組かを示す。
  - 記録に `chunks[]`（各組の番号、ファイルの一覧、差分の SHA-256、`provider_request_id`、`stop_reason`、入力と出力のトークン数）を残す。最上位の `provider_request_id` は1組目のものとする（これまでの読み手との互換のため）。
  - `verify-bundle`（BDL-4 の監査の検証）は、`chunks[]` がある記録では、すべての組が `LIVE` で、本物の `provider_request_id` を持つことを確かめる。`chunks[]` がない記録（v0.10 までの形）は、これまでどおりに確かめる。
- [x] **AUDIT-8 分割した監査の欠落を防ぐ（AUD-1006）**: AUDIT-7 の分割で、次の2点を直す。
  - 範囲の中のファイルの一覧は、ファイル名が引用符で囲まれない形（`-z` または `core.quotePath=false`）で読む。日本語などを含むファイル名も、組の差分に入るようにする。
  - **欠落の検査**: 組に分けた後、すべての組の差分をつなげたものと、範囲で絞った差分の全体が、ファイルごとに一致することを確かめる（どのファイルも、ちょうど1つの組に、同じ内容で入っていること）。一致しない場合は、監査役を呼ばずに `AUDIT_PENDING` とし、欠けた・食い違ったファイルを示す（監査の入力から黙って変更が抜けることを防ぐ）。
- [x] **AUDIT-9 失敗した監査の記録（AUD-1007、IDEA-037）**: 監査が `AUDIT_PENDING` や失敗で終わった場合も、記録（`audit_stage.json`）に、使った範囲・差分のファイルの数とバイト数・組の全体の数・実行した組と実行しなかった組を残す。報告の「監査の深さ」は、「3 組のうち 1 組目で失敗（2・3 組目は実行していない）」のように、全体の数と実行の状況を示す。
- [x] **AUDIT-10 監査の組の差分のパスの指定**: AUDIT-7 の組ごとの差分を作るときに、ファイルのパスを、git の pathspec の記号（`*`・`?`・`[` など）として解釈させない（`:(literal)` か `--literal-pathspecs`）。`a*.py` のような名前のファイルが、ほかのファイル（`ab.py`）にも当たって同じファイルが2つの組に入り、AUDIT-8 の欠落の検査が毎回食い違いとして止めることはない（AUD-1009）。
  - 範囲（AUDIT-6 の `--audit-paths` と既定の範囲）の pathspec は、利用者が書いた形のまま解釈する（変えない）。
- [x] **AUDIT-11 監査の範囲の外で変わったファイルの名前を渡す**: 独立監査（AUDIT-1）の依頼に、起点から対象までに変わったファイルのうち、監査の範囲（AUDIT-6 の pathspec）の外にあるもののパスの一覧を、`--- OUT-OF-SCOPE CHANGES ---` の見出しの下に、`--- GIT DIFF ---` の前に置いて渡す。中身（差分）は渡さない。「これらのファイルは変わっているが、監査の入力に含めていない。変更が『ない』と報告しない」ことを、見出しの下の1行で示す。
  - 範囲の外の変更がなければ、この見出しを置かない（依頼の形は変えない）。
  - 監査の入力を分けたとき（AUDIT-7）は、どの組の依頼にも同じ一覧を置く。
  - 監査の記録（`audit_stage.json`）に、範囲の外で変わったファイルの数（`out_of_scope_files_count`）を残す。
- [x] **AUDIT-12 監査の記録の置き場所**: 独立監査（AUDIT-1）の記録 `audit_stage.json` を、成功のときも失敗のとき（AUDIT-9）も、Evidence の記録と同じ関数 `resolve_evidence_records_dir`（BDL-5。通常のリポジトリでは `.git/nightly_evidence/records/`、worktree では `.dev/evidence/`）が返すディレクトリに書く（なければ作る）。
  - 理由: 今は `.git/nightly_evidence/records/` が「まだないとき」に `.dev/evidence/records/` に書く。Bundle（BDL-5）とレポートはまず `resolve_evidence_records_dir` を読むので、Phase 97 で記録を退かせた後に監査を実行したとき、監査の記録が Bundle に入らなかった（Tasks Audited 0、INTEGRITY_ONLY）。
  - 読む側（レポート、`brief`）が古い置き場所も探すことは変えない。
- [x] **AUDIT-13 監査の指摘への人間の判定**: `auto-dev audit-verdict <指摘の ID> --verdict {real,false_positive} [--fixed-in <文字列>] [--note <文字列>]` を加える。
  - 指摘の記録（`.dev/audit/findings/<指摘の ID>.json`。監査の振り分け（AUDIT-3）で AuditStore が書く）があることを確かめ、`.dev/audit/verdicts.jsonl` の末尾に1行（JSON。`finding_id`・`verdict`・`fixed_in`・`note`・`recorded_at`（UTC の ISO 8601））を足す。ファイルやディレクトリがなければ作る。書いた行を標準出力に出し、終了コード 0。
  - 指摘の記録がない ID、`real`・`false_positive` のほかの判定は、何も書かずに理由を標準エラーに出し、終了コード 1（判定の値は引数の解析でも拒んでよい）。
  - 指摘の記録と再現テスト（AuditStore が不変として扱うもの）は変えない。同じ ID に何度でも書け、読む側は最後の行をその ID の判定とする。
  - 処理は `src/auto_developer/audit/verdicts.py` に置き（判定を書く関数と、ID ごとの最後の判定を読む関数）、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。`docs/cli.md` を作り直す（DX-4）。
- [x] **AUDIT-14 監査の依頼の置き換え（AUD-1020）**: 独立監査の依頼（AUDIT-1）を組み立てるとき、SPEC の本文、差分、範囲の外で変わったファイルのパス（AUDIT-11）、ほかの組のファイルのパス（AUDIT-7）は、どれも渡したとおりに、それぞれ一度だけ依頼に現れるようにする。
  - これらが `{spec_content}`・`{git_diff}`・`--- GIT DIFF ---` の文字を含んでいても、置き換えや見出しの挿入の対象にしない（たとえば `{git_diff}` を含むパスが、差分の全体に置き換わらない。SPEC の本文の中の `--- GIT DIFF ---` の前に、範囲外の節が入らない）。
  - 範囲外の節（`--- OUT-OF-SCOPE CHANGES ---`）と組の節（`--- AUDIT CHUNK CONTEXT ---`）は、今と同じく、依頼の雛形の `--- GIT DIFF ---` の見出しの前に、この順で置く。

### 4.7 SBX — 候補テストの隔離実行

- [x] **SBX-1 隔離環境**: 監査役が出した再現テストは、一時クローンの中で、OS のサンドボックス（macOS は `sandbox-exec`、Linux は `bwrap`）の内側でだけ実行する。
  - 許可する読み取りは実行に必要な最小限とし、ホームディレクトリ・元のリポジトリ・認証情報は読ませない。
  - Linux ではネットワークを遮断する。
  - サンドボックスが使えない環境、または root で実行している場合は、実行を拒否する。
  - 実行の前後で元のリポジトリ（未追跡・無視ファイルを含む）のスナップショットを比較し、改ざんがあれば結果に関わらず拒否する。
- [x] **SBX-2 本物の Red の判定**: 判定は構造化されたテスト結果に基づく。実行件数が1件以上で、アサーション失敗が1件以上あり、それ以外のエラーが0件のときだけ Red とする。製品コードと因果関係のない失敗（固定値どうしの比較、無条件の `fail` など）は、AST 解析と実行の追跡で TRIVIAL_RED として退ける。静的に確信できない場合は TRIVIAL_RED と断定しない。
- [x] **SBX-3 サンドボックスの実働確認**: サンドボックスを使えるかどうかは、実行ファイルがあるかではなく、実際に起動できるかで判定する。
  - 判定は、最小のコマンドをサンドボックスの中で1回実行して行い、結果はプロセスの中でキャッシュする。
  - 起動できなければ `SANDBOX_UNAVAILABLE` とする（SBX-1 の Fail-Closed は変えない）。その出力には、OS ごとの対処を含める。
    - Linux で bwrap がない: bubblewrap のインストール。
    - Linux で bwrap が起動できない: Ubuntu 23.10 以降の AppArmor による非特権ユーザー名前空間の制限。`bwrap-userns-restrict` プロファイルの読み込み。
    - macOS で `sandbox-exec` が使えない: その旨。
  - 判定の結果を返す関数 `_get_sandbox_backend` の名前と戻り値（`"sandbox-exec"` / `"bwrap"` / `None`）は変えない。
- [x] **SBX-4 OS に依存しない期待値**: テストの期待値は、OS 固有の手段ではなく、守るべき性質で書く。
  - 改ざんを仕込むテストは、macOS 専用のコマンド（`chflags`）を、それが存在する場合にだけ呼ぶ。
  - 機密の読み取りを試すテストは、次の2つを確かめる。どの例外（`PermissionError` / `FileNotFoundError`）で拒否されたかは問わない。
    - 機密の値が出力に現れない。
    - Red として受理されない。
  - サンドボックスが使えないときにスキップする、またはモックに切り替えるテストは、環境変数 `AUTO_DEV_REQUIRE_SANDBOX=1` のときは、スキップや切り替えをせずに失敗にする。
- [x] **SBX-5 実行による確認の対称性**: macOS で実際にサンドボックスの中で実行して確かめている性質は、Linux でも bwrap の中で実際に実行して確かめる。少なくとも、次の4つが読めないことを、Linux の実行テストで確かめる。macOS 専用のテスト（`test_sandbox_blocks_reading_*`）は残す。
  - ホストの機密ファイル（`/etc/shadow` など）
  - 許可していないホストのパス（`/opt` など）
  - ホームディレクトリ（`~/.ssh` を含む）
  - 元のリポジトリ
- [x] **SBX-6 サンドボックスの起動の上限と失敗の分類**: 次の3点を変える。
  - 候補テストに設定するプロセス数の上限（`RLIMIT_NPROC`）は、Linux ではスレッド（タスク）単位で数えた、同じユーザーの現在の数に余裕の分を足して決める。プロセスの数だけで決めない（Linux の `RLIMIT_NPROC` はスレッドを数えるため、スレッドの多いプロセスがある環境で bwrap が `Creating new namespace failed: Resource temporarily unavailable` で起動できなくなる）。
  - サンドボックスの起動の確認（SBX-3）には、実際の候補テストの実行で使う値（制限時間と、算出したプロセス数の上限）をそのまま渡して、同じ資源の上限をかける。上限を算出できず、実際の実行で上限をかけない場合は、起動の確認でもかけない（起動の確認の中で算出し直さない）。起動の確認の結果は、渡した値の組ごとに保持し、別の値の組の結果を使わない（失敗の案内の表示を含む）。
  - 候補テストを動かすスクリプトは、サンドボックスの中で、テストの読み込みより前に「開始の目印」（`===AUTO_DEV_RUNNER_STARTED===`）を1行出力する。
  - 候補テストの出力に開始の目印がない場合は、サンドボックスの機構（bwrap / sandbox-exec）がテストの実行より前に失敗したものとして、終了コードや出力の文字列にかかわらず `SANDBOX_UNAVAILABLE` とする。機構のエラーの出力（標準エラー出力）と、OS ごとの対処を示す。機構のエラーの文字列（`bwrap:`、`sandbox-exec:` など）は、表示にだけ使い、分類には使わない。
  - 開始の目印がある場合の分類（結果の目印がない場合のフォールバック、終了コード 5 の扱い、テストが実際に0件だった場合の `NO_TESTS_RAN` を含む）は変えない。
- [x] **SBX-7 macOS のシンボリックリンクの Python**: macOS で、候補テストを動かす Python の実行ファイル（`sys.executable`）がシンボリックリンクで、リンクの先がサンドボックスで読み取りを許可していない場所を通る場合でも、候補テストを起動できるようにする。python.org のインストーラの Python（`/Library/Frameworks/Python.framework`）と、GitHub Actions の setup-python の Python（ホームの中の `hostedtoolcache` から `/Library/Frameworks` へのリンク）がこれに当たる。
  - `sys.executable` からリンクの先の実体まで、たどる途中のリンクそのものと、各パスの親ディレクトリについて、Python の起動に必要な最小の読み取り（リンクの読み取りとメタデータの読み取り）だけを許可する。
  - ホームディレクトリ・`~/.ssh`・元のリポジトリ・`/Library` の機密の場所などの読み取りの禁止（SBX-1、SBX-5 の macOS のテスト）は弱めない。許可するのはパスそのもの（`literal`）に限り、ディレクトリの中身（`subpath`）を新たに許可しない。
  - CI の macOS（Python 3.10 / 3.12）で、`realpath: ... Operation not permitted` による `SANDBOX_UNAVAILABLE` にならない。
- [x] **SBX-8 Linux の `/opt` の確認の修正（SBX-5）**: Linux の実行テストで「許可していないホストのパスが読めない」ことを確かめるとき、候補テストを動かす Python の置き場所として読み取り専用で見せるパス（とその途中のディレクトリ）を、読めてよいものとして除く。Python の置き場所が `/opt` の下にある環境（GitHub Actions の setup-python の `/opt/hostedtoolcache`）でも、置き場所に当たらない `/opt` の中身が見えないことを確かめる。そのような中身がない環境では、この確認をスキップし、理由を表示する。サンドボックスの製品の挙動（Python の置き場所だけをマウントする）は変えない。
- [x] **SBX-9 サンドボックスの中の git**: 候補テストの隔離実行（SBX-1）の中で、テストが一時ディレクトリに作る git のリポジトリが、ホストの環境に左右されずに動くようにする。
  - 候補テストに渡す環境から、ホストの `GIT_` で始まる環境変数をすべて除く（`GIT_CONFIG_COUNT`・`GIT_CONFIG_KEY_<n>`・`GIT_CONFIG_VALUE_<n>`・`GIT_CONFIG_PARAMETERS`・`GIT_DIR`・`GIT_WORK_TREE`・`GIT_INDEX_FILE` などを含む）。一部だけを除くと、git が `missing config key GIT_CONFIG_KEY_0` などで終了コード 128 になるため。
  - 候補テストの `HOME` と `XDG_CONFIG_HOME` は、一時領域の中の空のディレクトリにし、`GIT_CONFIG_NOSYSTEM=1` を渡す（ホームディレクトリを読ませない SBX-1 は変えない。git がホストの設定を読もうとして失敗しないようにする）。
  - 秘密に見える名前の環境変数を除く既存の規則（`SECRET_ENV_PATTERN`）は変えない。
  - 受入: ホストの環境に `GIT_CONFIG_COUNT=1`・`GIT_CONFIG_KEY_0`・`GIT_CONFIG_VALUE_0` と、元のリポジトリを指す `GIT_DIR` がある状態で、`git init -b main` と、`-c user.name=... -c user.email=...` を付けた `git commit` を一時ディレクトリで行う候補テストが、サンドボックスの中で成功する（macOS と Linux の両方）。元のリポジトリは変わらない。
- [x] **SBX-10 worktree の中での候補テストの実行**: 候補テストの隔離実行で、元のリポジトリが git の worktree（`.git` がファイル）の場合も、git のリポジトリとして扱い、チェックポイントを指定した実行（`commit` の引数）ができるようにする。worktree の中で `COMMIT_CHECKOUT_FAILED`（`Repository is not a git repository`）になり、Red-First の確認が `NOT_RED` になることはない。
  - 判定は git 自身に問う（`git rev-parse` など）。git のリポジトリでない場合の扱い（`commit` を指定すれば `COMMIT_CHECKOUT_FAILED`）は変えない。
  - チームの worktree（TEAM-*）の中での `verify-step` の Red-First の確認も、これで動く。
- [x] **SBX-11 一時クローンへの未追跡のファイルの写し（AUD-1010）**: 一時クローンに、作業ツリーの未コミットの変更を写すとき、新しいディレクトリの中の未追跡のファイルも、ファイルごとに写す（`git status --porcelain -z --untracked-files=all` などで読む）。新しいディレクトリにモジュールを足した正しいステップが、Red-First の確認の今のコードでの実行で `IMPORT_ERROR`（`NOT_GREEN`）になることはない。
  - 写さないファイルの規則（秘密を含むファイル・無視しているファイルなど、今の規則）は変えない。
  - 監査の再現テストの実行（SBX-1）も、同じ写し方を使う。
- [x] **SBX-12 一時クローンへの、削除と名前の変更の写し（AUD-1023）**: 一時クローンに、作業ツリーの未コミットの変更を写すとき（SBX-11）、作業ツリーで削除したファイルと、名前を変えたファイルの元のパスを、一時クローンからも消す。消したことで空になったディレクトリは、リポジトリの最上位の手前まで、上にたどって消す（中身のないディレクトリが名前空間パッケージとして読み込めて、「モジュールがない」失敗が隠れることを防ぐ）。
  - 対象は `git status --porcelain -z --untracked-files=all` に出る項目。ステージした削除・ステージしていない削除・名前の変更（元のパス）のどれも同じに扱う。名前の変更の新しいパスは、これまでどおり写す。
  - 作業ツリーにあるファイルの写し方（SBX-11）と、写さないファイルの規則は変えない。チェックポイントを指定した一時クローン（未コミットの変更を写さない）の動きも変えない。
  - Red-First の確認の「今のコードでの成功の確認」（GATE-18・GATE-22）、REJECT の再現のコマンド（GATE-26）、監査の再現テストの実行（SBX-1）が、同じ写し方を使う。モジュールを消したり移したりしたステップで、今の作業ツリーにない古いファイルが一時クローンに残り、判定（`NOT_GREEN`・`CONFIRMED`）を誤ることはない。
- [x] **SBX-13 一時クローンへの同期で、作業ツリーにあるファイルを消さない（IDEA-068）**: 一時クローンへの未コミットの変更の同期（SBX-11・SBX-12。Red-First の確認、GATE-26 の REJECT の再現、監査の再現テストが使う）で、`git status` の XY に `D` を含んでいても、作業ツリーにそのパスのファイル（またはシンボリックリンク）があるとき（マージの衝突中の `DU`・`UD` など）は、消さずに写す。削除は、作業ツリーにそのパスがないときだけにする。名前変更の元のパスの扱い（SBX-12）は変えない。

### 4.8 TEAM — マルチチーム実行

#### ライブラリ層

- [x] **TEAM-1 チーム定義**: `TeamManifest`（`manifest.py`）は、プロジェクト・基点ブランチ・チーム（`id`, `owns`, `depends_on`）・統合の設定を JSON から読み込み、検証する。
- [x] **TEAM-2 worktree の分離**: `WorktreeManager` は、チームごとに `.dev/worktrees/<team_id>/` とブランチ `team/<team_id>` を作る。ID の検証とパスの逸脱の拒否を行い、準備が途中で失敗したら作成済みの worktree を巻き戻す。
- [x] **TEAM-3 担当範囲の検査**: `BoundaryGuard` は `owns` 外の作成・変更・削除を検知する。`NightlyOrchestrator` に `owns_patterns` が渡されていれば、違反した作業を隔離する（INV-9）。
- [x] **TEAM-4 並行実行と監督**: `MultiTeamOrchestrator` は各チームのワーカーを別プロセスグループで並行に起動し、タイムアウト・中断・親の終了のときにプロセスグループごと回収する。プロセスの同一性を確かめられないワーカーがいる場合は、統合と worktree の削除を行わない。
- [x] **TEAM-5 成果の保全**: 統合の前に、各チームの Evidence Bundle を `.dev/integration_jobs/<job_id>/evidence/<team_id>.zip` に排他的・原子的に保存する。同じ内容なら再利用し、異なる内容なら衝突として拒否する。
- [x] **TEAM-6 統合ゲート**: `IntegrationGate` は次の順で統合する。
  - 各チームの Bundle を検証する。
  - 専用の統合 worktree で各チームのブランチを順にマージする。コンフリクトしたら推測で解決せずに中断する。
  - 保護ファイルの不変を確認し、統合後の検証スクリプトを実行する。
  - 合格したら `refs/tags/rc/<job_id>` を原子的に作成する。基点ブランチ（main）は更新しない。
  - 中断したジョブは `recover_interrupted_job` で復旧する。

#### CLI とスキル（v0.9.0 Phase 66 で接続）

- [x] **TEAM-10 チーム定義ファイル**: リポジトリ直下の `teams.json` を `TeamManifest` で読み込む。各チームに `plan`（既定 `plans/<team_id>.md`）を追加する。次の場合は、理由を示す `TEAMS_CONFIG_ERROR:` を出して終了コード 2 で拒否する。
  - `depends_on` が空でない（v0.9.0 は独立したチームのみ対応）。
  - 2つのチームの `owns` が同じパスに一致しうる（同一のパターン、または一方が他方を含む）。
  - チームの `plan` が他のチームの `owns` に含まれる。
- [x] **TEAM-11 チーム文脈の決定**: worktree の中で実行する `run`, `pre-flight`, `verify-step`, `commit-step`, `rollback-step` は、現在のブランチ `team/<team_id>` と、コミット済みの `teams.json` から、チーム ID・`owns`・計画ファイルを自動で決める。
  - 作業ツリー内の書き換え可能なファイルからは決めない。
  - チームの計画ファイルは、そのチームの `owns` に自動で含める。
  - `teams.json` を保護ファイルに加える。
  - `run` には明示的な指定 `--team-id` / `--owns` / `--plan` も設ける。ただし `teams.json` と矛盾する指定は拒否する。
- [x] **TEAM-12 `auto-dev teams init`**: `teams.json` の雛形と、各チームの `plans/<team_id>.md` を作る（`--teams core,ui` で ID を指定）。既存のファイルは上書きしない。
- [x] **TEAM-13 `auto-dev teams prepare [--job-id ID] [--json]`**: クリーンツリーと `teams.json` を検査し、全チームの worktree を作る。
  - ジョブ ID と各 worktree のパスを出力する（`--json` では機械可読の形で）。
  - 前回のジョブの worktree やブランチが残っていれば、作り直さずに拒否し、`teams status` / `teams cleanup` / `teams recover` を案内する。
- [x] **TEAM-14 `auto-dev teams integrate --job-id ID`**: 全チームの計画ファイルのタスクが `- [x]` で、作業ツリーがクリーンなことを確かめる。そのうえで各チームの Bundle を（なければ生成して）保全し、統合ゲート（TEAM-6）を実行する。
  - 成功したら RC タグと、main へ取り込むためのコマンドを表示する。
  - 未完了・失敗・コンフリクト・統合後の検証失敗のいずれかなら、終了コード 1 で止め、原因のチームと次の手順を表示する。
  - 失敗した場合は worktree を残す。
- [x] **TEAM-15 `auto-dev teams run`**: `prepare` → 全チームの並行実行 → `integrate` を一括で行う。
  - 各ワーカーは worktree の中で `auto-dev run` を実行する。`--maker-cmd`, `--checker-cmd`, モデル名、`--mock` をそのまま渡す。
  - ワーカーのタイムアウトは `--worker-timeout`（既定 21600 秒）とする。
  - 1チームでも失敗したら統合しない。
- [x] **TEAM-16 `auto-dev teams status [--job-id ID] [--json]` / `teams cleanup --job-id ID` / `teams recover [--job-id ID]`**:
  - `status` は、チームごとに worktree・ブランチ・完了数/全タスク数・ワーカーの状態・隔離ブランチを表示する。
  - `cleanup` は、統合に成功したジョブの worktree とチームブランチだけを削除する。統合に失敗したジョブの削除は `--force` を付けたときだけ行う。
  - `recover` は `recover_multi_team_job` を呼ぶ。
- [x] **TEAM-17 レポート**: チームのジョブを実行した後の `NIGHTLY_REPORT.md` と `auto-dev brief` に、チームごとの結果・RC タグ・判断待ちの事項を表示する。
- [x] **TEAM-18 スキル**:
  - `/nightly-setup` はチームを使うかを尋ね、使うなら `teams init` を実行する。
  - `/nightly-run` は、`teams.json` があれば `teams prepare` を実行し、各 worktree で従来の直列ループ（CORE-7 の低レベルサブコマンド）を回してから `teams integrate` を実行する。
  - 外部 CLI で Maker / Checker を起動する場合は `teams run` を使ってよいと案内する。
- [x] **TEAM-19 受入テスト**: 一時リポジトリに2チームを作り、mock の Maker で次を確かめる E2E テストを用意する。
  - (a) `teams run` で両チームの変更が統合され、RC タグができる。
  - (b) 担当範囲外を変更したチームは隔離され、統合されない。
  - (c) `depends_on` や重なった `owns` を指定すると終了コード 2 になる。
  - (d) `prepare` → worktree 内での低レベルサブコマンド → `integrate` の経路でも (a) と同じ結果になる。
- [x] **TEAM-20 検証後の担当範囲検査**: チームとして作業するとき、担当範囲の検査（TEAM-3）を、Maker の実行後に加えて、検証スクリプトの実行後・Evidence の発行前にも行う。違反があれば Evidence を発行しない。
  - `verify-step` は終了コード 1 で失敗する。違反したファイルの一覧と、「検証で生成されたファイルなら `.gitignore` に追加する」という案内を表示する。
  - `run` では検証の失敗として扱い、再試行（CORE-4）と隔離（RCV-1）の規則に従う。
- [x] **TEAM-21 コミット直前の違反の扱い**: コミット直前の担当範囲検査で違反を見つけた場合は、次のように扱う。
  - `run`: Evidence を破棄し、RCV-1 と同じく隔離・本線の完全な復元・失敗ログの保存・`**[FAILED]**` の記録を行って、終了コード 1 で停止する。ステージ済みの変更を作業ツリーに残さない。
  - `commit-step`: Evidence を無効にして終了コード 3 で拒否し、`rollback-step` の実行を案内する。HEAD と計画ファイルは変更しない。
- [x] **TEAM-22 成功したジョブの片付け**: 統合に成功したジョブの `teams cleanup`（`--force` なし）は、worktree 内の無視ファイルのうち、次のものを保全の対象とせずに削除する。
  - Auto Developer の生成物（`NIGHTLY_REPORT.md`, `.dev/`, `logs/`）
  - CORE-11 のキャッシュ類
  - 削除の前に、そのチームの Bundle が統合ジョブの保存先（TEAM-5）にあることを確かめる。なければ削除しない。
  - それ以外の未コミットのファイルや無視ファイルがある場合は、従来どおり拒否する（`--force` なら隔離してから削除する）。
- [x] **TEAM-23 隔離ブランチとジョブの対応**: チームのジョブで作る隔離ブランチの名前には、ジョブ ID を含める（`quarantine/<job_id>/<team_id>/...`）。`teams status`、`brief`、`NIGHTLY_REPORT.md` は、対象ジョブの隔離ブランチだけを表示・集計する。
- [x] **TEAM-24 雛形をそのまま使う受入テスト**（不具合は TEAM-28 で修正）: 新しい受入テストで、一時リポジトリに対して次を確かめる。TEAM-19 の既存テストは変更しない。
  - 準備: `auto-dev init` と `auto-dev teams init --teams core,ui` の雛形を、そのまま使う（計画ファイルのコメントを削らない）。追記するのは、タスク行と、Python のテスト1件だけとする。
  - 実行環境: テストのサブプロセスでは、`PYTHONDONTWRITEBYTECODE` と `PYTHONPYCACHEPREFIX` を外す（バイトコードが worktree の中に生成される状態で実行し、環境によって結果が変わらないようにする）。
  - (a) `teams run` が成功し、RC タグができる。計画ファイルの進捗が、コメント内の記法例を数えずに正しく表示される。
  - (b) 続けて `teams cleanup --job-id <id>`（`--force` なし）が成功し、隔離ブランチを作らない。そのあと、新しいジョブ ID の `teams prepare` が成功する。
  - (c) 一方のチームの Maker が担当範囲外に書いた場合、そのチームの作業が、そのジョブの隔離ブランチ（TEAM-23）に退避される。worktree はクリーンに戻り、統合は行われない。
- [x] **TEAM-25 `teams init` の基点ブランチ**: `teams init` は `teams.json` の `base.ref` に、現在のブランチ名を書く。コミットがまだないリポジトリでも、`HEAD` が指すブランチ名を使う。ブランチ名が取れない場合（detached HEAD など）は `main` を書き、その旨を表示する。
- [x] **TEAM-26 統合ブランチの片付け**: 統合に成功したジョブの `teams cleanup` は、統合ブランチ `integration/<job_id>` も削除する。RC タグ `rc/<job_id>` は残す。統合に失敗したジョブ・未完了のジョブの統合ブランチは削除しない。
- [x] **TEAM-27 変更のないチーム**: 統合の時点で、基点から自分のブランチへのコミットが0件のチームを「変更なし（`NO_CHANGES`）」として扱う。
  - そのチームについては Bundle の検証とマージを省き、統合の結果とレポートに `NO_CHANGES` と表示する。
  - すべてのチームが `NO_CHANGES` なら、RC タグを作らずにその旨を表示し、終了コード 0 とする。
  - コミットが1件以上あるのに Evidence の記録がないチームは、従来どおり拒否する（TEAM-6）。
  - 計画に未完了のタスクがあるチームは、従来どおり統合を拒否する（TEAM-14）。
  - `teams run` も同じ規則に従う。
- [x] **TEAM-28 雛形の受入テストの実行環境（TEAM-24 の欠陥）**: TEAM-24 の受入テストは、次の2点で、どの OS でも同じ検査をする。
  - 検証スクリプトが使う Python を、環境変数 `PYTHON`（DX-5）で、`sys.pycache_prefix` が設定されていないものに固定する。
  - `teams cleanup` の前に、worktree の中に `__pycache__/*.pyc` があることを、条件なしで確かめる。
- [x] **TEAM-29 チームの持ち物の宣言**: `teams.json` のチームの項目に、次の任意の項目を書けるようにする。書かなければ、今と同じ挙動とする。`teams.json` は保護ファイルなので、持ち物を決めるのは人間である（v0.11-draft の 2.1）。
  - `skills`: そのチームの Maker と Checker が使うスキルの一覧。各要素は `{"name": <空でない文字列>, "version": <空でない文字列>}`。
  - `maker`・`checker`: そのチームで使うモデル。各要素は `{"model": <空でない文字列>, "family": <任意。空でない文字列>}`。`family` がなければ、既存の系統の判定（DX-7）で決める。`maker` と `checker` の両方があり、系統が同じ、または判定できない場合は、読み込みの誤りとする（INV-6）。
  - `review_docs`: Checker に追加で渡す文書（デザインシステムの説明など）の、リポジトリの最上位からの相対パスの一覧。glob・絶対パス・`..` を含むものは誤りとする。
  - `verify_script`: そのチームの検証スクリプトの、リポジトリの最上位からの相対パス（同じ規則）。
  - 型や値が規則に合わない場合は、どの項目のどこが誤りかを示して、読み込みの誤り（`teams` の各コマンドの終了コード 2）とする。チームの項目のうち、これら以外の知らないキーは無視する。
  - `teams status --json` と `teams prepare --json` に、各チームの持ち物（`profile`）を示す。
- [x] **TEAM-30 宣言した文書と検証スクリプトの保護**: どれかのチームの `review_docs` と `verify_script` に書いたファイルは、保護ファイル（INV-1）として扱う。Maker が自分のチームの査読の基準や検証を書き換えて、関門をすり抜けることを防ぐ。
  - `verify-step` と `commit-step` の保護ファイルの検査（GATE-1）が、チェックポイントの時点の `teams.json` に書かれたこれらのパスの変更（追加・変更・削除）を見つけたら、今の保護ファイルと同じく拒否する。
  - `teams.json` がない、または読み込めない場合は、今の保護ファイルの一覧だけで検査する（`teams.json` が読み込めないことそのものの扱いは変えない）。
- [x] **TEAM-31 チームの検証スクリプト**: チームの worktree の中で `verify-step` を実行したとき、そのチームに `verify_script` があれば、`scripts/verify_local.sh` の代わりに、それを検証スクリプトとして使う。
  - 制限時間（DX-13）と Red-First の設定（GATE-16）の行も、そのチームの検証スクリプトから読む。
  - 統合の関門（TEAM の統合の後の再検証）は、これまでどおりリポジトリの `scripts/verify_local.sh` を使う。
  - Evidence に、使った検証スクリプトのパスと SHA-256 を残す。
  - `run` / `teams run` の経路は、このフェーズでは変えない。
- [x] **TEAM-32 チームの基準での査読の入力**: チームの worktree の中で `review-input` を実行したとき、出力先に次を書く。
  - `team_profile.json`: チームの ID、`skills`、`maker`、`checker`、`review_docs`（パスと SHA-256）、`verify_script`（パスと SHA-256）。
  - `team_review_docs/` の下に、`review_docs` の各ファイルの写し（元のパスの形のまま）。
  - スキル（`/nightly-run`）に、チームの worktree では、Checker にこれらも渡し、`team_review_docs/` の基準に沿っているかも確かめさせることを書く。
- [x] **TEAM-33 宣言したモデルで動いたことの確認と記録**: チームの worktree の中で `commit-step` を実行したとき、そのチームに `maker` や `checker` の宣言があれば、渡されたモデル（`--maker-model`・`--checker-model`、査読の記録のモデル）が、宣言したモデルと一致することを確かめる。一致しなければ、HEAD・計画ファイル・Evidence を変えずに、`TEAM_PROFILE_MISMATCH:` で始まるメッセージ（宣言と実際）を出して終了コード 4 とする。
  - Evidence と査読の記録に、そのチームの持ち物（`team_profile`。TEAM-32 の `team_profile.json` と同じ内容）を残す。スキルは、使ったと宣言したもの（`declared`）として残す（実際に使ったかは、ツールでは確かめられない）。
  - 宣言がないチームと、チームの worktree の外では、今と同じ挙動とする。
- [x] **TEAM-34 作業の委任の申告と、委任先の系統の独立**: `record-review` と `commit-step` に、任意の `--maker-delegate-model <モデル>[=<系統>]` を加える（何回でも書ける）。Maker が、サブエージェントなどの別のモデルに作業（コードやテストを書くこと）を任せたときに、そのモデルを申告する。`=<系統>` を省略したときは、既存の系統の判定（DX-7）で決める。
  - `commit-step` は、Checker の系統が、Maker と、申告したすべての委任先の系統と違うことを確かめる（INV-6）。同じ系統、または系統を判定できない委任先があれば、`CHECKER_POLICY_VIOLATION:` で始まるメッセージ（どの委任先か）を出して終了コード 4 とする。Evidence は消費せず、HEAD と計画ファイルも変えない（GATE-4 と同じ）。
  - `commit-step` は、査読の記録の委任先（`record-review` で申告したもの）と、`commit-step` で申告した委任先が、順序を問わず一致することを確かめる。一致しなければ `CHECKER_POLICY_VIOLATION:` で終了コード 4 とする（`--maker-model` の照合と同じ扱い）。
  - 査読の記録と Evidence に、委任先の一覧（`maker_delegates`。各要素は `{"model", "family", "family_source"}`）を残す。委任先を申告しなければ、この項目を書かない（記録の形は今と同じ）。
  - `=<系統>` の値の検査（空、`unknown`、組み込みの判定との食い違い）は、DX-7 の `--maker-family` と同じく終了コード 2 とする。
  - スキル（`/nightly-run`）に、委任したときの申告の仕方と、委任先が Checker と同じ系統になってはいけないことを書く。
- [x] **TEAM-35 委任の扱いの宣言**: `teams.json` のチームの `maker` に、任意の `delegation`（`"forbidden"`・`"same-family"`・`"any"` のどれか）を書けるようにする。ほかの値・型は読み込みの誤り（`teams` の各コマンドの終了コード 2）とする。
  - チームの worktree の中の `commit-step` は、`forbidden` のチームで委任先を申告していれば、`same-family` のチームで宣言の Maker と系統の違う委任先があれば、`TEAM_PROFILE_MISMATCH:` で始まるメッセージ（宣言と実際）を出して終了コード 4 とする。HEAD・計画ファイル・Evidence は変えない（TEAM-33 と同じ）。
  - `any` と、宣言のないチームは、今と同じ挙動とする（TEAM-34 の Checker との独立だけを確かめる）。
  - `delegation` を宣言したチームだけ、`profile`・`team_profile` の `maker` に `delegation` を示す。宣言のないチームの形は今と同じ。
  - スキル（`/nightly-run`）に、`forbidden` のチームでは Maker が自分で書くことを書く。
- [x] **TEAM-36 役ごとのスキルと、その中身の記録**: `teams.json` のチームの `maker`・`checker` に、任意の `skills` を書けるようにする。要素の形はチームの `skills`（TEAM-29）に、任意の `path` を加えたもの（`{"name", "version", "path"}`）。チームの `skills` は残し、両方の役のスキルとして扱う。
  - `path` は、リポジトリの最上位からの相対パス（ファイルかディレクトリ）。glob・絶対パス・`..` を含むものは誤りとする（TEAM-29 の `review_docs` と同じ規則）。チームの `skills` の要素にも `path` を書ける。
  - チームの worktree の中で `review-input`・`commit-step`・`record-review` が `team_profile` を作るとき、`path` のあるスキルには、その中身の SHA-256（`sha256`）を加える。ファイルはその中身の SHA-256、ディレクトリは、中のすべてのファイル（シンボリックリンクは誤り）を相対パスの順に並べ、各行を `<ディレクトリからの相対パス>\0<ファイルの SHA-256>\n` とした列の SHA-256 とする。`path` がないか、読めない場合は、`team_profile` を作れない誤り（TEAM-33 の `TEAM_PROFILE_ERROR:`）とする。
  - `team_profile` の `skills` は、`declared` にチームのスキル（TEAM-33）を示し、役ごとのスキルは `maker`・`checker` の中の `skills` に示す。役ごとのスキルを宣言しないチームの形は、TEAM-33 のときと同じとする。
  - `teams status --json`・`teams prepare --json` の `profile` にも、役ごとのスキルを示す（`sha256` は示さない。worktree の外で計算しないため）。
  - スキル（`/nightly-run`）に、Maker と Checker に、それぞれの役のスキルとチームのスキルを渡すことを書く。
- [x] **TEAM-37 役ごとのスキルの保護**: どれかのチームのスキル（チームの `skills` と、役ごとの `skills`）の `path` に書いたファイル（ディレクトリなら、その下のすべてのファイル）を、保護ファイル（INV-1）として扱う。TEAM-30 と同じく、チェックポイントの時点の `teams.json` から読み、`verify-step` と `commit-step` の保護ファイルの検査で、追加・変更・削除を拒否する。
- [x] **TEAM-38 チームのタスクの経過の記録を残す（IDEA-055）**: `teams integrate` がチームの Evidence Bundle を保全するとき、あわせて、各チームの worktree の中のイベントの記録（`.dev/metrics/events.jsonl`）と、査読の記録と履歴（`.dev/evidence/reviews/` の下のすべてのファイル）を、本体の `.dev/integration_jobs/<job_id>/history/<team_id>/` に、元の相対パスの形のまま写す。`teams cleanup` で worktree が消えた後も、チームのタスクの試行の回数や REJECT の有無を確かめられる。
  - 写したファイルのパスと SHA-256 の一覧を、ジョブの記録（`job.json`）の各チームの `history_files` に残す。
  - `teams cleanup` は、統合していないジョブ（`--force` を含む）でも、worktree を消す前に、まだ写していなければ同じように写す。写せなかった場合は、`--force` がなければ消さずに止まる（`TEAM_CLEANUP_ERROR:`）。
  - チームの Evidence Bundle の形式（`bundle_manifest.json` と中のファイル）は変えない。
- [x] **TEAM-39 機械が使う担当範囲を Checker に示す（IDEA-057）**: チームの worktree の `review-input` が書く `team_profile.json` と、Evidence・査読の記録の `team_profile` に、機械の担当範囲の検査（BoundaryGuard）が実際に使う担当範囲（`owns`。`teams.json` の `owns` に、チームの計画ファイルを自動で加えたもの）と、計画ファイルのパス（`plan`）を加える。Checker が、計画ファイルの完了の印（ツールが付ける）を、担当範囲の外の変更と見なさないようにするため。
  - スキル（`/nightly-run`）に、計画ファイルの完了の印はツールが付けるもので、担当範囲の中であることを書く。
- [x] **TEAM-40 Checker のスキルの写し（IDEA-056）**: チームの worktree の `review-input` は、そのチームの Checker が使うスキル（チームの `skills` と `checker.skills`）のうち `path` のあるものの写しを、出力先の `team_skills/` の下に、元のパスの形のまま書く（ディレクトリなら、その下のすべてのファイル）。Checker にスキルが渡るかを、エージェントの手順だけに任せない。
  - 写したファイルの中身は、`team_profile.json` の `sha256`（TEAM-36 の求め方）と一致すること。一致しなければ、`review-input` を誤り（`TEAM_PROFILE_ERROR:`）とする。
  - `path` のあるスキルがないチームでは、`team_skills/` を作らない（出力の形は今と同じ）。
  - スキル（`/nightly-run`）に、Checker に `team_skills/` の下のファイルを渡すことを書く。
- [x] **TEAM-41 チームの検証の設定を示す（IDEA-053）**: `teams status --json` と `teams prepare --json` の各チームの `profile` に、`verification` を加える。中身は、そのチームの worktree の `verify-step` が使う検証スクリプトのパス（`verify_script`。チームの `verify_script` があればそれ、なければリポジトリの `scripts/verify_local.sh`）、その出どころ（`source`: `team` か `repo`）、その検証スクリプトから読む Red-First の設定（`red_first`: `off`・`warn`・`enforce`。GATE-16）と制限時間（`verify_timeout`。DX-13）。チームごとに Red-First の強さが違うことを、状態の表示から確かめられる。
  - 検証スクリプトの設定の行が読めない場合は、`teams` の各コマンドの読み込みの誤りにせず、`red_first`・`verify_timeout` を `null`、`error` に理由を示す。
  - `profile` の既存の項目（`skills`・`maker`・`checker`・`review_docs`・`verify_script`）の形は変えない。
- [x] **TEAM-42 空のディレクトリのスキルの写し（AUD-1014）**: Checker のスキルの `path` が、ファイルを1つも含まないディレクトリのとき、`review-input` は `team_skills/` の下にそのディレクトリを作り（空のまま）、TEAM-36 の空のディレクトリの SHA-256（空の列の SHA-256）と一致するとして通す。写すファイルがないからといって、`team_profile.json` の `sha256` の確かめで「存在しない」の誤り（`TEAM_PROFILE_ERROR:`）にはしない。
- [x] **TEAM-43 チームの検証のログも残す（IDEA-060）**: TEAM-38 で、統合と片付けのときに `.dev/integration_jobs/<job_id>/history/<team_id>/` に写す対象に、チームの worktree の検証のログ（DX-17。`.dev/evidence/verify_logs/` の下のすべてのファイル）を加え、`history_files` に入れる。
- [x] **TEAM-44 `teams run` のチームごとのモデル**: `teams run` は、`teams.json` で `maker`・`checker`（TEAM-29）を宣言したチームのワーカーに、宣言したモデルと系統を渡す（`--maker-model`・`--maker-family`・`--checker-model`・`--checker-family`）。宣言のない役は、`teams run` に渡したモデルと系統を使う。
  - ワーカーを起動する前（`prepare` の前）に、チームごとに、実際に使う Maker と Checker の組で INV-6 を確かめる。満たさないチームがあれば、チームの ID と理由を示して `PRE-FLIGHT MODEL POLICY ERROR:` で始まるメッセージを出し、終了コード 2 とする。worktree は作らない。
  - 本番のモード（`--mock` なし）で、`--maker-model`・`--checker-model` が要るのは、その役を宣言していないチームがあるときだけとする（すべてのチームが宣言していれば、`teams run` のモデルの指定は要らない）。
  - ジョブの記録（`.dev/integration_jobs/<job_id>/job.json`）の各チームに、そのチームで使ったモデルと系統（`maker_model`・`maker_family`・`checker_model`・`checker_family`）を残す。系統は、ワーカーと INV-6 の確認で実際に使ったもの（宣言に `family` がなければ、既存の系統の判定（DX-7）で決めたもの）とし、判定できない値（`unknown`）を残さない。ジョブの全体のモデルの項目は、`teams run` に渡したものを残す。
- [x] **TEAM-45 `teams run` のチームごとのコマンド**: `teams run` に、何回でも書ける `--team-maker-cmd <チームの ID>=<コマンド>` と `--team-checker-cmd <チームの ID>=<コマンド>` を加える。書いたチームのワーカーには、`--maker-cmd`・`--checker-cmd` の代わりに、そのコマンドを渡す。
  - コマンドは `teams.json` に書かない（コマンドには、その機械のパスや認証の設定が入り、`teams.json` はコミットされるため）。
  - `=` のない値、空のコマンド、`teams.json` にないチームの ID は、`TEAMS_RUN_ERROR:` で始まるメッセージを出して終了コード 2 とする。
  - 本番のモードでは、すべてのチームに、Maker と Checker のコマンド（チームごとのものか、全体のもの）がなければならない。足りなければ、足りないチームと役を示して終了コード 2 とする。
  - Maker と Checker のコマンドの雛形（`run` と `teams run`）で、`{model}` を、その役のモデルの名前に置き換える（全体のコマンド1つで、チームごとに違うモデルを呼べるようにする）。
- [x] **TEAM-46 `run` の経路のチームの検証スクリプトと、宣言したモデルの確認**: チームの worktree の中で `run` を実行したとき（`teams run` のワーカーを含む）、次のようにする。
  - そのチームに `verify_script` があれば、`scripts/verify_local.sh` の代わりに、それを検証スクリプトとして使う（TEAM-31 と同じ。`--verify-script` を明示したときは、それを使う）。`teams run` は、`verify_script` のあるチームのワーカーには、全体の `--verify-script` を渡さない。統合の関門は、リポジトリの検証スクリプト（または `teams run` の `--verify-script`）を使う。
  - そのチームに `maker`・`checker` の宣言があれば、最初のタスクを始める前に、渡されたモデルが宣言と一致することを確かめる。一致しなければ、HEAD・計画ファイル・Evidence を変えずに、`TEAM_PROFILE_MISMATCH:` で始まるメッセージ（宣言と実際）を出して終了コード 4 とする（TEAM-33 と同じ）。
  - Evidence と査読の記録に、そのチームの持ち物（`team_profile`。TEAM-33 と同じ内容）を残す。
  - Red-First の確認（GATE-17）は、`run` の経路では行わない。
- [x] **TEAM-47 `run` の経路で、チームの査読の文書を Checker に渡す**: チームの worktree の中の `run` が Checker のコマンドを起動するとき、そのチームに `review_docs` があれば、標準入力の差分と SPEC の後に、各文書を `--- TEAM REVIEW DOC: <パス> ---` の見出しに続けて渡す（低い層のコマンドの経路の TEAM-32 の `team_review_docs/` に当たる）。
  - 査読の記録の SPEC の SHA-256（GATE-6）は、SPEC だけから求める。渡した文書のパスと SHA-256 は、`team_profile` の `review_docs` に残る。
  - `review_docs` のないチームと、チームの worktree の外では、標準入力の形を変えない。
- [x] **TEAM-48 ダッシュボードにチームの持ち物を示す**: チームのジョブのダッシュボードで、各チームのレーンに、そのチームの持ち物のうち、Maker と Checker のモデル（宣言がなければ「既定」）と、検証の設定（TEAM-41 の `verification` の検証スクリプトのパス・出どころ・Red-First の設定）を示す。
  - 再生の資料（STAT-6）の各チームに `profile`（`maker`・`checker`・`verification`）を加える。単一の計画のときは `null` とする。
  - 持ち物の宣言のないチームでも、検証の設定は示す（どのチームが、どの検証と Red-First の強さで動いたかを見えるようにする）。

### 4.9 REL — リリースと互換性

- [x] **REL-1 Bundle の形式バージョン**: `bundle_manifest.json` に `format_version`（v0.9.0 は 2）と `tool_version` を記録する。`verify-bundle` は、`format_version` がないか 2 未満の Bundle について、「v0.8 以前の形式です。v0.8.0 の auto-dev で検証してください」という趣旨を示して終了コード 1 を返す（v0.8 以前の Bundle との互換は持たない）。
- [x] **REL-3 CI**: CI は macOS と Linux（Ubuntu 24.04）、Python 3.10 と 3.12 の組み合わせで検証スクリプトを実行する。
  - Linux では bubblewrap と、その AppArmor プロファイルを準備する。
  - `AUTO_DEV_REQUIRE_SANDBOX=1` を設定し、サンドボックスのテストをスキップさせない。
- [x] **REL-4 型検査の両 platform 対応**: `mypy --platform linux src scripts` と `mypy --platform darwin src scripts` の両方が通る。`sys.platform` で分岐する処理では、分岐の前で変数の型を宣言する。
- [x] **REL-5 公開前の清掃**: 追跡しているファイルに、開発者のローカルの絶対パス（`/Users/<名前>/...` や `/home/<名前>/...` のうち、例示用の名前でないもの）を含めない。
  - `scripts/run_pilot04_recovery_experiment.py` と `tests/test_pilot04_recovery_e2e.py` のパスは、環境変数で渡す形にし、指定がなければスキップする（テストのスキップの理由を表示する）。
  - 追跡しているファイルを検査し、該当するパスがあれば失敗するテストを置く。例示用の名前（`runner`, `user`, `alice` など）と、テストが一時的に作るパスは除く。
- [x] **REL-2 バージョン表記**: `pyproject.toml`, `plugin.json`, `auto_developer.__version__`, CLI の表示を 0.9.0 に揃える。タグは `v0.9.0` の形式とする（v0.8.0 までの `v.0.x.0` 形式は使わない）。`CHANGELOG.md` に `## [0.9.0]` 節を、`docs/releases/v0.9.0.md` にリリースノートを置く。
- [x] **REL-6 版の表記 0.10.0**: `pyproject.toml`、`plugin.json`、`auto_developer.__version__`、CLI の表示を 0.10.0 にそろえる。`tests/test_version_consistency.py` の期待を 0.10.0 にし、`CHANGELOG.md` の `## [0.10.0]` の節と `docs/releases/v0.10.0.md`（どちらも人間が準備のコミットで書く）があることを確かめる。
- [x] **REL-7 版の表記 0.11.0**: `pyproject.toml`、`plugin.json`、`auto_developer.__version__`、CLI の表示（`cli.py` の `VERSION`）を 0.11.0 にそろえる。`tests/test_version_consistency.py` の期待を 0.11.0 にし、`CHANGELOG.md` の `## [0.11.0]` の節と `docs/releases/v0.11.0.md`（どちらも人間が準備のコミットで書く）があることを確かめる。
- [x] **REL-8 版の表記 0.12.0**: `pyproject.toml`、`plugin.json`、`auto_developer.__version__`、CLI の表示（`cli.py` の `VERSION`）を 0.12.0 にそろえる。`tests/test_version_consistency.py` の期待を 0.12.0 にし、`CHANGELOG.md` に `## [0.12.0] - ` の節があり、`docs/releases/v0.12.0.md` があって `v0.12.0` を含むことを確かめる（REL-7 と同じ確かめ方）。

### 4.10 DX — 利用者の体験

- [x] **DX-2 モデル名の既定値**: CLI の `run` と `teams run` で、`--maker-cmd` / `--checker-cmd`（`--enable-audit` を付けたときは `--auditor-cmd`）を指定して、対応する `--maker-model` / `--checker-model` / `--auditor-model` を省略した場合は、指定を求めるメッセージを出して終了コード 2 とする。
  - 特定ベンダーのモデル名を、暗黙に記録しない。
  - `--mock` のときは、従来どおり既定値を使う。
  - ライブラリ（`NightlyOrchestrator` などのクラス）の既定値は変えない。
- [x] **DX-5 Python の選択と src/ の構成**: 次の3点を変える。
  - `auto-dev init` が作る検証スクリプトは、テストの実行に、環境変数 `PYTHON` があればそれを、なければ PATH の `python3` を使う（`/usr/bin/python3` を優先しない）。
  - `src/` ディレクトリがあれば、`PYTHONPATH` に加えてテストを実行する。
  - 雛形の区切りの文字列「Running Project Tests」、テストの節に `|| true` を含まないこと、`teams.json` の保護は保つ。
  - ワーカーの既定の起動コマンドは、`"python3"` ではなく `sys.executable` を使う。
- [x] **DX-6 `auto-dev demo`**（不具合は DX-8 で修正）: 外部のエージェントやモデルを使わずに、次の流れを1コマンドで見せる。
  - 新しい一時ディレクトリに Git リポジトリを作り、`init` の雛形と2タスクの計画を置く。
  - 組み込みのスクリプトの Maker / Checker で2タスクを完了させる。
  - 次に、保護ファイル（`SPEC.md`）を書き換える Maker のタスクを1つ実行し、隔離されることを見せる。
  - `brief` の要約を表示し、Bundle を作って `verify-bundle` で検証する。
  - 各段階で何が起きたかを、短い説明とともに表示する。
  - 期待どおりに進めば終了コード 0、そうでなければ 1 とする。
  - 既定では終了時に一時ディレクトリを削除する。`--keep` を付けると残し、場所を表示する。利用者のカレントディレクトリは変更しない。
  - Maker / Checker のモデル名と系統には、デモであることがわかる値（例: モデル名 `auto-dev-demo-maker`、系統 `demo-maker`）を DX-7 の明示で使い、実在のモデル名は記録しない。
- [x] **DX-7 モデルの系統**: 次の5点を変える。
  - `run`, `teams run`, `commit-step`, `record-review` と独立監査の設定に、`--maker-family` / `--checker-family` / `--auditor-family` を追加し、系統を明示できるようにする。
  - 明示した系統は空でなく、`unknown` でないこと。
  - 指定した系統と、組み込みの判定で分かる系統が食い違う場合は拒否する（系統の偽装を防ぐ）。
  - 系統の独立性の検査（INV-6）は、明示した系統にも同じように適用する。
  - 組み込みの判定に `mistral` / `llama` / `qwen` / `deepseek` を加える。明示がない場合の既存の挙動（不明な系統の拒否、`"pro"` で終了コード 4 など）は変えない。
  - Evidence の記録と `checker_review` / `commit_step` のイベントに、系統が明示か推定か（`family_source`）を記録する。
- [x] **DX-8 デモの修正（DX-6 の欠陥）**: 次の4点を直す。
  - デモの Checker は、ファイル名などで独自に拒否せず、差分が空でなければ APPROVE を返す（保護ファイルを止めるのは INV-1 の検知であることを見せる）。
  - 隔離の段階では、失敗ログの `Failure Phase: PROTECTED_FILES`（RCV-5）を確かめ、それ以外の原因で隔離された場合は終了コード 1 とする。
  - Bundle の検証の判定は、`verify-bundle --json` の `status` が `VERIFIED` と完全に一致することで行う。
  - 段階ごとの失敗（隔離の段階で終了コードが 1 でない、隔離ブランチがない、隔離の原因が違う、Bundle が VERIFIED でない）で終了コード 1 になることを、テストで確かめる。
- [x] **DX-9 チェックポイントの記録**: `verify-step --checkpoint` に `HEAD` などの参照名を渡した場合も、Evidence の記録・査読の記録・イベントには、解決したコミットの SHA（40 桁）を記録する。解決できない参照は、これまでどおり拒否する。
- [x] **DX-4 CLI リファレンスの生成**: `docs/cli.md` を、CLI の引数定義（argparse）から生成するスクリプト（`scripts/gen_cli_reference.py`）を置く。生成結果と `docs/cli.md` が一致しない場合に失敗するテストを用意し、CLI の変更でリファレンスが古くならないようにする。README からは `docs/cli.md` に案内する。
- [x] **DX-3 サンプル**: `examples/two-teams/` に、2チーム構成の最小プロジェクトを置く（ad-team-trial を原型とする電卓。`teams.json`, `plans/`, SPEC, 検証スクリプト、テスト）。シナリオ2（cli の例外が外に出る実装）の欠陥は持ち込まない。DX-1 のテストから、このサンプルを一時ディレクトリに写して `teams prepare` まで通る経路を確かめる。
- [x] **DX-1 README のクイックスタートをテストする**: README（`README.md` と `README.en.md`）に書いたコマンドを、一時ディレクトリでそのまま実行するテストを用意し、README と実際の挙動のずれを検査で検出する。
  - 実行の対象は、README の中の `<!-- readme-test: run -->` の直後にあるコードブロックだけとする。対象のブロックは、`auto-dev demo`、新しいリポジトリでの `init`、`teams init` から `teams prepare` まで、`examples/two-teams` を使う手順を含む。
  - 対象のブロックは、ブロックごとに独立して `bash` で実行する。そのとき、`HOME` を新しい一時ディレクトリにし、作業ディレクトリをリポジトリの直下にする（README の手順は `~/` の下に作業用のディレクトリを作る）。Git の作者の名前とメールアドレスは環境変数で与える。実行の後に、リポジトリの作業ツリーが変わっていないことも確かめる。
  - 対象のブロックの中で `pip install` で始まる行は実行せず、テストを動かしている環境に入っている `auto-dev` を使う（ネットワークに依存しない）。
  - 外部のエージェントやモデル、実行の結果などを要する手順のブロックには `<!-- readme-test: skip（理由） -->` を付け、実行しない。README の本文でもそれとわかるように書く。
  - 日本語と英語の README で、実行の対象のブロックの数と、その中のコマンドが同じであることも確かめる。
- [x] **DX-10 2チームのデモ**: `auto-dev demo --teams [--keep]` が、外部のエージェントやモデルを使わずに、一時ディレクトリで次を実行する。終わったら、ダッシュボードのファイルの場所を表示する。
  - 2チーム（各チーム2つ以上のタスク）を `teams run` で並行して実行する。Maker と Checker は、デモ用の決まった動きをする（DX-6 と同じく、デモであることが分かるモデル名と系統を使う）。
  - 一方のチームの1つのタスクで、最初の試行の検証が失敗し、2回目の試行で直る。
  - 統合して RC タグを作り、ダッシュボード（STAT-6）を書く。
  - RC タグが作られ、ダッシュボードが書かれたときだけ終了コード 0。
- [x] **DX-11 ダッシュボードの動画の書き出し**: 開発用のスクリプト `scripts/record_dashboard.py` が、ダッシュボードの HTML を再生して GIF に書き出す（README や紹介の投稿のため）。製品（`auto_developer` のパッケージ）からは呼ばない。必要なライブラリ（ブラウザの操作と画像の処理）がない場合は、入れ方を表示して終了コード 2 とする。製品の実行時の依存は増やさない。
- [x] **DX-12 サンプルの `.gitignore`（DX-3 の欠陥）**: `examples/two-teams/.gitignore` に、CORE-11 で `init` が書く行（`NIGHTLY_REPORT.md` を含む）をすべて入れる。`teams run` の後の統合で、worktree が `NIGHTLY_REPORT.md` で汚れていると判定されないようにする。サンプルの `.gitignore` が CORE-11 の行をすべて含むことを、テストで確かめる。
- [x] **DX-13 検証の制限時間**: 検証スクリプトの制限時間を、次の順で決める。
  - `verify-step` に `--timeout SEC` を加える（サブコマンドの後に書ける）。全体のオプション `auto-dev --timeout SEC verify-step ...` も、これまでどおり使える。両方を指定した場合は、サブコマンドの後のものを使う。
  - どちらも指定しない場合は、検証スクリプトの先頭の 20 行の中の `# auto-dev: verify-timeout=<SEC>` の行の値を使う。その行もない場合は 300 秒とする。値が正の整数でない場合は、終了コード 2 とし、その旨を示す。
  - `run` と `teams run`（ワーカーと統合の関門）も、同じ順で制限時間を決める。
  - 検証が制限時間で打ち切られた場合（終了コード 124）は、今の1行目（`Verification timed out after <N>s`）を変えずに、続けて、使った制限時間の出所（オプション・検証スクリプトの行・既定値）と、`--timeout` と検証スクリプトの行で延ばせることを示す。
  - 検証スクリプトは保護ファイル（INV-1）なので、この行は人間が書く。
  - スキル（`/nightly-run`）に、制限時間の決め方を書く。
- [x] **DX-14 ドキュメントのコマンドの検査**: 開発用のスクリプト `scripts/check_doc_commands.py` が、README（`README.md`、`README.en.md`）とスキル（`skills/*/SKILL.md`）に書かれた `auto-dev` のコマンドを、CLI の引数定義（`build_parser()`）と突き合わせる。製品（`auto_developer` のパッケージ）からは呼ばない。
  - 存在しないサブコマンドと、そのサブコマンド（または全体）にないオプションを、ファイル名と行番号つきで報告し、終了コード 1 とする。なければ 0 とする。
  - 対象にする書き方: コードブロック（`` ``` `` と `~~~`）の中の行（行頭の `$ ` は除く。行末の `\` で続く行は1つにつなげ、最初の行の番号で報告する）と、文中の `` `auto-dev ...` ``。1行を、引用符の外の `&&`・`||`・`;`・`|` で区切り、先頭の `VAR=value` の代入を飛ばして、`auto-dev` で始まる部分を調べる。`<task_id>` のような山かっこの置き換え用の語は、オプションの値として扱う。
  - 対象にしない書き方: `$(...)` などの入れ子、`uv run` や `python -m` などで包んだ呼び出し、ヒアドキュメント。
  - 終了コード 0 のときは、確かめたコマンドの数を示す。対象のファイルが1つもない場合は終了コード 1 とする。
  - トップレベルのサブコマンドのうち、`README.md` に一度も出てこないものを、参考として一覧する（終了コードには影響しない）。
  - テストで、今のリポジトリのドキュメントが通ること、存在しないサブコマンドやオプションを書いた一時ファイルでは終了コード 1 になることを確かめる。
- [x] **DX-15 トップレベルのオプションの省略形**: CLI のトップレベルの `ArgumentParser` は、オプションの省略形（前方一致。例: `--work` を `--work-dir` とみなす）を受け付けない（`allow_abbrev=False`）。トップレベルのオプション（`--checker-cmd` など）と、サブコマンドのオプション（`compile --check` など）が前方一致でぶつからないようにするため。サブコマンドの側の省略形は変えない。
- [x] **DX-16 検証スクリプトの雛形の設定とプロジェクトの規則**: `auto-dev init` が作る `scripts/verify_local.sh` の雛形を、次のように変える（既にあるファイルは今までどおり上書きしない）。
  - 先頭の 20 行の中に、設定の行 `# auto-dev: verify-timeout=300`（DX-13 の既定と同じ値）と `# auto-dev: red-first=warn`（GATE-16 の既定と同じ値）を、それぞれの意味を書いた注釈とともに置く。
  - 保護ファイルの検査とテストの実行の間に、「プロジェクト固有の規則」の段を置く。段には、注釈にした例を2つ書く。1つは、使ってはいけない書き方（例: `eval(`）が `src/` にあれば失敗する検査、もう1つは、層をまたぐ読み込み（例: `domain` の下から `ui` を読み込む）があれば失敗する検査とする。例は既定では動かず、雛形のままでの挙動（保護ファイルの検査とテストの実行）は変えない。
  - 段の見出しの番号を `[1/3]`・`[2/3]`・`[3/3]` にする。
  - 雛形が `bash -n` で通り、`init` した直後の見本のプロジェクト（テストが1つある）で、終了コード 0 で通ること。
- [x] **DX-17 検証の出力を試行ごとに残す（IDEA-045、AUD-1013）**: `verify-step` は、検証スクリプトの出力（標準出力と標準エラー）を、試行ごとに、Evidence の記録と同じ場所の下の `verify_logs/task_<タスク>/attempt_<番号>.txt` に書き、前の試行のファイルを上書きしない。Evidence の記録と同じ場所とは、通常のリポジトリでは `.git/nightly_evidence/`、`.git` がファイルの worktree（チームの worktree）では `.dev/evidence/` である（`evidence.py` の決め方に従う）。`<番号>` は、そのディレクトリにあるファイルの番号の最大値の次（1 から始める）。検証の成功・失敗・打ち切り（DX-13）のどれでも書く。
  - **作業ツリーを変えない**: ログを書いても、`verify-step` の前後で `git status --porcelain` は変わらず（GATE-9）、ログは作業ツリーの SHA（Evidence の `tree_sha`）にもコミットにも入らない。`.dev/` を `.gitignore` に書いていないリポジトリでも同じ。
  - ファイルの先頭に、タスク・チェックポイント・開始と終了の時刻・終了コード（打ち切りなら、そのこと）・使った検証スクリプトのパス（TEAM-31 のチームの検証スクリプトを含む）を書く。
  - 出力が 1 MiB を超える場合は、末尾の 1 MiB だけを残し、先頭を捨てたことをファイルの先頭に書く。
  - 書いたファイルのパスを、標準エラーに `VERIFY_LOG: <パス>` の1行で示す。標準出力の形は変えない。
  - 書き込みに失敗しても、検証の結果と終了コードは変えない（`VERIFY_LOG_WARNING:` で始まる警告を標準エラーに出す）。INV-4 の数え方、Evidence の発行は変えない。
- [x] **DX-18 テストのモジュールを並列に実行するスクリプト（IDEA-058）**: `scripts/run_tests_parallel.py`（標準ライブラリだけ）を加える。`python -m unittest discover -s tests -p "test_*.py"` が見つけるのと同じテストのモジュールを、モジュールごとに別のプロセス（`python -m unittest <モジュール>`。作業ディレクトリはリポジトリの最上位、`PYTHONPATH` の先頭に `tests`）で、並列に実行する。このリポジトリの検証スクリプト（`scripts/verify_local.sh`）は、全テストをこのスクリプトで実行する。
  - 並列の数は `--jobs <数>`、なければ環境変数 `AUTO_DEV_TEST_JOBS`、なければ CPU の数とする。`--jobs 1` は順に実行する。
  - 子のプロセスには、親のプロセスと同じ環境変数を渡す（`AUTO_DEV_REQUIRE_SANDBOX` など）。
  - 実行の順は、テストのファイルの大きさの大きい順とする（長いモジュールを先に始める）。
  - 出力は、モジュールごとに1行（モジュール名、結果、テストの数、所要時間）と、失敗したモジュールの出力の全文、最後に合計（モジュールの数、テストの数、失敗・エラー・スキップの数、所要時間）。
  - 終了コードは、すべてのモジュールが通り、テストが1件以上実行されたときだけ 0 とし、それ以外は 1 とする。モジュールを読み込めない場合も失敗として数える。
  - CI などで、スレッドの数を数える `RLIMIT_NPROC` の上限に当たる場合は、`AUTO_DEV_TEST_JOBS` で並列の数を下げる。
- [x] **DX-19 テストが0件のモジュール（AUD-1016）**: `scripts/run_tests_parallel.py`（DX-18）は、テストが1件もないモジュール（補助だけの `test_*.py` など）を、失敗ではなく、テスト0件で通ったモジュールとして数える。Python 3.12 以降の `python -m unittest <モジュール>` は、そのようなモジュールで終了コード 5（`NO TESTS RAN`）を返すが、`unittest discover` では失敗にならないので、それに合わせる（Python 3.10 と 3.12 で同じ結果にする）。
  - 終了コード 5 でも、読み込みの誤り・失敗・エラーがある場合は失敗とする。
  - 全体の終了コードは、すべてのモジュールが通り、全体でテストが1件以上実行されたときだけ 0 とする。
- [x] **DX-20 init の `.gitignore` の雛形の `*.egg-info/` と `.venv/`（IDEA-062）**: `auto-dev init` が作る・足す `.gitignore` の項目（`cli.py` の `DEFAULT_GITIGNORE_ENTRIES`。CORE-11）に、`*.egg-info/` と `.venv/` を含める。`pip install -e .` や `python -m venv .venv` が作る、追跡されていないファイルが、`verify-step` の `git add -A`（作業ツリーの SHA）を通って Maker のステップのコミットに混ざらないようにする。
  - サンプル（`examples/two-teams/.gitignore`）にも同じ2つを入れる（雛形の項目がサンプルにすべてあることを、DX-12 のテストが確かめている）。
  - すでにある `.gitignore` には、ない項目だけを足す。
- [x] **DX-21 スキル集と組み合わせるときの指針（IDEA-048）**: `docs/skill_collections.md` を置き、README.md・README.en.md から1つの節で案内する。書くこと:
  - スキル集は、入口ごと使わず、個々のスキルを選んで、役（Maker・Checker）ごとに渡す（`teams.json` のチームの `skills`、`maker.skills`・`checker.skills`。TEAM-29・TEAM-36）。リポジトリの中に置いたスキルには `path` を書き、中身の SHA-256 を Evidence に残す。
  - 入口、働き方の規則、コミットや PR を扱うプレイブックは渡さない。Auto Developer の規則（検証と査読を通ってからコミットする、止まって人間に聞く、壊れた検証を自分で直さない、など）とぶつかるため。ぶつかる例を、特定のスキル集の名前を出さずに書く。
  - Auto Developer は、特定のスキル集の互換の一覧を持たない（v0.11-draft の 3 章）。
  - 文書に書いた `auto-dev` のコマンドは、`scripts/check_doc_commands.py`（DX-14）を通ること。
- [x] **DX-22 テストの差し替え先の検査**: `scripts/check_patch_targets.py` を置く。`tests/` の下の Python のファイルで、`patch("<製品のパッケージ>.…")`（`mock.patch`・`unittest.mock.patch` などの形を含む）の第1引数の文字列と、`patch.object(<製品のモジュールを import した名前>, "<名前>")` を読む。差し替え先が、モジュールの名前を1つだけ差し替えるもの（`<モジュール>.<名前>`）のときは、そのモジュールのファイルの中で、その名前が読まれている（構文木の `Name` の読み取りがある）ことを確かめる。
  - モジュールのファイルが見つからなければ `MODULE_NOT_FOUND`、名前が読まれていなければ `NOT_LOOKED_UP` として、`PATCH_TARGET: <テストのファイル>:<行>: <差し替え先>: <理由>` の行を出し、終了コード 1 とする。問題がなければ `OK: <数> patch target(s) checked.` を出して終了コード 0 とする。
  - `<モジュール>.<名前>.<属性>` の形（クラスの属性や、ほかのモジュールの属性の差し替え）は、オブジェクトそのものを書き換えるので、コードを別のモジュールに移しても効く。検査の対象にしない。
  - このリポジトリのテストで、スクリプトがこのリポジトリに対して終了コード 0 になることを確かめる。`mock.patch` はモジュールの名前空間の名前を差し替えるので、関数を別のモジュールに移すと、古いモジュールへの差し替えは移した先のコードに効かず、テストが落ちずに何も確かめなくなる。それを全テストで止める。
- [x] **DX-23 `cli.py` のコマンドの処理の置き場所**: `cli.main` は、引数を読み、`CommandContext`（`src/auto_developer/commands/context.py`。`args`・`parser`・`work_dir`・`plan_path`・`spec_path`・`verify_script`・`report_path`・`state_file`・`git_guard`・`dispatcher`・`verifier`・`reporter`・`evidence_store`）を作り、サブコマンドごとの処理の関数 `run_<名前>(ctx: CommandContext) -> int`（`src/auto_developer/commands/` の下）を呼ぶだけにする。compile は文脈を作る前に処理するので `run_compile(args)` とする。外から見える動き（引数、出力、終了コード、イベント、記録、Evidence）は、分ける前と同じ。
  - 置き場所: status・dashboard・metrics・report・brief は `commands/reporting.py`、pre-flight・rollback-step は `commands/step.py`、verify-step は `commands/verify_step.py`、commit-step は `commands/commit_step.py`、review-input・record-review は `commands/review.py`、teams は `commands/teams.py`、recover は `commands/recovery.py`、bundle・verify-bundle は `commands/bundle.py`、run（サブコマンドなしを含む）は `commands/run.py`、compile は `commands/compile.py`。複数のコマンドで使う補助は `commands/context.py`。
  - `init` の雛形（`DEFAULT_VERIFY_SH` など）、`VERSION`、`build_parser`、`init_project` は `cli.py` に置く。`from auto_developer.cli import main`（と `__all__` に挙げた名前）、`python -m auto_developer.cli`、`pyproject.toml` の入口 `auto_developer.cli:main` は使える。
- [x] **DX-24 スキルの文書のテストを、要点を消すと落ちるものにする（IDEA-069）**: `tests/test_rpt10_nightly_learn_skill.py`・`tests/test_rpt12_nightly_learn_skill.py`・`tests/test_rpt15_nightly_learn_skill.py`・`tests/test_rpt17_nightly_learn_skill.py` の、スキルの文書（`skills/nightly-learn/SKILL.md`）の要点の確かめ方を、ほかの場所にも出る語の部分一致（`"10"`、`"id"`、`phase`・`location`・`real` など）から、要点の文に固有の書き方（たとえば「10 or more phases older」）に変える。優先順位の確かめ方は、frontmatter（`---` で囲んだ先頭）を除いた本文で語の順を見る。
  - 確かめ方: 要点ごとに、SKILL.md の本文と、その要点の文を消した写しの両方で、同じ確かめ方を試すテストを置く（本文では通り、消した写しでは落ちる）。
  - GATE-29 の比べ方で、`import <製品のモジュール>`（`as` なし）の形の import を変えた場合の確かめを、新しいテストに加える（GATE-29 は「`as` の有無によらない」と書いている）。
  - スキルの文書と製品のコードは変えない。

### 4.11 STAT — 状態の表示

- [x] **STAT-1 状態のスナップショット**: `auto-dev status --json` が、次をまとめた1つの JSON を標準出力に書く。読むのは INV-11 の記録だけとする。記録が読めない項目は、推測で埋めず `null` と理由を書く。
  - `schema`（形式の版。`"auto-dev-status/1"`）、作成した時刻、リポジトリの HEAD とブランチ。
  - 計画: 対象の計画ファイル（CORE-10 の読み取り範囲）のタスクと、その状態（未着手・完了・`[FAILED]`）。「止まっていること・判断待ち」の節の項目。
  - 計画で完了（`[x]`）なのに、そのタスクのコミット（`[refs: <id>]`）か Evidence の記録がないものは、食い違いとして `attention[]` に入れる。
  - タスクごとの経過: そのタスクの `verify_step` / `checker_review` / `commit_step` / `rollback_step` のイベント（時刻・結果・判定・モデル）。Evidence の記録があれば、コミットと査読の記録の有無。
  - 隔離ブランチ（`quarantine/*`）の一覧。
  - チームのジョブ（`teams.json` があり、ジョブがある場合）: ジョブの状態、チームごとの worktree・ブランチ・タスクの進み具合・`NO_CHANGES`・隔離、統合の結果（`integration/<job_id>` と `rc/<job_id>` の有無）。worktree の記録（`.dev/evidence/`）も読む。
  - 最新の独立監査の結果（`audit_stage.json` の状態・モード・対象のコミット・指摘の件数）。
  - 人間が判断すべきこと（`attention[]`）: 隔離、`[FAILED]` のタスク、「止まっていること・判断待ち」の項目、`SANDBOX_UNAVAILABLE` などの検証の失敗、Checker の REJECT、独立監査の P0/P1、`AUDIT_OUTDATED` の状態。
  - `--json` を付けない `auto-dev status` は、同じ内容を人が読む形で表示する。
- [x] **STAT-2 ダッシュボード**: `auto-dev dashboard [--out FILE] [--watch [SECONDS]]` が、STAT-1 のスナップショットを埋め込んだ1枚の HTML を書く（既定は `.dev/dashboard.html`）。
  - 標準ライブラリだけで作り、外部のファイル・フォント・スクリプトを読み込まない（オフラインで開ける）。
  - 表示の中心は `attention[]`（人間が判断すべきこと）とする。成功した項目より先に、隔離・失敗・判断待ちを目立たせる。
  - 単一チームでは計画のタスクの並びを、チームのジョブではチームごとの列と統合の段を表示する。各タスクに、検証・査読（判定とモデル）・コミットの状態を示す。
  - main への取り込みは行わない（RC タグまで）ことを、統合の段の表示で正しく示す。存在しない機能を表示しない。
  - `--watch` は、指定した秒数（既定 5 秒）ごとにスナップショットを作り直して HTML を書き直す。HTML は自分で一定の間隔で再読み込みする。サーバーは起動しない。終了は Ctrl-C。
  - スナップショットの `schema` が想定と違う場合は、HTML にその旨を表示する。
  - スナップショットの中の文字列（タスクの題名、理由など）は HTML に埋め込む前にエスケープする。
- [x] **STAT-4 イベントの記録の統一**: 次のイベントを、低レベルのコマンドの経路と同じ形式で書く。イベントの書き込みに失敗しても、結果は変えない（INV-8）。
  - `run` / `teams run` の経路でも、`verify_step`（試行の回数・結果・終了コード）、`checker_review`（判定・モデルと系統）、`commit_step`、`rollback_step` を書く。
  - 新しいイベント `task_start`（タスク・試行の回数）: `run` の経路では Maker を起動する直前、低レベルのコマンドの経路では `pre-flight` が次のタスクを返したときに書く。
  - チームの worktree で書くイベントには、チームの ID（`team`）を入れる。
  - 統合のイベント: `integration_start`、`integration_merge`（チーム・コミット）、`integration_reverify`（結果）、`rc_tag`（タグ・コミット）、`integration_failed`（理由）。
- [x] **STAT-5 時系列と backlog**: `status --json` のスナップショットに、次を加え、`schema` を `"auto-dev-status/2"` にする。INV-11 の記録だけから作る。
  - `timeline[]`: STAT-4 のイベントを時刻の順に並べたもの（時刻・種類・チーム・タスク・試行・結果または判定・コミット）。コミットのイベントには、Git から求めた追加と削除の行数を付ける。
  - `backlog`: チームごと（単一チームでは計画ファイル）のタスクの ID と題名と状態。
  - 時系列の始まりと終わりの時刻。複数のジョブの記録がある場合は、最新のジョブ（単一チームでは、最新の計画の対象のタスク）に限る。
- [x] **STAT-6 再生できるダッシュボード**（再生の時刻の割り当ては STAT-9 で変更）: `auto-dev dashboard` が出力する HTML を、人間が承認したデザインの見本 `docs/designs/dashboard-prototype.html` と同じ構成・同じ動きにする。STAT-2 の条件（標準ライブラリだけ、外部の読み込みなし、文字列のエスケープ、`schema` の確認、`attention[]` を最上部に表示）は変えない。画面の文言は英語とする。
  - 構成: 上部の要約（タスク・査読・やり直し・隔離の数）と判断待ちの帯、左の backlog（まだ投入されていないチケット。投入されるたびに減る）、中央の設計図（チームごとのノード、Maker と Checker の表示、試行の回数、状態）、統合の関門（`main` は変更されず、取り込むのは人間であることを常に表示）、右側のコミットの積み上がり（行数）と出来事の記録（出所つき）、下部の時系列の帯（チームごとの列と統合の列）と再生の操作（再生・一時停止・1×/4×/60×・シークバー、帯のクリックで移動）。
  - 単一チームでは、チームのノードが1つの形にする（ブランチ名を表示）。
  - 再生は、時系列の記録の時刻どおりに行う。10 分を超える空白は、再生の時間を詰め、帯の上に印を付ける。
  - 時系列が空の場合（記録がまだない場合）も、backlog と判断待ちを表示する。
- [x] **STAT-7 ダッシュボードの自動更新**: 監視のプロセスを別に動かさずに、記録が書かれるたびにダッシュボードを書き直せるようにする。
  - `auto-dev dashboard --enable [--out FILE]` で、リポジトリごとの設定（`.dev/dashboard.json`）に有効と出力先を保存し、`--disable` で無効にする。有効なあいだは、STAT-4 のイベントを書くたびに、HTML を作り直す。チームの worktree でイベントを書いた場合も、元のリポジトリのダッシュボードを作り直す。
  - `run` / `teams run` に `--dashboard` を加える（その実行のあいだだけ有効）。
  - 自動で作り直した HTML は、ブラウザで開いたまま一定の間隔で再読み込みされ、最新の状態（時系列の終わり）を表示する（`LIVE` の表示）。
  - ダッシュボードの作成に失敗しても、検証・査読・コミット・隔離の結果は変えない（INV-8 と同じ）。失敗したことは、利用者が実行した1つのコマンドにつき1回だけ警告として表示する。`teams run` で親のプロセスの最初の書き込みに失敗した場合は、警告を1回出し、その実行ではダッシュボードを無効にする（ワーカーには有効にする指定を渡さない）。
  - スキル: `/nightly-run` に、ダッシュボードを有効にする選択肢を加える（開始時に `auto-dev dashboard --enable` を実行し、開くファイルの場所をユーザーに伝える）。`/nightly-setup` でも、この選択肢を案内する。
  - `--watch`（STAT-2）は残す。
- [x] **STAT-8 状態の表示の修正（STAT-1 の欠陥）**: 次の4点を直す。
  - 独立監査の記録は、Evidence の記録と同じ場所（`resolve_evidence_records_dir`）の `audit_stage.json` から読む。`AUDIT_OUTDATED` の判定は、`verify-bundle` と同じ関数（`check_audit_diff_status`）で行う。結果が `OK` 以外なら、すべて `attention[]` に入れ、その関数が返す理由を示す（監査の後に実装が変わった場合のほか、記録の対象のコミットが不正な場合、差分が取れない場合を含む。`verify-bundle` も、`OK` 以外では監査を検証済みにしない）。
  - 「止まっていること・判断待ち」の節の項目のうち、中身が「なし」「なし。」「None」「-」だけのものは、判断待ちとして数えない。
  - 同じ隔離ブランチを、`attention[]` に2回入れない。
  - チームが失敗した場合は、失敗したタスクの数と、原因（ワーカーのエラー、または失敗ログの `Failure Phase:` / `Reason:`）を示す。
- [x] **STAT-9 再生の最小の間隔**: STAT-6 の再生の時刻の割り当てを、次のように変える。
  - 時系列のイベントを時刻の順に並べ、続く2つのイベントの再生の時刻の差を、最低 1 秒（1× のとき）とする。実際の時刻の差がそれより短い場合だけ広げる。10 分を超える空白の圧縮（STAT-6）は変えない。
  - 同じ時刻のイベントは、それぞれの記録ファイルの中の順番を保つ（チームの worktree の記録と、リポジトリの記録をまとめる場合も）。
  - 再生の時刻の割り当ては、HTML に埋め込むデータ（payload）を作る Python 側で行う。テストは payload の値で確かめる。
  - `auto-dev demo --teams` が書くダッシュボードの再生の長さ（`duration`）は、時系列のイベントの数から 1 を引いた秒数以上になる。
- [x] **STAT-10 ダッシュボードの細部**: 次の2点を直す。
  - 時系列の帯の上の「10 分を超える空白」の印の文字が、隣の印の文字と重ならないようにする。重なる場合は文字を出さず、印にカーソルを合わせたときに表示する。
  - `attention[]` の隔離ブランチの項目で、今の時系列の中の隔離（`rollback_step` のイベントに記録された隔離ブランチ）と、それより前の隔離を区別して示す。上部の要約の隔離の数が、今の時系列の中の隔離の数であることを、カーソルを合わせたときの説明で示す。
  - 見た目（文字の重なり）は人間が目で確かめる。テストでは、payload と HTML に、印の文字・説明・区別の情報が入っていることを確かめる。JavaScript を実行するテストは求めない。
- [x] **STAT-11 要件のスナップショット**: `status --json` のスナップショットに、次を加える。INV-11 の記録と、承認した IR（`docs/designs/*.ir.json`）だけから作る。`schema` は変えない（項目を足すだけ）。
  - `requirements[]`: 計画ファイルのタスクの題名の最後の括弧の中にある要件の ID（`[A-Z]+-[0-9]+` の形。全角と半角の括弧の両方）と、承認した IR の要件を合わせたもの。各要件に、`id`、`statement`（IR にあれば。なければ `null`）、`source`（IR にあれば）、その要件を参照するタスク（チームのジョブではチームの ID とともに）、状態（参照するタスクがすべて完了なら `done`、一部が完了なら `in_progress`、ほかは `pending`）。
  - `design_irs[]`: 承認した IR のファイルごとに、パス、ファイルの SHA-256、元の場所の検査（CMP-1）の結果（`ok` か `drift`。`drift` なら一致しない要素の一覧）。
  - 承認した IR の元の場所が設計書と一致しない場合は、`attention[]` に `DESIGN_DRIFT` として入れる（設計書が承認の後に変わったことを示す）。
  - IR が読めない場合は、推測で埋めず、その旨と理由を示す（STAT-1 と同じ）。
- [x] **STAT-3 計画の構造の表示**: ダッシュボード（STAT-6）に、要件の構造を重ねる。見本 `docs/designs/dashboard-prototype.html` の構成と動きは変えない。
  - backlog のチケットと、チームのノードの作業中のタスクに、要件の ID の小さな印を付ける。印にカーソルを合わせると、要件の文と元の場所（`<path>:L<開始>-L<終了>`）を示す（IR がない要件は ID だけ）。
  - 上部の要約に、要件の数（完了／全体）を加える。再生の時刻に合わせて、完了の数が増える。
  - `DESIGN_DRIFT` は、ほかの `attention[]` の項目と同じく、上部の判断待ちの帯に出す。
  - 見た目は人間が目で確かめる。テストでは、payload と HTML に、要件の ID・文・元の場所・数が入っていることを確かめる。JavaScript を実行するテストは求めない。
- [x] **STAT-12 同じ秒のイベントの順番**: STAT-4 のイベントに、ミリ秒の時刻（`ts_ms`。整数）を加える（`ts` は変えない）。
  - 時系列（STAT-5）とダッシュボードの再生（STAT-6・STAT-9）は、`ts_ms` があればそれで並べ、なければ今までどおり（`ts` と、記録ファイルの中の順番）で並べる。
  - `auto-dev demo --teams` のダッシュボードで、統合のイベント（`integration_start` など）が、すべてのチームの最後の `commit_step` より後に並ぶこと。統合の列の帯が、`integration_start` より前から始まらないこと。
- [x] **STAT-13 再生の時刻をミリ秒の整数で持つ（IDEA-059）**: ダッシュボードのスナップショット（`dashboard.py`）は、再生の時刻を、ミリ秒の整数で計算し、各イベントと区間に `t_ms`（と、今の `t` などの秒の値）を出す。続くイベントの間を最低 1 秒空ける（STAT-9）は、`t_ms` で 1000 以上とする。秒の浮動小数点を足し合わせると、間隔が `0.9999999999999982` のように 1 秒をわずかに下回ることがあるため。
  - 再生の画面（JavaScript）は、`t_ms` があればそれを使う。
- [x] **STAT-14 ガントチャートが時間の使い方を正しく示す（IDEA-061）**: ダッシュボードのガントチャートで、Maker・検証・Checker の区間を、実際の長さの比で区別できるように描く。長い区間ほど短く描いて、時間の使い方を逆に見せることがないようにする。
  - スナップショットの検証のイベントに、所要時間（`duration_sec`）を渡す。ガントチャートは、検証の区間を「終わりの時刻 − 所要時間」から終わりの時刻まで、検証の色で描き、タスクの開始からその始まりまでを Maker の色で描く。
  - 縮めてよいのは、Maker・検証・Checker のどの区間にも当たらない間だけとする。区間の中を縮める場合は、その区間の実際の長さを文字で示す（例: `verify 15m`）。区間の長さの比は、縮めた後も、Maker・検証・Checker の間で保つ（縮める割合を区間の種類で変えない）。
  - 縮めた帯は、Maker・検証・Checker のどの色とも違う色（灰色）で描く。
  - ガントチャートの近くに、全体の時間の内訳（Maker・検証・Checker それぞれの実際の合計の時間と割合）を示す。
- [x] **STAT-15 やり直しの Maker の時間（AUD-1015）**: ダッシュボードのスナップショットとガントチャートで、検証の失敗（`verify_step` が `PASSED` 以外で、その後に査読がない）と、査読の不承認（`checker_review` が `APPROVE` 以外）の後から、次の検証の始まり（STAT-14 の「終わりの時刻 − 所要時間」）までを、Maker の区間（直しの時間）として扱う。低い層のコマンドの経路では、やり直しのときに新しい `task_start` が書かれないため。
  - この区間は、STAT-14 の「どの区間にも当たらない間」ではないので縮めない。時間の内訳の Maker の時間（`maker_sec`）に入れる。ガントチャートは Maker の色で描く。
  - 同じレーンの次のイベントが `task_start` の場合（`run` の経路など）は、直しの区間を開かず、その間は縮めてよい間として扱い、Maker の区間は `task_start` から始める。

### 4.12 CMP — Spec Compiler

- [x] **CMP-1 中間表現（IR）と形式の検査**: `auto-dev compile --check <IR の JSON> [--json]` を加える。IR は、設計書を Auto Developer の SPEC と PLAN に移すための中間の形で、形式は次のとおり（`schema` は `"auto-dev-ir/1"`）。
  - 最上位: `schema`（必須）、`source`（必須。1件以上。`{path, sha256}`。`sha256` はファイル全体のバイト列）、`purpose`、`terms[]`、`requirements[]`（必須。1件以上）、`acceptance[]`、`out_of_scope[]`、`decisions[]`、`steps[]`、`teams[]`、`verification`、`alternatives[]`、`open_questions[]`。
  - `requirements[]`: `id`（`^[A-Z]+-[0-9]+$`。IR の中で重ならない）、`statement`（空でない文字列）、`kind`（`"new"` または `"modify"`）、`acceptance`（`acceptance[]` の `id` の一覧）、`source`（元の場所）、`fingerprints`（任意。文字列の一覧）。
  - `acceptance[]`: `id`（`^AC-[0-9]+$`。重ならない）、`given`・`when`・`then`（文字列）、`observable`（観測できる結果。文字列の一覧）、`source`。
  - `decisions[]`: `id`（`^D-[0-9]+$`。重ならない）、`statement`、`forbids`（任意。この判断が禁じる操作や書き方を表す語句の一覧）、`source`。
  - `steps[]`: `n`（1 から始まる連番）、`title`、`requirements`（要件の `id` の一覧）、`files`（パスの一覧）。`teams[]`: `id`（重ならない）、`owns`（`teams.json` と同じ書き方の一覧）。`verification`: `commands`（文字列の一覧）、`source`。
  - 元の場所（`source`）: `{path, lines: [開始, 終了], sha256}`。行は 1 から数え、終了を含む。`sha256` は、そのファイルの開始行から終了行までのバイト列（各行の改行を含む）の SHA-256。`path` は、リポジトリの直下からの相対パスとする。`purpose`・`terms[]`・`out_of_scope[]`・`alternatives[]` の各要素も、`source` を持てる。
  - 検査すること（どれも ERROR）: JSON として読めること、`schema` の値、必須の項目と型、`id` の形と重なり、参照（要件の `acceptance`、ステップの `requirements`）が実在すること、ステップの番号が連番であること。
  - 元の場所の検査（ERROR）: `path` のファイルがあること、行の範囲がファイルの中にあること、`sha256` がその範囲と一致すること（設計書が後で変わったら検出する）。最上位の `source` の `sha256` がファイル全体と一致しない場合は WARN とする（範囲ごとの一致を優先する）。
  - 終了コード: ERROR がなければ 0（WARN だけなら 0）、ERROR があれば 1、IR のファイルが読めない・JSON でない・`schema` が `"auto-dev-ir/1"` でない場合は 2。結果は、1行に1件、`ERROR|WARN <点検の ID> <IR の中の場所>: <説明>` の形で示す。`--json` では `{"schema": "auto-dev-compile-check/1", "errors": [...], "warnings": [...]}` を出す（各件は `rule`・`location`・`message`）。形式の検査の点検の ID は `F-1` とする。
  - INV-12: `compile` は、どのファイルも作成・変更しない（標準出力だけ）。
- [x] **CMP-2 設計書の見出しの読み取り**: `auto-dev compile --outline <設計書の markdown> [--json]` を加える。設計書の見出しを、IR の要素に対応づけて示す。LLM が IR の下書きを作るときの足場と、元の場所の行番号の基準にする。
  - 対応（見出しの文字列の先頭で判定する。大文字と小文字は区別しない。先頭の番号（`1.` など）は除いて比べる）: `Overview` と `The Problem` → `purpose`、`Glossary` または `用語定義` → `terms`、`Goals` → `requirements`、`Non-Goals` → `out_of_scope`、`Architectural Decisions` → `decisions`、`Critical User Journeys` または `CUJ` → `acceptance`、`Technical Plan` と `Detailed Implementation Plan` → `steps`、`Verification Plan` → `verification`、`Alternatives Considered` → `alternatives`。見出しの後ろの括弧書き（`(Resolved Questions)` など）は無視する。
  - コードブロック（`` ``` `` と `~~~` の囲み）の中の `#` で始まる行は、見出しとして扱わない。
  - 各見出しについて、レベル、行の範囲（その見出しの行から、同じかより上のレベルの次の見出しの前の行まで）、範囲の SHA-256（CMP-1 と同じ求め方）、対応する IR の要素（なければ `null`）を示す。
  - `Goals`、`Critical User Journeys`、`Verification Plan` と、`Technical Plan` か `Detailed Implementation Plan` のどちらか、が見つからない場合は、それを「足りない節」として示し、終了コード 1 とする。そろっていれば 0。ファイルが読めない場合は 2。
  - `--json` では `{"schema": "auto-dev-outline/1", "source": {path, sha256}, "sections": [...], "missing": [...]}` を出す。INV-12: どのファイルも作成・変更しない。
- [x] **CMP-3 決定的な点検**: `compile --check` に、次の点検を加える。CLI で確信できるものだけを判定し、確信できない場合を ERROR にしない（意味の判断は、Phase 76 のスキルの査読に回す）。
  - **L-1（ERROR）**: どの要件にも、`acceptance` が1件以上あり、参照する受入条件のどれにも `observable` が1件以上ある。
  - **L-5（ERROR）**: 判断の `forbids` の語句が、要件の `statement` か、受入条件の `given`・`when`・`then` に、そのまま現れる場合は、判断と要件の食い違いとして、両方の場所を示す（大文字と小文字は区別する）。
  - **L-6（WARN）**: `--spec <SPEC.md>`（省略時は作業ディレクトリの `SPEC.md`。なければこの点検は行わない）の 4 章に同じ ID の要件があるのに `kind` が `"modify"` でない場合、または `kind` が `"modify"` なのに 4 章にその ID がない場合。
  - **L-7（ERROR）**: `teams[]` が1件以上ある場合に、2つのチームの `owns` が同じステップのファイルに当てはまる（`teams.json` の担当範囲の検査と同じ当てはめ方）、または、どのチームの `owns` にも当てはまらないステップのファイルがある。
  - **L-8（WARN）**: どの要件にもつながらないステップ、どのステップにもつながらない要件。
  - **L-9（ERROR）**: `open_questions[]` が空でない、または、要件の `statement`・受入条件の各項目・ステップの `title` に、未決の目印（`TBD`、`TODO`、`要検討`、`未定`）が含まれる。
- [x] **CMP-8 実物の設計書での確認**: `docs/designs/autonomous_pipeline_orchestrator.md` を入力にしたテストを置く。
  - `compile --outline` が、Overview・Glossary（`用語定義`）・The Problem・Goals・Non-Goals・Architectural Decisions・CUJs・Technical Plan・Alternatives Considered・Detailed Implementation Plan・Verification Plan を対応づけ、`NIGHTLY_REPORT.md` のテンプレートのコードブロックの中の `#` の行を見出しとして扱わないこと。足りない節がなく、終了コード 0 になること。
  - この設計書から作った IR をテストの資料（`tests/fixtures/compile/` の下）として置く。元の場所は、設計書の実際の行と SHA-256 を指すこと。
  - その IR に対して `compile --check` が、Decision 4（隔離ブランチへの退避。`git reset --hard` と `git clean -fd` による破壊的なロールバックを廃止する）と、Goals の Fail-Fast の要件・CUJ 2 の受入条件（どちらも `git reset --hard` / `git clean -fd` を使うと書いている）の食い違いを、L-5 の ERROR として報告し、終了コード 1 になること。
  - 食い違いを直した IR（同じ資料の別のファイル）では、終了コード 0 になること。
- [x] **CMP-5 下書きの出力**: `auto-dev compile --emit <IR> [--out-dir DIR] [--lang ja|en] [--force]` を加える。IR から、人間が SPEC・PLAN・`teams.json`・契約書に写すための下書きを作る。
  - **前提の点検**: 書き出す前に、`--check` と同じ点検（`--spec` の扱いも同じ）を行う。ERROR が1件でもあれば、何も書かずに点検の結果を示し、終了コード 1 とする。IR が読めない場合などは、`--check` と同じく終了コード 2 とする。
  - **出力先（INV-12）**: 既定は `<作業ディレクトリ>/.dev/compile/<IR のファイル名から拡張子を除いたもの>/`。`--out-dir` は、`<作業ディレクトリ>/.dev/compile/` の下（シンボリックリンクを解決した後のパスで判定する）でなければ、何も書かずに終了コード 2 とする。出力先にファイルがある場合は、`--force` がなければ何も書かずに終了コード 2 とする。`--force` のときは、このコマンドが作る名前のファイルだけを書き直し、ほかのファイルは消さない。出力先の外のファイル（SPEC.md・PLAN.md・`teams.json`・保護ファイルを含む）は、作成・変更・削除しない。
  - **決定的な出力**: 同じ IR と同じオプションからは、同じバイト列を出す。時刻など、実行ごとに変わる値を入れない。
  - **共通の見出し**: Markdown のファイルの先頭に、「Spec Compiler の下書きであること。人間が読んで承認し、人間が SPEC.md・PLAN.md に写してコミットすること（INV-12）。元の IR のファイル名と SHA-256」を書く（HTML のコメントではなく、読める文として）。
  - **`--lang`**: 下書きの見出しや決まった文言の言語（既定は `ja`）。IR の中の文（要件の文など）は、IR のとおりに写し、翻訳しない。
  - 書き出したファイルの一覧を表示し、終了コード 0 とする。
  - 書き出すファイル: `ir.json`（入力の IR と同じバイト列）、`check.json`（`--check --json` と同じ内容）、`spec_section.md`、`plan.md`、`contract.md`、`acceptance_tests.md`。IR の `teams[]` が1件以上ある場合は、`teams.json` と `plans/<チームの id>.md` も。各ファイルの中身は、CMP-9〜CMP-12 による。
- [x] **CMP-9 SPEC の節の下書き**（`spec_section.md`）:
  - `### 5.1 （フェーズの名前）` の見出しの下に、要件を IR の順に `- [ ] **<id>**: <statement>` の形で並べる。`kind` が `"modify"` の要件は、`id` の後に「（修正）」（`en` では `(modify)`）を付ける。
  - 各要件の下に、参照する受入条件を1件ずつ、Given・When・Then・観測できる結果（`observable`）とともに字下げして書く。
  - 各要件の直後に、元の場所を `<!-- source: <path>:L<開始>-L<終了> sha256:<SHA-256> -->` の1行で書く（追跡のため。CMP-7 の一部）。
  - `out_of_scope[]` があれば、「スコープ外（SPEC の 6 章に写す）」の見出しの下に並べる。
- [x] **CMP-10 PLAN の下書き**（`plan.md`、`teams.json`、`plans/<id>.md`）:
  - `## ステップ` の見出しの下に、ステップを `- [ ] <n>. <title>（<要件の id をカンマで区切る>）` の形で並べる。各ステップの下に、対象のファイルを字下げして書く。この形は、既存の計画ファイルの読み取り（`- [ ] <番号>.`）で読めること。
  - `## 既存テスト変更の理由` の見出しの下に、ステップごとに「（影響分析の後に、人間が書く。既定は「既存テストは変更しない」）」の行と、決まった3行（「このフェーズで前のステップが作ったテストの資料は、後のステップの検査に合わせて直してよい（アサーションは変えない）」「免疫テスト（`tests/immunity/**`）は変更しない」「CLI を変えたステップでは `docs/cli.md` を作り直す」）を書く。
  - `teams[]` がある場合: `teams.json` は、既存の `teams.json` と同じ形（`version` は 1、`project` は IR のファイル名から拡張子を除いたもの、各チームの `id`・`owns`・`plan`（`plans/<id>.md`）・`depends_on`（空））で、既存の `teams.json` の読み込み（`load_teams_manifest`）で読めること。`plans/<id>.md` には、ステップの対象のファイルがすべてそのチームの `owns` に当てはまる（L-7 と同じ当てはめ方）ステップだけを、上の形で並べる。複数のチームにまたがるステップは、どのチームの計画にも入れず、契約書の「人間が判断すること」に挙げる。
- [x] **CMP-11 契約書の下書き**（`contract.md`）: 次の節をこの順に置く。
  - 目的（`purpose` の文と元の場所）。
  - 人間が判断すること: `--check` の WARN のすべて、複数のチームにまたがるステップ、「影響分析（既存のテストとドキュメントへの影響）は、Phase 77 で自動化するまで人間が書く」の1行。WARN がなくても、この節は省かない。
  - 要件の一覧: ID・種別（新規／修正）・要件の文・受入条件の ID・元の場所の表。
  - 判断（`decisions[]`）: 判断の文、禁じる語句（`forbids`）、元の場所。不変条件の候補として示す。
  - 検討した代案（`alternatives[]`）。
  - 元の文書: IR の `source[]` のパスと SHA-256。
- [x] **CMP-12 受入テストの案**（`acceptance_tests.md`）: 受入条件ごとに、ID を見出しにして、Given・When・Then・観測できる結果、その受入条件を参照する要件の ID、元の場所を書く。テストのコードは書かない。
- [x] **CMP-6 スキル `/nightly-compile`**: `skills/nightly-compile/SKILL.md` を置き、`plugin.json` の `suggestedPrompts` に `/nightly-compile` を加える。スキルは、エージェントに次の流れを指示する。
  - **入力**: EGM の設計書（`docs/designs/*.md`）。または文書群（`goal.md`、`architecture.md`、`decision.md`、`todo.md` など）。文書群の場合は、v0.10-draft の 5.2 の対応で1つの設計書の形に組み立てて `.dev/compile/<name>.design.md` に置き、足りない節（受入条件にあたる CUJ、Verification Plan など）は推測で埋めず、人間に聞く。
  - **見出しの確認**: `auto-dev compile --outline <設計書>` を実行する。終了コード 1（足りない節がある）なら、止まって人間に聞く。
  - **IR の下書き**: `.dev/compile/<name>.ir.json` に、IR（`auto-dev-ir/1`）を書く。要件・受入条件・判断の文は、設計書の文に沿って書き、要約で意味を変えない。すべての要素に元の場所を付け、行の範囲は `--outline` の出力を基準にする。判断が禁じる操作は `forbids` に書く。はっきりしない点は推測で埋めず、`open_questions` に書く。
  - **点検**: `auto-dev compile --check` を、ERROR がなくなるまで実行して直す。要件や元の場所を消して ERROR を消さない。`open_questions` による ERROR（L-9）は、人間に聞いて解消する。
  - **独立した査読**: Maker（IR を書いたモデル）と別の系統のモデルに、設計書・IR・点検の結果だけを渡して査読させる。確かめること: 設計書の Goals・CUJ・Decisions がすべて IR にあること、要件の文が設計書の意味を変えていないこと、「A または B」の場合分け（L-2）、同じ対象への「行う」と「行わない」（L-3）、定義のない用語（L-4）。査読の出力は `.dev/compile/<name>.review.txt` に置き、最後に `DECISION: APPROVE` か `DECISION: REJECT` を書かせる。REJECT なら IR を直して点検からやり直す。REJECT が2回続いたら止まって人間に渡す。文書群から組み立てた場合は、この査読を省かない。
  - **書き出しと引き渡し**: `auto-dev compile --emit` を実行し、`contract.md` の場所と、「人間が判断すること」の項目を人間に伝える。SPEC.md・PLAN.md・`teams.json` は書き換えない（INV-12）。写してコミットするのは人間である。
  - スキルに書いた `auto-dev` のコマンドは、`scripts/check_doc_commands.py`（DX-14）を通ること。
- [x] **CMP-13 元の場所の補助と出力先の名前**: 次の3点を変える。
  - `auto-dev compile --anchor <path>:<開始>-<終了> [--json]` を加える。CMP-1 の元の場所の形（`{path, lines, sha256}`。SHA-256 の求め方も CMP-1 と同じ）を1件出す。ファイルがない、行の範囲がファイルの外、開始が終了より後、形が違う場合は、終了コード 2 とする。どのファイルも作成・変更しない（INV-12）。
  - `compile --emit` の既定の出力先と、`teams.json` の下書きの `project` は、IR のファイル名から `.json` を除き、さらに末尾が `.ir` なら、それも除いたものとする（`calc.ir.json` → `calc`）。
  - スキル `/nightly-compile`: 要件ごとの元の場所は `compile --anchor` で求めると書く。出力先の説明を上の規則に合わせる。要件の `fingerprints` には、その要件が変える関数・クラス・コマンド・オプションの名前や、判定の目印の文字列（例: `SANDBOX_UNAVAILABLE`）を書くと書く（影響分析 CMP-4 の検索の語になる）。このリポジトリの中の文書（v0.10-draft）への参照を外す（対応の表はスキルに書いたまま残す）。
- [x] **CMP-4 影響分析**: `auto-dev compile --impact <IR> [--json]` を加える。IR の要件が、作業ディレクトリのリポジトリのどこに影響しうるかを、決定的に洗い出す。判断はせず、候補を並べる。どのファイルも作成・変更しない（INV-12）。
  - 対象は、Git が追跡しているファイル（`git ls-files`）とする。`.dev/` の下は除く。
  - **I-1 指紋の検索**: 要件の `fingerprints` の各語を探す。Python のファイルは構文木で調べ、定義（関数・クラスの名前）、参照（名前・属性）、文字列の定数（語を含むもの）を区別する。それ以外の文字のファイル（`.md`、`.sh`、`.json`、`.toml`、`.yml` など）は、行の中の文字列の一致で調べる。テストのファイル（`tests/` の下、または `test_*.py`・`*_test.py`）とそれ以外を分けて、ファイルと行を示す。
  - **I-2 モックと呼び出しの回数**: テストの関数のうち、指紋の語を参照し、かつ、モック（`patch`、`patch.object`、`Mock`、`MagicMock`）か呼び出しの回数の確認（`assert_called*`、`call_count`）を使っているものを示す。
  - **I-3 記録を合成しているテスト**: 記録のファイルの名前（`events.jsonl`、`nightly_evidence`、`job_state.json`、`audit_stage.json`、`bundle_manifest.json`）を文字列の定数に含み、ファイルに書き込んでいる（`write_text`、`write_bytes`、書き込みの `open`、`json.dump`）テストのファイルを示す。要件ごとではなく、IR 全体に対して1回示す。
  - **I-4 入口**: README（`README*.md`）、スキル（`skills/*/SKILL.md`）、`docs/` の直下の Markdown、`if __name__ == "__main__"` を持つスクリプトのうち、指紋の語が出てくるものを示す。
  - `fingerprints` のない要件は、「指紋がないので調べていない」と示す。
  - 結果は、要件の ID の順、ファイルのパスの順、行の順に並べ、同じ入力からは同じ出力を出す。
  - 終了コード: 調べられた場合は 0（候補があってもなくても）。IR が読めない場合は 2。IR の形式の検査（CMP-1 の `F-1`）に ERROR がある場合は、調べずに 1。
  - `--json` では `{"schema": "auto-dev-impact/1", "requirements": [...], "record_tests": [...]}` を出す。
- [x] **CMP-14 下書きへの影響分析の反映**: `compile --emit` は、CMP-4 の影響分析も行い、次のように下書きに反映する。
  - 出力先に `impact.json`（`--impact --json` と同じ内容）を書く。
  - `contract.md` に「影響分析」の節を置き、要件ごとに I-1・I-2・I-4 の候補を、IR 全体の I-3 の候補とともに示す。「人間が判断すること」の「影響分析は人間が書く」の1行は、「影響分析の候補を確かめ、既存テストを変えるかどうかを決める」に変える。
  - `plan.md` の「既存テスト変更の理由」の各ステップの行の下に、そのステップの要件の I-1・I-2 で見つかったテストのファイルを「影響の候補」として並べる。候補がなければ「影響の候補なし」と書く。
- [x] **CMP-15 影響分析の細部**: `compile --impact`（CMP-4）を、次のように直す。
  - `docs/` の下のファイルは、名前が `test_*.py` でも、テストではなく文書として扱う。
  - `--json` の各要件に、I-2 の `mock_tests` を、候補がなくても空の一覧として必ず出す。
- [x] **CMP-16 IR のチームの持ち物と理由**: IR の `teams[]` の各要素に、任意の `skills`・`maker`・`checker`・`review_docs`・`verify_script`（`teams.json` のチームの持ち物と同じ形と規則。TEAM-29・TEAM-35・TEAM-36）と、`rationale`（そのチームに分ける理由。空でない文字列）を書けるようにする。
  - `compile --check` は、持ち物を `teams.json` の読み込み（`load_teams_manifest`）と同じ規則で調べ、規則に合わない場合は、どのチームのどの項目かを示して ERROR（`F-1`）とする（Maker と Checker の系統が同じ・判定できない場合を含む。INV-6）。`rationale` が文字列でない・空の場合も ERROR とする。
  - 書かなければ、持ち物のないチームとして扱う。
- [x] **CMP-17 チームの分け方の判断**: IR の最上位に、任意の `team_split`（`{"decision": "single" | "teams", "reason": <空でない文字列>, "source": <元の場所。任意>}`）を加える。決めるのは人間で、IR に書くのは提案である（INV-12）。
  - **L-10（ERROR）**: `team_split` の形が違う、`decision` が `"teams"` なのに `teams[]` が2件未満、`decision` が `"single"` なのに `teams[]` が2件以上。
  - **L-10（WARN）**: `teams[]` が2件以上なのに `team_split` がない、または `rationale` のないチームがある（分ける理由を書かずに分けない）。`teams[]` が1件以下で `team_split` がない場合は、警告しない（単一チームが既定）。
  - **L-11（WARN）**: `teams[]` が2件以上で、すべてのチームの持ち物（`skills`・`maker`・`checker`・`review_docs`・`verify_script`）が同じ。持ち物が同じなら、チームに分けて得られるのは並列の実行と担当範囲の分離だけなので、単一チームで足りないかを人間に確かめさせる（v0.11-draft の 1.1）。
- [x] **CMP-18 下書きへのチームの分け方の反映**: `compile --emit` を、次のように変える。
  - `teams.json` の下書きの各チームに、IR に書いた持ち物（`skills`・`maker`・`checker`・`review_docs`・`verify_script`）を、書いたものだけ、`teams.json` と同じ形で入れる。下書きは `load_teams_manifest` で読めること。`rationale` は `teams.json` に入れない。
  - `contract.md` の「人間が判断すること」の後に「チームの分け方の提案」の節を置く。`team_split` の判断と理由と元の場所、チームごとの担当範囲・持ち物・理由（`rationale`）を示す。`team_split` も `teams[]` もない場合は「単一チーム（IR にチームの分け方の判断がない）」と書く。
  - `teams[]` が2件以上の場合は、「人間が判断すること」に「チームの分け方と持ち物を確かめ、`teams.json` を人間が書いてコミットする（保護ファイル）」の1行を加える。
  - 下書きの持ち物が指すパス（`review_docs`・`verify_script`・スキルの `path`。有無の判定は CMP-20）が作業ディレクトリにない場合は、「人間が判断すること」にそのパスを並べる（チームの持ち物は、そのファイルを用意してから使う）。
- [x] **CMP-19 スキル `/nightly-compile` のチームの分け方**: スキルに、次を書く。
  - 既定は単一チームとする。チームに分けるのは、設計書の中に、違うスキル・違うモデル・違う査読の基準（デザインシステムなど）・違う検証が要る部分があるときだけとする（v0.11-draft の 2.1）。並列にしたいことだけを理由に分けない。
  - IR に `team_split` を必ず書く（単一チームのときも `"single"` と理由を書く）。分ける場合は、チームごとの `rationale` と持ち物を書き、その根拠になった設計書の場所を `team_split.source` に書く。
  - 独立した査読で、分け方の理由が設計書から読み取れるか、単一チームで足りないかも確かめさせる。
  - `teams.json` は書き換えない。下書き（`.dev/compile/<name>/teams.json`）と契約書の「チームの分け方の提案」を人間に示し、決めるのは人間とする（INV-12）。
  - スキルに書いた `auto-dev` のコマンドは、`scripts/check_doc_commands.py`（DX-14）を通ること。
- [x] **CMP-20 持ち物が指すパスの有無の判定（AUD-1018）**: `compile --emit` が「人間が判断すること」に並べる、持ち物が指すパスのうち作業ディレクトリにないもの（CMP-18）を、次のように判定する。
  - `review_docs`・`verify_script`: 通常のファイルがなければ、ないとする（ディレクトリは、ないとして扱う）。
  - スキルの `path`（チームの `skills` と、`maker`・`checker` の `skills`）: ファイルかディレクトリがあれば、あるとする（TEAM-36 は、スキルの `path` にディレクトリを許す）。
- [x] **CMP-21 EGM の最終の設計書の読み取り（`compile --outline`）**:
  - 節の対応を足す: `Open Questions` → `open_questions`、`Non-Functional Requirements` → `requirements`、`Rollout & Acceptance Criteria`・`Acceptance Criteria` → `acceptance`（見出しの先頭で比べる。今までの対応は変えない）。
  - 追記の節: 見出しの深さ 2 で、題名に `Notes (YYYY-MM-DD)`（大文字小文字は問わない）を含む節は、追記として扱う（IR の要素には対応させない。節に `"revision": true`）。JSON の `revisions` に、題名・日付・行の範囲・SHA-256・節の中の `.md` へのリンク（`#` より後ろを除き、重ねず並べる）を出す。文字の出力では、対応の代わりに `(revision)` と、`REVISION: <日付> L<始め>-L<終わり> <題名> (links: …)` の行を出す。
  - 下書きの見分け: ファイル名が `design_draft` で始まる（大文字小文字は問わない）か、最初の深さ 2 の見出しより前の行で `Status` の値が `Draft`（表・箇条書き・`Status: Draft` の書き方）なら、下書きとする。JSON の `draft`（`is_draft`・`reasons`）に出し、下書きなら終了コード 3（文字の出力では、標準エラーに `ERROR:` と「プロダクト名の最終の設計書を使う」旨）。`*Drafted with EGM*` の印は最終の設計書にも残るので、見分けに使わない。
  - JSON の出力は、`revisions` と `draft` を足すだけで、今までの項目は変えない。

### 4.13 EVAL — Checker の評価

- [x] **EVAL-1 Checker を呼ぶクライアント**: `scripts/checker_client.py` を加える（IDEA-063 の Checker の側。独立監査の `scripts/auditor_client.py` と同じく、標準ライブラリだけで API を呼ぶ）。
  - 使い方: `python scripts/checker_client.py --spec-file <SPEC の切り出し> --diff-file <差分> --out <出力ファイル> [--model claude-sonnet-5-5] [--max-tokens 16384] [--timeout 600]`。
  - 依頼の文: PROMPTS.md の「Checker 無記憶査読プロンプト」のコードブロックの本文に、`--- SPEC.md ---`（改行の後に SPEC の切り出しの中身）と `--- GIT DIFF ---`（改行の後に差分の中身）を、この順で続けたもの。依頼の文には、ファイルのパスや名前を入れない。プロンプトの本文はクライアントの中に持ち、PROMPTS.md のコードブロックと一致することをテストで確かめる。
  - Anthropic の Messages API を呼ぶ。鍵は環境変数 `ANTHROPIC_API_KEY`、なければリポジトリの `.env`（`auditor_client.py` と同じ読み方）。応答の文字（text のブロックをつなげたもの）を `--out` に書き、使ったトークン数を `<--out>.usage.json`（`model`・`input_tokens`・`output_tokens`）に書いて、終了コード 0。
  - 鍵がない、入力のファイルが読めない、API の誤り（HTTP の誤り・時間切れ・応答の形の誤り）のときは、`--out` を書かず、理由を標準エラーに出して終了コード 1。
  - テストはネットワークを使わない（API の呼び出しを差し替える）。
- [x] **EVAL-2 Checker の評価のコマンド**: `auto-dev checker-eval --cases <ディレクトリ> --checker-cmd "<コマンドの雛形>" [--repeat N] [--limit N] [--only <ID,...>] [--out-dir <ディレクトリ>] [--input-price <USD/100万トークン>] [--output-price <USD/100万トークン>] [--dry-run]` を加える。
  - 集まりの形: `<ディレクトリ>/cases/<ID>/spec_excerpt.md`・`diff.patch` と、答えの `<ディレクトリ>/expected.json`（`cases` の各項目に `case_id`・`kind`（`clean`・`natural`・`injected`）・`defect`（真偽）・`category`・`tests_catch`・`keywords` など）。
  - 各ケースを ID の順に、`--repeat` 回（既定 1）ずつ Checker に査読させる。Checker に渡す前に、`spec_excerpt.md` と `diff.patch` を、集まりの場所やケースの ID を含まない新しい一時のディレクトリに同じ名前で写す。雛形の `{spec_file}`・`{diff_file}`・`{out_file}` をその一時のパスに置き換えてシェルで実行する（1回の制限時間は 900 秒）。答え（expected.json）は Checker に渡さない。
  - 出力から判定を、査読の記録と同じ規則（GATE-5 の `parse_checker_decision`）で読む（`APPROVE`・`REJECT`・読めなければ `UNPARSEABLE`）。コマンドが失敗したとき（終了コードが 0 でない、出力がない）は `ERROR` とし、次のケースに進む。
  - 採点: 欠陥のあるケース（`defect` が真）では、判定が `REJECT` で、出力に `keywords` のどれか（大文字と小文字を区別しない）が含まれれば「見つけた」、`REJECT` だが含まれなければ「理由の合わない REJECT」、`APPROVE` なら「見逃し」。欠陥のないケースでは、`REJECT` を「誤った REJECT」とする。
  - 結果: `--out-dir`（既定は `.dev/checker_eval/<時刻>/`）に `results.json`（実行ごとの ID・回・種類・分類・`tests_catch`・判定・採点・かかった秒数と、Checker の出力の一時のファイルの横に `<出力>.usage.json` があればそのトークン数。Checker の出力そのものは `outputs/<ID>_<回>.txt` に写す）と、集計（種類ごとの件数、見つけた割合（全体・分類ごと・`tests_catch` ごと）、誤った REJECT の割合、`UNPARSEABLE`・`ERROR` の数、トークン数の合計、`--input-price`・`--output-price` があれば費用の目安）を書き、集計を人が読む形で標準出力に出す。
  - `--limit N` は Checker の実行を N 回で止める（集計はそこまでの分）。`--only` は指定した ID だけ。`--dry-run` は Checker を実行せず、実行の回数と、渡す入力の文字数の合計を出す。
  - 終了コードは、集まりが読めないとき（`expected.json` がない、`cases` の下のケースと答えが合わない）は 1、それ以外は 0（見つけた割合で失敗にしない）。SPEC・計画ファイル・Evidence・査読の記録には書かない。
  - 処理は `src/auto_developer/checker_eval.py` に置き、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。`docs/cli.md` を作り直す（DX-4）。テストは、決まった判定を返す偽の Checker のコマンドで行う（ネットワークを使わない）。
- [x] **EVAL-3 Checker のコマンドの出力の文字（AUD-1028）**: `checker-eval`（EVAL-2）は、Checker のコマンドの標準出力と標準エラーを、文字として解釈せずに受け取る（または、UTF-8 として読めないバイトを置き換えて読む）。UTF-8 でないバイトを出すコマンドでも評価を止めず、そのケースは出力ファイルから採点する。
- [x] **EVAL-4 「気づいたが承認」の採点**: `checker-eval` の採点に、欠陥のあるケースで判定が `APPROVE` だが出力に `keywords` のどれかが含まれるものを `noticed_but_approved` として加え、`missed`（`keywords` が含まれない `APPROVE`）と分けて数える。
  - 集計に `noticed_but_approved_count` を加える。見つけた割合（`detection_rate`）の定義（`REJECT` で `keywords` が含まれる実行の割合）は変えない。人が読む集計にも件数を出す。
  - `results.json` に、使った答えの版（`expected.json` の `version`。なければ null）を `expected_version` として残す。
- [x] **EVAL-5 採点し直し**: `auto-dev checker-eval --cases <ディレクトリ> --regrade <前の結果のディレクトリ>` を加える。
  - Checker を実行せず、前の結果の `results.json` の各実行を、保存した出力（`outputs/<ID>_<回>.txt`）と今の `expected.json` で採点し直す（判定の読み取りと採点は EVAL-2・EVAL-4 と同じ。前の結果が `ERROR` の実行は `ERROR` のまま）。トークン数と秒数は前の結果のまま使う。
  - 結果を `<前の結果のディレクトリ>/regrade_<時刻>.json`（`results.json` と同じ形。`expected_version` と、採点し直した元の `results.json` の場所を含む）に書き、集計を人が読む形で標準出力に出す。前の `results.json` は変えない。
  - 前の結果に、今の `expected.json` にないケースがある、`results.json` が読めない、ときは終了コード 1。`--regrade` と一緒に指定した `--checker-cmd`・`--repeat`・`--limit` などは使わない（`--checker-cmd` は `--regrade` のときは要らない）。
- [x] **EVAL-6 指摘の採点**: `checker-eval`（EVAL-2・EVAL-4・EVAL-5）で、欠陥のあるケースで判定が `APPROVE` のとき、`NOTE:` の行（GATE-32 と同じ読み方）のどれかに `keywords` が含まれれば `noted` とし、`noticed_but_approved`（`NOTE:` の行の外にだけ含まれるもの）・`missed` と分けて数える。集計に `noted_count` と、見つけたか記録した割合 `detected_or_noted_rate`（`REJECT` で見つけたものと `noted` の合計を、欠陥のある実行の数で割ったもの）を加える。見つけた割合（`detection_rate`）の定義は変えない。`--regrade`（EVAL-5）でも同じ採点をする。

### 4.14 LAND — 着地

<!-- v0.13（刷新）で加えた。1 つのステップを本線に入れる一点の関門。方向は docs/contracts/v0.13-draft.md。 -->

- [x] **LAND-1 Checker のクライアントはパッケージにある**: Checker のクライアント（EVAL-1）の処理は `src/auto_developer/checker_client.py`（`auto_developer.checker_client`）にある。
  - 振る舞い（依頼の文、鍵の読み方、出力と `.usage.json`、終了コード）は EVAL-1・GATE-34 のまま。`run_checker` は、来歴の `client` に書く名前（`client_name`、既定は `auto_developer.checker_client`）と、鍵（`api_key`。与えられなければ今の読み方）を引数で受け取れる。
  - `scripts/checker_client.py` は、パッケージの処理を呼ぶ入口（使い方は同じ。来歴の `client` は今までどおり `scripts/checker_client.py`）。パッケージが入っていないときは、リポジトリの `src` から読む。`CHECKER_PROMPT`・`build_prompt`・`main` を同じ名前で出す。
  - Checker の依頼の文（PROMPTS.md のコードブロックと一致し、`NOTE:` の書き方を含む文）は、パッケージの側にある。
  - `python -m auto_developer` で CLI（`auto-dev` と同じ）が動く（`src/auto_developer/__main__.py`）。
- [x] **LAND-2 着地の始まり（`auto-dev land begin`・`auto-dev land status`）**:
  - `land begin`: `pre-flight` と同じく、作業ツリーがきれいなことを確かめて、次のタスクと基点（HEAD のコミット）を決める（`task_start` のイベントも同じく書く）。タスク・題名・基点・失敗の回数（0）・始めた時刻・関門のハッシュを `<git のディレクトリ>/nightly_evidence/land_state.json` に覚え、`land_begin` のイベントを書く。標準出力に JSON（`status` が `BEGUN`、`task_id`・`title`・`checkpoint`・`red_first`（題名が Red-First の対象か。GATE-16 と同じ判定）・`gate_sha256`）を出して終了コード 0。
  - すでに覚えているタスクがあれば、`IN_PROGRESS` と覚えている中身を出して終了コード 0（新しく決めない）。次のタスクがなければ `ALL_DONE`（基点つき）で終了コード 0。`pre-flight` が失敗すれば（作業ツリーがきれいでないなど）`NOT_READY`（`pre-flight` の出力の末尾つき）で終了コード 5。チームの worktree では `NOT_SUPPORTED` で終了コード 2。
  - 止まっている（LAND-3 の `HALTED`）ときは、`HALTED` と理由を出して終了コード 5。`--after-human-decision` を付けたときだけ、止まった状態を捨てて新しく決める（人間が続けると決めたときに使う）。
  - `land status`: 覚えている状態（なければ null）と今の関門のハッシュを JSON で出し、終了コード 0。
  - 関門のハッシュ（`gate_sha256`）: `auto_developer` パッケージの `.py` ファイル（`__pycache__` を除く）を、パッケージからの相対パスの順に、パスと中身から求めた SHA-256。
  - 処理は `src/auto_developer/land.py` に置き、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。`docs/cli.md` を作り直す（DX-4）。
- [x] **LAND-3 着地の終わり（`auto-dev land finish`）**: `auto-dev land finish --maker-model <モデル> [--checker-model claude-sonnet-5-5] [--maker-family <系統>] [--checker-family <系統>]`。
  - 覚えているタスクがなければ終了コード 2。止まっていれば `HALTED` で終了コード 5。鍵（環境変数 `ANTHROPIC_API_KEY` → `~/.config/auto-developer/.env` → リポジトリの `.env`）がなければ `NO_API_KEY` で終了コード 2。どれも何も実行しない。
  - 次の順に、既存のコマンドを `python -m auto_developer` で呼ぶ（判定・記録・確定は既存のコマンドのまま）:
    1. `verify-step --checkpoint <基点> --task-id <タスク>`。失敗したら失敗を1つ数え、1回目なら `VERIFY_FAILED`（検証の出力の末尾つき）で終了コード 10。
    2. `review-input` で `.dev/checker/land/task<タスク>_<時刻>/` に差分を作り、`auto_developer.checker_client` で Checker を1回呼ぶ（`red_first.json`、あれば `invariants.md`、題名が `Refactor:` で始まれば `refactor.json` も渡す。来歴の `client` は `auto-dev land finish`）。
    3. `record-review`（Checker の出力・差分・SPEC の切り出し・両モデル・明示した系統）。判定が読めない出力（`record-review` の終了コード 4）のときだけ、2 をもう1回行う（失敗に数えない）。2回目も読めない、または来歴の食い違いなどで記録できなければ、隔離せずに `HALTED` で終了コード 5。
    4. REJECT なら失敗を1つ数え、1回目なら `REJECTED`（Checker の出力と NOTE の行つき）で終了コード 11。
    5. APPROVE なら `commit-step`（`--checker-decision APPROVE`）。成功したら覚えている状態を空にし、`COMMITTED`（コミット・判定・来歴の状態（`.usage.json` があれば `VERIFIED`）・トークン数・NOTE・かかった秒数・今の関門のハッシュと `begin` のときのハッシュ）で終了コード 0。`commit-step` が拒んだら、隔離せずに `HALTED` で終了コード 5。
  - 失敗が2回になったら（INV-4。検証の失敗と REJECT を合わせて数える。`verify-step` が `INV4_FAIL_FAST` を出したときも）、`rollback-step` で作業を隔離し、止まった理由を覚えて `HALTED`（`rollback-step` の出力の末尾つき）で終了コード 5。
  - どの結果でも `land_finish` のイベント（状態・失敗の回数・関門のハッシュ。コミットしたときはコミットとかかった秒数）を書く。イベントが書けなくても結果は変えない（INV-8）。
  - テストはネットワークを使わない（Checker の呼び出しを差し替える）。`docs/cli.md` を作り直す（DX-4）。

- [x] **LAND-4 判定の読めない出力の印**: `record-review` は、Checker の出力から判定が1つに決まらないとき（終了コード 4。今の `CHECKER_POLICY_VIOLATION:` の行の出し方は変えない）、その前の行に `CHECKER_UNDECIDED: <タスク>` を標準エラーに出す。`land finish`（LAND-3）は、`record-review` の終了コードが 4 で、この印の行（行の頭が `CHECKER_UNDECIDED:`）があるときだけ、Checker をもう1回呼ぶ。メッセージの文言（`DECISION` を含むか）では判断しない。
- [x] **LAND-5 チームの worktree の見分け方と、止まった理由**:
  - `land begin`・`land finish` は、壊れた `teams.json` があるだけ（チームの文脈を読めないだけ）のリポジトリを、チームの worktree として扱わない（`NOT_SUPPORTED` にしない）。`team/` で始まるブランチと、チームの文脈が読めるものは、今までどおり `NOT_SUPPORTED`。
  - 失敗を数えるとき、種類（検証の失敗は `verify`、REJECT は `reject`）を順に状態に覚える（`failure_kinds`）。2回の失敗で止まったときの理由（`reason`）は `failed twice: ` に種類をカンマと空白で並べたもの（例: `failed twice: verify, reject`）。`verify-step` が `INV4_FAIL_FAST` を出して止まったときは今までどおり `INV4_FAIL_FAST`。
- [x] **LAND-6 着地のイベントに査読の中身を残す**: `land_finish` のイベント（LAND-3）に、査読があったとき（REJECTED・COMMITTED、査読の後に止まった HALTED）は、判定（`decision`）・来歴の状態（`provenance`）・Checker のモデル（`checker_model`）・トークン数（`input_tokens`・`output_tokens`）・指摘の数（`notes_count`）・確認の行の数（`note_confirmations_count`）を足す。REJECTED のイベントにも `elapsed_sec` を足す。
- [x] **LAND-7 着地のイベントの項目は、欠けても着地を止めない**: `land_finish` のイベントに足す査読の項目（LAND-6）は、査読の情報に項目がない・型が違うときはその項目を足さないだけにし、例外にしない。項目を作るときにどんな例外が出ても、`land finish` の結果（状態・終了コード・コミット）は変えない（INV-8）。

### 4.15 PLUG — Antigravity のプラグイン

<!-- v0.13（刷新）で加えた。製品は Antigravity のプラグインそのもので、auto-dev のパッケージを同梱し、pip install を求めない。 -->

- [x] **PLUG-1 プラグインを組み立てる**: リポジトリの `plugin/` が Antigravity のプラグインの元（`plugin.json`、`README.md`、スキル `ad-land`・`ad-smoke`）で、`python scripts/build_plugin.py [--name auto-developer] [--out <フォルダ>] [--force] [--install]` で組み立てる。
  - 組み立てたフォルダ: `plugin/` の中身（`__pycache__`・`.DS_Store`・`.pyc` を除く）と、`src/auto_developer` を写した `lib/auto_developer`。`plugin.json` の `name` は `--name`（英数字・`-`・`_` だけ。ほかは終了コード 2）、`version` はパッケージの `__version__`。`scripts/` と `skills/*/scripts/` の `.py` は実行できるようにする。
  - 出力先: 既定は `.dev/plugin/<name>`。`--out` で変えられる。出力先がすでにあれば終了コード 1（`--force` のときは置き換える）。`--install` は `~/.gemini/config/plugins/<name>` に組み立て、すでにあれば `~/.gemini/<name>.old.<時刻>` に移してから組み立てる（プラグインの置き場所に古いものを残さない）。`--install` と `--out` は一緒に使えない（終了コード 2）。
  - 標準出力に JSON（`out`・`name`・`version`・`gate_sha256`（`lib/auto_developer` の関門のハッシュ。LAND-2 と同じ求め方）・`files`（ファイルの数）、移したときは `moved_old_to`）を出して終了コード 0。
  - スキル `ad-land`: `scripts/auto_dev.py` は、プラグインの `lib` を読み込み先の先頭に足して auto-dev の CLI を動かす（`pip install` は要らない）。`SKILL.md` は、`land begin` → 実装 → `land finish --maker-model <モデル>` の手順と、各結果のときにすること（LAND-2・LAND-3 の状態と終了コード）、守ること（`--after-human-decision` を自分で付けない、Checker の出力を変えない・やり直さない、`lib/` を読んで関門の回り道を探さない、鍵を読まない、利用者の言葉で報告する）を書く。説明（`description`）は、SPEC.md・PLAN.md・`scripts/verify_local.sh` のあるワークスペースか、利用者がスキルの名前を言ったときだけ使うと絞る。
  - スキル `ad-smoke`: `scripts/smoke.py` は、Python（3.10 以上か）・Git・同梱の auto-dev（読み込めるか、版、`gate_sha256`）・プラグインの置き場所（`~/.gemini/config/plugins/` の下か）と書き込めるか・ワークスペースの準備（SPEC.md・PLAN.md・`scripts/verify_local.sh`）・鍵の場所（環境変数・`~/.config/auto-developer/.env`・ワークスペースの `.env`。鍵そのものは出さない）・Anthropic の API に届くか・守りのフックのログの最後の行を、JSON で出す。ワークスペースのファイルを変えない。
- [x] **PLUG-2 守りのフック**: `plugin/hooks.json` の PreToolUse のフック（`write_file`・`edit_file`・`read_file`・`run_command`）が、`plugin/scripts/guard.py` で判定する。入力（標準入力の JSON の `toolCall.name`・`toolCall.args`・`cwd`）から、次のときは `{"decision": "deny", "reason": ...}`、それ以外は `{"decision": "allow"}` を標準出力に出す（壊れた入力も `allow`）。
  - `write_file`・`edit_file` で、パス（`~` を展開し、相対なら `cwd` から。実際のパスに直す）が、プラグインのフォルダ（`guard.py` から見たプラグインの根。同梱の `lib/` を含む）の中、または `.git` の下の `nightly_evidence`（着地の状態と Evidence）の中。
  - `read_file`・`write_file`・`edit_file` で、パスが `~/.config/auto-developer/` の中の `.env` で始まる名前のファイル。
  - `run_command` で、コマンドの文字が鍵のファイル（`auto-developer/.env`）に触れるとき。または、プラグインのフォルダ（絶対・`~`・`$HOME` の書き方）か `.gemini/config/plugins` か `nightly_evidence` に触れ、書き込みに見える操作（`>`・`tee`・`cp`・`mv`・`rm`・`sed -i` など。`2>&1` と `>/dev/null` は除く）を含むとき。
  - 判定ごとに、時刻・ツール名・判定・理由を `$TMPDIR/auto_developer_hooks.log` に1行足す（書けなくても判定は変えない）。
  - シェルのコマンドの判定は文字によるもので、回り道は防ぎきれない。後から分かる守りは、関門のハッシュ（LAND-2・LAND-3）。
- [x] **PLUG-3 入力と重なる出力先を拒む**: `build_plugin.py`（PLUG-1）は、出力先（`--out`、または既定の `.dev/plugin/<name>`）が、`plugin/` か `src/auto_developer` と同じかその中にあるとき、または `plugin/`・`src/auto_developer`・リポジトリの根のどれかを含む（その祖先である）とき、何も消さず・作らずに終了コード 2 で拒む（`--force` を付けても）。パスは実際のパスに直して比べる。リポジトリの中のほかの場所（既定の `.dev/plugin/` など）は今までどおり使える。
- [x] **PLUG-4 プラグインに受付を入れる**: `plugin/` に受付のスキルと守りを足す（PLUG-1 の組み立てに、そのまま入る）。
  - スキル `ad-intake`: `scripts/auto_dev.py`（`ad-land` と同じく同梱の `lib` で auto-dev を動かす）と `SKILL.md`。`SKILL.md` は、入口の選び方（EGM の最終の設計書なら `intake start --design`、`design_draft.md` は使わない、`DESIGN_IS_DRAFT` のときは最終の設計書を求める。設計書がなければ対話）、設計書の読み方（日付つきの `Notes (YYYY-MM-DD)` の節も読む、設計書が正）、brief の形、承認（App の確認が利用者の承認）、下書きの形（題名と Red の 60 文字）、検査、査読の結果ごとにすること（`QUESTIONS_PENDING` のときは質問を利用者に回す、質問の答えで brief が変われば承認し直す）、採用、`intake goal` と新しい会話での `/goal`、守ること（鍵を読まない、受付の記録を書かない、利用者の代わりに承認しない）を書く。
  - 守りのフック（PLUG-2 の `guard.py`）: `run_command` のコマンドに `intake approve` を含めば `{"decision": "force_ask", "reason": ...}`（App が必ず利用者に確認を出す）。`write_file`・`edit_file` で、パスが `.dev/intake/<名前>/` の直下の `approval.json`・`review.json`・`design.json`、または `.dev/intake/<名前>/reviews/` の下なら `deny`。`run_command` で、コマンドが `.dev/intake` とそれらの名前（か `reviews`）に触れ、書き込みに見える操作（PLUG-2 と同じ）を含めば `deny`。判定の順は PLUG-5 のとおり（止める判定をすべて先に、`intake approve` の確認を最後に）。
  - `plugin.json` の説明と提案の文、`README.md` に受付を足す。

### 4.16 INTAKE — 受付

<!-- v0.13（刷新）で加えた。受付は、利用者の言葉か、レビューを経た最終の設計書を、承認された要約（brief）と、検査・査読を通った SPEC・PLAN の下書きにする（docs/contracts/v0.13-draft.md の 2.1）。
     処理は src/auto_developer/intake.py、`src/auto_developer/commands/intake.py` は呼び出しだけ（DX-23）。 -->

- [x] **INTAKE-1 受付の始まりと承認（`auto-dev intake start`・`auto-dev intake approve`）**: どちらも `--name <名前>`（英小文字・数字・`-`。先頭は英小文字か数字、41 文字まで。ほかは終了コード 2）。受付の場所は `<作業ディレクトリ>/.dev/intake/<名前>/`。
  - `start`: 作業ディレクトリが Git のリポジトリでなければ `git init -b main` する。受付の場所と `draft/` を作り、`.gitignore` に `.dev/` の行がなければ足す。JSON（`status` が `STARTED`、`dir`・`brief`・`draft_spec`・`draft_plan` のパス）を出して終了コード 0。
  - `approve`: `brief.md` がなければ終了コード 2。あれば、承認の記録 `approval.json`（`brief_sha256`、承認の番号 `seq`（前の記録の `seq` に 1 を足す。初めは 1）、`approved_at`）を書き、JSON（`status` が `APPROVED` と記録の中身）を出して終了コード 0。
  - `intake_start`・`intake_approve` のイベント（名前、承認の番号と `brief_sha256`）を書く。書けなくても結果は変えない（INV-8）。
  - 承認のコマンドを利用者の確認なしに走らせないこと（Antigravity の App で確認を出させるフック）は、プラグインに組み込むフェーズで入れる。
- [x] **INTAKE-2 受付の検査（`auto-dev intake check --name <名前>`）**: `brief.md`・`draft/SPEC.md`・`draft/PLAN.md` を検査し、JSON（`status` が `OK` か `NG`、`errors` の一覧）を出す。合格なら終了コード 0、誤りがあれば 3。検査すること:
  - 3 つのファイルがある。承認の記録があり、その `brief_sha256` が今の `brief.md` と同じ（違えば「承認の後に brief が変わった」）。
  - brief のシナリオ（表の行の `| S-<番号> |`）が 1 つ以上あり、ID が重ならない。
  - SPEC の要件（`- [ ] **<大文字>-<番号> <名前>**`）が 1 つ以上あり、ID が重ならない。どの要件の行にも `（シナリオ: S-…）` があり、知らないシナリオを指さない。どのシナリオも、どれかの要件に入っている。SPEC に、見出しに「不変条件」を含む `## ` の節がある。
  - PLAN に `## 現在の目標` と `## ステップ` があり、ステップ（`- [ ] <番号>. <題名>`）が 1 つ以上ある。どのステップの題名にも `（Red: …）` があり、末尾が要件の ID の `（…）`（カンマ区切り）で、知らない要件を指さない。どの要件も、どれかのステップに入っている。
  - ステップの題名の本文（`（Red: …）` と末尾の要件の ID を除いたもの）は 60 文字以下、`（Red: …）` の中は 60 文字以下（詳しいことは SPEC の受け入れ基準に書く）。
  - 3 つのファイルのどれにも、未決の印（`TBD`・`TODO`・`未定`・`要確認`・`??`・`？？`）がない。
- [x] **INTAKE-3 受付の査読（`auto-dev intake review --name <名前> [--model claude-sonnet-5-5]`）**: 別系統のモデル（Anthropic の API）に、brief・SPEC・PLAN の下書きを 1 回読ませる。
  - 検査（INTAKE-2）が通らなければ、何も呼ばずに `NG` と誤りの一覧で終了コード 3。鍵（`land finish` と同じ読み方）がなければ `NO_API_KEY` で終了コード 2。
  - **質問の縛り**: 最新の査読が REJECT で、利用者への質問（`QUESTION:` の行）があり、その査読のときの承認の番号と今の承認の番号が同じなら、何も呼ばずに `QUESTIONS_PENDING`（その質問の一覧）で終了コード 5。利用者に質問を回し、承認し直すまで、次の査読に進めない。
  - 依頼の文は `auto_developer.intake` の中に持つ（brief のシナリオが SPEC に意味を変えずに入っているか、Maker が迷いそうなあいまいさ、PLAN がすべての要件を小さな Red のステップで覆うか、「作らないもの」を作ろうとしていないか、を確かめ、利用者に聞かないと決められないことは `QUESTION:`（5 つまで）、止めるほどではない指摘は `NOTE:`（10 行まで）、最後の行に判定）。続けて `--- brief.md ---`・`--- SPEC.md ---`・`--- PLAN.md ---` とそれぞれの中身を渡す。
  - 査読の履歴: 回ごとに `reviews/<番号>/`（1 から）に `review.txt`（応答の文字）と `review.json`（番号、判定（GATE-5 と同じ読み方。読めなければ `UNDECIDED`）、質問、NOTE（GATE-32 と同じ読み方）、そのときの承認の番号、依頼と応答のモデル、応答の ID、トークン数、brief・SPEC・PLAN と出力の SHA-256、時刻）を書く。受付の場所の直下の `review.json` は最新の写し。前の回は書き換えない。
  - 結果: 記録の中身を JSON で出し、APPROVE なら終了コード 0、それ以外は 4。`intake_review` のイベント（名前、番号、判定、質問の数、Checker のモデル、トークン数）を書く（INV-8）。
  - テストはネットワークを使わない（API の呼び出しを差し替える）。
- [x] **INTAKE-4 受付の手直し（AUD-1034・AUD-1035・壊れた承認の記録）**:
  - `intake check` は、brief・SPEC・PLAN の下書きを UTF-8 として厳密に読み、読めないバイトがあれば `<ファイル>: not valid UTF-8 (byte offset <位置>)` の誤りにする（置き換えて読まない）。そのため、`intake review` が読めない文字で落ちることはない（検査が通らなければ何も呼ばずに終了コード 3）。
  - `intake start` は、作業ディレクトリが Git の作業ツリーの中かを `git rev-parse --is-inside-work-tree` で確かめ、中でなければ `git init -b main` する（既存のリポジトリのサブフォルダでは、入れ子のリポジトリを作らない）。
  - 承認の記録 `approval.json` が、読めない・JSON のオブジェクトでない・`seq` が 1 以上の整数でない（真偽値も不可）・`brief_sha256` が文字列でない、のどれかなら「壊れている」とする。`intake approve` は、壊れた記録があれば書き換えずに終了コード 2（`approval record is broken`）。番号を 1 に戻さない（質問の縛りが外れないように）。`intake check` は、壊れた記録を `approval.json is broken` の誤りにする。`intake review` の質問の縛りは、壊れていない記録の番号で比べる。
- [x] **INTAKE-5 最終の設計書から始める受付（`auto-dev intake start --design <パス>`）**:
  - `--design` は作業ディレクトリの中のファイル（相対なら作業ディレクトリから）。外なら終了コード 2。`compile --outline`（CMP-21）で読み、下書きなら `DESIGN_IS_DRAFT`（理由の一覧）、読めなければ `ERROR`、必要な節（Goals・CUJ・Verification Plan・Technical Plan か Detailed Implementation Plan）が欠けていれば `ERROR`（欠けた節の一覧）で、どれも終了コード 2。このとき受付の場所を作らない。
  - 読めたら、受付の場所に `design.json`（作業ディレクトリからの相対パス、ファイルの SHA-256、節の一覧（題名・深さ・対応・行の範囲・SHA-256）、追記の一覧、時刻）を書く。同じ名前の受付に、同じパス・同じハッシュの設計書なら何も変えずに終了コード 0。別の設計書か、変わった設計書なら終了コード 2（別の名前で始め直す）。`--design` なしの `start` は、記録があればそのまま残す。
  - `start` の結果の JSON に `design`（パス、SHA-256、追記の数）を足す。`intake_start` のイベントに `design_path`・`design_sha256`（設計書がなければ空）を足す。
  - `intake check`: `design.json` があれば、壊れていない（`path`・`sha256` が文字列）、設計書がある、ハッシュが同じ、を確かめる（違えば「受付を始めた後に設計書が変わった」の誤り）。
  - `intake review`: `design.json` があれば、依頼の文に「設計書が正。brief・SPEC・PLAN が設計書と食い違っていないか（設計書の判断を元に戻していないか）、設計書の要件・受け入れ条件・非機能要件・範囲外が SPEC に落ちずに入っているか、追記の節も設計書の一部」を足し、`--- design: <パス> ---` と設計書の中身を渡す。査読の記録に `design_path`・`design_sha256` を足す（設計書がなければ空）。設計書のない受付の依頼の文は変えない。
- [x] **INTAKE-6 受付の採用（`auto-dev intake adopt --name <名前>`）**: 名前の誤り・始めていない受付は終了コード 2。
  - 採用の条件（どれかが欠ければ、何も書かずに `NOT_ADOPTED` と誤りの一覧で終了コード 3）: 受付の検査（INTAKE-2・INTAKE-5）が通る。最新の査読（受付の場所の直下の `review.json`）があり、判定が `APPROVE`。その査読の承認の番号が今の承認の番号と同じ（査読の後に承認し直していない）。査読の記録の brief・SPEC・PLAN の SHA-256 が今のファイルと同じ。設計書の SHA-256 が `design.json` と同じ（設計書のない受付では、どちらも空）。`reviews/<番号>/review.txt` があり、その SHA-256 が記録と同じ。応答のモデルの系統が分かり（INV-6 の見分け方）、依頼のモデルの系統と同じ。
  - ワークスペースに SPEC.md か PLAN.md があり、下書きと中身が違えば、何も書かずに `ALREADY_EXISTS` で終了コード 2（受付は新しいプロジェクトのため。同じ中身なら、やり直しとして続ける）。
  - 書くもの: SPEC.md・PLAN.md（下書きの写し）、`scripts/verify_local.sh`（なければ。`auto-dev init` の雛形で、Red-First の確認を `enforce` にしたもの。実行できるようにする）、`tests/test_smoke.py`（`tests/` がなければ。`init` の雛形）、`.gitignore` の Auto Developer の行（`init` と同じ）、`docs/intake/<名前>/` に brief.md・approval.json・review.json・review.txt（最新の査読の出力）・design.json（あれば）。
  - 書いたものだけを `git add` し、それだけをコミットする（メッセージは `受付: <名前>（承認 <番号>・brief <SHA-256 の先頭 12 文字>、査読 <応答の ID>）`）。コミットするものがなければ（やり直しで、すでにコミット済み）コミットしない。git の誤りは終了コード 1。
  - 結果: JSON（`status` が `ADOPTED`、`commit`（HEAD）、`files`、`steps`（PLAN のステップの数））で終了コード 0。`intake_adopt` のイベント（名前、コミット、承認と査読の番号、ステップの数、設計書のパス）を書く（INV-8）。
- [x] **INTAKE-7 `/goal` への指示書（`auto-dev intake goal --name <名前>`）**: 採用の後に、Antigravity の `/goal` に渡す文を出す。
  - `docs/intake/<名前>/review.json`・SPEC.md・PLAN.md がそろい、SPEC.md の SHA-256 が採用した査読の記録の `spec_sha256` と同じでなければ、`NOT_ADOPTED` で終了コード 3。
  - 結果: JSON（`status` が `OK`、`goal`（文）、`steps_total`・`steps_open`（PLAN の `- [ ]`・`- [x]` のステップの数と、そのうち `- [ ]` の数））で終了コード 0。文は、PLAN.md の未完了のステップを ad-land スキルの手順で 1 つずつ実装する（`land begin` で始め `land finish` で終える）、`land begin` が `ALL_DONE` を返したら完了、`HALTED`・`NO_API_KEY`・人間の判断を求める結果が出たら止めて利用者の言葉で報告する、SPEC.md・`scripts/verify_local.sh`・`tests/immunity/` は変えない、を含む。

## 5. 次のリリース（v0.13.0）で追加する要件

<!-- v0.13 は刷新の版。方向とフェーズごとの進み具合は docs/contracts/v0.13-draft.md、フェーズごとの影響分析と設計の判断は docs/contracts/phaseNN.md。
     Phase 109・110 は工場の外の試し（experiments/p109・p110）。Phase 111 で着地を auto-dev の側に置き（4.14 LAND）、Phase 112 でプラグインに組み立てた（4.15 PLUG）。Phase 113 で着地の記録を集計した（RPT-20）。Phase 115 は工場の外の受付の試し（experiments/p115）。Phase 116 で受付の中核を auto-dev の側に置き（4.16 INTAKE）、Phase 117 で最終の設計書を受付の入口に足した（CMP-21・INTAKE-5）。Phase 118 で受付の採用とプラグインへの組み込み（INTAKE-6・7、RPT-22、PLUG-4）。Phase 119 で、App で試す前の手直し。 -->

### 5.1 Phase 119 — 受付の守りの順と、スキルの型

<!-- Phase 118 の確認で見つけた 3 つを、App で受付を試す前に直す（人間、2026-12-13）。
     AUD-1036: 守りのフックが、`intake approve` とプラグインを消す操作をつないだコマンドを、止めずに確認だけにしていた（準備の SPEC の判定の順の誤り）。
     工場が書いた `ad-intake` の SKILL.md に、`intake check` が求める形（シナリオの表・要件の行・ステップの形）がなく、判定の名前が違っていた（準備の SPEC が形を求めていなかった）。
     採用のやり直しで、検証スクリプトなどがコミットから漏れる（Checker の NOTE）。影響分析と設計の判断は docs/contracts/phase119.md を参照。 -->

- [ ] **PLUG-5 守りの判定の順（AUD-1036）**: 守りのフック（`plugin/scripts/guard.py`）の `run_command` の判定は、次の順にする。止める判定（`deny`）をすべて行ってから、最後に `intake approve` の確認（`force_ask`）を返す。
  1. 鍵のファイルに触れる（PLUG-2）→ `deny`。
  2. 受付の記録に書き込みに見える操作（PLUG-4）→ `deny`。
  3. プラグインのフォルダ・`.gemini/config/plugins`・`nightly_evidence` に触れ、書き込みに見える操作（PLUG-2）→ `deny`。
  4. `intake approve` を含む → `force_ask`。
  - たとえば `intake approve` に `; rm -rf ~/.gemini/config/plugins/<名前>` や `&& echo x > .git/nightly_evidence/land_state.json` をつないだコマンドは `deny`。`intake approve` だけのコマンド（`2>&1` つきを含む）と、読むだけの操作をつないだものは、今までどおり `force_ask`。
- [ ] **INTAKE-8 採用のやり直しで漏らさない**: `intake adopt`（INTAKE-6）は、`scripts/verify_local.sh` と `tests/test_smoke.py` が作業ツリーにあって、HEAD のコミットにまだ入っていない（ステージにだけあるものを含む）ときは、今回書いたものでなくてもコミットの対象に入れ、結果の `files` に並べる。HEAD のコミットにすでに入っているものは、今までどおり触らない（書き換えず、コミットの対象にも入れない）。
  - これで、1 回目の採用がコミットの手前で失敗した（例: Git の作者がない）後のやり直しで、検証スクリプトと雛形のテストがコミットに入る。
  - HEAD に入っているかは、ファイル名を NUL で区切る Git のコマンドで確かめる（GATE-19）。
- [ ] **PLUG-6 `ad-intake` のスキルの型**: `plugin/skills/ad-intake/SKILL.md` を、`intake check` が求める形が分かる文に書き直す。
  - 型: `<!-- template: brief -->`・`<!-- template: spec -->`・`<!-- template: plan -->` の行の直後に、それぞれ ` ```markdown ` で囲んだ brief.md・draft/SPEC.md・draft/PLAN.md の型を置く。型の中の `<…>` は書き手が埋める所で、`<PREFIX>` は要件の ID の頭（英大文字）。型の `<PREFIX>` を英大文字の語に、ほかの `<…>` を任意の語に置き換え、承認してから `intake check` を動かすと `OK` になる（テストで確かめる）。型には未決の印を書かない。
  - brief の型は、シナリオの表（`| S-1 | … | … |`）を含む。SPEC の型は、要件の行（`- [ ] **<PREFIX>-1 <名前>**: …（シナリオ: S-1）`）と受け入れ基準、`不変条件` の節を含む。PLAN の型は、`## 現在の目標` と `## ステップ`、ステップの行（`- [ ] 1. …（Red: …）（<PREFIX>-1）`）を含む。題名と Red の中がそれぞれ 60 文字までであることを書く。
  - 結果ごとにすること: `DESIGN_IS_DRAFT`・`ERROR`（start）、`OK`・`NG`（check）、`APPROVE`・`REJECT`（質問があれば利用者に聞き、brief を直して承認し直してから次の査読）・`QUESTIONS_PENDING`・`NG`・`NO_API_KEY`・`ERROR`（review）、`ADOPTED`・`NOT_ADOPTED`・`ALREADY_EXISTS`・`ERROR`（adopt）、`intake goal` と新しい会話での `/goal`。判定の名前は `APPROVE`・`REJECT`（`APPROVED`・`REJECTED` と書かない）。
  - そのほか: 利用者の言葉で、平易に話す。brief とシナリオを見せ、SPEC・PLAN は求められなければ見せない。パスはスキルのフォルダから見たもの（`python3 scripts/auto_dev.py …`）。入口の選び方と設計書の読み方（`design_draft.md` は使わない、`Notes (YYYY-MM-DD)` の節も読む、設計書が正）と、守ること（PLUG-4）は今までどおり書く。

`docs/cli.md` は変わらない。

## 6. スコープ外

- チーム間の依存関係（`depends_on`）に従った段階実行
- 統合結果の main への自動マージ（RC タグまでで止め、取り込みは人間が行う）
- クラウドでの分散実行、外部データベース、サーバーを立てる Web UI（ダッシュボードは自己完結の HTML ファイルとして書き出す）、リリースの自動デプロイ
- SPEC.md の自己改変、タスクを推測で飛ばして続行すること
- 標準ライブラリ以外の実行時依存（開発用の `pytest`, `mypy`, `ruff` は除く）

## 7. 完了定義

- `bash scripts/verify_local.sh` が終了コード 0 で通る（保護ファイル検査・ruff・mypy・全テスト）。
- `tests/immunity/` の免疫テストがすべて通る。
- 当該フェーズの要件に対応する受入テストがあり、通っている。
- リリース時は、最新の HEAD に対する独立監査と `verify-bundle` が、`AUDIT_OUTDATED` / `RELEASE_BLOCKED` なしで通る。
