from __future__ import annotations

import json

from auto_developer.commands.context import CommandContext
from auto_developer.learning import collect_failures, format_failures_summary


def run_failures(ctx: CommandContext) -> int:
    """failures サブコマンドの処理 (RPT-9 / DX-23)。"""
    args = ctx.args
    ledger = collect_failures(
        ctx.work_dir,
        plan_path=ctx.plan_path,
        phase=args.phase,
    )
    if args.out is not None:
        out_path = args.out if args.out.is_absolute() else (ctx.work_dir / args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if args.json:
        print(json.dumps(ledger, ensure_ascii=False, indent=2))
    else:
        print(format_failures_summary(ledger))
    return 0
