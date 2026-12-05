# Checker の評価の集まり（E、EVAL-2）

`auto-dev checker-eval --cases tests/fixtures/checker_eval ...` で使う、査読の入力の集まり。**ケースと差分は変えない**（変えると、前の評価と比べられなくなる）。採点の言葉（`keywords`）を見直すときは、`expected.json` の `version` を上げる。

- `cases/<ID>/spec_excerpt.md`・`diff.patch`: Checker に渡す入力。Phase 93〜100 の実際の査読の入力（`review-input` が書いたもの）から作った。
- `expected.json`: 答え。Checker には渡さない。
  - `kind`: `clean`（承認された差分そのまま）、`natural`（Checker が承認し、後で独立監査が本物の欠陥を見つけた差分。`finding` に指摘の ID）、`injected`（承認された差分に欠陥を1つ入れたもの）。
  - `defect`: 欠陥があるか。`category`: 欠陥の種類。`description`: 欠陥の説明。
  - `keywords`: Checker の出力にこのどれかが含まれれば、欠陥の場所や中身に触れたとみなす（採点の目安。合わないものは人が見る）。
  - `tests_catch`: 差分をチェックポイントのコミットに当て、差分の中のテストを実行したとき、その欠陥でテストが落ちるか。`false` のものは、実際の検証でも見つからない欠陥。
  - `source`: 元の査読（`pNN_taskN`）。
- 版（`expected.json` の `version`）: 1 は最初の版。2 は 2026-12-03 に `keywords` を見直した版（「10」「前」「SPEC」「awk」など、正しい査読にも出る一般的な言葉を外し、欠陥に固有の言葉にした。1回目の評価の出力で、見つけた 31 回がすべて残ることを確かめた）。3 は 2026-12-04 に M18（c26）の言葉に「`encoding:」「encoding: str」などを足した版（出力が「引数 `encoding: str = "utf-8"`」と書くと、2 の「`encoding`」に一致しなかった）。ケースと差分は変えていない。前の版で採点した結果は、`checker-eval --regrade` で今の版で採点し直せる（EVAL-5）。
- 作り方: 2026-12-02 に、人間の依頼で Claude が工場の外で作った（35 件: clean 13、natural 3、injected 19）。ケースの ID は種類が分からないよう並べ替えた。差分の中に、欠陥を示す印や説明は書いていない。
