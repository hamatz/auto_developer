"""Thin command handler for `auto-dev intake` (INTAKE-1 / DX-23)."""

from __future__ import annotations

import json
from typing import Any

from auto_developer.commands.context import CommandContext
from auto_developer.intake import intake_approve, intake_check, intake_review, intake_start
from auto_developer.intake_adopt import intake_adopt, intake_goal


def run_intake(ctx: CommandContext) -> int:
    """`intake` サブコマンドの処理。"""
    args = ctx.args
    subcmd = getattr(args, "intake_subcommand", None)
    payload: dict[str, Any]
    rc: int
    if subcmd == "start":
        payload, rc = intake_start(
            ctx.work_dir,
            name=args.name,
            design=args.design,
            plan_path=args.plan,
        )
    elif subcmd == "approve":
        payload, rc = intake_approve(
            ctx.work_dir,
            name=args.name,
            mode=args.mode,
            plan_path=args.plan,
        )
    elif subcmd == "check":
        payload, rc = intake_check(ctx.work_dir, name=args.name)
    elif subcmd == "review":
        payload, rc = intake_review(
            ctx.work_dir,
            name=args.name,
            model=args.model,
            plan_path=args.plan,
        )
    elif subcmd == "adopt":
        payload, rc = intake_adopt(ctx.work_dir, name=args.name, plan_path=args.plan)
    elif subcmd == "goal":
        payload, rc = intake_goal(ctx.work_dir, name=args.name)
    else:
        payload = {
            "status": "ERROR",
            "error": "Specify an intake subcommand (start, approve, check, review, adopt, goal)",
        }
        rc = 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc
