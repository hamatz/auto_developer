# 契約書: Phase 90（v0.11.0）— 経験を規則に・Checker の質・スキル集の、最初の一歩

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-11-29（Phase 89 完了の時点 caea19a に対する分析）
範囲: v0.11.0 の範囲（v0.11-draft の 6.4）のうち、L・E・S の最初の一歩と、Phase 89 の後の独立監査の指摘 AUD-1018。
-->

## 1. このフェーズの目的

v0.11.0 は「G と T を仕上げ、L・E・S は小さな最初の一歩だけ」と決めた（6.4）。Phase 89 で T が閉じたので、このフェーズで L・E・S の最初の一歩を入れる。どれも、主な使い方（エージェントが auto-dev を呼ぶ経路）で効く。

1. **L: 【機械】の印を自己申告にしない（GATE-25、IDEA-050）。** PLAN の作業手順の【機械】の行に、守らせている要件の ID を書かせ、その要件が SPEC にあり実装済みであることをテストで確かめる。印が実際の仕組みを指していることが、リポジトリの中で確かめられるようになる。
2. **E: 「証明された REJECT」と「意見の REJECT」を記録で分ける（GATE-26、IDEA-049）。** Checker に、REJECT のときは欠陥を示すコマンド（`REPRODUCE:` の行）を書かせ、`record-review` が一時クローンで実行して `PROVEN`・`UNPROVEN` を残す。判定は変えない。Checker の質の計測（IDEA-036、v0.12）の材料にする。
3. **S: スキル集と組み合わせるときの指針（DX-21、IDEA-048）。** 個々のスキルを選んで役ごとに渡し、入口や働き方の規則は渡さない、を文書にする。
4. **AUD-1018（CMP-20）**: スキルの `path` がディレクトリのとき、あるのに契約書の下書きに「ない」と出る誤りを直す。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | CMP-20 | 持ち物が指すパスの有無の判定（スキルはディレクトリも可） |
| 2 | GATE-25 | PLAN の【機械】の行に要件の ID、静的なテストで実在を確かめる |
| 3 | GATE-26 | REJECT の `REPRODUCE:` の行を一時クローンで実行して記録（判定は変えない） |
| 4 | DX-21 | `docs/skill_collections.md` と README の案内 |

## 3. 設計の判断

### 3.1 GATE-25 の ID は「実装済みの要件」か不変条件に限る

【機械】は「破れば止まる」の意味なので、まだ実装されていない要件（`- [ ]`）を指すのは誤りとする。準備で、今の12行の【機械】の行と ID の対応を決めた（PLAN の「現在の目標」）。テストを書くステップで、Maker が PLAN の【機械】の行に ID を書く（準備で書くと、テストがチェックポイントでも通り、Red-First が `NOT_RED` になるため）。

### 3.2 GATE-26 は Checker の出力から機械で読む

再現のコマンドを、エージェントが `record-review` の引数で渡す形にすると、伝え間違いや省略が起きる。判定の行（`DECISION:`）と同じく、Checker の出力の `REPRODUCE:` の行を機械で読む。実行は、Red-First の確認の「今のコードでの成功の確認」と同じ一時クローンの中で行い、元のリポジトリが変わったら `REPO_MODIFIED` とする。Checker が書いたコマンドを実行するので、3つまで、1つ 120 秒までとする。

### 3.3 GATE-26 で判定を変えない

最初は記録だけにする（v0.11-draft の 2.4）。`UNPROVEN` の REJECT にも正しい指摘はある（テストで示しにくい設計の誤りなど）。判定を変えるかは、記録がたまってから決める。

### 3.4 DX-21 は特定のスキル集の名前を出さない

v0.11-draft の 3 章（特定のスキル集の互換の一覧を持たない）に合わせ、ぶつかる例は一般的な形で書く。

## 4. 影響分析

準備のときに、要件どおりの小さな試しの実装（`_collect_missing_team_profile_paths` の判定、PLAN.md の12行の【機械】の行に ID を書き、静的なテストを置く、`record-review` が `REPRODUCE:` の行を記録に入れる（実行はしない）、README の節と文書）をリポジトリの複製に置き、全テスト（173 モジュール）を実行した。失敗した既存テストはなかった。

- `test_audit_provenance_and_release` が、クラウドの作業環境の並列の実行の中で止まった（Phase 89 の準備でも2回あった）。単独で実行すると 80 件が2秒で通った。この環境だけの現象で、試しの実装の影響ではない。
- 試しの実装に含めなかったもの: `REPRODUCE:` のコマンドの一時クローンでの実行と結果、イベントの `reproduction_results`、`record-review` の表示、スキルと PROMPTS の文、README.en.md。

### 4.1 指紋

- CMP-20: `src/auto_developer/compiler.py` の `_collect_missing_team_profile_paths`。
- GATE-25: `PLAN.md` の作業手順、新しい静的なテスト。`tests/test_gate21_*` のような既存の静的なテストの形に合わせる。
- GATE-26: `src/auto_developer/cli.py` の `record-review`（`parse_checker_decision` の後、`evidence_store.record_review` の呼び出し）、`src/auto_developer/evidence.py` の `record_review`、`src/auto_developer/verifier.py` の一時クローンの作り方（`_create_isolated_clone` と GATE-18・22 の今のコードでの実行）、`skills/nightly-run/SKILL.md`、`PROMPTS.md`・`PROMPTS.en.md`。
- DX-21: `README.md`・`README.en.md`（`tests/test_dx1_readme_quickstart.py` が README の内容を確かめている）、`docs/skill_collections.md`、`scripts/check_doc_commands.py`。

### 4.2 既存テスト

変更しない。

## 5. 決めたこと（2026-11-29、人間）

- v0.11.0 の範囲（6.4）。Phase 90 の後は、リリースの準備（Phase 91）。
- IDEA-063 は、Phase 90 の準備で書き直す（主な経路ではその場のスクリプトで足りている。残るのは補助の経路の決まったコマンド）。

## 6. 確かめてほしいこと

- 3.1（ID は実装済みの要件か不変条件に限る）と 3.2（`REPRODUCE:` の行を機械で読み、3つまで・120 秒まで実行する）でよいか。

## 7. 人間が行うこと

- 準備のコミット。その前に、Phase 89 の記録を `.git/nightly_evidence/archive/phase89/` に退かせる。
- ステップ 4 の後: Linux での全テスト、CI、査読の記録の突き合わせ（REJECT があれば `reproduction` も）、Bundle の検証、独立監査（`--audit-baseline` は Phase 90 の準備のコミット）。
