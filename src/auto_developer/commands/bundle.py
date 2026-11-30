"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import json
import sys

from auto_developer.bundler import EvidenceBundler
from auto_developer.commands.context import CommandContext, _resolve_cli_team_context


def run_bundle(ctx: CommandContext) -> int:
    """bundle サブコマンド の処理。"""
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
    try:
        reporter.generate_standalone_report(
            report_path=report_path,
            repo_dir=work_dir,
            plan_path=effective_plan_path,
        )
    except Exception as e:  # noqa: BLE001
        print(f"REPORT_WARNING: Failed to refresh report before bundle: {e}", file=sys.stderr)

    bundler = EvidenceBundler(repo_dir=work_dir, plan_path=effective_plan_path)
    out_path = bundler.create_bundle(dest_path=args.out, job_id=args.job_id)
    print(f"BUNDLE CREATED: {out_path}")
    return 0


def run_verify_bundle(ctx: CommandContext) -> int:
    """verify-bundle サブコマンド の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir

    bundler = EvidenceBundler(repo_dir=work_dir)
    res = bundler.verify_bundle(args.bundle_path)
    if getattr(args, "json", False):
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        print("=== AUTO DEVELOPER / BUNDLE VERIFICATION ===")
        print(f" Status:         {res.status}")
        print(f" Job ID:         {res.job_id or 'Unknown'}")
        print(f" Head Commit:    {res.head_commit or 'Unknown'}")
        print(f" Verified Files: {len(res.file_hashes)}")
        print(f" Tasks Audited:  {len(res.tasks)}")
        if getattr(res, "audit_stage_verified", False):
            info = getattr(res, "audit_stage_info", {}) or {}
            meta = info.get("audit_metadata", {}) or {}
            prov = meta.get("provider", "independent")
            m_name = meta.get("auditor_model", "N/A")
            print(f" Audit Stage:    VERIFIED (Provider: {prov}, Model: {m_name})")
        if res.errors:
            print(" Errors:")
            for err in res.errors:
                print(f"  ✗ {err}")
        if res.warnings:
            print(" Warnings:")
            for warn in res.warnings:
                print(f"  ⚠ {warn}")
    if res.status == "VERIFIED":
        return 0
    elif res.status == "INTEGRITY_ONLY":
        return 2
    else:
        return 1
