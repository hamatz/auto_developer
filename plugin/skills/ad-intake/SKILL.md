---
name: ad-intake
description: Guide a new project from an approved EGM design doc or user idea through Auto Developer intake (`intake start` -> `brief` -> `approve` -> `draft` -> `check` -> `review` -> `adopt` -> `intake goal`). Use only when the user asks to run intake or turn a design doc/idea into SPEC.md and PLAN.md for Auto Developer.
---

# ad-intake

`auto-dev` の受付（intake）を順に進め、承認と査読を通した `SPEC.md`・`PLAN.md` をワークスペースに採用するスキルです。

## 実行コマンド

同梱ランタイムを使うため、`scripts/auto_dev.py` 経由で実行します（`pip install` 不要）。

```bash
python3 <plugin-root>/skills/ad-intake/scripts/auto_dev.py intake ...
```

## 手順

### 1. 入口を選ぶ
- EGM の最終の設計書がある場合: `intake start --design <パス> --name <名前>` を使う。
- `design_draft.md` は使わない。`DESIGN_IS_DRAFT` が返った場合は止めて、利用者に最終の設計書を求める。
- 設計書がない場合: `intake start --name <名前>` を使い、対話で要件を整理する。

### 2. 設計書の読み方
- 設計書を正（authoritative）として扱う。
- 日付つきの `Notes (YYYY-MM-DD)` 節も含めて最後まで読む。

### 3. brief を書いて承認を得る
- `.dev/intake/<名前>/brief.md` に、目的・スコープ・主な制約・完了条件を短くまとめる。
- 利用者に要約を示し、確認を得てから `intake approve --name <名前>` を実行する。
- App の確認プロンプトへの承認が利用者の承認になる。利用者の代わりに承認しない。

### 4. 下書き（draft）の作成と検査
- `.dev/intake/<名前>/draft/SPEC.md` と `PLAN.md` を作成する。
- `PLAN.md` の各ステップの題名と Red 記述は 60 文字以内など、受付の規約に合わせる。
- `intake check --name <名前>` を実行し、エラーがなくなるまで下書きを直す。

### 5. 査読（review）と結果ごとの対応
- `intake review --name <名前>` を実行する。
- `APPROVED`: 採用へ進む。
- `QUESTIONS_PENDING`: 質問を利用者にそのまま回して回答を得る。回答で `brief.md` を変えた場合は、`intake approve` で承認し直す。
- `REJECTED`: 指摘に沿って下書きを修正し、`intake check` → `intake review` をやり直す。

### 6. 採用（adopt）と `/goal` への引き継ぎ
- `intake adopt --name <名前>` で `SPEC.md`・`PLAN.md` 等をワークスペースに採用しコミットする。
- `intake goal --name <名前>` で `/goal` 用の指示文を取得し、新しい会話で `/goal` を使って `ad-land` で進めるよう案内する。

## 守ること
- API キー（`~/.config/auto-developer/.env*`）を読んだり変更したりしない。
- 受付の記録（`.dev/intake/<名前>/approval.json`・`review.json`・`design.json`・`reviews/`）を直接書いたり書き換えたりしない。
- 利用者の代わりに `intake approve` を承認しない。
