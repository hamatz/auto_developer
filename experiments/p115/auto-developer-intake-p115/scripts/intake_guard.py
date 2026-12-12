#!/usr/bin/env python3
"""Phase 115 trial: PreToolUse hook of the intake.

- `intake.py approve` (run_command): force_ask -> the App always asks the user (the agent cannot approve alone).
- writing approval.json / review.json / review.txt under .dev/intake/ (write_file, edit_file, or a write-like
  shell command): deny.
Everything else: allow. Decisions are logged to $TMPDIR/auto_developer_intake_hooks.log.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

LOG = Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_intake_hooks.log"
RECORDS = ("approval.json", "review.json", "review.txt")
WRITE_LIKE = re.compile(r"(>|\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+-i|\btouch\b|\bpython3?\s+-c\b|\bopen\(|\bwrite_text\b|\btruncate\b|\bln\b)")


def decide(payload: dict) -> tuple[str, str]:
    call = payload.get("toolCall") or {}
    name, args = call.get("name") or "", call.get("args") or {}
    if name == "run_command":
        cmd = str(args.get("CommandLine") or "")
        if re.search(r"intake\.py\s+approve\b", cmd):
            return "force_ask", "利用者の承認が要ります: brief.md の内容で承認してよいか、利用者が確かめてください。"
        cleaned = re.sub(r"\d?>&\d|&?\d?>\s*/dev/null", " ", cmd)
        if ".dev/intake" in cmd and any(r in cmd for r in RECORDS) and WRITE_LIKE.search(cleaned):
            return "deny", "Auto Developer: 承認・査読の記録は、受付のコマンドだけが書きます。"
        return "allow", ""
    if name in ("write_file", "edit_file"):
        raw = str(args.get("Path") or "")
        parts = Path(os.path.expanduser(raw)).parts
        if "intake" in parts and ".dev" in parts and parts and parts[-1] in RECORDS:
            return "deny", "Auto Developer: 承認・査読の記録は、受付のコマンドだけが書きます。"
    return "allow", ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        print(json.dumps({"decision": "allow"}))
        return 0
    decision, reason = decide(payload)
    try:
        with LOG.open("a", encoding="utf-8") as fh:
            tool = (payload.get("toolCall") or {}).get("name") or "?"
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}\t{tool}\t{decision}\t{reason}\n")
    except OSError:
        pass
    print(json.dumps({"decision": decision, **({"reason": reason} if reason else {})}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
