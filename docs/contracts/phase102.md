# 契約書: Phase 102（v0.12）— Checker の評価の道具の手直し（E）

<!--
SPEC.md・PLAN.md を確定する前に、人間が確認するための資料です。
作成: 2026-12-03（Phase 101 の完了 d4b7cb5・監査 406e006、Checker の評価の1回目の時点に対する分析）
範囲: E の2つ目。
-->

## 1. このフェーズの目的

Checker の評価の1回目（2026-12-03、claude-sonnet-5-5、35 件 × 2 回、2.48 ドル）の結果:

| 種類 | 見つけた割合 |
| --- | --- |
| 欠陥を入れたもの（テストでも落ちる） | 18/20 |
| 欠陥を入れたもの（テストでは落ちない） | 13/18 |
| もともと欠陥があったもの（AUD-1025〜1027） | 0/6 |
| 欠陥のないものを誤って REJECT | 1/26 |

見逃しを読むと、3つの型があった。差分の外の知識が要る端の場合（6 回）、読み違え（2 回）、気づいたが承認（5 回）。3つ目は、出力に欠陥の言葉があるのに「見逃し」に数えられていて、集計から見えなかった。また、採点の言葉（`keywords`）に、正しい査読にも出る一般的な言葉が混ざっていた。

このフェーズで評価の道具を直し、次に Checker の指示やモデルを変えて比べる（モデルの比較、指示の調整）ための土台にする。

1. **AUD-1028 の修正（EVAL-3）**。
2. **「気づいたが承認」を数える（EVAL-4）**。答えの版も結果に残す。
3. **採点し直し（EVAL-5）**: 保存した出力を、Checker を呼ばずに今の答えで採点し直す。採点の言葉を直しても、前の評価と比べられる。

## 2. 要件の一覧

| ステップ | ID | 内容 |
| --- | --- | --- |
| 1 | EVAL-3 | Checker のコマンドの出力を文字として解釈しない（AUD-1028） |
| 2 | EVAL-4 | `noticed_but_approved` の採点と数、`expected_version` |
| 3 | EVAL-5 | `--regrade <前の結果>`（Checker を呼ばない） |

準備のコミットで書いたもの:

- SPEC の Phase 101 の要件（EVAL-1・EVAL-2）を、新しい 4.13 EVAL へ移す。
- `tests/fixtures/checker_eval/expected.json` の `keywords` を見直し、`version` を 2 にした（3.2）。ケースと差分は変えていない。README.md に版の説明を足した。
- BACKLOG: AUD-1029（誤検知）を消した（番号は BACKLOG.md の先頭のコメントに足した。判定は `verdicts.jsonl` にある）。
- v0.12-draft の E の中身と進み具合。

## 3. 設計の判断

### 3.1 見つけた割合の定義は変えない

`noticed_but_approved` は、見つけた数には入れない。査読の役目は欠陥のある差分を止めることで、気づいても承認すれば欠陥は入る。分けて数えるのは、「見る力」と「止める基準」のどちらの問題かを見分けるため。気づいたが承認が多ければ、指示（止める基準）を変えれば上がる見込みがある。0 なのに見逃すなら、モデルや入力の問題。

### 3.2 採点の言葉の見直し（version 2）

1回目の出力で、一般的な言葉の一致を調べた。たとえば、c30 の2回目は、承認した出力の中で、正しい説明の「`git ls-tree` の結果から」に `ls-tree` が一致した。c24 は、関係のない「不正な判定」に「不正な」が一致した。次のような言葉を外し、欠陥に固有の言葉にした。

- 外した言葉の例: 「10」「前」「順」「SPEC」「awk」「## 6」「not in」「.dev」「failure」「失敗」「unknown」「見送り」「do not emit」「proposal material」（元のスキルの文にある）。
- 足した言葉の例: 「end_idx = idx」「含めない」（M06）、「順序が逆」（M13）、「`encoding`」「一般化」（M18）、「Use them as proposal material」（M16）、「使われない」（M01）。

