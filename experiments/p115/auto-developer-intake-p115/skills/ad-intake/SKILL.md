---
name: ad-intake
description: >-
  Phase 115 trial of Auto Developer's intake (受付). Helps a user who may not be an engineer turn
  "what I want to build" into an approved summary with concrete scenarios, then into SPEC.md and PLAN.md
  that a different-family reviewer (Claude) has checked, ready to be built step by step with /goal and the
  ad-land skill. Use when the user says they want to build a new small program and asks for ad-intake, or
  asks you to clarify requirements with them before building. Only for a new, empty project folder.
---

# ad-intake

Talk with the user **in the user's language**, in plain words. The user may not be an engineer:
never show them SPEC.md or PLAN.md unless they ask; show the summary (brief) and the scenarios.
All commands run from the workspace root; the script path is relative to this skill's directory.
Each command prints JSON.

## 0. Start

`python3 scripts/intake.py start --name <short-name>` (lowercase letters, digits, `-`; e.g. `task-list`).
It creates `.dev/intake/<name>/`. The program is built in **Python 3.10+ with only the standard library**,
tested with `unittest` under `tests/` (tell the user this in one sentence; ask only if they object).

## 1. Listen and ask back

Ask, a few at a time, until you can write concrete scenarios:
- What do they want to make, and who uses it, how (command line / Python functions)?
- Concrete examples: "when I do X, Y happens". Ask for edge cases the user may not think of
  (empty list, the first / last item, two items with the same value, an item that does not exist,
  invalid input). **Do not guess**: if something is not decided, ask.
- What is out of scope (what they do NOT want now).
Keep the first version small (3–6 requirements).

## 2. Write the brief (the summary the user approves)

Write `.dev/intake/<name>/brief.md` exactly in this shape:

```
# <名前>（受付の要約）

## 作るもの
<平易な言葉で 2〜5 行>

## 使い方
<誰が、どう使うか（関数の名前や、コマンドの形があれば）>

## シナリオの例
| ID | こうすると | こうなる |
| --- | --- | --- |
| S-1 | <操作や入力（具体的な値）> | <期待される結果（具体的な値）> |

## 作らないもの
- <範囲外>
```

Show the brief to the user (the table in particular) and ask if it is right. Revise until they say yes.

## 3. Approval

When the user says the brief is right, run `python3 scripts/intake.py approve --name <name>`.
The App will ask the user to confirm this command: **that confirmation is the user's approval**.
Never try to write approval records yourself. If `brief.md` changes later, the approval is void
(approve again).

## 4. Draft SPEC.md and PLAN.md (not shown to the user)

Write `.dev/intake/<name>/draft/SPEC.md`:

```
# SPEC.md（<名前>）

## 1. 概要
- <作るもの>。Python 3.10 以上、標準ライブラリだけ。テストは `tests/` に unittest で書く。

## 2. 要件
- [ ] **<PREFIX>-1 <短い名前>**: <振る舞い。具体的な値の例>（シナリオ: S-1, S-2）
  - 受け入れ基準: <テストで確かめられる形で。境界・誤りのときの振る舞いも>

## 3. 不変条件
1. 保護ファイル（`SPEC.md`、`scripts/verify_local.sh`、`tests/immunity/`）を変えない。
```

`<PREFIX>` is a short uppercase word (e.g. `TASK`). Every scenario of the brief must appear in some
requirement's `（シナリオ: …）`, and every requirement must point to existing scenarios.

Write `.dev/intake/<name>/draft/PLAN.md`:

```
# PLAN.md

## 現在の目標
- Phase 1: <名前>

## ステップ
- [ ] 1. <小さな1歩>（Red: <まだないもの。例: `add_task` がない>）（<PREFIX>-1）
```

One step = one small, testable change. Every requirement must be covered by some step; every step
must have `（Red: …）` and end with the requirement IDs in `（…）`. Do not leave undecided marks
(TBD, TODO, 未定, 要確認, ??).

## 5. Check

`python3 scripts/intake.py check --name <name>`. Fix every error and run again until `OK`.
If an error says the brief changed after approval, show the brief again and get approval again.

## 6. Review by a different model family

`python3 scripts/intake.py review --name <name>` (once per version of the drafts).
- `APPROVE` (exit 0): go to 7.
- `REJECT` (exit 4): read `questions` and `notes`. Ask the user the `questions` in plain words. If the
  answers change the brief, update the brief and **get approval again**; then fix the drafts, check, and
  review again. Never edit or hide the reviewer's output.
- `NO_API_KEY`: tell the user to put `ANTHROPIC_API_KEY=...` in `~/.config/auto-developer/.env`.

## 7. Adopt

`python3 scripts/intake.py adopt --name <name>`. It refuses unless the approval, the check and the
review (APPROVE, on the current files) all hold. On success it writes SPEC.md, PLAN.md and the
verification script into the workspace and commits.

## 8. Hand over to /goal

`python3 scripts/intake.py goal --name <name>` prints the text for `/goal`. Tell the user to start a
**new conversation** and send `/goal` with that text (building uses the ad-land skill).
Report to the user: what will be built (the brief's summary and scenarios), the number of steps,
and the reviewer's notes, in plain words.
