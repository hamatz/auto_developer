from __future__ import annotations

import json
import sys
from typing import Any

from auto_developer.commands.context import CommandContext, _resolve_cli_team_context
from auto_developer.metrics import MetricsLog
from auto_developer.models import JobState
from auto_developer.multi_team import resolve_active_team_job_id


def run_pre_flight(ctx: CommandContext) -> int:
    """pre-flight サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    git_guard = ctx.git_guard
    dispatcher = ctx.dispatcher

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    try:
        git_guard.assert_clean_working_tree()
        tasks = dispatcher.parse_plan(effective_plan_path)
    except (RuntimeError, FileNotFoundError) as e:
        print(f"PRE-FLIGHT ERROR: {e}", file=sys.stderr)
        return 2
    next_task = dispatcher.get_next_pending_task(tasks)
    checkpoint = git_guard.get_current_checkpoint()
    result: dict[str, Any] = {
        "clean": True,
        "checkpoint": checkpoint,
        "next_task": {
            "id": next_task.task_id,
            "title": next_task.title,
        }
        if next_task
        else None,
    }
    if team_ctx is not None:
        result["team_id"] = team_ctx.team_id
        result["plan"] = team_ctx.plan_rel_path
        result["owns"] = team_ctx.owns_patterns
    if next_task is not None:
        try:
            metrics = MetricsLog(
                repo_dir=work_dir,
                plan_path=effective_plan_path,
                team_id=team_ctx.team_id if team_ctx else None,
            )
            pf_phase = metrics.get_current_phase()
            pf_attempt = metrics.count_verify_attempts(next_task.task_id, checkpoint, phase=pf_phase) + 1
            metrics.record_event(
                "task_start",
                task_id=next_task.task_id,
                checkpoint=checkpoint,
                attempt=pf_attempt,
                phase=pf_phase,
            )
        except Exception as e:  # noqa: BLE001
            print(f"METRICS_WARNING: Failed to record task_start event: {e}", file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def run_rollback_step(ctx: CommandContext) -> int:
    """rollback-step サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    state_file = ctx.state_file
    git_guard = ctx.git_guard
    dispatcher = ctx.dispatcher
    reporter = ctx.reporter
    evidence_store = ctx.evidence_store

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref=args.checkpoint or "HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    metrics = MetricsLog(
        repo_dir=work_dir,
        plan_path=effective_plan_path,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    tasks = dispatcher.parse_plan(effective_plan_path)
    target = next((t for t in tasks if t.task_id == args.task_id), None)
    task_id = target.task_id if target else args.task_id
    evidence_store.clear_evidence(task_id=task_id)
    if target:
        dispatcher.mark_task_status(effective_plan_path, target, status="failed")
    rollback_job_id = ""
    if team_ctx:
        rollback_job_id = resolve_active_team_job_id(work_dir, team_id=team_ctx.team_id) or ""
    if not rollback_job_id and state_file.is_file():
        try:
            rollback_job_id = JobState.load(state_file).job_id
        except (OSError, json.JSONDecodeError, ValueError):
            rollback_job_id = ""
    from auto_developer.guard import QuarantineObjectError, format_snapshot_only_files_lines

    try:
        quarantine_branch = git_guard.quarantine_and_restore(
            args.checkpoint,
            task_id=task_id,
            job_id=rollback_job_id,
            team_id=team_ctx.team_id if team_ctx else "",
        )
    except QuarantineObjectError as exc:
        if target:
            log_path = work_dir / "logs" / "nightly" / f"task_{target.task_id}_failure.log"
            base_reason = args.reason or "Verification failed"
            reporter.write_failure_log(
                log_path,
                {
                    "task_id": target.task_id,
                    "title": target.title,
                    "checkpoint": args.checkpoint,
                    "quarantined_branch": "",
                    "snapshot_path": None,
                    "snapshot_only_files": [],
                    "snapshot_only_error": str(exc),
                    "failure_phase": "ROLLBACK",
                    "reason": f"{base_reason} ({exc})",
                    "attempt_1_log": str(exc),
                },
            )
        print(f"ROLLBACK FAILED: {exc}", file=sys.stderr)
        return 1
    snapshot_path = git_guard.last_quarantine_snapshot
    snapshot_only_files = list(git_guard.last_snapshot_only_files)
    snapshot_only_error = git_guard.last_snapshot_only_error
    git_object_files = list(git_guard.last_git_object_files)
    if target:
        log_path = work_dir / "logs" / "nightly" / f"task_{target.task_id}_failure.log"
        reporter.write_failure_log(
            log_path,
            {
                "task_id": target.task_id,
                "title": target.title,
                "checkpoint": args.checkpoint,
                "quarantined_branch": quarantine_branch,
                "snapshot_path": str(snapshot_path) if snapshot_path else None,
                "snapshot_only_files": snapshot_only_files,
                "snapshot_only_error": snapshot_only_error,
                "git_object_files": git_object_files,
                "failure_phase": "ROLLBACK",
                "reason": args.reason or "Verification failed",
                "attempt_1_log": args.reason,
            },
        )
    metrics.record_event(
        "rollback_step",
        task_id=task_id,
        checkpoint=args.checkpoint,
        quarantine_branch=quarantine_branch or None,
        reason=args.reason or "",
    )
    print(f"ROLLED BACK TO {args.checkpoint} (Work quarantined to: {quarantine_branch or 'none'})")
    for snap_line in format_snapshot_only_files_lines(
        snapshot_path,
        snapshot_only_files,
        repo_dir=work_dir,
        error_reason=snapshot_only_error,
        git_object_files=git_object_files,
    ):
        print(snap_line)
    return 0
