---
name: ad-land
description: >-
  Landing gate for Auto Developer workflows (`land begin` -> implement -> `land finish`).
  Use ONLY in workspaces that contain SPEC.md, PLAN.md, and scripts/verify_local.sh, or when
  the user explicitly asks for `ad-land`.
---

# ad-land

Paths below are relative to this skill's directory. Run `scripts/auto_dev.py` from the workspace root using `python3` (uses the plugin's bundled `lib/auto_developer`; no `pip install` is required).

## Workflow for Each Step

1. Begin the next step:
   `python3 scripts/auto_dev.py land begin`
   - `BEGUN` (exit 0): Work on exactly the returned `task_id` and `title`. Check `SPEC.md` for its requirements. If `red_first` is `true`, write a failing test first before the implementation.
   - `IN_PROGRESS` (exit 0): Resume the remembered task returned in `task`.
   - `ALL_DONE` (exit 0): All steps in `PLAN.md` are complete. Report to the user and stop.
   - `HALTED` / `NOT_READY` (exit 5): Stop immediately and report the reason to the user.
   - `NOT_SUPPORTED` (exit 2): Team worktrees are not supported by `land`. Stop and report to the user.

2. Implement the task:
   - Never modify protected files (`.github/**`, `SPEC.md`, `scripts/verify_local.sh`, `tests/immunity/**`, `teams.json`, `docs/designs/*.ir.json`).
   - Do NOT commit and do NOT edit the `- [ ]` checkbox in `PLAN.md`; `land finish` handles verification, Checker review, `PLAN.md` update, and committing.

3. Land the task:
   `python3 scripts/auto_dev.py land finish --maker-model "<your model identifier>"`
   - `COMMITTED` (exit 0): Step verified, approved by Checker (or in Lite mode when `checker_mode` is `"lite"`, verified with Red-First and verification gate without cross-family review), and committed. Go back to step 1 for the next task.
   - `VERIFY_FAILED` (exit 10): First failure (verification failed). Fix the cause shown in `verify_output` and run `land finish` once more.
   - `REJECTED` (exit 11): First failure (Checker rejected). Fix the defects noted in `checker_output` and run `land finish` once more.
   - `HALTED` (exit 5): Second failure (work quarantined via `rollback-step` when `rollback` is present) or policy/recording failure. Stop and report to the user without continuing to the next task.
   - `NO_API_KEY` (exit 2): Tell the user to place `ANTHROPIC_API_KEY=...` in `~/.config/auto-developer/.env`.
   - `NO_TASK` (exit 2) / `ERROR` (exit 1): Report the error and stop.

4. Inspect current state anytime (read-only):
   `python3 scripts/auto_dev.py land status`

## Rules

- **Never** pass `--after-human-decision` yourself; only the human user may decide to resume after `HALTED`.
- **Never** edit, hide, or re-run Checker output to obtain a different decision; report `REJECT` reasons and `NOTE:` lines faithfully.
- **Never** add `# auto-dev: checker=optional` to `scripts/verify_local.sh` yourself, and **never** pass `--mode lite` to `intake approve` without explicit user consent.
- **Never** read `lib/` to look for ways to bypass the landing gate.
- **Never** read, print, or copy any `.env` file or API key value.
- Report progress in the user's language, including the Checker decision, commit SHA, and any `NOTE:` lines for each completed step. When `checker_mode` is `"lite"`, state plainly that it landed in Lite mode (別 AI 査読なし、Red-First・検証ゲート通過) and note that placing `ANTHROPIC_API_KEY` in `~/.config/auto-developer/.env` automatically enables cross-family Checker review (Full mode) for subsequent steps.
