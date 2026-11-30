from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from auto_developer.commands.context import CommandContext, _resolve_cli_team_context
from auto_developer.dispatcher import TaskDispatcher
from auto_developer.metrics import MetricsLog
from auto_developer.models import JobState
from auto_developer.multi_team import get_multi_team_report_summary


def run_status(ctx: CommandContext) -> int:
    """status サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir

    from auto_developer.status import collect_status_snapshot, format_status_text

    snapshot = collect_status_snapshot(work_dir, plan_path=args.plan)
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
    else:
        print(format_status_text(snapshot))
    return 0


def run_dashboard(ctx: CommandContext) -> int:
    """dashboard サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir

    from auto_developer.dashboard import (
        DEFAULT_DASHBOARD_REFRESH_SECONDS,
        resolve_dashboard_output_path,
        resolve_main_repo_dir,
        save_dashboard_config,
        watch_dashboard,
        write_dashboard,
    )

    if args.enable and args.disable:
        print("ERROR: --enable and --disable cannot be used together.", file=sys.stderr)
        return 2
    if args.watch is not None and (args.enable or args.disable):
        print("ERROR: --watch cannot be combined with --enable or --disable.", file=sys.stderr)
        return 2
    if args.enable:
        cfg_path = save_dashboard_config(work_dir, enabled=True, out_path=args.out)
        main_repo = resolve_main_repo_dir(work_dir)
        resolved_out = (
            (work_dir.resolve() / args.out).resolve()
            if args.out is not None and not args.out.is_absolute()
            else (
                args.out.resolve()
                if args.out is not None
                else resolve_dashboard_output_path(main_repo)
            )
        )
        print(f"DASHBOARD AUTO-UPDATE ENABLED: {cfg_path}")
        try:
            out_file = write_dashboard(
                main_repo,
                out_path=resolved_out,
                plan_path=args.plan,
                refresh_seconds=DEFAULT_DASHBOARD_REFRESH_SECONDS,
            )
            print(f"DASHBOARD WRITTEN: {out_file}")
        except Exception as e:  # noqa: BLE001
            print(f"DASHBOARD_WARNING: Failed to write initial dashboard: {e}", file=sys.stderr)
        return 0
    if args.disable:
        cfg_path = save_dashboard_config(work_dir, enabled=False)
        print(f"DASHBOARD AUTO-UPDATE DISABLED: {cfg_path}")
        return 0
    if args.watch is not None:
        if args.watch < 1:
            print("ERROR: --watch interval must be >= 1 second.", file=sys.stderr)
            return 2
        return watch_dashboard(
            work_dir,
            out_path=args.out,
            plan_path=args.plan,
            interval_sec=args.watch,
        )
    out_file = write_dashboard(work_dir, out_path=args.out, plan_path=args.plan)
    print(f"DASHBOARD WRITTEN: {out_file}")
    return 0


def run_metrics(ctx: CommandContext) -> int:
    """metrics サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path

    metrics = MetricsLog(repo_dir=work_dir, plan_path=plan_path)
    target_phase = args.phase or metrics.get_current_phase()
    result = metrics.compute_phase_metrics(target_phase)
    if getattr(args, "append_to", None):
        target_file: Path = args.append_to
        target_phase_name = str(result.get("phase", ""))
        m_num = re.search(r"\d+", target_phase_name)
        if m_num:
            p_num_str = re.escape(m_num.group(0))
            section_pattern = re.compile(rf"^##\s+Phase\s+{p_num_str}\b", re.MULTILINE)
            err_label = f"## Phase {m_num.group(0)}"
        else:
            escaped_name = re.escape(target_phase_name)
            section_pattern = re.compile(rf"^##\s+{escaped_name}\b", re.MULTILINE)
            err_label = f"## {target_phase_name}"

        if target_file.exists():
            existing_text = target_file.read_text(encoding="utf-8")
            if section_pattern.search(existing_text):
                print(
                    f"ERROR: Section '{err_label}' already exists in {target_file}",
                    file=sys.stderr,
                )
                return 1
        report_text = metrics.format_metrics_report(result)
        with open(target_file, "a", encoding="utf-8") as f:
            f.write(f"\n{report_text}\n")
        return 0
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(metrics.format_metrics_report(result))
    return 0


def run_report(ctx: CommandContext) -> int:
    """report サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    report_path = ctx.report_path
    reporter = ctx.reporter

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    out_p = args.out or report_path
    gen_p = reporter.generate_standalone_report(
        report_path=out_p,
        repo_dir=work_dir,
        plan_path=effective_plan_path,
    )
    print(f"REPORT GENERATED: {gen_p}")
    return 0


