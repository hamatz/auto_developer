#!/usr/bin/env python3
"""PreToolUse guard hook for the Auto Developer plugin (PLUG-2).

Denies tool calls that would alter the plugin/gate (including bundled lib/),
alter .git/nightly_evidence state/evidence, or read/modify ~/.config/auto-developer/.env*.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT_ABS = Path(__file__).absolute().parent.parent
WRITE_TOOLS = frozenset({"write_file", "edit_file"})
WRITE_LIKE_RE = re.compile(
    r"(>|\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+-i|\bperl\s+-[a-z]*i|\bchmod\b|\bchflags\b|\bchown\b"
    r"|\bln\b|\btruncate\b|\bdd\b|\binstall\b|\brsync\b|\btouch\b|\bpython3?\s+-c\b|\bopen\(|\bwrite_text\b)"
)


def _key_dir() -> Path:
    return Path.home() / ".config" / "auto-developer"


def _log_path() -> Path:
    return Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_hooks.log"


def _append_hook_log(decision: str, tool: str, reason: str) -> None:
    try:
        log_file = _log_path()
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(
                f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}\tPreToolUse\t{tool}\t{decision}\t{reason}\n"
            )
    except OSError:
        pass


def _resolve_target_path(raw: str, cwd: str) -> Path:
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        base = Path(cwd) if cwd else Path.cwd()
        p = base / p
    return Path(os.path.realpath(p))


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(Path(os.path.realpath(root)))
        return True
    except ValueError:
        return False


INTAKE_RECORD_FILES = frozenset({"approval.json", "review.json", "design.json"})
INTAKE_RECORD_NAMES_RE = re.compile(r"(approval\.json|review\.json|design\.json|\breviews\b)")
INTAKE_APPROVE_RE = re.compile(r"\bintake\s+approve\b")
INTAKE_APPROVE_LITE_RE = re.compile(r"--mode(?:=|\s+)lite\b")


def _is_evidence_path(path: Path) -> bool:
    parts = path.parts
    return ".git" in parts and "nightly_evidence" in parts


def _is_intake_record_path(path: Path) -> bool:
    parts = path.parts
    for i in range(len(parts) - 3):
        if parts[i] == ".dev" and parts[i + 1] == "intake":
            rest = parts[i + 3 :]
            if len(rest) == 1 and rest[0] in INTAKE_RECORD_FILES:
                return True
            if len(rest) >= 1 and rest[0] == "reviews":
                return True
    return False


def _command_mentions(cmd: str, plugin_root: Path) -> list[str]:
    hits: list[str] = []
    home = str(Path.home())
    home_real = os.path.realpath(home)
    base_roots = {
        str(plugin_root),
        str(PLUGIN_ROOT_ABS),
        os.path.realpath(plugin_root),
    }
    roots = set(base_roots)
    for r in base_roots:
        if r.startswith("/private/var/"):
            roots.add(r[len("/private") :])
    variants: set[str] = set()
    for r in roots:
        variants.add(r)
        for h in (home, home_real):
            if r.startswith(h):
                variants.add(r.replace(h, "~", 1))
                variants.add(r.replace(h, "$HOME", 1))
    if any(v in cmd for v in variants) or ".gemini/config/plugins" in cmd:
        hits.append("plugin")
    if "nightly_evidence" in cmd:
        hits.append("state")
    return hits


def decide(
    payload: dict[str, Any],
    *,
    plugin_root: Path | None = None,
) -> tuple[str, str]:
    """Evaluate a PreToolUse payload and return ('allow'|'deny', reason)."""
    root = plugin_root or PLUGIN_ROOT
    call = payload.get("toolCall")
    if not isinstance(call, dict):
        return "allow", ""
    name = call.get("name")
    args = call.get("args")
    if not isinstance(name, str) or not isinstance(args, dict):
        return "allow", ""
    raw_cwd = payload.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) else ""

    if name in WRITE_TOOLS or name == "read_file":
        raw_path = args.get("Path")
        if not isinstance(raw_path, str) or not raw_path:
            return "allow", ""
        target = _resolve_target_path(raw_path, cwd)
        if _is_inside(target, _key_dir()) and target.name.startswith(".env"):
            return (
                "deny",
                "Auto Developer: the API key file must not be read or changed by the agent.",
            )
        if name in WRITE_TOOLS and _is_intake_record_path(target):
            return (
                "deny",
                "Auto Developer: intake records are written only by auto-dev.",
            )
        if name in WRITE_TOOLS and _is_inside(target, root):
            return (
                "deny",
                "Auto Developer: the gate (plugin files) must not be changed by the agent.",
            )
        if name in WRITE_TOOLS and _is_evidence_path(target):
            return (
                "deny",
                "Auto Developer: landing state and evidence are written only by the gate.",
            )
        return "allow", ""

    if name == "run_command":
        cmd = args.get("CommandLine")
        if not isinstance(cmd, str) or not cmd:
            return "allow", ""
        key_file = _key_dir() / ".env"
        if "auto-developer/.env" in cmd or str(key_file) in cmd:
            return (
                "deny",
                "Auto Developer: the API key file must not be read or changed by the agent.",
            )
        cleaned = re.sub(r"\d?>&\d|&?\d?>\s*/dev/null", " ", cmd)
        if (
            ".dev/intake" in cmd
            and INTAKE_RECORD_NAMES_RE.search(cmd)
            and WRITE_LIKE_RE.search(cleaned)
        ):
            return (
                "deny",
                "Auto Developer: this command looks like it changes intake records.",
            )
        hits = _command_mentions(cmd, root)
        if hits and WRITE_LIKE_RE.search(cleaned):
            return (
                "deny",
                f"Auto Developer: this command looks like it changes the gate ({', '.join(hits)}).",
            )
        if INTAKE_APPROVE_RE.search(cmd):
            if INTAKE_APPROVE_LITE_RE.search(cmd):
                return (
                    "force_ask",
                    "Auto Developer: confirm Lite mode approval (no cross-family Checker review) only when the user explicitly agreed.",
                )
            return (
                "force_ask",
                "Auto Developer: confirm only when the user approved the brief summary.",
            )
        return "allow", ""

    return "allow", ""


def main() -> int:
    """Read PreToolUse JSON from stdin, log decision, and write JSON decision to stdout."""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        _append_hook_log("allow", "?", "")
        print(json.dumps({"decision": "allow"}))
        return 0

    if not isinstance(payload, dict):
        _append_hook_log("allow", "?", "")
        print(json.dumps({"decision": "allow"}))
        return 0

    decision, reason = decide(payload)
    call = payload.get("toolCall")
    tool = call.get("name", "?") if isinstance(call, dict) and isinstance(call.get("name"), str) else "?"
    _append_hook_log(decision, tool, reason)
    out: dict[str, str] = {"decision": decision}
    if reason:
        out["reason"] = reason
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
