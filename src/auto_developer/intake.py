"""Intake core implementation (SPEC 5.1: INTAKE-1)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.metrics import MetricsLog

INTAKE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def _validate_name(name: str) -> str | None:
    if not INTAKE_NAME_RE.fullmatch(name):
        return (
            f"Invalid intake name '{name}': must match [a-z0-9][a-z0-9-]{{0,40}} "
            "(lowercase letters, digits, hyphens; starts with letter/digit; max 41 chars)."
        )
    return None


def _intake_dir(work_dir: Path, name: str) -> Path:
    return work_dir / ".dev" / "intake" / name


def _ensure_gitignore_dev(work_dir: Path) -> None:
    gitignore = work_dir / ".gitignore"
    if gitignore.is_file():
        text = gitignore.read_text(encoding="utf-8", errors="replace")
        existing_lines = {line.strip() for line in text.splitlines()}
        if ".dev/" in existing_lines or ".dev" in existing_lines:
            return
        prefix = "" if (not text or text.endswith("\n")) else "\n"
        gitignore.write_text(f"{text}{prefix}.dev/\n", encoding="utf-8")
    else:
        gitignore.write_text(".dev/\n", encoding="utf-8")


def _record_intake_event(
    work_dir: Path,
    event_name: str,
    *,
    plan_path: Path | None = None,
    **kwargs: Any,
) -> None:
    """Record an intake event without letting logging failures alter outcomes (INV-8)."""
    try:
        MetricsLog(repo_dir=work_dir, plan_path=plan_path).record_event(event_name, **kwargs)
    except Exception as exc:  # noqa: BLE001
        print(f"METRICS_WARNING: Failed to record '{event_name}': {exc}", file=sys.stderr)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_approval_seq(approval_path: Path) -> int:
    if not approval_path.is_file():
        return 0
    try:
        data = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    raw_seq = data.get("seq")
    if isinstance(raw_seq, int) and not isinstance(raw_seq, bool) and raw_seq >= 1:
        return raw_seq
    return 0


def intake_start(
    work_dir: Path,
    *,
    name: str,
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Initialize git (if needed), intake directories, and .gitignore entry (INTAKE-1)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    git_entry = work_dir / ".git"
    if not git_entry.exists():
        proc = subprocess.run(
            ["git", "init", "-b", "main"],
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            return {"status": "ERROR", "error": f"git init failed: {detail}"}, 1

    idir = _intake_dir(work_dir, name)
    draft_dir = idir / "draft"
    draft_dir.mkdir(parents=True, exist_ok=True)
    _ensure_gitignore_dev(work_dir)
    _record_intake_event(work_dir, "intake_start", plan_path=plan_path, name=name)

    return {
        "status": "STARTED",
        "name": name,
        "dir": str(idir),
        "brief": str(idir / "brief.md"),
        "draft_spec": str(draft_dir / "SPEC.md"),
        "draft_plan": str(draft_dir / "PLAN.md"),
    }, 0


def intake_approve(
    work_dir: Path,
    *,
    name: str,
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Record approval of brief.md with incrementing sequence number (INTAKE-1)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    idir = _intake_dir(work_dir, name)
    brief_path = idir / "brief.md"
    if not brief_path.is_file():
        return {
            "status": "ERROR",
            "error": f"brief.md not found: {brief_path}",
        }, 2

    approval_path = idir / "approval.json"
    brief_sha = _sha256_file(brief_path)
    seq = _read_approval_seq(approval_path) + 1
    approved_at = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "brief_sha256": brief_sha,
        "seq": seq,
        "approved_at": approved_at,
    }
    idir.mkdir(parents=True, exist_ok=True)
    approval_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _record_intake_event(
        work_dir,
        "intake_approve",
        plan_path=plan_path,
        name=name,
        seq=seq,
        brief_sha256=brief_sha,
    )
    return {
        "status": "APPROVED",
        **record,
    }, 0
