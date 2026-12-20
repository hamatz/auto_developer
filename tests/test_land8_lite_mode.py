"""Tests for LAND-8: Lite mode landing guarded by `# auto-dev: checker=optional`."""

from __future__ import annotations

import hashlib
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

from auto_developer.land import land_begin, land_finish
from auto_developer.verifier import parse_checker_mode_from_text, resolve_checker_mode

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env.pop("ANTHROPIC_API_KEY", None)
    env["HOME"] = str(home)
    env["GIT_AUTHOR_NAME"] = "Tester"
    env["GIT_AUTHOR_EMAIL"] = "tester@example.com"
    env["GIT_COMMITTER_NAME"] = "Tester"
    env["GIT_COMMITTER_EMAIL"] = "tester@example.com"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    if extra:
        env.update(extra)
    return env


def _git(cwd: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_env(home),
        capture_output=True,
        text=True,
        check=True,
    )


def _cli(cwd: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_env(home),
        capture_output=True,
        text=True,
        check=False,
    )


def _init_repo(
    repo_dir: Path,
    home: Path,
    *,
    checker_directive: str | None = None,
    verify_exit: int = 0,
) -> str:
    _git(repo_dir, home, "init", "-b", "main")
    (repo_dir / "SPEC.md").write_text(
        "# SPEC\n\n## 3. 不変条件\n- INV-1: ok\n\n### 5.1 Phase 1\n- [ ] **APP-1**: ok() returns True.\n",
        encoding="utf-8",
    )
    (repo_dir / "PLAN.md").write_text(
        "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n\n## ステップ\n- [ ] 1. Add ok() (APP-1)\n",
        encoding="utf-8",
    )
    (repo_dir / ".gitignore").write_text(".dev/\n", encoding="utf-8")
    scripts_dir = repo_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    directive_line = f"# auto-dev: checker={checker_directive}\n" if checker_directive is not None else ""
    verify_script = scripts_dir / "verify_local.sh"
    verify_script.write_text(
        f"#!/usr/bin/env bash\n# auto-dev: red-first=off\n{directive_line}exit {verify_exit}\n",
        encoding="utf-8",
    )
    verify_script.chmod(0o755)
    (repo_dir / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
    _git(repo_dir, home, "add", ".")
    _git(repo_dir, home, "commit", "-m", "init")
    return _git(repo_dir, home, "rev-parse", "HEAD").stdout.strip()


class TestLand8LiteMode(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.repo = self.base / "repo"
        self.home.mkdir()
        self.repo.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _read_events(self) -> list[dict[str, Any]]:
        path = self.repo / ".git" / "nightly_evidence" / "events.jsonl"
        if not path.is_file():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_resolve_checker_mode_variants(self) -> None:
        self.assertEqual(resolve_checker_mode(None), "required")
        self.assertEqual(parse_checker_mode_from_text("#!/bin/bash\nexit 0\n"), "required")
        self.assertEqual(
            parse_checker_mode_from_text("#!/bin/bash\n# auto-dev: checker=optional\n"),
            "optional",
        )
        self.assertEqual(
            parse_checker_mode_from_text("#!/bin/bash\n# auto-dev: checker=required\n"),
            "required",
        )
        with self.assertRaises(ValueError):
            parse_checker_mode_from_text("#!/bin/bash\n# auto-dev: checker=bogus\n")

    def test_commit_step_full_without_checker_model_returns_2(self) -> None:
        cp = _init_repo(self.repo, self.home, checker_directive="optional")
        res = _cli(
            self.repo,
            self.home,
            "commit-step",
            "--task-id",
            "1",
            "--checkpoint",
            cp,
            "--maker-model",
            MAKER,
        )
        self.assertEqual(res.returncode, 2, msg=res.stdout + res.stderr)

    def test_commit_step_lite_rejections(self) -> None:
        # 1. Missing checker=optional in checkpoint
        cp = _init_repo(self.repo, self.home, checker_directive=None)
        (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
        v = _cli(self.repo, self.home, "verify-step", "--checkpoint", cp, "--task-id", "1")
        self.assertEqual(v.returncode, 0, msg=v.stdout + v.stderr)
        c1 = _cli(
            self.repo,
            self.home,
            "commit-step",
            "--task-id",
            "1",
            "--checkpoint",
            cp,
            "--maker-model",
            MAKER,
            "--checker-mode",
            "lite",
        )
        self.assertEqual(c1.returncode, 4, msg=c1.stdout + c1.stderr)
        self.assertIn("CHECKER_POLICY_VIOLATION:", c1.stderr)

        # 2. Tampering working tree only (checkpoint still required)
        verify_path = self.repo / "scripts" / "verify_local.sh"
        verify_path.write_text(
            "#!/usr/bin/env bash\n# auto-dev: red-first=off\n# auto-dev: checker=optional\nexit 0\n",
            encoding="utf-8",
        )
        c2 = _cli(
            self.repo,
            self.home,
            "commit-step",
            "--task-id",
            "1",
            "--checkpoint",
            cp,
            "--maker-model",
            MAKER,
            "--checker-mode",
            "lite",
        )
        self.assertEqual(c2.returncode, 4, msg=c2.stdout + c2.stderr)
        self.assertIn("CHECKER_POLICY_VIOLATION:", c2.stderr)

        # 3. Team worktree rejected
        team_repo = self.base / "team_repo"
        team_repo.mkdir()
        _init_repo(team_repo, self.home, checker_directive="optional")
        (team_repo / "plans").mkdir(exist_ok=True)
        (team_repo / "plans" / "core.md").write_text(
            "# PLAN (core)\n\n## ステップ\n- [ ] 1. Add ok() (APP-1)\n",
            encoding="utf-8",
        )
        (team_repo / "teams.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "project": "demo",
                    "teams": [
                        {
                            "id": "core",
                            "owns": ["app.py"],
                            "plan": "plans/core.md",
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        _git(team_repo, self.home, "add", "plans/core.md", "teams.json")
        _git(team_repo, self.home, "commit", "-m", "add teams.json")
        team_cp = _git(team_repo, self.home, "rev-parse", "HEAD").stdout.strip()
        _git(team_repo, self.home, "checkout", "-b", "team/core")
        (team_repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
        v_team = _cli(team_repo, self.home, "verify-step", "--checkpoint", team_cp, "--task-id", "1")
        self.assertEqual(v_team.returncode, 0, msg=v_team.stdout + v_team.stderr)
        c3 = _cli(
            team_repo,
            self.home,
            "commit-step",
            "--task-id",
            "1",
            "--checkpoint",
            team_cp,
            "--maker-model",
            MAKER,
            "--checker-mode",
            "lite",
        )
        self.assertEqual(c3.returncode, 4, msg=c3.stdout + c3.stderr)
        self.assertIn("CHECKER_POLICY_VIOLATION:", c3.stderr)

    def test_land_lite_mode_end_to_end_without_api_key(self) -> None:
        _init_repo(self.repo, self.home, checker_directive="optional")
        with patch.dict(os.environ, _env(self.home), clear=True):
            b_payload, b_rc = land_begin(self.repo)
            self.assertEqual(b_rc, 0, msg=b_payload)
            self.assertEqual(b_payload["status"], "BEGUN")
            self.assertEqual(b_payload["checker_mode"], "lite")

            (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            f_payload, f_rc = land_finish(self.repo, maker_model=MAKER)
        self.assertEqual(f_rc, 0, msg=f_payload)
        self.assertEqual(f_payload["status"], "COMMITTED")
        self.assertEqual(f_payload["checker_mode"], "lite")
        self.assertEqual(f_payload["decision"], "SKIPPED")
        self.assertEqual(f_payload["provenance"], "NONE")
        self.assertEqual(f_payload["tokens"], {"input": None, "output": None})
        self.assertEqual(f_payload["notes"], [])

        rec_path = self.repo / ".git" / "nightly_evidence" / "records" / "task_1.json"
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        self.assertEqual(rec["checker"]["mode"], "lite")
        self.assertEqual(rec["checker"]["decision"], "SKIPPED")
        self.assertEqual(rec["checker"]["provenance"], "NONE")

        finish_events = [ev for ev in self._read_events() if ev.get("event") == "land_finish"]
        self.assertEqual(finish_events[-1]["checker_mode"], "lite")
        self.assertEqual(finish_events[-1]["decision"], "SKIPPED")
        self.assertEqual(finish_events[-1]["provenance"], "NONE")

    def test_land_auto_upgrades_to_full_when_api_key_present(self) -> None:
        _init_repo(self.repo, self.home, checker_directive="optional")

        def _fake_checker(
            *,
            spec_file: Path,
            diff_file: Path,
            out_file: Path,
            extra_files: Sequence[Path] | None = None,
            model: str = CHECKER,
            repo_dir: Path | None = None,
            client_name: str = "auto-dev land finish",
            api_key: str | None = None,
        ) -> int:
            del repo_dir, api_key
            text = "looks good\nDECISION: APPROVE\n"
            out_file.write_text(text, encoding="utf-8")
            usage = {
                "model": CHECKER,
                "input_tokens": 50,
                "output_tokens": 10,
                "request_model": model,
                "response_model": CHECKER,
                "response_id": "msg_upgrade_001",
                "stop_reason": "end_turn",
                "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(),
                "diff_sha256": hashlib.sha256(diff_file.read_bytes()).hexdigest(),
                "extra_files": [
                    {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                    for p in (extra_files or ())
                ],
                "output_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "client": client_name,
            }
            out_file.with_name(f"{out_file.name}.usage.json").write_text(
                json.dumps(usage), encoding="utf-8"
            )
            return 0

        env_with_key = _env(self.home, {"ANTHROPIC_API_KEY": "sk-test-upgrade"})
        with patch.dict(os.environ, env_with_key, clear=True), patch(
            "auto_developer.land.run_checker", side_effect=_fake_checker
        ) as mock_checker:
            b_payload, b_rc = land_begin(self.repo)
            self.assertEqual(b_rc, 0, msg=b_payload)
            self.assertEqual(b_payload["checker_mode"], "full")

            (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            f_payload, f_rc = land_finish(self.repo, maker_model=MAKER)
        self.assertTrue(mock_checker.called)
        self.assertEqual(f_rc, 0, msg=f_payload)
        self.assertEqual(f_payload["status"], "COMMITTED")
        self.assertEqual(f_payload["checker_mode"], "full")
        self.assertEqual(f_payload["provenance"], "VERIFIED")

    def test_land_required_without_api_key_returns_no_api_key(self) -> None:
        _init_repo(self.repo, self.home, checker_directive="required")
        with patch.dict(os.environ, _env(self.home), clear=True):
            b_payload, b_rc = land_begin(self.repo)
            self.assertEqual(b_rc, 0, msg=b_payload)
            self.assertEqual(b_payload["checker_mode"], "full")
            f_payload, f_rc = land_finish(self.repo, maker_model=MAKER)
        self.assertEqual(f_rc, 2)
        self.assertEqual(f_payload["status"], "NO_API_KEY")

    def test_land_lite_verify_failure_and_halt(self) -> None:
        _init_repo(self.repo, self.home, checker_directive="optional", verify_exit=1)
        with patch.dict(os.environ, _env(self.home), clear=True):
            b_payload, b_rc = land_begin(self.repo)
            self.assertEqual(b_rc, 0, msg=b_payload)
            (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            f1, rc1 = land_finish(self.repo, maker_model=MAKER)
            self.assertEqual(rc1, 10, msg=f1)
            self.assertEqual(f1["status"], "VERIFY_FAILED")
            f2, rc2 = land_finish(self.repo, maker_model=MAKER)
            self.assertEqual(rc2, 5, msg=f2)
            self.assertEqual(f2["status"], "HALTED")


if __name__ == "__main__":
    unittest.main()
