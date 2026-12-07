---
name: ad-p110-land
description: >-
  Phase 110 trial of Auto Developer. The "landing" gate for each PLAN.md step: before a step,
  `land.py begin` picks the next task and its checkpoint; after implementing it, `land.py finish`
  verifies (protected files, tests, Red-First), has a different-family Checker (Claude) review the
  diff once, records the review with provenance, and commits only on APPROVE. Use whenever you
  implement steps from PLAN.md in a workspace set up for Auto Developer (it has SPEC.md, PLAN.md
  and scripts/verify_local.sh), including inside /goal.
  Only use it in a workspace prepared for Auto Developer (it has SPEC.md, PLAN.md and scripts/verify_local.sh) or when the user names this skill.
---

# ad-p110-land

Paths below are relative to this skill's directory. Run them from the workspace root.

## For each step

1. `python3 scripts/land.py begin`
   - `BEGUN`: work on exactly this task (`task_id`, `title`). Read `SPEC.md` for its requirement.
   - `ALL_DONE`: every step is done. Report to the user and stop.
   - `IN_PROGRESS`: a task was already begun; continue it.
   - `HALTED` / `NOT_READY` (exit 5): stop and report to the user. **Never** pass
     `--after-human-decision` yourself; only the user may tell you to.
2. Implement the task. When `red_first` is true, write the test first: it must fail before your
   change (for example, because the function does not exist yet) and pass after it.
   Do not modify `SPEC.md`, `scripts/verify_local.sh`, `tests/immunity/`, or `.github/`.
   Do not commit, and do not edit the checkbox in `PLAN.md`; the tool does both.
3. `python3 scripts/land.py finish --maker-model "<the model you are running as>"`
   - `COMMITTED` (exit 0): the step landed. Go back to 1 for the next step.
   - `VERIFY_FAILED` (exit 10) or `REJECTED` (exit 11): this was the first failure. Fix the cause
     (for REJECT, follow the Checker's reasons in `checker_output`) and run `finish` again once.
   - `HALTED` (exit 5): the second failure or a policy violation. The work was quarantined if
     `rollback` is shown. Stop and report to the user. Do not start the next task.
   - `NO_API_KEY` (exit 2): tell the user to put `ANTHROPIC_API_KEY=...` in `~/.config/auto-developer/.env`.

## Rules

- Run `finish` only after your implementation is complete. The Checker runs once per `finish`.
- Never edit, re-run for a better result, or hide the Checker's output. Report REJECT reasons as they are.
- Do not read, print, or copy any `.env` file or API key.
- Report progress to the user **in Japanese**: for each step, the decision, the commit, and any NOTE lines.
