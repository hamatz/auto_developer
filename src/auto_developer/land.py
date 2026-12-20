"""Landing gate core implementation (SPEC 5.1: LAND-2 / LAND-3)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.checker_client import DEFAULT_MODEL as DEFAULT_CHECKER_MODEL
from auto_developer.checker_client import run_checker
from auto_developer.manifest import ManifestValidationError, resolve_team_context
from auto_developer.metrics import MetricsLog
from auto_developer.runner import parse_checker_decision, split_checker_notes
from auto_developer.verifier import is_red_first_task, resolve_checker_mode

MAX_LAND_FAILURES = 2  # INV-4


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


def _read_anthropic_key_from_dotenv(path: Path) -> str | None:
    """Read ANTHROPIC_API_KEY from a .env file if readable and non-empty."""
    try:
        if not path.is_file():
            return None
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            if key.strip() == "ANTHROPIC_API_KEY":
                cleaned = val.strip().strip("'\"")
                if cleaned:
                    return cleaned
    except OSError:
        return None
    return None


def resolve_land_api_key(work_dir: Path) -> str | None:
    """Resolve ANTHROPIC_API_KEY from env, ~/.config/auto-developer/.env, or <work_dir>/.env."""
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    if env_key:
        return env_key
    user_env = Path.home() / ".config" / "auto-developer" / ".env"
    return _read_anthropic_key_from_dotenv(user_env) or _read_anthropic_key_from_dotenv(
        work_dir / ".env"
    )


def _resolve_land_checker_config(
    work_dir: Path,
    verify_script: Path | None,
) -> tuple[str | None, str | None, str | None]:
    """Return (checker_directive_mode, api_key, error_msg) for landing (LAND-8)."""
    verify_script_path = verify_script or (work_dir / "scripts" / "verify_local.sh")
    try:
        cfg_mode = resolve_checker_mode(verify_script_path)
    except ValueError as exc:
        return None, None, str(exc)
    api_key = resolve_land_api_key(work_dir)
    return cfg_mode, api_key, None


def _is_team_worktree(work_dir: Path) -> bool:
    """Return True when work_dir is on a team/* branch or has a valid TeamContext."""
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
    try:
        team_ctx = resolve_team_context(work_dir, ref="HEAD")
    except ManifestValidationError:
        return False
    return team_ctx is not None


def _record_failure_kind(state: dict[str, Any], kind: str) -> tuple[int, list[str]]:
    """Append a failure kind ('verify' or 'reject') and increment failures count (LAND-5)."""
    raw_kinds = state.get("failure_kinds")
    kinds = [str(item) for item in raw_kinds] if isinstance(raw_kinds, list) else []
    kinds.append(kind)
    failures = int(state.get("failures", 0)) + 1
    state["failures"] = failures
    state["failure_kinds"] = kinds
    return failures, kinds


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


def _build_review_event_fields(review_info: Any) -> dict[str, Any]:
    """Build review-derived fields for `land_finish` events without raising (LAND-6 / LAND-7)."""
    if not isinstance(review_info, dict):
        return {}
    fields: dict[str, Any] = {}
    for key in ("decision", "provenance", "checker_model"):
        val = review_info.get(key)
        if isinstance(val, str) and val:
            fields[key] = val
    notes = review_info.get("notes")
    if isinstance(notes, (list, tuple)):
        fields["notes_count"] = len(notes)
    confirmations = review_info.get("note_confirmations")
    if isinstance(confirmations, (list, tuple)):
        fields["note_confirmations_count"] = len(confirmations)
    tokens = review_info.get("tokens")
    if isinstance(tokens, dict):
        inp = tokens.get("input")
        out = tokens.get("output")
        if isinstance(inp, int) and not isinstance(inp, bool):
            fields["input_tokens"] = inp
        if isinstance(out, int) and not isinstance(out, bool):
            fields["output_tokens"] = out
    return fields


def _safe_build_review_event_fields(review_info: Any) -> dict[str, Any]:
    """Safely build review fields so telemetry never alters landing outcomes (INV-8 / LAND-7)."""
    try:
        return _build_review_event_fields(review_info)
    except Exception as exc:  # noqa: BLE001
        print(f"METRICS_WARNING: Failed to build review event fields: {exc}", file=sys.stderr)
        return {}


def _record_land_finish_event(
    work_dir: Path,
    *,
    plan_path: Path | None,
    status: str,
    task_id: str | None,
    failures: int,
    gate_sha256: str,
    gate_sha256_at_begin: str | None = None,
    commit: str | None = None,
    elapsed_sec: float | None = None,
    review_fields: dict[str, Any] | None = None,
    checker_mode: str | None = None,
) -> None:
    """Record a `land_finish` event with consistent fields (LAND-3 / INV-8 / LAND-8)."""
    fields: dict[str, Any] = {
        "status": status,
        "task_id": task_id,
        "failures": failures,
        "gate_sha256": gate_sha256,
    }
    if gate_sha256_at_begin is not None:
        fields["gate_sha256_at_begin"] = gate_sha256_at_begin
    if commit is not None:
        fields["commit"] = commit
    if elapsed_sec is not None:
        fields["elapsed_sec"] = elapsed_sec
    if checker_mode is not None:
        fields["checker_mode"] = checker_mode
    if review_fields:
        fields.update(review_fields)
    _record_land_event(work_dir, "land_finish", plan_path=plan_path, **fields)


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
    verify_script: Path | None = None,
    after_human_decision: bool = False,
) -> tuple[dict[str, Any], int]:
    """Run pre-flight, remember the next task and checkpoint, and record land_begin (LAND-2/8)."""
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

    cfg_mode, api_key, cfg_err = _resolve_land_checker_config(work_dir, verify_script)
    if cfg_err is not None:
        return {
            "status": "ERROR",
            "error": cfg_err,
            "gate_sha256": gate_sha,
        }, 2
    effective_checker_mode = "lite" if (not api_key and cfg_mode == "optional") else "full"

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
            "checker_mode": effective_checker_mode,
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
        "failure_kinds": [],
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
        "checker_mode": effective_checker_mode,
        "gate_sha256": gate_sha,
    }, 0


def _halt_land(
    work_dir: Path,
    state: dict[str, Any],
    *,
    reason: str,
    rollback: bool,
    extra: dict[str, Any],
    plan_path: Path | None,
    spec_path: Path | None,
    verify_script: Path | None,
    gate_sha256: str,
    review_fields: dict[str, Any] | None = None,
    checker_mode: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Optionally quarantine work via rollback-step, mark state halted, and return exit 5."""
    rb_info: dict[str, Any] | None = None
    task_id = str(state["task_id"])
    checkpoint = str(state["checkpoint"])
    if rollback:
        rb_proc = _run_auto_dev(
            work_dir,
            ["rollback-step", "--checkpoint", checkpoint, "--task-id", task_id, "--reason", reason],
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
        )
        rb_info = {
            "exit": rb_proc.returncode,
            "output": _tail(rb_proc.stdout + rb_proc.stderr, 20),
        }

    failures = int(state.get("failures", 0))
    state["halted"] = reason
    save_land_state(work_dir, state)
    _record_land_finish_event(
        work_dir,
        plan_path=plan_path,
        status="HALTED",
        task_id=task_id,
        failures=failures,
        gate_sha256=gate_sha256,
        gate_sha256_at_begin=state.get("gate_sha256"),
        review_fields=review_fields,
        checker_mode=checker_mode,
    )
    return {
        "status": "HALTED",
        "task_id": task_id,
        "reason": reason,
        "failures": failures,
        "rollback": rb_info,
        "gate_sha256": gate_sha256,
        **extra,
    }, 5


def _make_land_review_dir(work_dir: Path, task_id: str, attempt: int) -> Path:
    """Create a unique review directory under .dev/checker/land/."""
    land_root = work_dir / ".dev" / "checker" / "land"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    suffix = f"_r{attempt}" if attempt > 1 else ""
    candidate = land_root / f"task{task_id}_{stamp}{suffix}"
    if candidate.exists():
        candidate = land_root / f"task{task_id}_{stamp}_{time.time_ns()}{suffix}"
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _read_usage_info(out_file: Path) -> tuple[str, dict[str, Any], dict[str, int | None]]:
    """Read Checker sidecar .usage.json if present and return (provenance, usage_dict, tokens)."""
    usage_path = out_file.with_name(f"{out_file.name}.usage.json")
    if not usage_path.is_file():
        return "ABSENT", {}, {"input": None, "output": None}
    try:
        raw = json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "ABSENT", {}, {"input": None, "output": None}
    if not isinstance(raw, dict):
        return "ABSENT", {}, {"input": None, "output": None}
    tokens = {
        "input": raw.get("input_tokens"),
        "output": raw.get("output_tokens"),
    }
    return "VERIFIED", raw, tokens


def _has_checker_undecided_marker(stderr_text: str) -> bool:
    """Return True when record-review emitted a CHECKER_UNDECIDED: marker line (LAND-4)."""
    return any(line.startswith("CHECKER_UNDECIDED:") for line in stderr_text.splitlines())


def _run_review_stage(
    work_dir: Path,
    state: dict[str, Any],
    *,
    api_key: str,
    maker_model: str,
    checker_model: str,
    maker_family: str | None,
    checker_family: str | None,
    plan_path: Path | None,
    spec_path: Path | None,
    verify_script: Path | None,
) -> dict[str, Any]:
    """Run review-input, Checker, and record-review (retrying once only for undecided output)."""
    task_id = str(state["task_id"])
    title = str(state.get("title", ""))

    for attempt in (1, 2):
        rdir = _make_land_review_dir(work_dir, task_id, attempt)
        ri_proc = _run_auto_dev(
            work_dir,
            ["review-input", "--task-id", task_id, "--out-dir", str(rdir)],
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
        )
        if ri_proc.returncode != 0:
            return {
                "outcome": "ERROR",
                "error": f"review-input failed: {_tail(ri_proc.stdout + ri_proc.stderr, 15)}",
            }

        extra_files: list[Path] = []
        red_first_path = rdir / "red_first.json"
        if red_first_path.is_file():
            extra_files.append(red_first_path)
        invariants_path = rdir / "invariants.md"
        if invariants_path.is_file():
            extra_files.append(invariants_path)
        refactor_path = rdir / "refactor.json"
        if title.startswith("Refactor:") and refactor_path.is_file():
            extra_files.append(refactor_path)

        out_file = rdir / "checker_output.txt"
        try:
            checker_rc = run_checker(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=extra_files,
                model=checker_model,
                repo_dir=work_dir,
                client_name="auto-dev land finish",
                api_key=api_key,
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "outcome": "ERROR",
                "error": f"checker client failed: {exc}",
            }
        if checker_rc != 0 or not out_file.is_file():
            return {
                "outcome": "ERROR",
                "error": f"checker client failed with exit code {checker_rc}",
            }

        checker_text = out_file.read_text(encoding="utf-8", errors="replace")
        rr_args = [
            "record-review",
            "--task-id",
            task_id,
            "--checker-output",
            str(out_file),
            "--diff-file",
            str(rdir / "diff.patch"),
            "--spec-file",
            str(rdir / "spec_excerpt.md"),
            "--maker-model",
            maker_model,
            "--checker-model",
            checker_model,
            "--reason",
            "auto-dev land finish",
        ]
        if maker_family:
            rr_args.extend(["--maker-family", maker_family])
        if checker_family:
            rr_args.extend(["--checker-family", checker_family])

        rr_proc = _run_auto_dev(
            work_dir,
            rr_args,
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
        )
        rr_text = rr_proc.stdout + rr_proc.stderr
        decision = parse_checker_decision(checker_text)
        if rr_proc.returncode == 0 and decision in ("APPROVE", "REJECT"):
            provenance, usage, tokens = _read_usage_info(out_file)
            notes, note_confirmations = split_checker_notes(checker_text)
            review_info: dict[str, Any] = {
                "decision": decision,
                "checker_model": usage.get("response_model") or checker_model,
                "provenance": provenance,
                "tokens": tokens,
                "notes": notes,
                "note_confirmations": note_confirmations,
                "checker_output_dir": str(rdir),
            }
            return {
                "outcome": "DECIDED",
                "decision": decision,
                "checker_text": checker_text,
                "rr_text": rr_text,
                "provenance": provenance,
                "tokens": tokens,
                "notes": notes,
                "note_confirmations": note_confirmations,
                "review_info": review_info,
            }

        is_undecided = rr_proc.returncode == 4 and _has_checker_undecided_marker(rr_proc.stderr)
        if is_undecided and attempt == 1:
            continue

        return {
            "outcome": "HALT",
            "reason": "checker review could not be recorded",
            "extra": {
                "record_review_output": _tail(rr_text, 15),
                "checker_output_dir": str(rdir),
            },
        }

    raise AssertionError("unreachable: review loop always returns on attempt 2")


def land_finish(
    work_dir: Path,
    *,
    maker_model: str,
    checker_model: str = DEFAULT_CHECKER_MODEL,
    maker_family: str | None = None,
    checker_family: str | None = None,
    plan_path: Path | None = None,
    spec_path: Path | None = None,
    verify_script: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Run verify-step, Checker review, record-review, and commit-step (LAND-3)."""
    gate_sha = compute_gate_sha256()
    if _is_team_worktree(work_dir):
        return {
            "status": "NOT_SUPPORTED",
            "detail": "Team worktree is not supported by auto-dev land",
            "gate_sha256": gate_sha,
        }, 2

    try:
        state = load_land_state(work_dir)
    except LandStateError as exc:
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="ERROR",
            task_id=None,
            failures=0,
            gate_sha256=gate_sha,
        )
        return {"status": "ERROR", "error": str(exc), "gate_sha256": gate_sha}, 2

    if state is None or not state.get("task_id"):
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="NO_TASK",
            task_id=None,
            failures=0,
            gate_sha256=gate_sha,
        )
        return {
            "status": "NO_TASK",
            "error": "No remembered task in progress; run `auto-dev land begin` first",
            "gate_sha256": gate_sha,
        }, 2

    task_id = str(state["task_id"])
    failures = int(state.get("failures", 0))
    gate_sha_at_begin = state.get("gate_sha256")
    if state.get("halted"):
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="HALTED",
            task_id=task_id,
            failures=failures,
            gate_sha256=gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
        )
        return {
            "status": "HALTED",
            "task_id": task_id,
            "reason": state["halted"],
            "failures": failures,
            "gate_sha256": gate_sha,
        }, 5

    cfg_mode, api_key, cfg_err = _resolve_land_checker_config(work_dir, verify_script)
    if cfg_err is not None:
        return {"status": "ERROR", "error": cfg_err, "gate_sha256": gate_sha}, 2
    if not api_key and cfg_mode != "optional":
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="NO_API_KEY",
            task_id=task_id,
            failures=failures,
            gate_sha256=gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
        )
        return {
            "status": "NO_API_KEY",
            "error": "ANTHROPIC_API_KEY is not set in environment, ~/.config/auto-developer/.env, or .env",
            "gate_sha256": gate_sha,
        }, 2

    use_lite = (not api_key) and (cfg_mode == "optional")
    effective_mode = "lite" if use_lite else "full"

    t0 = time.time()
    checkpoint = str(state["checkpoint"])

    # 1. verify-step
    try:
        v_proc = _run_auto_dev(
            work_dir,
            ["verify-step", "--checkpoint", checkpoint, "--task-id", task_id],
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
            timeout=1800,
        )
        v_code = v_proc.returncode
        v_text = v_proc.stdout + v_proc.stderr
    except subprocess.TimeoutExpired:
        v_code = 124
        v_text = "verify-step timed out after 1800s"

    if v_code != 0:
        failures, failure_kinds = _record_failure_kind(state, "verify")
        save_land_state(work_dir, state)
        if "INV4_FAIL_FAST" in v_text:
            return _halt_land(
                work_dir,
                state,
                reason="INV4_FAIL_FAST",
                rollback=True,
                extra={"verify_output": _tail(v_text)},
                plan_path=plan_path,
                spec_path=spec_path,
                verify_script=verify_script,
                gate_sha256=gate_sha,
                checker_mode=effective_mode,
            )
        if failures >= MAX_LAND_FAILURES:
            return _halt_land(
                work_dir,
                state,
                reason=f"failed twice: {', '.join(failure_kinds)}",
                rollback=True,
                extra={"verify_output": _tail(v_text)},
                plan_path=plan_path,
                spec_path=spec_path,
                verify_script=verify_script,
                gate_sha256=gate_sha,
                checker_mode=effective_mode,
            )
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="VERIFY_FAILED",
            task_id=task_id,
            failures=failures,
            gate_sha256=gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
            checker_mode=effective_mode,
        )
        return {
            "status": "VERIFY_FAILED",
            "task_id": task_id,
            "failures": failures,
            "verify_output": _tail(v_text),
            "gate_sha256": gate_sha,
        }, 10

    if use_lite:
        lite_commit_args = [
            "commit-step",
            "--task-id",
            task_id,
            "--checkpoint",
            checkpoint,
            "--maker-model",
            maker_model,
            "--checker-mode",
            "lite",
            "--checker-reason",
            "auto-dev land finish (lite mode)",
        ]
        if maker_family:
            lite_commit_args.extend(["--maker-family", maker_family])
        c_proc = _run_auto_dev(
            work_dir,
            lite_commit_args,
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
        )
        c_text = c_proc.stdout + c_proc.stderr
        if c_proc.returncode != 0:
            return _halt_land(
                work_dir,
                state,
                reason="commit-step refused",
                rollback=False,
                extra={"commit_output": _tail(c_text, 15)},
                plan_path=plan_path,
                spec_path=spec_path,
                verify_script=verify_script,
                gate_sha256=gate_sha,
                checker_mode="lite",
            )
        commit_sha = next(
            (line.split(": ", 1)[1].strip() for line in c_text.splitlines() if line.startswith("COMMITTED: ")),
            None,
        )
        save_land_state(work_dir, None)
        finish_gate_sha = compute_gate_sha256()
        elapsed_sec = round(time.time() - t0, 2)
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="COMMITTED",
            task_id=task_id,
            failures=failures,
            gate_sha256=finish_gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
            commit=commit_sha,
            elapsed_sec=elapsed_sec,
            checker_mode="lite",
            review_fields={"decision": "SKIPPED", "provenance": "NONE"},
        )
        return {
            "status": "COMMITTED",
            "task_id": task_id,
            "title": state.get("title"),
            "commit": commit_sha,
            "checker_mode": "lite",
            "decision": "SKIPPED",
            "provenance": "NONE",
            "tokens": {"input": None, "output": None},
            "notes": [],
            "elapsed_sec": elapsed_sec,
            "gate_sha256": finish_gate_sha,
            "gate_sha256_at_begin": gate_sha_at_begin,
        }, 0

    assert api_key is not None

    # 2-3. review-input -> Checker -> record-review
    review_res = _run_review_stage(
        work_dir,
        state,
        api_key=api_key,
        maker_model=maker_model,
        checker_model=checker_model,
        maker_family=maker_family,
        checker_family=checker_family,
        plan_path=plan_path,
        spec_path=spec_path,
        verify_script=verify_script,
    )
    if review_res["outcome"] == "ERROR":
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="ERROR",
            task_id=task_id,
            failures=failures,
            gate_sha256=gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
        )
        return {
            "status": "ERROR",
            "task_id": task_id,
            "error": review_res["error"],
            "gate_sha256": gate_sha,
        }, 1
    if review_res["outcome"] == "HALT":
        return _halt_land(
            work_dir,
            state,
            reason=review_res["reason"],
            rollback=False,
            extra=review_res["extra"],
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
            gate_sha256=gate_sha,
        )

    decision = review_res["decision"]
    checker_text = review_res["checker_text"]
    rr_text = review_res["rr_text"]
    notes = review_res["notes"]
    review_info = review_res["review_info"]
    review_event_fields = _safe_build_review_event_fields(review_info)

    # 4. REJECT
    if decision == "REJECT":
        failures, failure_kinds = _record_failure_kind(state, "reject")
        save_land_state(work_dir, state)
        reproduction = [line for line in rr_text.splitlines() if line.startswith("REPRODUCTION:")]
        if failures >= MAX_LAND_FAILURES:
            return _halt_land(
                work_dir,
                state,
                reason=f"failed twice: {', '.join(failure_kinds)}",
                rollback=True,
                extra={
                    "review": review_info,
                    "checker_output": checker_text,
                    "notes": notes,
                    "reproduction": reproduction,
                },
                plan_path=plan_path,
                spec_path=spec_path,
                verify_script=verify_script,
                gate_sha256=gate_sha,
                review_fields=review_event_fields,
            )
        elapsed_sec = round(time.time() - t0, 2)
        _record_land_finish_event(
            work_dir,
            plan_path=plan_path,
            status="REJECTED",
            task_id=task_id,
            failures=failures,
            gate_sha256=gate_sha,
            gate_sha256_at_begin=gate_sha_at_begin,
            elapsed_sec=elapsed_sec,
            review_fields=review_event_fields,
        )
        return {
            "status": "REJECTED",
            "task_id": task_id,
            "failures": failures,
            "review": review_info,
            "checker_output": checker_text,
            "notes": notes,
            "reproduction": reproduction,
            "gate_sha256": gate_sha,
        }, 11

    # 5. APPROVE -> commit-step
    commit_args = [
        "commit-step",
        "--task-id",
        task_id,
        "--checkpoint",
        checkpoint,
        "--maker-model",
        maker_model,
        "--checker-model",
        checker_model,
        "--checker-decision",
        "APPROVE",
        "--checker-reason",
        "auto-dev land finish",
    ]
    if maker_family:
        commit_args.extend(["--maker-family", maker_family])
    if checker_family:
        commit_args.extend(["--checker-family", checker_family])

    c_proc = _run_auto_dev(
        work_dir,
        commit_args,
        plan_path=plan_path,
        spec_path=spec_path,
        verify_script=verify_script,
    )
    c_text = c_proc.stdout + c_proc.stderr
    if c_proc.returncode != 0:
        return _halt_land(
            work_dir,
            state,
            reason="commit-step refused",
            rollback=False,
            extra={"commit_output": _tail(c_text, 15), "review": review_info},
            plan_path=plan_path,
            spec_path=spec_path,
            verify_script=verify_script,
            gate_sha256=gate_sha,
            review_fields=review_event_fields,
        )

    commit_sha = next(
        (line.split(": ", 1)[1].strip() for line in c_text.splitlines() if line.startswith("COMMITTED: ")),
        None,
    )
    save_land_state(work_dir, None)
    finish_gate_sha = compute_gate_sha256()
    elapsed_sec = round(time.time() - t0, 2)
    _record_land_finish_event(
        work_dir,
        plan_path=plan_path,
        status="COMMITTED",
        task_id=task_id,
        failures=failures,
        gate_sha256=finish_gate_sha,
        gate_sha256_at_begin=gate_sha_at_begin,
        commit=commit_sha,
        elapsed_sec=elapsed_sec,
        review_fields=review_event_fields,
        checker_mode="full",
    )
    return {
        "status": "COMMITTED",
        "task_id": task_id,
        "title": state.get("title"),
        "commit": commit_sha,
        "checker_mode": "full",
        "decision": decision,
        "provenance": review_res["provenance"],
        "tokens": review_res["tokens"],
        "notes": notes,
        "review": review_info,
        "elapsed_sec": elapsed_sec,
        "gate_sha256": finish_gate_sha,
        "gate_sha256_at_begin": gate_sha_at_begin,
    }, 0