見直した言葉で1回目の出力を採点し直すと、見つけた 31 回はすべて残る。見逃し 13 回は、見逃し 8 回と、気づいたが承認 5 回（c21 の2回、c26 の2回、c30 の2回目）に分かれる。EVAL-5 ができたら、道具で同じ結果になることを確かめる（7 章）。

### 3.3 採点し直しは、元の結果を変えない

採点し直しの結果は別のファイル（`regrade_<時刻>.json`）に書き、元の `results.json` は変えない。答えの版を両方に残すので、どの版で採点したかが分かる。

### 3.4 時間切れの孫のプロセス（AUD-1029）は扱わない

監査の指摘 AUD-1029 は「時間切れのとき、孫のプロセスがパイプを持っていると待ち続ける」としたが、POSIX の `subprocess.run` は時間切れの後に `communicate()` をやり直さない（Windows だけ）。手元で制限時間 2 秒にして試し、2.0 秒で `ERROR` になった。孫のプロセスが残ることはあるが、評価は止まらないので、このフェーズでは扱わない。

## 4. 影響分析

準備のときに、EVAL-3（標準出力・標準エラーを文字として解釈しない）と EVAL-4（`noticed_but_approved`）の試しの実装を複製に置き、評価のテスト（test_checker_eval・test_checker_client）と全テストを実行した。ruff・mypy も通った。

- 失敗した既存テスト: なし。test_checker_eval の「見逃し」のテストは、偽の Checker の出力に `keywords` が含まれないので、`missed` のまま。
- `--regrade` のときは `--checker-cmd` が要らないので、引数の必須の扱いが変わる（今は必須）。`docs/cli.md` が変わる（DX-4）。

### 4.1 形式の違い

- EVAL-3: 標準出力・標準エラーに UTF-8 でないバイト（`0xff 0xfe` など）。出力ファイルが UTF-8 でないとき（今と同じく置き換えて読む）。
- EVAL-4: `keywords` が空のケース。大文字と小文字。`REJECT` と `APPROVE` の両方の出力に同じ言葉があるとき。
- EVAL-5: 前の結果が `ERROR`・`UNPARSEABLE` の実行。出力ファイルがない実行。`expected.json` に `version` がないとき（null）。前の結果にトークン数がないとき。
- Python の版による違い: なし（`subprocess` のバイトの扱いは 3.10 と 3.12 で同じ）。

### 4.2 指紋

- EVAL-3・EVAL-4・EVAL-5: `src/auto_developer/checker_eval.py`、`src/auto_developer/commands/checker_eval.py`、`src/auto_developer/cli.py`（`--regrade` と `--checker-cmd` の扱い）、`docs/cli.md`。

## 5. 決めたこと（人間）

- 評価の1回目の後、先に道具の手直し（C）をし、モデルの比較（A）と指示の調整（B）はその後にする（2026-12-03）。

## 6. 確かめてほしいこと

- 見つけた割合に「気づいたが承認」を入れないこと（3.1）。
- 採点の言葉の見直し（3.2）。

## 7. 人間が行うこと

- 準備のコミットの前に、Phase 101 の記録を `.git/nightly_evidence/archive/phase101/` に退かせる（Evidence の記録は `records/task_*.json`。監査の記録 `records/audit_stage.json`、`.dev/audit/verdicts.jsonl`、`.dev/checker_eval/` は残す）。
- ステップ 3 の後: Linux での全テスト、CI、査読の記録の突き合わせ、独立監査（`--audit-baseline` は Phase 102 の準備のコミット）、その後に Bundle の検証。監査の指摘があれば `auto-dev audit-verdict` で判定を記録する。
- その後、1回目の結果を採点し直す（費用はかからない）。見つけた 31、気づいたが承認 5、見逃し 8 になるはず。

```bash
auto-dev checker-eval --cases tests/fixtures/checker_eval --regrade .dev/checker_eval/20261203_214307
```
