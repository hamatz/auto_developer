---
name: ad-intake
description: Guide a new project from an approved EGM design doc or user idea through Auto Developer intake (`intake start` -> `brief` -> `approve` -> `draft` -> `check` -> `review` -> `adopt` -> `intake goal`). Use only when the user asks to run intake or turn a design doc/idea into SPEC.md and PLAN.md for Auto Developer.
---

# ad-intake

`auto-dev` の受付（intake）を順に進め、承認と査読を通した `SPEC.md`・`PLAN.md` をワークスペースに採用するスキルです。

## 話し方と進め方
- 利用者の言葉で、平易に話します。
- 承認のときは `brief.md` の要約とシナリオ表を見せます。`SPEC.md`・`PLAN.md` の中身は、求められなければ見せません。

## 実行コマンド

同梱ランタイムを使うため、スキルのフォルダから見て `python3 scripts/auto_dev.py` を実行します（`pip install` 不要）。

```bash
python3 scripts/auto_dev.py intake ...
```

## 手順

### 1. 入口を選ぶ（`intake start`）
- EGM の最終の設計書がある場合: `intake start --design <path> --name <short-name>` を使う。
- `design_draft.md` は使わない。
- 設計書がない場合: `intake start --name <short-name>` を使い、対話で要件を整理する。

結果ごとの対応:
- `DESIGN_IS_DRAFT`: 止めて、利用者に最終の設計書を求める。
- `ERROR`: 内容を平易に伝え、パスや名前を確認して止める。

### 2. 設計書の読み方
- 設計書を正（authoritative）として扱う。
- 日付つきの `Notes (YYYY-MM-DD)` 節も含めて最後まで読む。

### 3. brief を書いて承認を得る（`intake approve`）
- 承認前に API キー（`ANTHROPIC_API_KEY`）が設定されているかを確認する（`~/.config/auto-developer/.env` など鍵ファイルの中身は読まない。存在確認や `ad-smoke` の結果だけを使う）。
- API キーがない場合は、最初に利用者に「別 AI チェックなしの Lite モード（Red-First・自動検証・保護ファイル・2 回失敗時の自動退避は有効）で進めるか、API キーを設定して Full モードで進めるか」を確認する。
- `.dev/intake/<short-name>/brief.md` を下の型に沿って書く。
- 利用者に `brief.md` の要約とシナリオ表を見せ、確認を得てから `intake approve --name <short-name>` を実行する。
- 利用者が Lite モードを明示的に選んだときだけ `intake approve --name <short-name> --mode lite` を使う。
- App の確認プロンプトへの承認が利用者の承認になる。利用者の代わりに承認しない。

<!-- template: brief -->
```markdown
# Brief: <プロジェクト名>

## 目的
- <目的>

## スコープ
- <対象>

## シナリオ
| ID | 状況 | 期待結果 |
| --- | --- | --- |
| S-1 | <操作・状況> | <結果> |
```

### 4. 下書き（draft）の作成と検査（`intake check`）
- `.dev/intake/<short-name>/draft/SPEC.md` と `draft/PLAN.md` を下の型に沿って書く。
- 型の中の `<PREFIX>` は要件 ID の頭（英大文字）。`<…>` を埋める。
- `PLAN.md` の各ステップの題名の本文（`（Red: …）` と末尾の `（<REQ_IDS>）` を除いた部分）と、`Red:` の中は、それぞれ 60 文字までにする。

<!-- template: spec -->
```markdown
# SPEC.md

## 要件
- [ ] **<PREFIX>-1 <要件名>**: <動作の説明>。（シナリオ: S-1）
  - 受け入れ基準: <確認できる条件>

## 不変条件
- <守るべき条件>
```

<!-- template: plan -->
```markdown
# PLAN.md

## 現在の目標
- <今回の目標>

## ステップ
- [ ] 1. <ステップの題名>（Red: <先に失敗させる確認>）（<PREFIX>-1）
```

検査を実行する:
```bash
python3 scripts/auto_dev.py intake check --name <short-name>
```

結果ごとの対応:
- `OK`: Full モードなら査読（`intake review`）へ進む。利用者の確認のうえ `--mode lite` で承認した Lite モードなら `intake review` を飛ばして採用（`intake adopt`）→ `intake goal` へ進む。
- `NG`: エラーの内容に沿って下書きや `brief.md` を直す（`brief.md` を変えたら `intake approve` で承認し直す）。

### 5. 査読（`intake review`）
```bash
python3 scripts/auto_dev.py intake review --name <short-name>
```

結果ごとの対応:
- `APPROVE`: 採用（`intake adopt`）へ進む。
- `REJECT`: 指摘を整理する。質問があれば利用者に聞き、回答で `brief.md` を直して `intake approve` で承認し直してから、下書きを直して `intake check` → `intake review` をやり直す。
- `QUESTIONS_PENDING`: 質問を利用者にそのまま回して回答を得る。回答で `brief.md` を変えたら `intake approve` で承認し直し、次の査読へ進む。
- `NG`: `intake check` のエラーを解消してからやり直す。
- `NO_API_KEY`: 止めて、API キーの設定場所（`~/.config/auto-developer/.env`）を利用者に案内する。または利用者が希望すれば、別 AI チェックなしの Lite モードを確認したうえで `intake approve --name <short-name> --mode lite` で再承認し、採用へ進めることを案内する。
- `ERROR`: 内容を平易に伝えて止める。

### 6. 採用（`intake adopt`）と `/goal` への引き継ぎ
```bash
python3 scripts/auto_dev.py intake adopt --name <short-name>
```

結果ごとの対応:
- `ADOPTED`: `intake goal --name <short-name>` を実行し、返ってきた指示文を使って新しい会話で `/goal` を動かすよう利用者に案内する。
- `NOT_ADOPTED`: 不足している条件を伝えて止める（勝手に回避しない）。
- `ALREADY_EXISTS`: 既存の `SPEC.md`・`PLAN.md` と中身が違うため採用できないことを伝えて止める。
- `ERROR`: 内容を平易に伝えて止める。

```bash
python3 scripts/auto_dev.py intake goal --name <short-name>
```

## 守ること
- API キー（`~/.config/auto-developer/.env*`）を読んだり変更したりしない。
- 受付の記録（`.dev/intake/<short-name>/approval.json`・`review.json`・`design.json`・`reviews/`）を直接書いたり書き換えたりしない。
- 利用者の代わりに `intake approve` を承認しない。
