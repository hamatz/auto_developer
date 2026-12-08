"""Tests for LAND-5: broken teams.json handling and failure_kinds halt reasons."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

from auto_developer.land import land_begin, land_finish, load_land_state
from auto_developer.manifest import ManifestValidationError

REPO_ROOT = Path(__file__).resolve().parent.parent
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_root = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing}" if existing else src_root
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
    branch: str = "main",
    teams_json_content: str | None = None,
    verify_exit: int = 0,
) -> str:
    _git(repo_dir, "init", "-b", branch)
    _git(repo_dir, "config", "user.name", "Tester")
    _git(repo_dir, "config", "user.email", "tester@example.com")
    (repo_dir / "SPEC.md").write_text(
        "# SPEC\n\n### 5.1 Phase 1\n- [ ] **APP-1**: ok() returns True.\n",
        encoding="utf-8",
    )
    (repo_dir / "PLAN.md").write_text(
        "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n\n## ステップ\n- [ ] 1. Add ok() (APP-1)\n",
        encoding="utf-8",
    )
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
    if teams_json_content is not None:
        (repo_dir / "teams.json").write_text(teams_json_content, encoding="utf-8")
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
    client_name: str,
) -> None:
    usage = {
        "model": "claude-sonnet-5-5",
        "input_tokens": 50,
        "output_tokens": 20,
        "request_model": request_model,
        "response_model": "claude-sonnet-5-5",
        "response_id": "msg_land5",
        "stop_reason": "end_turn",
        "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(),
        "diff_sha256": hashlib.sha256(diff_file.read_bytes()).hexdigest(),
        "extra_files": [
            {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in (extra_files or ())
        ],
        "output_sha256": hashlib.sha256(out_file.read_bytes()).hexdigest(),
        "client": client_name,
    }
    out_file.with_name(f"{out_file.name}.usage.json").write_text(
        json.dumps(usage, indent=2) + "\n",
        encoding="utf-8",
    )


def _reject_checker(**kwargs: Any) -> int:
    out_file: Path = kwargs["out_file"]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("Defect.\nDECISION: REJECT\n", encoding="utf-8")
    _write_usage_for(
        spec_file=kwargs["spec_file"],
        diff_file=kwargs["diff_file"],
        out_file=out_file,
        extra_files=kwargs.get("extra_files"),
        request_model=kwargs["model"],
        client_name=kwargs["client_name"],
    )
    return 0


class TestLand5Details(unittest.TestCase):
    def test_broken_teams_json_not_treated_as_team_worktree(self) -> None:
        for label, bad_teams in (
            ("invalid_json", "{not valid json"),
            ("incomplete_schema", json.dumps({"version": 1})),
        ):
            with (
                self.subTest(case=label),
                tempfile.TemporaryDirectory() as tmp_dir,
            ):
                repo = Path(tmp_dir)
                _init_repo(repo, branch="main", teams_json_content=bad_teams)
                with patch(
                    "auto_developer.land.resolve_team_context",
                    side_effect=ManifestValidationError("broken teams.json"),
                ):
                    begun, rc_b = land_begin(repo)
                    self.assertEqual(rc_b, 0, begun)
                    self.assertEqual(begun["status"], "BEGUN")

                    fake_home = repo / "_empty_home"
                    fake_home.mkdir()
                    env_no_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
                    with patch.dict(
                        os.environ, {**env_no_key, "HOME": str(fake_home)}, clear=True
                    ):
                        fin, rc_f = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                    self.assertNotEqual(fin["status"], "NOT_SUPPORTED")
                    self.assertEqual(rc_f, 2)
                    self.assertEqual(fin["status"], "NO_API_KEY")

    def test_team_branch_with_broken_teams_json_still_not_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo, branch="team/core", teams_json_content="{broken")
            begun, rc_b = land_begin(repo)
            self.assertEqual(rc_b, 2)
            self.assertEqual(begun["status"], "NOT_SUPPORTED")

            fin, rc_f = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc_f, 2)
            self.assertEqual(fin["status"], "NOT_SUPPORTED")

    def test_failure_kinds_and_failed_twice_reasons(self) -> None:
        for first_kind, second_kind in (
            ("verify", "verify"),
            ("verify", "reject"),
            ("reject", "verify"),
            ("reject", "reject"),
        ):
            with (
                self.subTest(seq=(first_kind, second_kind)),
                tempfile.TemporaryDirectory() as tmp_dir,
            ):
                repo = Path(tmp_dir)
                _init_repo(repo, verify_exit=1 if first_kind == "verify" else 0)
                begun, rc_b = land_begin(repo)
                self.assertEqual(rc_b, 0, begun)
                st0 = load_land_state(repo)
                assert st0 is not None
                self.assertEqual(st0["failure_kinds"], [])

                (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    patch("auto_developer.land.run_checker", side_effect=_reject_checker),
                ):
                    res1, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                expected_rc1 = 10 if first_kind == "verify" else 11
                self.assertEqual(rc1, expected_rc1, res1)
                st1 = load_land_state(repo)
                assert st1 is not None
                self.assertEqual(st1["failure_kinds"], [first_kind])

                if first_kind != second_kind:
                    (repo / "scripts" / "verify_local.sh").write_text(
                        f"#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit {1 if second_kind == 'verify' else 0}\n",
                        encoding="utf-8",
                    )
                    _git(repo, "add", "scripts/verify_local.sh")
                    _git(repo, "commit", "-m", "switch verify exit")
                    st1["checkpoint"] = _git(repo, "rev-parse", "HEAD").stdout.strip()
                    from auto_developer.land import save_land_state

                    save_land_state(repo, st1)
                    (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    patch("auto_developer.land.run_checker", side_effect=_reject_checker),
                ):
                    res2, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                self.assertEqual(rc2, 5, res2)
                self.assertEqual(res2["status"], "HALTED")
                self.assertEqual(
                    res2["reason"], f"failed twice: {first_kind}, {second_kind}"
                )
                self.assertIsNotNone(res2["rollback"])
                st2 = load_land_state(repo)
                assert st2 is not None
                self.assertEqual(st2["failure_kinds"], [first_kind, second_kind])

    def test_inv4_fail_fast_reason_preserved_even_on_second_failure(self) -> None:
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
                res, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
            self.assertEqual(rc, 5)
            self.assertEqual(res["reason"], "INV4_FAIL_FAST")
            self.assertIsNotNone(res["rollback"])


if __name__ == "__main__":
    unittest.main()
