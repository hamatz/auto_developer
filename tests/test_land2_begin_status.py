"""Acceptance and unit tests for LAND-2: `auto-dev land begin` and `auto-dev land status`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.land import compute_gate_sha256, resolve_land_state_path

REPO_ROOT = Path(__file__).resolve().parent.parent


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


def _run_land(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), "land", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _init_repo(repo_dir: Path, plan_text: str) -> str:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Tester")
    _git(repo_dir, "config", "user.email", "tester@example.com")
    (repo_dir / "SPEC.md").write_text("# SPEC\n\n### 5.1 Phase 1\n- [ ] **APP-1**: ok\n", encoding="utf-8")
    (repo_dir / "PLAN.md").write_text(plan_text, encoding="utf-8")
    (repo_dir / ".gitignore").write_text(".dev/\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "init")
    return _git(repo_dir, "rev-parse", "HEAD").stdout.strip()


class TestLand2BeginStatus(unittest.TestCase):
    def test_begin_success_writes_state_events_and_red_first_flag(self) -> None:
        for title, expected_red_first in (
            ("Add feature (Red: missing test) (APP-1)", True),
            ("Add feature (APP-1)", False),
        ):
            with (
                self.subTest(expected_red_first=expected_red_first),
                tempfile.TemporaryDirectory() as tmp_dir,
            ):
                repo = Path(tmp_dir)
                head = _init_repo(
                    repo,
                    f"# PLAN\n\n## 現在の目標\n- Phase 1: test\n\n## ステップ\n- [ ] 1. {title}\n",
                )
                proc = _run_land(repo, "begin")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "BEGUN")
                self.assertEqual(payload["task_id"], "1")
                self.assertEqual(payload["title"], title)
                self.assertEqual(payload["checkpoint"], head)
                self.assertIs(payload["red_first"], expected_red_first)
                self.assertEqual(payload["gate_sha256"], compute_gate_sha256())

                state_path = resolve_land_state_path(repo)
                assert state_path is not None
                self.assertTrue(state_path.is_file())
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["task_id"], "1")
                self.assertEqual(saved["checkpoint"], head)
                self.assertEqual(saved["failures"], 0)
                self.assertEqual(saved["gate_sha256"], payload["gate_sha256"])
                self.assertTrue(saved["started_at"])

                events_file = repo / ".git" / "nightly_evidence" / "events.jsonl"
                events = [
                    json.loads(line)
                    for line in events_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                event_names = [e["event"] for e in events]
                self.assertIn("task_start", event_names)
                self.assertIn("land_begin", event_names)
                land_ev = next(e for e in events if e["event"] == "land_begin")
                self.assertEqual(land_ev["task_id"], "1")
                self.assertEqual(land_ev["checkpoint"], head)
                self.assertIs(land_ev["red_first"], expected_red_first)
                self.assertEqual(land_ev["gate_sha256"], payload["gate_sha256"])

    def test_begin_in_progress_returns_existing_state_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(
                repo,
                "# PLAN\n\n## ステップ\n- [ ] 1. First\n- [ ] 2. Second\n",
            )
            first = _run_land(repo, "begin")
            self.assertEqual(first.returncode, 0, first.stderr)
            state_path = resolve_land_state_path(repo)
            assert state_path is not None
            before_bytes = state_path.read_bytes()

            second = _run_land(repo, "begin")
            self.assertEqual(second.returncode, 0, second.stderr)
            payload = json.loads(second.stdout)
            self.assertEqual(payload["status"], "IN_PROGRESS")
            self.assertEqual(payload["task"]["task_id"], "1")
            self.assertEqual(payload["checkpoint"], head)
            self.assertEqual(state_path.read_bytes(), before_bytes)

    def test_begin_all_done_returns_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(
                repo,
                "# PLAN\n\n## ステップ\n- [x] 1. Done\n",
            )
            proc = _run_land(repo, "begin")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ALL_DONE")
            self.assertEqual(payload["checkpoint"], head)
            self.assertEqual(payload["gate_sha256"], compute_gate_sha256())

    def test_begin_dirty_tree_returns_not_ready_exit_5(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo, "# PLAN\n\n## ステップ\n- [ ] 1. Task\n")
            (repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")

            proc = _run_land(repo, "begin")
            self.assertEqual(proc.returncode, 5)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "NOT_READY")
            self.assertIn("PRE-FLIGHT ERROR", payload["detail"])

    def test_begin_halted_requires_after_human_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo, "# PLAN\n\n## ステップ\n- [ ] 1. Task\n")
            state_path = resolve_land_state_path(repo)
            assert state_path is not None
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps(
                    {
                        "task_id": "1",
                        "title": "1. Task",
                        "checkpoint": head,
                        "failures": 2,
                        "halted": "verification failed twice",
                    }
                ),
                encoding="utf-8",
            )

            blocked = _run_land(repo, "begin")
            self.assertEqual(blocked.returncode, 5)
            blocked_payload = json.loads(blocked.stdout)
            self.assertEqual(blocked_payload["status"], "HALTED")
            self.assertEqual(blocked_payload["reason"], "verification failed twice")

            resumed = _run_land(repo, "begin", "--after-human-decision")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            resumed_payload = json.loads(resumed.stdout)
            self.assertEqual(resumed_payload["status"], "BEGUN")
            self.assertEqual(resumed_payload["task_id"], "1")
            self.assertEqual(resumed_payload["checkpoint"], head)

    def test_begin_team_worktree_returns_not_supported_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            wt_dir = base / "wt_core"
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (repo / "plans").mkdir()
            (repo / "plans" / "core.md").write_text("# PLAN\n\n## ステップ\n- [ ] 1. Core\n", encoding="utf-8")
            (repo / "teams.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "project": "demo",
                        "teams": [
                            {
                                "id": "core",
                                "owns": ["src/**"],
                                "plan": "plans/core.md",
                                "depends_on": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init teams")
            _git(repo, "worktree", "add", "-b", "team/core", str(wt_dir), "HEAD")

            proc = _run_land(wt_dir, "begin")
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "NOT_SUPPORTED")

    def test_status_empty_active_and_corrupted_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo, "# PLAN\n\n## ステップ\n- [ ] 1. Task\n")

            empty_status = _run_land(repo, "status")
            self.assertEqual(empty_status.returncode, 0, empty_status.stderr)
            empty_payload = json.loads(empty_status.stdout)
            self.assertIsNone(empty_payload["state"])
            self.assertEqual(empty_payload["gate_sha256"], compute_gate_sha256())

            begun = _run_land(repo, "begin")
            self.assertEqual(begun.returncode, 0, begun.stderr)
            active_status = _run_land(repo, "status")
            self.assertEqual(active_status.returncode, 0, active_status.stderr)
            active_payload = json.loads(active_status.stdout)
            self.assertEqual(active_payload["state"]["task_id"], "1")

            state_path = resolve_land_state_path(repo)
            assert state_path is not None
            state_path.write_text("{corrupt", encoding="utf-8")

            corrupt_status = _run_land(repo, "status")
            self.assertEqual(corrupt_status.returncode, 0, corrupt_status.stderr)
            corrupt_payload = json.loads(corrupt_status.stdout)
            self.assertIsNone(corrupt_payload["state"])
            self.assertIn("state_error", corrupt_payload)

            corrupt_begin = _run_land(repo, "begin")
            self.assertEqual(corrupt_begin.returncode, 5)
            self.assertEqual(json.loads(corrupt_begin.stdout)["status"], "NOT_READY")

    def test_compute_gate_sha256_deterministic_and_excludes_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pkg = Path(tmp_dir) / "pkg"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("x = 1\n", encoding="utf-8")
            (pkg / "sub").mkdir()
            (pkg / "sub" / "mod.py").write_text("y = 2\n", encoding="utf-8")
            (pkg / "__pycache__").mkdir()
            (pkg / "__pycache__" / "ignored.py").write_text("z = 3\n", encoding="utf-8")

            sha1 = compute_gate_sha256(pkg)
            (pkg / "__pycache__" / "ignored.py").write_text("z = 999\n", encoding="utf-8")
            sha2 = compute_gate_sha256(pkg)
            self.assertEqual(sha1, sha2)

            (pkg / "sub" / "mod.py").write_text("y = 3\n", encoding="utf-8")
            sha3 = compute_gate_sha256(pkg)
            self.assertNotEqual(sha1, sha3)


if __name__ == "__main__":
    unittest.main()
