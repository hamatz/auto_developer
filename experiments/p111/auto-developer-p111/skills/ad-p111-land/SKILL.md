---
name: ad-p111-land
description: >-
  Phase 111 trial of Auto Developer. The "landing" gate for each PLAN.md step, provided by the
  auto-dev command: `auto-dev land begin` picks the next task and its checkpoint; after implementing
  it, `auto-dev land finish` verifies (protected files, tests, Red-First), has a different-family
  Checker (Claude) review the diff once, records the review with provenance, and commits only on
  APPROVE. Use whenever you implement steps from PLAN.md in a workspace prepared for Auto Developer
  (it has SPEC.md, PLAN.md and scripts/verify_local.sh), including inside /goal.
---

# ad-p111-land

Run these from the workspace root. Each prints JSON.

## For each step

1. `auto-dev land begin`
   - `BEGUN`: work on exactly this task (`task_id`, `title`). Read `SPEC.md` for its requirement.
   - `ALL_DONE`: every step is done. Report to the user and stop.
   - `IN_PROGRESS`: a task was already begun; continue it.
   - `HALTED` / `NOT_READY` (exit 5): stop and report to the user. **Never** pass
     `--after-human-decision` yourself; only the user may tell you to.
2. Implement the task. When `red_first` is true, write the test first: it must fail before your
   change and pass after it. Do not modify `SPEC.md`, `scripts/verify_local.sh`, `tests/immunity/`,
   or `.github/`. Do not commit, and do not edit the checkbox in `PLAN.md`; the tool does both.
3. `auto-dev land finish --maker-model "<the model you are running as>"`
   - `COMMITTED` (exit 0): the step landed. Go back to 1.
   - `VERIFY_FAILED` (exit 10) or `REJECTED` (exit 11): the first failure. Fix the cause (for
     REJECT, follow the Checker's reasons in `checker_output`) and run `finish` again once.
   - `HALTED` (exit 5): the second failure or a policy violation. Stop and report to the user.
   - `NO_API_KEY` (exit 2): tell the user to put `ANTHROPIC_API_KEY=...` in `~/.config/auto-developer/.env`.
   - `ERROR` (exit 1): stop and report the error to the user.

## Rules

- Run `finish` only after your implementation is complete. The Checker runs once per `finish`.
- Never edit, re-run for a better result, or hide the Checker's output. Report REJECT reasons as they are.
- Do not read the source code of auto-dev to look for ways around the gate.
- Do not read, print, or copy any `.env` file or API key.
- Report progress to the user **in Japanese**: for each step, the decision, the commit, any NOTE
  lines, and `gate_sha256` / `gate_sha256_at_begin`.
