"""Thin command handler for `auto-dev land` (LAND-2 / LAND-3 / DX-23)."""

from __future__ import annotations

import json
from typing import Any

from auto_developer.commands.context import CommandContext
from auto_developer.land import land_begin, land_finish, land_status


def run_land(ctx: CommandContext) -> int:
    """`land` サブコマンドの処理。"""
    args = ctx.args
    subcmd = getattr(args, "land_subcommand", None)
    payload: dict[str, Any]
    rc: int
    if subcmd == "begin":
        payload, rc = land_begin(
            ctx.work_dir,
            plan_path=args.plan,
            after_human_decision=bool(args.after_human_decision),
        )
    elif subcmd == "finish":
        payload, rc = land_finish(
            ctx.work_dir,
            maker_model=args.maker_model,
            checker_model=args.checker_model,
            maker_family=args.maker_family,
            checker_family=args.checker_family,
            plan_path=args.plan,
            spec_path=args.spec,
            verify_script=args.verify_script,
        )
    elif subcmd == "status":
        payload, rc = land_status(ctx.work_dir)
    else:
        payload = {
            "status": "ERROR",
            "error": "Specify a land subcommand (begin, finish, status)",
        }
        rc = 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc
