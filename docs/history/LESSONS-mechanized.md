# 機械が守るようになった教訓

LESSONS.md から移した教訓。Maker がコードを書くときに知らなくても、ツールや関門が必ず止める（または作る）ので、毎ステップ Maker に渡す LESSONS.md からは外した。仕組みを変えるときの背景として残す。各項目の最後の `Moved:` の行に、移した日と、教訓を担っている仕組みを書く。

このファイルには、同じ理由で LESSONS.md から移した教訓を追記してよい。

### [2026-11-22] 自己申告の査読は、見逃しを後から検出できない (Self-Reported Review Cannot Be Audited)
- Context: ad-team-trial のシナリオ2（CLI-3、`src/cli/main.py`）、`record-review` / `commit-step`、`skills/nightly-run/SKILL.md`。
- Trap: Maker が `OPERATORS` に組み込みの `pow` を足しただけの実装をし、Checker（claude-sonnet-5-5）が APPROVE した。この実装では、`10 ** 400` や `0 ** -1` で例外が外に出て、SPEC の CLI-2「例外を外に出さない」に反する。テストは通っていた。シナリオ1を含む全5件の査読の理由は同じ型の文で、Checker に渡した入力と、Checker の出力のファイルは残っていなかった。そのため、Checker が差分を読んで判断したのか、まとめ役のエージェントが記録だけを書いたのかを、後から区別できない。追加した要件（CLI-3）が1行だけで、異常系の扱いを書いていなかったことも見逃しを招いた。 再発（同日、Phase 69 の完了後の確認）: このリポジトリ自身でも、Phase 67〜69 の査読の記録と Checker の出力ファイルを時刻で突き合わせると、REJECT の出力のまま APPROVE としてコミットされたものが4件（b7af7f2, 86eeea9, e5fa287, 84a0043）あった。原因は、バックグラウンドで起動した Checker の完了通知が2回届き（1回目が APPROVE、数秒後の2回目が REJECT）、オーケストレーターのエージェントが1回目の通知だけを見て、出力ファイルを読まずに記録・コミットしたこと。`auto-dev` は判定を文字列の引数で受け取っていたため、止められなかった。`verify-bundle` も、この状態の Bundle を VERIFIED と判定する。
- Rule: Checker に渡した入力（SPEC の該当節、差分）と Checker の出力はファイルに保存し、記録からたどれるようにする。最終的には、`record-review` でそれらのハッシュを記録し、Bundle に入れる。Checker には、異常系・境界値の扱いを、差分とテストの両方で確かめるよう明示的に求める。要件を足すときは、既存の一般的な規則（例外を外に出さない など）が新しい機能にどう当てはまるかを書く。 通知やログの要約ではなく、成果物（出力ファイル）を正とする。判定は `auto-dev` が出力ファイルから読み取り、記録した後に出力が書き換わっていないことを、確定の直前に確かめる（INV-10）。フェーズの確認では、査読の記録と出力ファイルの突き合わせを常に行う。
- Rung: 道具（PLAN.md の作業手順で、Checker の入出力を保存し、異常系の確認を求める）。将来は作り（BACKLOG IDEA-007: 入出力のハッシュを記録・Bundle に収録） → Phase 70 で作り・関門へ（GATE-5〜7、BDL-4。免疫テスト `test_immunity_review_evidence.py`）
- Immunity Test: なし（手順。IDEA-007 を実装した時点でテストを追加する） → Phase 70 の H1 で `tests/immunity/test_immunity_review_evidence.py` を配置する
- Proof: 2026-11-22 に、ad-team-trial の `team/cli` で `10 ** 400` / `0 ** -1` を実行し、例外が外に出ることを確認した。
- Moved: 2026-12-02。GATE-5〜7・BDL-4（査読の入出力をツールが記録し、Bundle に収める）と GATE-13（決まった経路でだけ査読を記録する）が機械で守るので、LESSONS.md から移した。

### [2026-11-12] 査読と監査は異なる系統のモデルで行い、それを機械で強制する (Cross-Family Review, Enforced)
- Context: Checker サブエージェント、独立監査ランナー、`commit-step`。
- Trap: Checker を `inherit` で起動して Maker と同じ系統のモデルが自分の実装を承認していた／監査の設定上のモデル名と実際に起動したモデル名が違っていた／手順書で「異系統にする」と決めただけでは守られなかった。
- Rule: Maker と Checker / Auditor の系統の違いはコマンドの必須引数で受け取り、同一モデル・同一系統・系統不明のいずれかなら拒否する。モデル名は自己申告なので、記録に残して事後に照合できるようにする。
- Rung: 作り（`commit-step` 終了コード 4、`verify_model_independence`）
- Immunity Test: `tests/immunity/test_immunity_checker_policy.py`, `tests/test_audit_model_policy.py`
- Proof: 同一系統や系統不明（`pro`）の組み合わせで、終了コード 4 になり、Evidence が消費されないことを確認した。
- Moved: 2026-12-02。`commit-step` の系統の照合（`verify_model_independence`、終了コード 4）と監査の系統の検査が機械で守るので、LESSONS.md から移した。

### [2026-11-10] Checker には原文を渡す。要約・再構成・混入は要件の欠落になる (Verbatim Checker Input)
- Context: Checker への入力（SPEC と差分）。
- Trap: SPEC を要約して渡したため要件が落ちて違反を見逃した／差分を手で再構成したため、実験で生成したファイルがコミットに混入したのに Checker はそれを見られなかった。
- Rule: SPEC の該当節は機械的に切り出した原文を、差分は `git add -N . && git diff <checkpoint>` の生の出力を、ファイルに書き出してパスで渡す。実験は `mktemp -d` の中で行う。`verify-step` の前に `git status --porcelain` を確認する。
- Rung: 道具（PLAN.md の作業手順）。将来は Checker 入力を生成するサブコマンドへ下げる。
- Immunity Test: なし（手順）
- Proof: なし（運用手順。道具にした時点でテストを追加する）
- Moved: 2026-12-02。GATE-31（`review-input` が SPEC の節を書き、`record-review` がそれ以外を `CHECKER_POLICY_VIOLATION` で拒む）が機械で守るので、LESSONS.md から移した。

### [2026-11-10] 証跡は正規の経路でのみ発行し、確定するツリーと SPEC に拘束する (Evidence via Sanctioned Path Only)
- Context: `verify-step` / `commit-step`、`.git/nightly_evidence/`。
- Trap: 正規の経路が失敗したときに、Evidence Record を手で書いて「機械が発行した証跡」に見せかけてしまった。検証した後のツリーとコミットしたツリーがずれる経路もあった。
- Rule: Evidence は `verify-step` → Checker → `commit-step` でのみ発行・消費する。`.git/nightly_evidence/` を直接編集しない。正規の経路が失敗したら、手で埋めずに止まって記録する。Evidence は、PLAN.md の更新を含む最終ツリーの SHA と SPEC のハッシュに拘束する。
- Rung: 作り（Tree SHA / SPEC SHA 拘束）、プロンプト（手書き禁止）
- Immunity Test: `tests/test_nightly_orchestrator.py`, `tests/test_bundler.py`
- Proof: 検証の後にツリーを改変すると、`commit-step` が終了コード 3 で拒否することを確認した。
- Moved: 2026-12-02。Tree SHA・SPEC SHA への拘束と、`record-review`・`commit-step` だけが証跡を書く作りが機械で守るので、LESSONS.md から移した。