def run_brief(ctx: CommandContext) -> int:
    """brief / morning-brief サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    report_path = ctx.report_path
    state_file = ctx.state_file
    reporter = ctx.reporter

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    mt_summary: dict[str, Any] | None = None
    try:
        mt_summary = get_multi_team_report_summary(work_dir)
    except Exception as e:  # noqa: BLE001
        print(f"REPORT_WARNING: Failed to summarize multi-team job: {e}", file=sys.stderr)

    if mt_summary is not None:
        try:
            gen_p = reporter.generate_standalone_report(
                report_path=report_path,
                repo_dir=work_dir,
                plan_path=effective_plan_path,
            )
            if gen_p.exists():
                print(gen_p.read_text(encoding="utf-8"))
                return 0
        except Exception as e:  # noqa: BLE001
            print(f"REPORT_WARNING: Failed to generate standalone report: {e}", file=sys.stderr)

    if state_file.exists():
        from auto_developer.evidence import resolve_evidence_records_dir

        state = JobState.load(state_file)
        total_tasks = len(state.completed_tasks) + (1 if state.quarantined_task else 0)
        if total_tasks == 0 and effective_plan_path.is_file():
            try:
                total_tasks = len(TaskDispatcher().parse_plan(effective_plan_path))
            except OSError:
                total_tasks = 0
        summary: dict[str, Any] = {
            "status": state.status,
            "total_tasks": total_tasks,
            "succeeded_count": len(state.completed_tasks),
            "quarantined_count": 1 if state.quarantined_task else 0,
            "checkpoint": state.checkpoint_hash,
            "completed_tasks": state.completed_tasks,
            "quarantined_task": state.quarantined_task,
        }
        if mt_summary is not None:
            summary["multi_team"] = mt_summary
        else:
            for cand_audit in [
                resolve_evidence_records_dir(work_dir) / "audit_stage.json",
                work_dir / ".dev" / "evidence" / "records" / "audit_stage.json",
                work_dir / ".git" / "nightly_evidence" / "audit_stage.json",
                work_dir / ".dev" / "audit_stage.json",
            ]:
                if cand_audit.is_file():
                    try:
                        summary["audit_stage"] = json.loads(cand_audit.read_text(encoding="utf-8"))
                        break
                    except (json.JSONDecodeError, OSError):
                        pass
        try:
            reporter.write_report(
                report_path,
                summary,
                repo_dir=work_dir,
                plan_path=effective_plan_path,
            )
        except Exception as e:  # noqa: BLE001
            print(f"REPORT_WARNING: Failed to write report from job_state: {e}", file=sys.stderr)
        print(reporter.format_console_brief(summary))
        return 0
    else:
        try:
            gen_p = reporter.generate_standalone_report(
                report_path=report_path,
                repo_dir=work_dir,
                plan_path=effective_plan_path,
            )
            if gen_p.exists():
                print(gen_p.read_text(encoding="utf-8"))
                return 0
        except Exception as e:  # noqa: BLE001
            print(f"REPORT_WARNING: Failed to generate standalone report: {e}", file=sys.stderr)

        if report_path.exists():
            print(report_path.read_text(encoding="utf-8"))
            return 0
        else:
            print("No execution state or report found. Have you run the orchestrator yet?", file=sys.stderr)
            return 1
