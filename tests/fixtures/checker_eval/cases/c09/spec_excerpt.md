### 5.1 Phase 95 — Checker に渡す SPEC の節をツールが書く

<!-- v0.12 の後半は G → L → E → T・S の順（2026-12-01 に人間が決めた）。G（硬い関門）の最初。Phase 92〜94 で3回続いた手順の逸脱（Checker に SPEC の一部だけを渡す）を、ツールで止める。
     検証の待ち時間（IDEA-058 の残り）は、Mac での計測の結果を見てから決める。影響分析と設計の判断は docs/contracts/phase95.md を参照。 -->

- [ ] **GATE-31 Checker に渡す SPEC の節をツールが書く**: `review-input` は、出力先に `spec_excerpt.md` を書く。中身は SPEC.md の、`### 5.1` で始まる最初の行から、その後の最初の `## 6.` で始まる行まで（両端を含む。`awk '/^### 5\.1/,/^## 6\./' SPEC.md` と同じ）。`### 5.1` で始まる行がなければ SPEC.md の全体、`## 6.` で始まる行がなければ最後まで。
  - `record-review` は、`--spec-file` の中身が、今の SPEC.md から同じ規則で切り出したもの、または SPEC.md の全体と同じであること（前後の空白は比べない）を確かめ、違えば、`CHECKER_POLICY_VIOLATION:` で始まり `spec_excerpt.md` に触れるメッセージを出して終了コード 4 とする。これまでの「SPEC.md の中の、空でない連続した一部分であればよい」を置き換える。要約や書き換えを拒むこと（GATE-13）は変えない。
  - チームの worktree でも同じ（その worktree の SPEC.md から切り出す）。`run` の経路（GATE-7）は変えない。
  - スキル `/nightly-run` の手順（単一チームとチームの両方）の「`SPEC.md` の関係する節を、そのまま `<review_dir>/spec_excerpt.md` に書き出す」を、「`review-input` が書いた `<review_dir>/spec_excerpt.md` を、変えずに Checker と `record-review` に渡す」に直す。`review-input` が書くファイルの一覧にも `spec_excerpt.md` を加える。
  - 理由: Phase 92〜94 で、Maker は Checker に 5.1 のうちステップの要件だけを渡した。スキルの「関係する節」と、PLAN の「5.1 の全体」が食い違い、`record-review` も一部分を受け付けていた。

## 6. スコープ外
