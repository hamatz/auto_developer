from __future__ import annotations

import json
import sys

from auto_developer.audit.verdicts import record_audit_verdict
from auto_developer.commands.context import CommandContext


def run_audit_verdict(ctx: CommandContext) -> int:
    """audit-verdict サブコマンドの処理 (AUDIT-13 / DX-23)。"""
    args = ctx.args
    try:
        record = record_audit_verdict(
            ctx.work_dir,
            args.finding_id,
            args.verdict,
            fixed_in=args.fixed_in,
            note=args.note,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(record, ensure_ascii=False))
    return 0
