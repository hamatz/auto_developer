### 5.1 Phase 96 — 失敗の台帳と、規則の案を出すスキル（L）

<!-- v0.12 の後半の L（直した経験を規則に変える輪。IDEA-035、v0.11-draft の 2.3）の最初。集めるのはツール（決まった規則だけ）、まとめて規則の案を書くのはエージェントのスキル、決めるのは人間（Spec Compiler と同じ分担）。
     影響分析と設計の判断は docs/contracts/phase96.md を参照。 -->

- [ ] **RPT-9 失敗の台帳**: `auto-dev failures` を加える。フェーズをまたいで、次のものを、記録のファイルを読むだけで集める（git を呼ばず、`--out` を指定したときのほかは何も書かない）。
  - イベント（RPT-3）から: Checker の REJECT（`checker_review` の判定が `REJECT` のもの。理由と、あれば再現の結果の一覧 `reproduction_results`）、`PASSED` でない検証（`verify_step` の結果が `FAILED`・`RED_FIRST_NOT_CONFIRMED`・`REFACTOR_CHECK_FAILED`・`CIRCUIT_BREAKER` などのもの。試行の回数と終了コード）、隔離（`rollback_step`。理由）。どれも、フェーズ・タスク・時刻を持つ。
  - 査読の履歴（GATE-12）から: 判定が `REJECT` の記録ごとに、記録の場所、タスク、理由、Checker の出力のうち最後の判定の行より前の部分（末尾の 1500 文字まで）。Evidence の場所（通常のリポジトリでは `.git/nightly_evidence/`）の直下と、その `archive/` の下のディレクトリの両方を読む。
  - 検証のログ（DX-17）から: 終了コードが 0 でない試行のログに出る、失敗したテストのモジュール（並列の実行の `FAIL test_<名前> (` の行と、unittest の `FAIL:`・`ERROR:` の行から読む）と、そのログの場所。2つ以上の別のタスク（ディレクトリとタスクの組）で失敗したモジュールを `repeated_failing_test_modules` に挙げる。
  - 計画ファイルの `## 作業手順` の節の、`【機械` で始まる印の行と `【手順` で始まる印の行の数（`procedure_lines`。【手順】の行を減らしていく目安）。
  - 出力: 既定は人が読む要約（種類ごとの数、フェーズごとの数、繰り返し失敗したテストのモジュール、最近の REJECT の理由 10 件、作業手順の行の数）。`--json` で全部を JSON で出す。`--out <ファイル>` で JSON をそのファイルに書く（親のディレクトリがなければ作る）。`--phase <N>` で、そのフェーズに絞る（イベントはフェーズ、査読の履歴と検証のログは `archive/phase<N>` と、N が計画ファイルの今のフェーズなら直下）。
  - 記録がない、または読めないファイルは飛ばす（誤りにしない）。終了コードは 0。処理は `src/auto_developer/learning.py` に置き、`src/auto_developer/commands/` には呼び出しだけを置く（DX-23）。
- [ ] **RPT-10 規則の案を出すスキル `/nightly-learn`**: `skills/nightly-learn/SKILL.md` を置き、`plugin.json` の `suggestedPrompts` と、README.md・README.en.md のスキルの表に加える。スキルに書く手順:
  - `auto-dev failures --json --out .dev/learn/failures.json` で台帳を作り、LESSONS.md、計画ファイルの作業手順（とくに【手順】の行）、BACKLOG.md と合わせて読む。
  - 同じ種類の失敗が、2つ以上の別のタスクかフェーズで起きているものをまとめる。根拠として、フェーズ・タスク・記録の場所を挙げる。
  - まとめごとに、対策の案を1つ、次の優先順位で選ぶ: 構造（設計で起きなくする）→ 型 → 機械の検査（lint・静的なテスト・検証スクリプト・auto-dev の検査）→ テスト（免疫テストの案）→ 文書（LESSONS.md・計画ファイルの【手順】）。文書は、判断が要って機械にできないものだけにする。【手順】の行を【機械】に移す案のときは、その行を挙げ、記録にある実際の逸脱でその検査が失敗することの確かめ方を書く。
  - 結果を `.dev/learn/proposals.md` に書く。SPEC.md・計画ファイル・LESSONS.md・BACKLOG.md・保護ファイル・テストは変えない（案を出すだけ。決めるのは人間で、採った案は後のフェーズの準備で要件にする）。
  - スキルの存在と、上の手順の要点（コマンド、出力の場所、優先順位、変えないもの）をテストで確かめる。

## 6. スコープ外
