"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import json

from auto_developer.commands.context import CommandContext


def run_recover(ctx: CommandContext) -> int:
    """recover サブコマンド の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    state_file = ctx.state_file
    git_guard = ctx.git_guard
    evidence_store = ctx.evidence_store

    from auto_developer.recovery import RecoveryEngine
    engine = RecoveryEngine(
        repo_dir=work_dir,
        state_path=state_file,
        evidence_store=evidence_store,
        git_guard=git_guard,
    )
    as_json = getattr(args, "json", False)

    if args.action == "inspect":
        report = engine.inspect()
        if as_json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            print("=== AUTO DEVELOPER / CRASH RECOVERY INSPECTION ===")
            print(f" Diagnosis:          {report.diagnosis.value}")
            print(f" Can Auto-Recover:   {report.can_auto_recover}")
            print(f" Current Branch:     {report.current_branch} (base: {report.base_branch})")
            print(f" Current HEAD:       {report.head_commit[:7]}")
            print(f" Checkpoint:         {report.checkpoint_commit[:7]}")
            print(f" Working Tree Clean: {report.tree_clean}")
            if report.uncommitted_files:
                print(f" Uncommitted Files:  {', '.join(report.uncommitted_files)}")
            print(f" Explanation:        {report.explanation}")
            print(f" Recommended Action: {report.recommended_action}")
        return 0 if report.diagnosis.value == "HEALTHY" else 1

    elif args.action == "plan":
        plan = engine.plan()
        if as_json:
            print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
        else:
            print("=== AUTO DEVELOPER / RECOVERY PLAN ===")
            print(f" Diagnosis:        {plan.diagnosis.value}")
            print(f" Can Auto-Recover: {plan.can_auto_recover}")
            print(f" Explanation:      {plan.explanation}")
            print(" Actions to Apply:")
            if plan.actions:
                for i, act in enumerate(plan.actions, 1):
                    print(f"  {i}. [{act.action_type}] {act.description}")
            else:
                print("  (None - System is healthy)")
        return 0

    elif args.action == "apply":
        rec_result = engine.apply()
        if as_json:
            print(json.dumps(rec_result.to_dict(), ensure_ascii=False, indent=2))
        else:
            print("=== AUTO DEVELOPER / RECOVERY APPLY ===")
            print(f" Success:         {rec_result.success}")
            print(f" Resulting State: {rec_result.resulting_state}")
            print(f" Message:         {rec_result.message}")
            if rec_result.applied_actions:
                print(" Applied Actions:")
                for act_msg in rec_result.applied_actions:
                    print(f"  ✓ {act_msg}")
        return 0 if rec_result.success else 1

    # argparse の choices で action は inspect・plan・apply に限られるので、ここには来ない。
    raise AssertionError(f"unexpected recover action: {args.action}")
