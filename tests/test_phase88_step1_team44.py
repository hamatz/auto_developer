from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auto_developer.cli import main
from auto_developer.multi_team import MultiTeamOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=True,
    )


def _clean_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_path = str(REPO_ROOT / "src")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}{os.pathsep}{existing_pp}" if existing_pp else src_path
    return env


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(cwd), *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        env=_clean_subprocess_env(),
        check=False,
    )


def _init_repo(repo_dir: Path, teams_payload: list[dict[str, object]]) -> None:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.email", "test@example.com")
    _git(repo_dir, "config", "user.name", "Test User")

    (repo_dir / ".gitignore").write_text(".dev/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    (repo_dir / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTest spec.\n", encoding="utf-8")
    (repo_dir / "plans").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "core").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "core" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo_dir / "src" / "ui" / "view.py").write_text("LABEL = 'a'\n", encoding="utf-8")
    (repo_dir / "plans" / "core.md").write_text(
        "# Plan Core\n\n- [ ] 1. Update core\n", encoding="utf-8"
    )
    (repo_dir / "plans" / "ui.md").write_text(
        "# Plan UI\n\n- [ ] 1. Update ui\n", encoding="utf-8"
    )
    (repo_dir / "scripts").mkdir(parents=True, exist_ok=True)
    verify_sh = repo_dir / "scripts" / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_sh.chmod(0o755)

    manifest = {
        "version": 1,
        "project": "test-proj",
        "base_ref": "main",
        "teams": teams_payload,
    }
    (repo_dir / "teams.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "init repo")


def _flag_value(cmd: list[str], flag: str) -> str | None:
    if flag not in cmd:
        return None
    idx = cmd.index(flag)
    return cmd[idx + 1] if idx + 1 < len(cmd) else None


class TestPhase88Step1Team44(unittest.TestCase):
    def test_teams_run_passes_declared_models_and_records_per_team_models(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            _init_repo(
                repo_dir,
                [
                    {
                        "id": "core",
                        "plan": "plans/core.md",
                        "owns": ["src/core/**"],
                        "depends_on": [],
                        "maker": {"model": "claude-sonnet-5-5", "family": "claude"},
                        "checker": {"model": "gemini-4-hydrogen-medium", "family": "gemini"},
                    },
                    {
                        "id": "ui",
                        "plan": "plans/ui.md",
                        "owns": ["src/ui/**"],
                        "depends_on": [],
                        "maker": {"model": "custom-ui-maker", "family": "openai"},
                    },
                ],
            )

            captured_cmds: dict[str, list[str]] = {}

            def fake_run_workers(
                _self: MultiTeamOrchestrator,
                config: object,
                worker_cmd_factory: object = None,
                worker_fn: object = None,
                timeout_sec: float = 120.0,
            ) -> dict[str, object]:
                for t in config.teams:  # type: ignore[attr-defined]
                    captured_cmds[t.team_id] = worker_cmd_factory(  # type: ignore[operator]
                        t.team_id, repo_dir / ".dev" / "worktrees" / t.team_id
                    )
                return {}

            with mock.patch.object(
                MultiTeamOrchestrator, "run_workers", autospec=True, side_effect=fake_run_workers
            ):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "teams",
                        "run",
                        "--job-id",
                        "job-t44-models",
                        "--mock",
                        "--maker-model",
                        "gemini-3.8-flash",
                        "--checker-model",
                        "claude-opus-5.5",
                        "--checker-family",
                        "claude",
                    ]
                )

            self.assertEqual(rc, 1)
            self.assertIn("core", captured_cmds)
            self.assertIn("ui", captured_cmds)

            core_cmd = captured_cmds["core"]
            self.assertEqual(_flag_value(core_cmd, "--maker-model"), "claude-sonnet-5-5")
            self.assertEqual(_flag_value(core_cmd, "--maker-family"), "claude")
            self.assertEqual(_flag_value(core_cmd, "--checker-model"), "gemini-4-hydrogen-medium")
            self.assertEqual(_flag_value(core_cmd, "--checker-family"), "gemini")

            ui_cmd = captured_cmds["ui"]
            self.assertEqual(_flag_value(ui_cmd, "--maker-model"), "custom-ui-maker")
            self.assertEqual(_flag_value(ui_cmd, "--maker-family"), "openai")
            self.assertEqual(_flag_value(ui_cmd, "--checker-model"), "claude-opus-5.5")
            self.assertEqual(_flag_value(ui_cmd, "--checker-family"), "claude")

            job_rec = json.loads(
                (
                    repo_dir / ".dev" / "integration_jobs" / "job-t44-models" / "job.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(job_rec["maker_model"], "gemini-3.8-flash")
            self.assertEqual(job_rec["maker_family"], "gemini")
            self.assertEqual(job_rec["checker_model"], "claude-opus-5.5")
            self.assertEqual(job_rec["checker_family"], "claude")

            by_team = {entry["team_id"]: entry for entry in job_rec["teams"]}
            self.assertEqual(by_team["core"]["maker_model"], "claude-sonnet-5-5")
            self.assertEqual(by_team["core"]["maker_family"], "claude")
            self.assertEqual(by_team["core"]["checker_model"], "gemini-4-hydrogen-medium")
            self.assertEqual(by_team["core"]["checker_family"], "gemini")

            self.assertEqual(by_team["ui"]["maker_model"], "custom-ui-maker")
            self.assertEqual(by_team["ui"]["maker_family"], "openai")
            self.assertEqual(by_team["ui"]["checker_model"], "claude-opus-5.5")
            self.assertEqual(by_team["ui"]["checker_family"], "claude")

    def test_teams_run_rejects_per_team_inv6_violation_before_prepare(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            _init_repo(
                repo_dir,
                [
                    {
                        "id": "core",
                        "plan": "plans/core.md",
                        "owns": ["src/core/**"],
                        "depends_on": [],
                        "maker": {"model": "claude-sonnet-5-5"},
                    },
                    {
                        "id": "ui",
                        "plan": "plans/ui.md",
                        "owns": ["src/ui/**"],
                        "depends_on": [],
                    },
                ],
            )

            proc = _run_cli(
                repo_dir,
                "teams",
                "run",
                "--job-id",
                "job-t44-inv6",
                "--mock",
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertTrue(
                any(
                    line.startswith("PRE-FLIGHT MODEL POLICY ERROR:")
                    for line in proc.stderr.splitlines()
                ),
                proc.stderr,
            )
            self.assertIn("core", proc.stderr)
            self.assertFalse((repo_dir / ".dev" / "worktrees" / "core").exists())
            self.assertFalse((repo_dir / ".dev" / "worktrees" / "ui").exists())

    def test_teams_run_production_allows_omitted_global_models_when_all_declared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            _init_repo(
                repo_dir,
                [
                    {
                        "id": "core",
                        "plan": "plans/core.md",
                        "owns": ["src/core/**"],
                        "depends_on": [],
                        "maker": {"model": "gemini-4-hydrogen-medium"},
                        "checker": {"model": "claude-sonnet-5-5"},
                    },
                    {
                        "id": "ui",
                        "plan": "plans/ui.md",
                        "owns": ["src/ui/**"],
                        "depends_on": [],
                        "maker": {"model": "claude-sonnet-5-5"},
                        "checker": {"model": "gemini-4-hydrogen-medium"},
                    },
                ],
            )

            captured_cmds: dict[str, list[str]] = {}

            def fake_run_workers(
                _self: MultiTeamOrchestrator,
                config: object,
                worker_cmd_factory: object = None,
                worker_fn: object = None,
                timeout_sec: float = 120.0,
            ) -> dict[str, object]:
                for t in config.teams:  # type: ignore[attr-defined]
                    captured_cmds[t.team_id] = worker_cmd_factory(  # type: ignore[operator]
                        t.team_id, repo_dir / ".dev" / "worktrees" / t.team_id
                    )
                return {}

            with mock.patch.object(
                MultiTeamOrchestrator, "run_workers", autospec=True, side_effect=fake_run_workers
            ):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "teams",
                        "run",
                        "--job-id",
                        "job-t44-prod-omit",
                        "--maker-cmd",
                        "true",
                        "--checker-cmd",
                        "printf 'DECISION: APPROVE\\n'",
                    ]
                )

            self.assertEqual(rc, 1)
            self.assertEqual(
                _flag_value(captured_cmds["core"], "--maker-model"),
                "gemini-4-hydrogen-medium",
            )
            self.assertEqual(
                _flag_value(captured_cmds["core"], "--checker-model"),
                "claude-sonnet-5-5",
            )
            self.assertEqual(
                _flag_value(captured_cmds["ui"], "--maker-model"),
                "claude-sonnet-5-5",
            )
            self.assertEqual(
                _flag_value(captured_cmds["ui"], "--checker-model"),
                "gemini-4-hydrogen-medium",
            )

            job_rec = json.loads(
                (
                    repo_dir / ".dev" / "integration_jobs" / "job-t44-prod-omit" / "job.json"
                ).read_text(encoding="utf-8")
            )
            self.assertIsNone(job_rec["maker_model"])
            self.assertIsNone(job_rec["checker_model"])
            by_team = {entry["team_id"]: entry for entry in job_rec["teams"]}
            self.assertEqual(by_team["core"]["maker_model"], "gemini-4-hydrogen-medium")
            self.assertEqual(by_team["core"]["checker_model"], "claude-sonnet-5-5")

    def test_teams_run_production_requires_global_model_for_undeclared_role(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            _init_repo(
                repo_dir,
                [
                    {
                        "id": "core",
                        "plan": "plans/core.md",
                        "owns": ["src/core/**"],
                        "depends_on": [],
                        "maker": {"model": "gemini-4-hydrogen-medium"},
                        "checker": {"model": "claude-sonnet-5-5"},
                    },
                    {
                        "id": "ui",
                        "plan": "plans/ui.md",
                        "owns": ["src/ui/**"],
                        "depends_on": [],
                        "maker": {"model": "gemini-4-hydrogen-medium"},
                    },
                ],
            )

            proc = _run_cli(
                repo_dir,
                "teams",
                "run",
                "--job-id",
                "job-t44-missing-chk",
                "--maker-cmd",
                "true",
                "--checker-cmd",
                "printf 'DECISION: APPROVE\\n'",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--checker-model", proc.stderr)
            self.assertNotIn("--maker-model", proc.stderr)
            self.assertFalse((repo_dir / ".dev" / "worktrees" / "core").exists())

    def test_teams_run_records_resolved_family_when_team_omits_family(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp) / "repo"
            repo_dir.mkdir()
            _init_repo(
                repo_dir,
                [
                    {
                        "id": "core",
                        "plan": "plans/core.md",
                        "owns": ["src/core/**"],
                        "depends_on": [],
                        "maker": {"model": "gemini-4-hydrogen-medium"},
                        "checker": {"model": "claude-sonnet-5-5"},
                    },
                    {
                        "id": "ui",
                        "plan": "plans/ui.md",
                        "owns": ["src/ui/**"],
                        "depends_on": [],
                        "maker": {"model": "gpt-5.2"},
                    },
                ],
            )

            def fake_run_workers(
                _self: MultiTeamOrchestrator,
                config: object,
                worker_cmd_factory: object = None,
                worker_fn: object = None,
                timeout_sec: float = 120.0,
            ) -> dict[str, object]:
                return {}

            with mock.patch.object(
                MultiTeamOrchestrator, "run_workers", autospec=True, side_effect=fake_run_workers
            ):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "teams",
                        "run",
                        "--job-id",
                        "job-t44-inferred-fam",
                        "--mock",
                        "--maker-model",
                        "gemini-3.8-flash",
                        "--checker-model",
                        "claude-opus-5.5",
                    ]
                )

            self.assertEqual(rc, 1)
            job_rec = json.loads(
                (
                    repo_dir / ".dev" / "integration_jobs" / "job-t44-inferred-fam" / "job.json"
                ).read_text(encoding="utf-8")
            )
            by_team = {entry["team_id"]: entry for entry in job_rec["teams"]}
            self.assertEqual(by_team["core"]["maker_family"], "gemini")
            self.assertEqual(by_team["core"]["checker_family"], "claude")
            self.assertEqual(by_team["ui"]["maker_family"], "openai")
            self.assertEqual(by_team["ui"]["checker_family"], "claude")
            for tid in ("core", "ui"):
                self.assertNotEqual(by_team[tid]["maker_family"], "unknown")
                self.assertNotEqual(by_team[tid]["checker_family"], "unknown")
