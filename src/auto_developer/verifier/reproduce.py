"""REJECT の再現のコマンドの実行（GATE-26）。"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from auto_developer.verifier.candidate import CommitCheckoutError, RedTestVerifier

REPRODUCE_COMMAND_TIMEOUT_SEC = 120


REPRODUCE_MAX_COMMANDS = 3


REPRODUCE_OUTPUT_MAX_CHARS = 4000


def _run_reproduce_command_in_clone(
    verifier: RedTestVerifier,
    cmd_str: str,
    timeout_sec: int,
) -> dict[str, Any]:
    """GATE-26: 単一の REPRODUCE コマンドを一時クローン内で実行し、結果を辞書で返す。"""
    try:
        tmpdir_ctx = tempfile.TemporaryDirectory()
    except OSError as e:
        return {
            "command": cmd_str,
            "result": "UNAVAILABLE",
            "exit_code": None,
            "output": str(e)[-REPRODUCE_OUTPUT_MAX_CHARS:],
        }

    with tmpdir_ctx as tmpdir:
        clone_path = Path(tmpdir) / "isolated_repo"
        try:
            verifier._create_isolated_clone(clone_path, commit=None)
        except (OSError, subprocess.SubprocessError, shutil.Error, CommitCheckoutError) as e:
            return {
                "command": cmd_str,
                "result": "UNAVAILABLE",
                "exit_code": None,
                "output": str(e)[-REPRODUCE_OUTPUT_MAX_CHARS:],
            }

        clone_resolved = clone_path.resolve()
        env = dict(os.environ)
        src_path = str(clone_resolved / "src")
        repo_path = str(clone_resolved)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{src_path}{os.pathsep}{repo_path}{os.pathsep}{existing_pp}"
            if existing_pp
            else f"{src_path}{os.pathsep}{repo_path}"
        )

        before_snapshot = verifier._capture_repo_snapshot()
        pgid: int | None = None
        stdout = ""
        stderr = ""
        returncode = 1
        timed_out = False
        timeout_err = ""
        execution_err = ""

        try:
            proc = subprocess.Popen(
                cmd_str,
                shell=True,
                cwd=clone_resolved,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=bool(os.name == "posix"),
            )
            pgid = proc.pid
            try:
                stdout, stderr = proc.communicate(timeout=timeout_sec)
            except subprocess.TimeoutExpired as e:
                timed_out = True
                timeout_err = str(e)
                if pgid and os.name == "posix":
                    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                        os.killpg(pgid, signal.SIGKILL)
                with contextlib.suppress(Exception):
                    stdout, stderr = proc.communicate(timeout=5)
            except Exception as e:  # noqa: BLE001
                execution_err = str(e)
                if pgid and os.name == "posix":
                    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                        os.killpg(pgid, signal.SIGKILL)
            finally:
                if pgid and os.name == "posix":
                    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                        os.killpg(pgid, signal.SIGKILL)
            returncode = proc.returncode if proc.returncode is not None else 1
        except Exception as e:  # noqa: BLE001
            execution_err = str(e)

        after_snapshot = verifier._capture_repo_snapshot()
        tampered_changes = verifier._compare_repo_snapshots_with_changes(before_snapshot, after_snapshot)
        combined_output = (stdout + "\n" + stderr).strip()

        if tampered_changes:
            tampered_paths = [path for path, _kind in tampered_changes]
            msg = f"Original repository was modified during REPRODUCE execution. Modified paths: {tampered_paths}"
            return {
                "command": cmd_str,
                "result": "REPO_MODIFIED",
                "exit_code": returncode if not timed_out and not execution_err else 1,
                "output": msg[-REPRODUCE_OUTPUT_MAX_CHARS:],
            }
        if timed_out:
            return {
                "command": cmd_str,
                "result": "TIMEOUT",
                "exit_code": 124,
                "output": (combined_output or timeout_err)[-REPRODUCE_OUTPUT_MAX_CHARS:],
            }
        if execution_err:
            return {
                "command": cmd_str,
                "result": "UNAVAILABLE",
                "exit_code": None,
                "output": execution_err[-REPRODUCE_OUTPUT_MAX_CHARS:],
            }
        if returncode == 0:
            return {
                "command": cmd_str,
                "result": "UNPROVEN",
                "exit_code": 0,
                "output": combined_output[-REPRODUCE_OUTPUT_MAX_CHARS:],
            }
        return {
            "command": cmd_str,
            "result": "PROVEN",
            "exit_code": returncode,
            "output": combined_output[-REPRODUCE_OUTPUT_MAX_CHARS:],
        }


def verify_reproduce_commands(
    repo_dir: Path,
    commands: list[str],
    timeout_sec: int = REPRODUCE_COMMAND_TIMEOUT_SEC,
) -> list[dict[str, Any]]:
    """GATE-26: REJECT の REPRODUCE コマンドを先頭から最大3件まで一時クローン内で実行する。"""
    if not commands:
        return []
    verifier = RedTestVerifier(repo_dir=repo_dir)
    results: list[dict[str, Any]] = []
    for cmd_str in commands[:REPRODUCE_MAX_COMMANDS]:
        results.append(_run_reproduce_command_in_clone(verifier, cmd_str, timeout_sec))
    return results
