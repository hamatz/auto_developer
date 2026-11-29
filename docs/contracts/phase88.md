# 契約書: Phase 88（v0.11.0）— `teams run` の経路でチームの持ち物を使う

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 87 完了の時点 ef2cb25 に対する分析）
範囲: 人間が、v0.11.0 を「G と T を仕上げ、L・E・S は小さな最初の一歩だけ」にすると決めた。その T の残りのうち、`teams run` の経路と表示。
-->

## 1. このフェーズの目的

Phase 83〜86 で、チームの持ち物（`teams.json` のスキル・モデル・査読の文書・検証スクリプト）は、低い層のコマンドの経路（`verify-step`・`review-input`・`commit-step`）では使われ、確かめられ、記録されるようになった。一方、`teams run`（外部の CLI で Maker と Checker を起動する経路）では、すべてのチームが同じコマンド・同じモデル・同じ検証スクリプトで動き、持ち物は表示にしか出ない。このフェーズで、`teams run` でも持ち物どおりに動くようにし、ダッシュボードで、どのチームがどの持ち物で動いたかを見えるようにする。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | TEAM-44 | `teams run` のチームごとのモデル（宣言を使い、チームごとに INV-6、ジョブの記録） |
| 2 | TEAM-45 | `teams run` のチームごとのコマンド（`--team-maker-cmd`・`--team-checker-cmd`）と、雛形の `{model}` |
| 3 | TEAM-46 | `run` の経路のチームの検証スクリプト、宣言したモデルの確認、`team_profile` の記録 |
| 4 | TEAM-47 | `run` の経路で、チームの査読の文書を Checker に渡す |
| 5 | TEAM-48 | ダッシュボードの各チームのレーンに持ち物を示す |

## 3. 設計の判断

### 3.1 モデルは `teams.json`、コマンドは引数

モデルは、チームの専門化の中身そのもので、人間が決めて保護ファイルに残すべきもの（TEAM-29）。コマンドは、その機械のパス・API の鍵の置き場所・CLI の版に依存し、`teams.json` はコミットされるので、そこに書かない。`teams run` の `--team-maker-cmd <チーム>=<コマンド>` で渡す。全体のコマンド1つで足りる場合のために、雛形の `{model}` をその役のモデルに置き換える。

### 3.2 全体のモデルの指定は、宣言のないチームのためだけ

すべてのチームが `maker`・`checker` を宣言していれば、`teams run` に `--maker-model`・`--checker-model` は要らない。宣言と全体の指定が両方あるチームでは、宣言を使う（宣言は保護ファイルにあり、人間が決めたもの）。

### 3.3 `run` の経路の検証スクリプトは、低い層の経路と同じ規則

チームの `verify_script` を使い、`--verify-script` を明示したときだけそれを使う（TEAM-31 の `verify-step` と同じ）。`teams run` の `--verify-script` は統合の関門のためのものなので、`verify_script` のあるチームのワーカーには渡さない。

### 3.4 `run` の経路の Red-First は、このフェーズでも入れない

`run` の経路の Maker は外部の CLI で、ステップの題名の約束（`Red:`）に従うとは限らない。入れるかどうかは、v0.11 の後に、`teams run` を実際に使ってから決める。

### 3.5 査読の文書は、SPEC の SHA-256 に混ぜない

GATE-6 の SPEC の SHA-256 は、SPEC だけから求める（Bundle の照合が SPEC.md と比べるため）。文書のパスと SHA-256 は `team_profile` の `review_docs` に残る。

## 4. 影響分析

準備のときに、要件どおりの小さな試しの実装をリポジトリの複製に置き、全テスト（163 モジュール・1354 件）を実行した。失敗した既存テストはなかった。試しの実装の範囲:

- `run_teams_job` のワーカーのコマンドを、チームの宣言のモデル・系統、チームごとのコマンドで作る。`verify_script` のあるチームに全体の `--verify-script` を渡さない。
- `NightlyOrchestrator.run` で、チームの worktree のとき、既定の検証スクリプトをチームの `verify_script` に替え、宣言したモデルと違えば終了コード 4 を返す。
- `CommandRunnerAdapter` の雛形の `{model}` の置き換え。
- ダッシュボードの再生の資料のチームに `profile` を加える（単一の計画では `null`）。

試しの実装に含めなかったもの（Maker が実装するときに影響を確かめる）: CLI の全体のモデルの指定を宣言のあるチームで省けるようにすること（TEAM-44 の3つ目の項目。`_resolve_cli_run_models` の誤りの文を変えないこと）、チームごとの INV-6 の誤りの文、ジョブの記録のチームのモデル、`run` の経路の `team_profile` の記録、Checker の標準入力の査読の文書、ガントチャートの JavaScript の表示。

### 4.1 指紋

- TEAM-44・45: `src/auto_developer/multi_team.py` の `run_teams_job` と `build_worker_cmd`、`src/auto_developer/cli.py` の `teams run` の引数と `run_teams_job` の2つの呼び出し、`docs/cli.md`。
- TEAM-45 の `{model}`: `src/auto_developer/runner.py` の `CommandRunnerAdapter`、`cli.py` の `run` の `CommandRunnerAdapter` の作成（モデルが決まる前に作っている）。
- TEAM-46・47: `src/auto_developer/orchestrator.py` の `run`（`resolve_team_context` の後）、検証（`self.verify_script`）、`run_checker` の呼び出し、`issue_evidence` と `record_review` の `team_profile`。`run_checker` に引数を足すときは、テストの偽のアダプターが受け取れない形にしない（文書があるときだけ渡すなど）。
- TEAM-48: `src/auto_developer/dashboard.py` の `_build_replay_payload` の `teams_out` と、レーンを描く JavaScript。

### 4.2 既存テスト

変更しない。ステップ 2 で `docs/cli.md` を作り直す（DX-4）。

## 5. 決めたこと（2026-11-29、人間）

- v0.11.0 の範囲は、G と T を仕上げ、L・E・S は小さな最初の一歩だけ（Phase 88〜91 の見込み）。

## 6. 確かめてほしいこと

- 3.1（コマンドを `teams.json` に書かない）と 3.2（宣言が全体の指定より優先する）でよいか。
- 3.4（`run` の経路の Red-First は入れない）でよいか。

## 7. 人間が行うこと

- 準備のコミット。その前に、Phase 87 の記録を `.git/nightly_evidence/archive/phase87/` に退かせる。
- ステップ 5 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証、独立監査（起点は Phase 88 の準備のコミット）、ad-team-trial のシナリオ 6。
