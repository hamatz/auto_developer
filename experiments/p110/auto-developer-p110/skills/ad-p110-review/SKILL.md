---
name: ad-p110-review
description: >-
  Phase 110 trial of Auto Developer. Reviews the current uncommitted changes in the workspace
  with a Checker from a different model family (Claude via the Anthropic API) and verifies the
  Checker's provenance (requested vs. responded model, hashes of input and output). Use when the
  user asks to run ad-p110-review or to have the trial Checker review their changes.
  Only use it in a workspace prepared for Auto Developer (it has SPEC.md, PLAN.md and scripts/verify_local.sh) or when the user names this skill.
---

# ad-p110-review

1. From the user's workspace root, run this skill's script with Python 3
   (the path is relative to this skill's directory):
   `python3 scripts/review.py --maker-model "<the model you, the agent, are running as>"`
   - Add `--base <rev>` only if the user names a base revision (default: `HEAD`, i.e. uncommitted changes).
   - Add `--spec-file <path>` only if the user names a requirements / acceptance-criteria file.
2. Run the script **exactly once**. Do not re-run it to get a different decision.
   Do not edit, summarize, or "fix" the Checker's output; report it as it is.
3. Do not open, print, or copy any `.env` file or API key yourself.
4. Report to the user **in Japanese**:
   - `decision` (APPROVE / REJECT / UNDECIDED) and, for REJECT, the reasons from
     `<out_dir>/checker_output.txt`,
   - `provenance` (VERIFIED or MISMATCH with `provenance_problems`),
   - `notes` (NOTE lines), `cost_usd_estimate`, `elapsed_sec`, `out_dir`.
   - Exit code 2 (`NO_API_KEY`): tell the user to put one line `ANTHROPIC_API_KEY=...` in
     `~/.config/auto-developer/.env`. Exit code 4: explain the refusal
     (`SECRET_FILES_IN_DIFF`, `NOTHING_TO_REVIEW`, or same-family Checker).
5. This is a trial: do not commit, and do not change code based on the review unless the user asks.
