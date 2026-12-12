"""Tests for INTAKE-1: auto-dev intake start and approve."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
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


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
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


class TestIntake1StartApprove(unittest.TestCase):
    def test_invalid_names_rejected_with_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            for bad_name in ("", "Upper", "-lead", "a/b", "a_b", "a" * 42):
                with self.subTest(name=bad_name):
                    p_start = _run_cli(work, "intake", "start", "--name", bad_name)
                    self.assertEqual(p_start.returncode, 2, p_start.stdout + p_start.stderr)
                    p_approve = _run_cli(work, "intake", "approve", "--name", bad_name)
                    self.assertEqual(p_approve.returncode, 2, p_approve.stdout + p_approve.stderr)

    def test_start_initializes_git_dirs_gitignore_and_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            name = "a" * 41
            proc = _run_cli(work, "intake", "start", "--name", name)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "STARTED")
            self.assertTrue((work / ".git").is_dir())
            self.assertEqual(
                _git(work, "symbolic-ref", "--short", "HEAD").stdout.strip(),
                "main",
            )
            intake_dir = work / ".dev" / "intake" / name
            self.assertEqual(Path(payload["dir"]).resolve(), intake_dir.resolve())
            self.assertEqual(Path(payload["brief"]).resolve(), (intake_dir / "brief.md").resolve())
            self.assertEqual(
                Path(payload["draft_spec"]).resolve(),
                (intake_dir / "draft" / "SPEC.md").resolve(),
            )
            self.assertEqual(
                Path(payload["draft_plan"]).resolve(),
                (intake_dir / "draft" / "PLAN.md").resolve(),
            )
            self.assertTrue((intake_dir / "draft").is_dir())
            gitignore = (work / ".gitignore").read_text(encoding="utf-8")
            self.assertIn(".dev/", gitignore.splitlines())

            events = [e for e in _read_events(work) if e.get("event") == "intake_start"]
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["name"], name)

    def test_start_in_existing_git_repo_does_not_duplicate_dev_gitignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            (repo / ".gitignore").write_text("*.pyc\n.dev/\n", encoding="utf-8")

            proc = _run_cli(repo, "intake", "start", "--name", "demo-app")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines.count(".dev/"), 1)

    def test_approve_requires_brief_and_increments_seq(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            self.assertEqual(_run_cli(repo, "intake", "start", "--name", "my-app").returncode, 0)

            missing = _run_cli(repo, "intake", "approve", "--name", "my-app")
            self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)

            brief_path = repo / ".dev" / "intake" / "my-app" / "brief.md"
            content1 = "# Brief v1\n"
            brief_path.write_text(content1, encoding="utf-8")
            sha1 = hashlib.sha256(content1.encode("utf-8")).hexdigest()

            p1 = _run_cli(repo, "intake", "approve", "--name", "my-app")
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            out1 = json.loads(p1.stdout)
            self.assertEqual(out1["status"], "APPROVED")
            self.assertEqual(out1["seq"], 1)
            self.assertEqual(out1["brief_sha256"], sha1)
            self.assertTrue(out1["approved_at"])

            content2 = "# Brief v2\n"
            brief_path.write_text(content2, encoding="utf-8")
            sha2 = hashlib.sha256(content2.encode("utf-8")).hexdigest()

            p2 = _run_cli(repo, "intake", "approve", "--name", "my-app")
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            out2 = json.loads(p2.stdout)
            self.assertEqual(out2["status"], "APPROVED")
            self.assertEqual(out2["seq"], 2)
            self.assertEqual(out2["brief_sha256"], sha2)

            saved = json.loads(
                (repo / ".dev" / "intake" / "my-app" / "approval.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved["seq"], 2)
            self.assertEqual(saved["brief_sha256"], sha2)

            events = [e for e in _read_events(repo) if e.get("event") == "intake_approve"]
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["seq"], 1)
            self.assertEqual(events[0]["brief_sha256"], sha1)
            self.assertEqual(events[1]["seq"], 2)
            self.assertEqual(events[1]["brief_sha256"], sha2)


if __name__ == "__main__":
    unittest.main()
