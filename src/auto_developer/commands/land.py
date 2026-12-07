"""Thin command handler for `auto-dev land` (LAND-2 / DX-23)."""

from __future__ import annotations

import json
from typing import Any

from auto_developer.commands.context import CommandContext
from auto_developer.land import land_begin, land_status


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
    elif subcmd == "status":
        payload, rc = land_status(ctx.work_dir)
    else:
        payload = {
            "status": "ERROR",
            "error": "Specify a land subcommand (begin, status)",
        }
        rc = 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc
