---
name: nightly-learn
description: Summarize recurring failures from the failure ledger and propose rules in priority order (structure -> types -> mechanical checks -> tests -> documentation) under .dev/learn/proposals.md without modifying SPEC.md, PLAN.md, LESSONS.md, BACKLOG.md, protected files, or tests.
---

# Nightly Learn: Failure Ledger to Rule Proposals

This skill guides the agent through analyzing recurring failures across phases and tasks and writing prioritized rule proposals to `.dev/learn/proposals.md` for human decision-making.

## Execution Steps

When the user runs `/nightly-learn`:

1. **Generate and Read the Failure Ledger & Context**:
   Run:
   ```bash
   auto-dev failures --json --out .dev/learn/failures.json
   ```
   Read `.dev/learn/failures.json` together with:
   - `LESSONS.md`
   - The plan file's workflow procedure section (`PLAN.md` or `plans/*.md` `## 作業手順`, especially `【手順】` lines)
   - `BACKLOG.md` (including items marked `見送り` in leading parentheses `（）`, i.e., human-deferred proposals)
   - `docs/history/LESSONS-mechanized.md` (lessons now enforced mechanically; skip if missing)
   - `docs/history/BACKLOG-done.md` (completed backlog items; skip if missing)

2. **Group Recurring Failures & Audit Findings**:
   - Identify failure patterns of the same kind occurring across **two or more (2つ以上)** distinct tasks or phases.
   - Include `checker_notes` from `.dev/learn/failures.json`: if notes of the same kind appear across **two or more (2つ以上)** distinct tasks, treat them as grouping and proposal material alongside other failures.
   - Include `audit_findings` from `.dev/learn/failures.json` according to their `verdict`:
     - **`real`**: Treat as failure material alongside other failures (use the finding's `phase` as its latest phase). If `fixed_in` (or `note`) indicates an omission in preparation (`SPEC.md`, plan, or contract / 準備: SPEC・計画・契約書), group it as a preparation-side failure (準備の側の失敗).
     - **`false_positive`**: If findings of the same kind occur across **two or more (2つ以上)** distinct phases, group them and propose countermeasures for the auditor instructions/scope (監査役への依頼: 監査の範囲・依頼の文) using the same priority order in Step 3.
     - **Unjudged (`verdict` is `null` / 判定のない指摘)**: Do **not** use as proposal material. Instead, list them one line per finding (`finding_id`, `phase`, `location`) under the `判定のない監査の指摘` section in `.dev/learn/proposals.md`, and prompt the human to record verdicts with `auto-dev audit-verdict`.
   - For each group, cite concrete evidence:
     - Phase(s), including the **latest phase** (`phase` of the most recent record in the ledger for this group)
     - Task(s)
     - Record path(s) / location(s) (e.g., review history, verify logs, events, or `LESSONS.md` entries)
     - **Existing countermeasures** already in place (completed `[x]` requirements in `SPEC.md`, `【機械】` lines in plan files, or items in `docs/history/LESSONS-mechanized.md` / `docs/history/BACKLOG-done.md`)

3. **Select One Countermeasure per Group (Strict Priority Order)**:
   - If a group already has an existing countermeasure **and** its latest phase is **10 or more phases older** than the current phase, **do not emit a proposal** for it; instead list it as one line per group (group name, latest phase, existing countermeasure) under the `解決済みと見られるもの` section in `.dev/learn/proposals.md`.
   - If a group's countermeasure matches a `BACKLOG.md` item marked `見送り` in leading parentheses `（）`, **do not emit a proposal** for it; instead list it as one line per item (group name / まとめの名前, BACKLOG ID, latest phase / 最後に起きたフェーズ) under the `人間が見送ったもの` section in `.dev/learn/proposals.md`. If there is a new record after the deferral reason (`見送り` reason), note that on the same line without turning it into a proposal (the human decides).
   - For all remaining groups, choose **one** countermeasure per group in the following priority order:
   1. **Structure** (構造): Eliminate the failure mode by design.
   2. **Types** (型): Prevent invalid states through types or schemas.
   3. **Mechanical checks** (機械の検査): Enforce via linters, static tests, verification scripts (`scripts/verify_local.sh`), or `auto-dev` checks.
   4. **Tests** (テスト): Propose an immunity test (`tests/immunity/`).
   5. **Documentation** (文書): Update `LESSONS.md` or plan `【手順】` lines — **only** when human/agent judgment is required and the rule cannot be mechanized.

   - When proposing to promote a `【手順】` line to `【機械】`, explicitly quote the `【手順】` line and describe how to verify that the proposed mechanical check fails on an actual recorded deviation.

4. **Write Proposals & Do Not Modify Existing Files**:
   - Write the resulting proposals to `.dev/learn/proposals.md`, ordered **newest-first** by each group's latest phase.
   - **Never modify** `SPEC.md`, plan files (`PLAN.md`, `plans/*.md`), `LESSONS.md`, `BACKLOG.md`, `docs/history/`, protected files (`.github/**`, `scripts/verify_local.sh`, `tests/immunity/**`, `teams.json`, `docs/designs/*.ir.json`), or any tests.
   - This skill only drafts proposals; a human decides which proposals to adopt and turns them into requirements when preparing a later phase.
