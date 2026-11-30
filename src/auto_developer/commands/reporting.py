from __future__ import annotations

import json
import sys

from auto_developer.commands.context import CommandContext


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
