from __future__ import annotations

import sys

from auto_developer.checker_eval import (
    CheckerEvalError,
    format_summary,
    resolve_default_out_dir,
    run_checker_eval_suite,
)
from auto_developer.commands.context import CommandContext


def run_checker_eval(ctx: CommandContext) -> int:
    """checker-eval サブコマンドの処理 (EVAL-2 / DX-23)。"""
    args = ctx.args
    out_dir = args.out_dir if args.out_dir is not None else resolve_default_out_dir(ctx.work_dir)
    try:
        payload = run_checker_eval_suite(
            cases_dir=args.cases,
            checker_cmd=args.checker_cmd,
            out_dir=out_dir,
            repeat=args.repeat,
            limit=args.limit,
            only=args.only,
            input_price=args.input_price,
            output_price=args.output_price,
            dry_run=args.dry_run,
        )
    except CheckerEvalError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if payload.get("dry_run"):
        print(
            f"Dry run: {payload['planned_runs']} executions, "
            f"{payload['total_input_chars']} total input chars"
        )
        return 0

    print(format_summary(payload["summary"]))
    print(f"Results written to: {out_dir / 'results.json'}")
    return 0
