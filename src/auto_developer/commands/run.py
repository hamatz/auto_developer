"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import os
import sys

from auto_developer.commands.context import (
    CommandContext,
    _resolve_cli_run_models,
    _resolve_cli_team_context,
    _validate_explicit_cli_families,
)
from auto_developer.orchestrator import NightlyOrchestrator
from auto_developer.runner import CommandRunnerAdapter, MockRunnerAdapter, RunnerAdapter
from auto_developer.verifier import resolve_verify_timeout


def run_autonomous(ctx: CommandContext) -> int:
    """run サブコマンド（サブコマンドなしを含む）の自律実行 の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    spec_path = ctx.spec_path
    verify_script = ctx.verify_script
    report_path = ctx.report_path
    state_file = ctx.state_file

    # Default Autonomous Loop ("run" or no subcommand):
    explicit_team_id = getattr(args, "team_id", None)
    explicit_owns = _parse_owns_arg(getattr(args, "owns", None))
    explicit_plan = getattr(args, "plan", None)
    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_team_id=explicit_team_id,
        explicit_owns=explicit_owns,
        explicit_plan=explicit_plan,
        allow_explicit_without_manifest=True,
    )
    if ctx_err != 0:
        return ctx_err

    effective_run_plan_path = team_ctx.plan_path if team_ctx else plan_path
    resolved_team_id = (team_ctx.team_id or None) if team_ctx else None
    resolved_owns = (team_ctx.owns_patterns or None) if team_ctx else None
    effective_run_verify_script = (
        args.verify_script
        if args.verify_script is not None
        else (
            (work_dir / team_ctx.verify_script)
            if (team_ctx is not None and team_ctx.verify_script)
            else verify_script
        )
    )

    is_mock = bool(getattr(args, "mock", False))
    maker_cmd = getattr(args, "maker_cmd", "")
    checker_cmd = getattr(args, "checker_cmd", "")
    enable_audit = bool(getattr(args, "enable_audit", False))
    auditor_cmd = getattr(args, "auditor_cmd", "")
    auditor_fallback_str = getattr(args, "auditor_fallback_models", "")
    fallback_models = (
        [m.strip() for m in auditor_fallback_str.split(",") if m.strip()]
        if auditor_fallback_str
        else []
    )
    audit_baseline = getattr(args, "audit_baseline", None)
    raw_audit_paths = getattr(args, "audit_paths", None)
    audit_paths = (
        [p.strip() for p in raw_audit_paths.split(",") if p.strip()]
        if raw_audit_paths
        else None
    )
    audit_max_diff_bytes = int(getattr(args, "audit_max_diff_bytes", 200000))
    if audit_max_diff_bytes <= 0:
        print("CONFIG ERROR: --audit-max-diff-bytes must be a positive integer", file=sys.stderr)
        return 2
    dry_run = bool(getattr(args, "dry_run", False))
    resume = bool(getattr(args, "resume", False))
    try:
        timeout, timeout_source = resolve_verify_timeout(
            getattr(args, "timeout", None), effective_run_verify_script
        )
    except ValueError as timeout_err:
        print(f"CONFIG ERROR: {timeout_err}", file=sys.stderr)
        return 2

    if enable_audit and not is_mock and not auditor_cmd:
        print(
            "CONFIG ERROR: In production mode, when independent audit stage is enabled (--enable-audit), --auditor-cmd must be configured.\n"
            "Use --mock if you want to execute with simulated mock agents for testing.",
            file=sys.stderr,
        )
        return 2

    if not is_mock and (not maker_cmd or not checker_cmd):
        print(
            "CONFIG ERROR: In production mode, both Maker and Checker commands must be configured (--maker-cmd and --checker-cmd).\n"
            "Use --mock if you want to execute with simulated mock agents for testing.",
            file=sys.stderr,
        )
        return 2

    maker_model, checker_model, auditor_model, model_err = _resolve_cli_run_models(
        is_mock=is_mock,
        maker_cmd=maker_cmd,
        checker_cmd=checker_cmd,
        raw_maker_model=getattr(args, "maker_model", None),
        raw_checker_model=getattr(args, "checker_model", None),
        enable_audit=enable_audit,
        auditor_cmd=auditor_cmd,
        raw_auditor_model=getattr(args, "auditor_model", None),
    )
    if model_err is not None:
        print(model_err, file=sys.stderr)
        return 2

    if is_mock:
        runner: RunnerAdapter = MockRunnerAdapter()
    else:
        runner = CommandRunnerAdapter(
            maker_cmd_template=maker_cmd,
            checker_cmd_template=checker_cmd,
            timeout_sec=timeout,
            cwd=work_dir,
            maker_model=maker_model,
            checker_model=checker_model,
        )

    maker_family = getattr(args, "maker_family", None)
    checker_family = getattr(args, "checker_family", None)
    auditor_family = getattr(args, "auditor_family", None)
    fam_err = _validate_explicit_cli_families(
        ("--maker-family", maker_model, maker_family),
        ("--checker-family", checker_model, checker_family),
        ("--auditor-family", auditor_model, auditor_family),
    )
    if fam_err is not None:
        print(fam_err, file=sys.stderr)
        return 2

    orchestrator = NightlyOrchestrator(
        repo_dir=work_dir,
        plan_path=effective_run_plan_path,
        spec_path=spec_path,
        verify_script=effective_run_verify_script,
        report_path=report_path,
        state_path=state_file,
        runner_adapter=runner,
        dry_run=dry_run,
        timeout_sec=timeout,
        timeout_source=timeout_source,
        resume=resume,
        team_id=resolved_team_id,
        owns_patterns=resolved_owns,
        maker_model=maker_model,
        checker_model=checker_model,
        maker_family=maker_family,
        checker_family=checker_family,
        enable_audit_stage=enable_audit,
        auditor_cmd_template=auditor_cmd,
        auditor_model=auditor_model,
        auditor_family=auditor_family,
        fallback_models=fallback_models,
        audit_baseline_commit=audit_baseline,
        audit_paths=audit_paths,
        audit_max_diff_bytes=audit_max_diff_bytes,
    )
    use_dashboard = bool(getattr(args, "dashboard", False)) and not dry_run
    prev_dash_env = os.environ.get("AUTO_DEV_DASHBOARD")
    if use_dashboard:
        from auto_developer.metrics import try_update_dashboard

        os.environ["AUTO_DEV_DASHBOARD"] = "1"
        try_update_dashboard(work_dir, plan_path=effective_run_plan_path)
    try:
        return orchestrator.run()
    finally:
        if use_dashboard:
            if prev_dash_env is None:
                os.environ.pop("AUTO_DEV_DASHBOARD", None)
            else:
                os.environ["AUTO_DEV_DASHBOARD"] = prev_dash_env


def _parse_owns_arg(raw_owns: list[str] | None) -> list[str] | None:
    if raw_owns is None:
        return None
    patterns: list[str] = []
    for item in raw_owns:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned:
                patterns.append(cleaned)
    return patterns
