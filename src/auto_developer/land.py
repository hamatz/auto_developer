"""Landing gate core implementation (SPEC 5.1: LAND-2 / LAND-3)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.manifest import ManifestValidationError, resolve_team_context
from auto_developer.metrics import MetricsLog
from auto_developer.verifier import is_red_first_task


class LandStateError(Exception):
    """Raised when land_state.json exists but cannot be parsed as a JSON object."""


def compute_gate_sha256(package_dir: Path | None = None) -> str:
    """Compute deterministic SHA-256 over all .py files in auto_developer (excluding __pycache__)."""
    root = (package_dir or Path(__file__).resolve().parent).resolve()
    py_files = sorted(
        (
            p
            for p in root.rglob("*.py")
            if p.is_file() and "__pycache__" not in p.relative_to(root).parts
        ),
        key=lambda p: p.relative_to(root).as_posix(),
    )
    digest = hashlib.sha256()
    for py_file in py_files:
        rel_posix = py_file.relative_to(root).as_posix()
        digest.update(rel_posix.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(py_file.read_bytes())
        digest.update(b"\x00")
    return digest.hexdigest()


def _resolve_git_dir(work_dir: Path) -> Path | None:
    """Return resolved .git directory for work_dir, or None if not inside a git repo."""
    proc = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    raw = Path(proc.stdout.strip())
    return (raw if raw.is_absolute() else (work_dir / raw)).resolve()


def resolve_land_state_path(work_dir: Path) -> Path | None:
    """Return <git_dir>/nightly_evidence/land_state.json, or None outside a git repo."""
    git_dir = _resolve_git_dir(work_dir)
    if git_dir is None:
        return None
    return git_dir / "nightly_evidence" / "land_state.json"


def load_land_state(work_dir: Path) -> dict[str, Any] | None:
    """Load persisted land state, returning None if absent/empty/{}."""
    state_path = resolve_land_state_path(work_dir)
    if state_path is None or not state_path.exists():
        return None
    try:
        raw_text = state_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LandStateError(f"Failed to read {state_path}: {exc}") from exc
    if not raw_text.strip():
        return None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise LandStateError(f"Invalid JSON in {state_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise LandStateError(f"Land state must be a JSON object: {state_path}")
    if not data:
        return None
    return data


def save_land_state(work_dir: Path, state: dict[str, Any] | None) -> None:
    """Persist land state dict, or remove state file when state is None."""
    state_path = resolve_land_state_path(work_dir)
    if state_path is None:
        return
    if state is None:
        state_path.unlink(missing_ok=True)
        return
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _is_team_worktree(work_dir: Path) -> bool:
    """Return True when work_dir is a multi-team worktree or team/* branch."""
    try:
        team_ctx = resolve_team_context(work_dir, ref="HEAD")
    except ManifestValidationError:
        return True
    if team_ctx is not None:
        return True
    if (work_dir / ".git").is_file():
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        branch = proc.stdout.strip() if proc.returncode == 0 else ""
        if branch.startswith("team/"):
            return True
    return False


def _build_child_env() -> dict[str, str]:
    """Build child environment ensuring the active src/auto_developer package is importable."""
    env = dict(os.environ)
    src_root = str(Path(__file__).resolve().parent.parent)
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p] if existing else []
    if not parts or parts[0] != src_root:
        env["PYTHONPATH"] = os.pathsep.join([src_root, *parts]) if parts else src_root
    return env


def _run_auto_dev(
    work_dir: Path,
    sub_args: Sequence[str],
    *,
    plan_path: Path | None = None,
    spec_path: Path | None = None,
    verify_script: Path | None = None,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Invoke `python -m auto_developer` as a child process with explicit paths."""
    cmd: list[str] = [
        sys.executable,
        "-m",
        "auto_developer",
        "--work-dir",
        str(work_dir),
    ]
    if plan_path is not None:
        cmd.extend(["--plan", str(plan_path)])
    if spec_path is not None:
        cmd.extend(["--spec", str(spec_path)])
    if verify_script is not None:
        cmd.extend(["--verify-script", str(verify_script)])
    cmd.extend(sub_args)
    return subprocess.run(
        cmd,
        cwd=work_dir,
        env=_build_child_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def _tail(text: str, max_lines: int = 40) -> str:
    """Return the last max_lines stripped lines of text."""
    lines = text.strip().splitlines()
    return "\n".join(lines[-max_lines:])


def _record_land_event(
    work_dir: Path,
    event_name: str,
    *,
    plan_path: Path | None = None,
    **kwargs: Any,
) -> None:
    """Record a landing event without letting logging failures affect gate outcomes (INV-8)."""
    try:
        MetricsLog(repo_dir=work_dir, plan_path=plan_path).record_event(event_name, **kwargs)
    except Exception as exc:  # noqa: BLE001
        print(f"METRICS_WARNING: Failed to record '{event_name}': {exc}", file=sys.stderr)


def land_status(work_dir: Path) -> tuple[dict[str, Any], int]:
    """Return remembered land state (or null) and current gate_sha256 (LAND-2)."""
    gate_sha = compute_gate_sha256()
    try:
        state = load_land_state(work_dir)
    except LandStateError as exc:
        return {"state": None, "state_error": str(exc), "gate_sha256": gate_sha}, 0
    return {"state": state, "gate_sha256": gate_sha}, 0


def land_begin(
    work_dir: Path,
    *,
    plan_path: Path | None = None,
    after_human_decision: bool = False,
) -> tuple[dict[str, Any], int]:
    """Run pre-flight, remember the next task and checkpoint, and record land_begin (LAND-2)."""
    gate_sha = compute_gate_sha256()
    if _resolve_git_dir(work_dir) is None:
        return {
            "status": "NOT_READY",
            "detail": "Not inside a git repository",
            "gate_sha256": gate_sha,
        }, 5
    if _is_team_worktree(work_dir):
        return {
            "status": "NOT_SUPPORTED",
            "detail": "Team worktree is not supported by auto-dev land",
            "gate_sha256": gate_sha,
        }, 2

    try:
        state = load_land_state(work_dir)
    except LandStateError as exc:
        if not after_human_decision:
            return {
                "status": "NOT_READY",
                "detail": f"Corrupted land state: {exc}",
                "gate_sha256": gate_sha,
            }, 5
        state = None

    if state is not None and state.get("halted"):
        if not after_human_decision:
            return {
                "status": "HALTED",
                "task_id": state.get("task_id"),
                "reason": state["halted"],
                "gate_sha256": gate_sha,
            }, 5
        save_land_state(work_dir, None)
        state = None

    if state is not None and state.get("task_id"):
        return {
            "status": "IN_PROGRESS",
            "task": state,
            "task_id": state["task_id"],
            "title": state.get("title"),
            "checkpoint": state.get("checkpoint"),
            "gate_sha256": gate_sha,
        }, 0

    preflight = _run_auto_dev(work_dir, ["pre-flight"], plan_path=plan_path)
    if preflight.returncode != 0:
        return {
            "status": "NOT_READY",
            "detail": _tail(preflight.stdout + preflight.stderr),
            "gate_sha256": gate_sha,
        }, 5

    try:
        info = json.loads(preflight.stdout)
    except json.JSONDecodeError:
        return {
            "status": "NOT_READY",
            "detail": _tail(preflight.stdout + preflight.stderr),
            "gate_sha256": gate_sha,
        }, 5
    if not isinstance(info, dict):
        return {
            "status": "NOT_READY",
            "detail": "pre-flight output was not a JSON object",
            "gate_sha256": gate_sha,
        }, 5
    if info.get("team_id"):
        return {
            "status": "NOT_SUPPORTED",
            "detail": "Team worktree is not supported by auto-dev land",
            "gate_sha256": gate_sha,
        }, 2

    checkpoint = str(info.get("checkpoint") or "")
    next_task = info.get("next_task")
    if not next_task:
        save_land_state(work_dir, None)
        return {
            "status": "ALL_DONE",
            "checkpoint": checkpoint,
            "gate_sha256": gate_sha,
        }, 0

    task_id = str(next_task["id"])
    title = str(next_task["title"])
    red_first = is_red_first_task(title)
    started_at = datetime.now(timezone.utc).isoformat()
    new_state: dict[str, Any] = {
        "task_id": task_id,
        "title": title,
        "checkpoint": checkpoint,
        "failures": 0,
        "started_at": started_at,
        "gate_sha256": gate_sha,
    }
    save_land_state(work_dir, new_state)
    _record_land_event(
        work_dir,
        "land_begin",
        plan_path=plan_path,
        task_id=task_id,
        title=title,
        checkpoint=checkpoint,
        red_first=red_first,
        gate_sha256=gate_sha,
    )
    return {
        "status": "BEGUN",
        "task_id": task_id,
        "title": title,
        "checkpoint": checkpoint,
        "red_first": red_first,
        "gate_sha256": gate_sha,
    }, 0
