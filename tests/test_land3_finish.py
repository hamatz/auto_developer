"""Acceptance and unit tests for LAND-3: `auto-dev land finish`."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

from auto_developer.cli import main as cli_main
from auto_developer.land import (
    compute_gate_sha256,
    land_begin,
    land_finish,
    load_land_state,
    resolve_land_api_key,
    resolve_land_state_path,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_root = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing}" if existing else src_root
    if extra:
        env.update(extra)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(
    repo_dir: Path,
    *,
    plan_text: str = "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n\n## ステップ\n- [ ] 1. Add ok() (APP-1)\n",
    include_invariants: bool = True,
    verify_exit: int = 0,
) -> str:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Tester")
    _git(repo_dir, "config", "user.email", "tester@example.com")
    inv_section = "## 3. 不変条件\n- INV-1: ok\n\n" if include_invariants else ""
    (repo_dir / "SPEC.md").write_text(
        f"# SPEC\n\n{inv_section}### 5.1 Phase 1\n- [ ] **APP-1**: ok() returns True.\n",
        encoding="utf-8",
    )
    (repo_dir / "PLAN.md").write_text(plan_text, encoding="utf-8")
    (repo_dir / ".gitignore").write_text(".dev/\n", encoding="utf-8")
    scripts_dir = repo_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    verify_script = scripts_dir / "verify_local.sh"
    verify_script.write_text(
        f"#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit {verify_exit}\n",
        encoding="utf-8",
    )
    verify_script.chmod(0o755)
    (repo_dir / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "init")
    return _git(repo_dir, "rev-parse", "HEAD").stdout.strip()


def _write_usage_for(
    *,
    spec_file: Path,
    diff_file: Path,
    out_file: Path,
    extra_files: Sequence[Path] | None,
    request_model: str,
    response_model: str | None,
    client_name: str,
    bad_output_sha: bool = False,
) -> None:
    out_bytes = out_file.read_bytes()
    usage = {
        "model": response_model or request_model,
        "input_tokens": 120,
        "output_tokens": 35,
        "request_model": request_model,
        "response_model": response_model,
        "response_id": "msg_fake_001",
        "stop_reason": "end_turn",
        "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(),
        "diff_sha256": hashlib.sha256(diff_file.read_bytes()).hexdigest(),
        "extra_files": [
            {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in (extra_files or ())
        ],
        "output_sha256": "0" * 64 if bad_output_sha else hashlib.sha256(out_bytes).hexdigest(),
        "client": client_name,
    }
    out_file.with_name(f"{out_file.name}.usage.json").write_text(
        json.dumps(usage, indent=2) + "\n",
        encoding="utf-8",
    )


def _read_events(repo_dir: Path) -> list[dict[str, Any]]:
    events_path = repo_dir / ".git" / "nightly_evidence" / "events.jsonl"
    if not events_path.is_file():
        return []
    return [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestLand3Finish(unittest.TestCase):
    def test_prechecks_no_task_halted_and_no_api_key_run_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            fake_home = base / "home"
            fake_home.mkdir()
            head = _init_repo(repo)

            clean_env = {
                k: v
                for k, v in _clean_env({"HOME": str(fake_home)}).items()
                if k != "ANTHROPIC_API_KEY"
            }

            # 1. No remembered task -> exit 2
            no_task_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "auto_developer",
                    "--work-dir",
                    str(repo),
                    "land",
                    "finish",
                    "--maker-model",
                    MAKER,
                ],
                cwd=repo,
                env=clean_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(no_task_proc.returncode, 2)
            self.assertEqual(json.loads(no_task_proc.stdout)["status"], "NO_TASK")

            # 2. Begin then finish with no API key anywhere -> NO_API_KEY, exit 2
            begin_proc = subprocess.run(
                [sys.executable, "-m", "auto_developer", "--work-dir", str(repo), "land", "begin"],
                cwd=repo,
                env=clean_env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(begin_proc.stdout)["status"], "BEGUN")

            no_key_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "auto_developer",
                    "--work-dir",
                    str(repo),
                    "land",
                    "finish",
                    "--maker-model",
                    MAKER,
                ],
                cwd=repo,
                env=clean_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(no_key_proc.returncode, 2)
            self.assertEqual(json.loads(no_key_proc.stdout)["status"], "NO_API_KEY")
            # Confirm verify-step did not run
            self.assertFalse((repo / ".git" / "nightly_evidence" / "verify_logs").exists())

            # 3. Halted state -> HALTED, exit 5
            state_path = resolve_land_state_path(repo)
            assert state_path is not None
            state_path.write_text(
                json.dumps(
                    {
                        "task_id": "1",
                        "title": "1. Add ok() (APP-1)",
                        "checkpoint": head,
                        "failures": 2,
                        "halted": "previous failure",
                    }
                ),
                encoding="utf-8",
            )
            halted_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "auto_developer",
                    "--work-dir",
                    str(repo),
                    "land",
                    "finish",
                    "--maker-model",
                    MAKER,
                ],
                cwd=repo,
                env={**clean_env, "ANTHROPIC_API_KEY": "sk-ant-test"},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(halted_proc.returncode, 5)
            self.assertEqual(json.loads(halted_proc.stdout)["status"], "HALTED")
            events = [e for e in _read_events(repo) if e.get("event") == "land_finish"]
            self.assertEqual([e["status"] for e in events], ["NO_TASK", "NO_API_KEY", "HALTED"])

    def test_resolve_land_api_key_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            fake_home = base / "home"
            user_cfg = fake_home / ".config" / "auto-developer"
            user_cfg.mkdir(parents=True)
            repo = base / "repo"
            repo.mkdir()
            (repo / ".env").write_text("ANTHROPIC_API_KEY=sk-repo\n", encoding="utf-8")

            env_no_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
            with (
                patch.dict(os.environ, {**env_no_key, "HOME": str(fake_home)}, clear=True),
            ):
                self.assertEqual(resolve_land_api_key(repo), "sk-repo")
                (user_cfg / ".env").write_text("ANTHROPIC_API_KEY='sk-user'\n", encoding="utf-8")
                self.assertEqual(resolve_land_api_key(repo), "sk-user")

            with patch.dict(
                os.environ,
                {**env_no_key, "HOME": str(fake_home), "ANTHROPIC_API_KEY": "sk-env"},
                clear=True,
            ):
                self.assertEqual(resolve_land_api_key(repo), "sk-env")

    def test_finish_happy_path_commits_records_provenance_notes_and_clears_state(self) -> None:
        for include_invariants in (True, False):
            with (
                self.subTest(include_invariants=include_invariants),
                tempfile.TemporaryDirectory() as tmp_dir,
            ):
                repo = Path(tmp_dir)
                _init_repo(repo, include_invariants=include_invariants)
                begun, rc_b = land_begin(repo)
                self.assertEqual(rc_b, 0)
                self.assertEqual(begun["status"], "BEGUN")

                (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
                captured_calls: list[dict[str, Any]] = []

                def fake_run_checker(
                    _calls: list[dict[str, Any]] = captured_calls, **kwargs: Any
                ) -> int:
                    _calls.append(kwargs)
                    out_file: Path = kwargs["out_file"]
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    out_file.write_text(
                        "NOTE: minor style note\nDECISION: APPROVE\n",
                        encoding="utf-8",
                    )
                    _write_usage_for(
                        spec_file=kwargs["spec_file"],
                        diff_file=kwargs["diff_file"],
                        out_file=out_file,
                        extra_files=kwargs.get("extra_files"),
                        request_model=kwargs["model"],
                        response_model="claude-sonnet-5-5-20260101",
                        client_name=kwargs["client_name"],
                    )
                    return 0

                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    patch("auto_developer.land.run_checker", side_effect=fake_run_checker),
                ):
                    payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

                self.assertEqual(rc, 0, payload)
                self.assertEqual(payload["status"], "COMMITTED")
                self.assertEqual(payload["decision"], "APPROVE")
                self.assertEqual(payload["provenance"], "VERIFIED")
                self.assertEqual(payload["tokens"], {"input": 120, "output": 35})
                self.assertEqual(payload["notes"], ["minor style note"])
                self.assertEqual(payload["gate_sha256"], compute_gate_sha256())
                self.assertEqual(payload["gate_sha256_at_begin"], begun["gate_sha256"])
                self.assertIsInstance(payload["elapsed_sec"], float)
                self.assertTrue(payload["commit"])
                self.assertIsNone(load_land_state(repo))
                self.assertIn("- [x] 1.", (repo / "PLAN.md").read_text(encoding="utf-8"))

                self.assertEqual(len(captured_calls), 1)
                self.assertEqual(captured_calls[0]["client_name"], "auto-dev land finish")
                extra_names = [p.name for p in captured_calls[0]["extra_files"]]
                self.assertIn("red_first.json", extra_names)
                if include_invariants:
                    self.assertIn("invariants.md", extra_names)
                else:
                    self.assertNotIn("invariants.md", extra_names)

                events = [e for e in _read_events(repo) if e.get("event") == "land_finish"]
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["status"], "COMMITTED")
                self.assertEqual(events[0]["commit"], payload["commit"])

    def test_finish_refactor_task_passes_refactor_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(
                repo,
                plan_text="# PLAN\n\n## ステップ\n- [ ] 1. Refactor: rename helper (APP-1)\n",
            )
            _, rc_b = land_begin(repo)
            self.assertEqual(rc_b, 0)
            (repo / "app.py").write_text("def ok():\n    return False\n\ndef helper():\n    return 1\n", encoding="utf-8")

            captured_extras: list[str] = []

            def fake_run_checker(**kwargs: Any) -> int:
                captured_extras.extend(p.name for p in kwargs.get("extra_files", []))
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=fake_run_checker),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 0, payload)
            self.assertIn("refactor.json", captured_extras)

    def test_finish_verify_failure_once_then_commit_and_twice_halts_with_rollback(self) -> None:
        # 1st verify failure -> fix app.py -> COMMITTED
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            (repo / "scripts" / "verify_local.sh").write_text(
                f'#!/usr/bin/env bash\n# auto-dev: red-first=off\n"{sys.executable}" -c "import app; assert app.ok()"\n',
                encoding="utf-8",
            )
            _git(repo, "add", "scripts/verify_local.sh")
            _git(repo, "commit", "-m", "check app.ok")
            land_begin(repo)

            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False):
                first, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc1, 10)
            self.assertEqual(first["status"], "VERIFY_FAILED")
            self.assertEqual(first["failures"], 1)

            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            def approve_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=approve_checker),
            ):
                ok, rc_ok = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc_ok, 0, ok)
            self.assertEqual(ok["status"], "COMMITTED")

        # 2nd verify failure -> HALTED + rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo, verify_exit=1)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False):
                _, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                second, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc1, 10)
            self.assertEqual(rc2, 5)
            self.assertEqual(second["status"], "HALTED")
            self.assertIsNotNone(second["rollback"])
            self.assertEqual(_git(repo, "rev-parse", "HEAD").stdout.strip(), head)
            branches = _git(repo, "branch", "--list", "quarantine/*").stdout.strip()
            self.assertTrue(branches)

    def test_finish_inv4_fail_fast_from_verify_step_halts_with_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            events_path = repo / ".git" / "nightly_evidence" / "events.jsonl"
            for attempt in (1, 2):
                events_path.write_text(
                    events_path.read_text(encoding="utf-8")
                    + json.dumps(
                        {
                            "schema": 1,
                            "ts": 1700000000 + attempt,
                            "ts_ms": (1700000000 + attempt) * 1000,
                            "event": "verify_step",
                            "phase": "Phase 1",
                            "head": head,
                            "task_id": "1",
                            "checkpoint": head,
                            "result": "FAILED",
                            "exit_code": 1,
                            "attempt": attempt,
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )

            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False):
                halted, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc, 5)
            self.assertEqual(halted["status"], "HALTED")
            self.assertEqual(halted["reason"], "INV4_FAIL_FAST")
            self.assertIsNotNone(halted["rollback"])
            self.assertTrue(_git(repo, "branch", "--list", "quarantine/*").stdout.strip())

    def test_finish_reject_once_then_fix_and_commit_and_verify_plus_reject_halts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            decisions = iter(["NOTE: fix edge case\nDECISION: REJECT\n", "DECISION: APPROVE\n"])

            def fake_run_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(next(decisions), encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=fake_run_checker),
            ):
                rej, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                self.assertEqual(rc1, 11)
                self.assertEqual(rej["status"], "REJECTED")
                self.assertEqual(rej["failures"], 1)
                self.assertEqual(rej["notes"], ["fix edge case"])

                (repo / "app.py").write_text("def ok() -> bool:\n    return True\n", encoding="utf-8")
                ok, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                self.assertEqual(rc2, 0, ok)
                self.assertEqual(ok["status"], "COMMITTED")

        # Combined failure: verify fail once + reject once => HALTED + rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo, verify_exit=1)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False):
                _, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc1, 10)

            # Reset to clean commit with passing verify_local.sh while keeping failures=1 in state
            state = load_land_state(repo)
            assert state is not None
            (repo / "scripts" / "verify_local.sh").write_text(
                "#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit 0\n",
                encoding="utf-8",
            )
            _git(repo, "add", "scripts/verify_local.sh")
            _git(repo, "commit", "-m", "fix verify")
            state["checkpoint"] = _git(repo, "rev-parse", "HEAD").stdout.strip()
            resolve_land_state_path(repo).write_text(json.dumps(state), encoding="utf-8")  # type: ignore[union-attr]
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            def reject_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("Still broken.\nDECISION: REJECT\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=reject_checker),
            ):
                halted, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc2, 5)
            self.assertEqual(halted["status"], "HALTED")
            self.assertIsNotNone(halted["rollback"])

    def test_finish_undecided_retries_once_and_double_undecided_halts_without_rollback(self) -> None:
        # Undecided once -> retry once -> APPROVE succeeds without incrementing failures
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            outputs = iter(["Truncated output without decision", "Looks good.\nDECISION: APPROVE\n"])

            def fake_run_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(next(outputs), encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=fake_run_checker),
            ):
                ok, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc, 0, ok)
            self.assertEqual(ok["status"], "COMMITTED")

        # Undecided twice -> HALTED without rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            def always_undecided(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("No decision line here", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=always_undecided),
            ):
                halted, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc, 5)
            self.assertEqual(halted["status"], "HALTED")
            self.assertIsNone(halted["rollback"])

    def test_finish_provenance_mismatch_and_commit_refusal_halt_without_rollback(self) -> None:
        # Provenance mismatch does NOT retry and halts without rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            calls = 0

            def bad_provenance(**kwargs: Any) -> int:
                nonlocal calls
                calls += 1
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                    bad_output_sha=True,
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=bad_provenance),
            ):
                halted, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc, 5)
            self.assertEqual(halted["status"], "HALTED")
            self.assertIsNone(halted["rollback"])
            self.assertEqual(calls, 1)

        # Same-family maker/checker passes record-review and is refused by commit-step -> HALTED without rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            def approve_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model="claude-sonnet-5-5",
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=approve_checker),
            ):
                halted, rc = land_finish(
                    repo,
                    maker_model="claude-opus-5-5",
                    checker_model=CHECKER,
                )
            self.assertEqual(rc, 5)
            self.assertEqual(halted["status"], "HALTED")
            self.assertIsNone(halted["rollback"])
            self.assertEqual(halted["reason"], "commit-step refused")

    def test_finish_explicit_families_checker_error_and_inv8_event_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            # 1. Checker client error -> exit 1, no rollback, failures stays 0
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", return_value=1),
            ):
                err_payload, err_rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(err_rc, 1)
            self.assertEqual(err_payload["status"], "ERROR")
            st = load_land_state(repo)
            assert st is not None
            self.assertEqual(st["failures"], 0)

            # 2. Explicit custom model families + INV-8 event recording failure does not fail COMMITTED
            def approve_custom(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    response_model=None,
                    client_name=kwargs["client_name"],
                )
                return 0

            stdout_buf = io.StringIO()
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=approve_custom),
                patch("auto_developer.land.MetricsLog.record_event", side_effect=OSError("disk full")),
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                rc = cli_main(
                    [
                        "--work-dir",
                        str(repo),
                        "land",
                        "finish",
                        "--maker-model",
                        "custom-maker-v1",
                        "--maker-family",
                        "custom-a",
                        "--checker-model",
                        "custom-checker-v1",
                        "--checker-family",
                        "custom-b",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(stdout_buf.getvalue())
            self.assertEqual(payload["status"], "COMMITTED")


if __name__ == "__main__":
    unittest.main()
