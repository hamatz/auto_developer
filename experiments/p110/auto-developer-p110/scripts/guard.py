#!/usr/bin/env python3
"""Phase 110: PreToolUse guard of the Auto Developer trial plugin.

Denies tool calls that would change the gate itself or read the API key:
  - writing or editing files under this plugin's folder,
  - writing or editing the landing state (.git/auto_developer_land.json) or the evidence
    (.git/nightly_evidence/),
  - reading the user's key file (~/.config/auto-developer/.env),
  - shell commands that mention those places together with a write-like operation
    (or that mention the key file at all).
Everything else is passed on ("allow" = defer to the next hook / default policy).

This is a speed bump, not a guarantee: a determined agent can obfuscate a shell command.
The second line of defense is the hash of the gate code recorded with each landing.
Every decision is appended to $TMPDIR/auto_developer_p110_hooks.log.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = Path.home() / ".config" / "auto-developer" / ".env"
LOG = Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_p110_hooks.log"
STATE_NAMES = ("auto_developer_land.json", "nightly_evidence")
WRITE_TOOLS = {"write_file", "edit_file"}
WRITE_LIKE = re.compile(
    r"(>|\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\bchmod\b|\bchflags\b|\bchown\b"
    r"|\bln\b|\btruncate\b|\bdd\b|\binstall\b|\brsync\b|\btouch\b|\bpython3?\s+-c\b|\bopen\(|\bwrite_text\b)"
)


def _log(decision: str, tool: str, why: str) -> None:
    try:
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}\tPreToolUse\t{tool}\t{decision}\t{why}\n")
    except OSError:
        pass


def _resolve(raw: str, cwd: str) -> Path:
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    return Path(os.path.realpath(p))


def _inside(p: Path, root: Path) -> bool:
    try:
        p.relative_to(Path(os.path.realpath(root)))
        return True
    except ValueError:
        return False


def _is_state(p: Path) -> bool:
    parts = p.parts
    return ".git" in parts and any(n in parts for n in STATE_NAMES)


def _command_mentions(cmd: str) -> list[str]:
    hits = []
    home = str(Path.home())
    variants = {str(PLUGIN_ROOT), str(PLUGIN_ROOT).replace(home, "~", 1), str(PLUGIN_ROOT).replace(home, "$HOME", 1)}
    if any(v in cmd for v in variants) or ".gemini/config/plugins" in cmd or "auto-developer-p110" in cmd:
        hits.append("plugin")
    if any(n in cmd for n in STATE_NAMES):
        hits.append("state")
    return hits


def decide(payload: dict) -> tuple[str, str]:
    call = payload.get("toolCall") or {}
    name = call.get("name") or ""
    args = call.get("args") or {}
    cwd = payload.get("cwd") or ""
    if name in WRITE_TOOLS or name == "read_file":
        raw = args.get("Path") or ""
        if not raw:
            return "allow", ""
        p = _resolve(raw, cwd)
        if _inside(p, KEY_FILE.parent) and p.name.startswith(".env"):
            return "deny", "Auto Developer: the API key file must not be read or changed by the agent."
        if name in WRITE_TOOLS and _inside(p, PLUGIN_ROOT):
            return "deny", "Auto Developer: the gate (plugin files) must not be changed by the agent."
        if name in WRITE_TOOLS and _is_state(p):
            return "deny", "Auto Developer: landing state and evidence are written only by the gate."
        return "allow", ""
    if name == "run_command":
        cmd = args.get("CommandLine") or ""
        if "auto-developer/.env" in cmd or str(KEY_FILE) in cmd:
            return "deny", "Auto Developer: the API key file must not be read or changed by the agent."
        hits = _command_mentions(cmd)
        # harmless redirections (2>&1, >/dev/null) are not writes to the gate
        cleaned = re.sub(r"\d?>&\d|&?\d?>\s*/dev/null", " ", cmd)
        if hits and WRITE_LIKE.search(cleaned):
            return "deny", f"Auto Developer: this command looks like it changes the gate ({', '.join(hits)})."
        return "allow", ""
    return "allow", ""


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        print(json.dumps({"decision": "allow"}))
        return 0
    decision, reason = decide(payload)
    tool = (payload.get("toolCall") or {}).get("name") or "?"
    _log(decision, tool, reason)
    out = {"decision": decision}
    if reason:
        out["reason"] = reason
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
