# 契約書: Phase 89（v0.11.0）— Spec Compiler が、チームの分け方と持ち物を提案する

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 88 完了の時点 3fe089a に対する分析）
範囲: v0.11.0 の T（チームの専門化）の最後。v0.11-draft の 2.1 の「Spec Compiler は、要件から、チームの分け方とチームごとの持ち物を提案し、その理由を契約書に書く。分ける理由がなければ単一チームを勧める（既定は単一チーム）。決めるのは人間」。
-->

## 1. このフェーズの目的

Phase 83〜88 で、チームの持ち物（スキル・モデル・査読の文書・検証スクリプト）を `teams.json` に宣言し、使い、確かめ、記録できるようになった。残っているのは、「どう分けるか、どんな持ち物にするか」を決める手前の支援である。今の Spec Compiler は、IR の `teams[]` に担当範囲（`owns`）しか書けず、分ける理由も、単一チームで足りるかの判断も、どこにも残らない。

このフェーズで、エージェントが `/nightly-compile` を実行したときに、設計書からチームの分け方と持ち物の**提案**が、理由と根拠の場所とともに出るようにする。主な使い方（エージェントが auto-dev を呼ぶ経路）で、そのまま効く変更である。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | CMP-16 | IR の `teams[]` に持ち物と `rationale`。`teams.json` と同じ規則で検査 |
| 2 | CMP-17 | IR の `team_split`（`single` / `teams` と理由）、L-10・L-11 |
| 3 | CMP-18 | `teams.json` の下書きに持ち物、`contract.md` に「チームの分け方の提案」 |
| 4 | CMP-19 | スキル `/nightly-compile` のチームの分け方 |

## 3. 設計の判断

### 3.1 既定は単一チーム

`teams[]` が1件以下で `team_split` がない IR は、今と同じく警告なしとする。分ける提案（`teams[]` が2件以上）のときだけ、理由（`team_split`・`rationale`）を求める。分ける理由のない分割を、警告で見えるようにする。

### 3.2 持ち物の検査は `teams.json` と同じ関数で行う

IR の持ち物の規則を別に書くと、`teams.json` と食い違う。`manifest.py` の持ち物の読み込み（`_parse_team_skills`・`_parse_team_model`・`_validate_team_model_pair`・`_validate_repo_rel_file_path`）を使い、その誤りを `compile --check` の ERROR に変える。

### 3.3 持ち物が同じなら警告（L-11）

v0.11-draft の 1.1 のとおり、すべてのチームが同じ持ち物なら、分けて得られるのは並列の実行と担当範囲の分離だけである。ERROR にはせず（担当範囲を分けたいこともある）、人間に確かめさせる WARN にする。

### 3.4 決めるのは人間（INV-12）

`compile` は `teams.json` を書き換えない。下書き（`.dev/compile/<name>/teams.json`）と契約書の節を示すだけで、`teams.json`（保護ファイル）は人間が書いてコミットする。下書きの持ち物が指すファイルがまだない場合は、契約書の「人間が判断すること」に並べる。

## 4. 影響分析

準備のときに、要件どおりの小さな試しの実装（`_validate_teams` で持ち物と `rationale` を検査、`team_split` と L-10・L-11 を `lint_ir` に追加、`render_teams_json` に持ち物、`render_contract_md` に「チームの分け方の提案」の節）をリポジトリの複製に置き、全テスト（168 モジュール・1377 件）を実行した。

- 最初の試しでは、L-10 の WARN を `teams[]` が1件のときにも出していて、`tests/test_cmp1_compile_schema.py` の `test_valid_ir_returns_zero_and_json_output`（`teams[]` が1件の正しい IR で、警告が0件）が失敗した。SPEC を「2件以上のときだけ」に絞り、試し直して、失敗する既存テストがないことを確かめた。
- 契約書の節を、チームのない IR にも加えても、既存のテスト（CMP-11 の契約書の節の順など）は失敗しなかった。
- 試しの実装に含めなかったもの: 持ち物が指すファイルがないときの「人間が判断すること」の行、`teams[]` が2件以上のときの1行、スキルの文。

### 4.1 指紋

- CMP-16: `src/auto_developer/compiler.py` の `_validate_teams`、`src/auto_developer/manifest.py` の持ち物の読み込みの関数。
- CMP-17: `compiler.py` の `lint_ir` と、新しい L-10・L-11 の関数。CMP-1 の IR の最上位の項目の一覧（`team_split` を足す）。
- CMP-18: `compiler.py` の `render_teams_json`・`render_contract_md`・`emit_ir_drafts`。
- CMP-19: `skills/nightly-compile/SKILL.md`。`tests/test_cmp6_nightly_compile_skill.py` は、スキルに書くべき語を確かめている（語を足すのは変更ではないが、消さないこと）。`scripts/check_doc_commands.py` を通すこと。

### 4.2 既存テスト

変更しない。

## 5. 決めたこと（2026-11-29、人間）

- 主な使い方は、エージェントが auto-dev を呼ぶ経路。新しい機能はまずそこに入れる。Phase 89 はその方針で選んだ。
- ad-team-trial のシナリオ 6 は飛ばした。Maker の役をするコマンドは、いずれ作る（IDEA-063）。

## 6. 確かめてほしいこと

- 3.1（1件以下は警告なし）と 3.3（持ち物が同じなら WARN で、ERROR にしない）でよいか。

## 7. 人間が行うこと

- 準備のコミット。その前に、Phase 88 の記録を `.git/nightly_evidence/archive/phase88/` に退かせる。
- ステップ 4 の後: Linux での全テスト、CI、査読の記録の突き合わせ、Bundle の検証、独立監査（`--audit-baseline` は Phase 89 の準備のコミット）。
