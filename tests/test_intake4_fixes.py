"""Tests for INTAKE-4: strict UTF-8 check, git rev-parse detection, and broken approval.json."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


VALID_BRIEF = "# Brief\n\n| S-1 | ユーザーが開く |\n"
VALID_SPEC = "# SPEC\n\n- [ ] **APP-1 開く**（シナリオ: S-1）\n\n## 不変条件\n- なし\n"
VALID_PLAN = "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n- [ ] 1. 開く（Red: 開けない）（APP-1）\n"


def _setup_intake(work: Path, name: str = "demo") -> Path:
    assert _run_cli(work, "intake", "start", "--name", name).returncode == 0
    idir = work / ".dev" / "intake" / name
    (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
    (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
    (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
    assert _run_cli(work, "intake", "approve", "--name", name).returncode == 0
    return idir


class TestIntake4Fixes(unittest.TestCase):
    def test_check_rejects_invalid_utf8_in_each_file_with_byte_offset(self) -> None:
        targets = (
            ("brief.md", "brief.md"),
            ("draft/SPEC.md", "draft/SPEC.md"),
            ("draft/PLAN.md", "draft/PLAN.md"),
        )
        for rel_path, label in targets:
            with self.subTest(file=rel_path), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                idir = _setup_intake(work)
                target = idir / rel_path
                raw = target.read_bytes() + b"\xff\xfe"
                expected_offset = len(target.read_bytes())
                target.write_bytes(raw)

                proc = _run_cli(work, "intake", "check", "--name", "demo")
                self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
                errors = json.loads(proc.stdout)["errors"]
                expected_msg = f"{label}: not valid UTF-8 (byte offset {expected_offset})"
                self.assertIn(expected_msg, errors)

    def test_start_in_subfolder_of_git_repo_does_not_create_nested_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            sub = repo / "packages" / "app"
            sub.mkdir(parents=True)

            proc = _run_cli(sub, "intake", "start", "--name", "sub-app")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["status"], "STARTED")
            self.assertFalse((sub / ".git").exists())
            self.assertTrue((sub / ".dev" / "intake" / "sub-app" / "draft").is_dir())

    def test_start_outside_git_repo_initializes_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            proc = _run_cli(work, "intake", "start", "--name", "fresh-app")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((work / ".git").is_dir())

    def test_broken_approval_json_refused_by_approve_and_check(self) -> None:
        broken_contents = (
            ("invalid_json", "{not json"),
            ("json_array", "[1, 2, 3]"),
            ("missing_seq", json.dumps({"brief_sha256": "abc"})),
            ("zero_seq", json.dumps({"seq": 0, "brief_sha256": "abc"})),
            ("bool_seq", json.dumps({"seq": True, "brief_sha256": "abc"})),
            ("str_seq", json.dumps({"seq": "1", "brief_sha256": "abc"})),
            ("missing_sha", json.dumps({"seq": 1})),
            ("non_str_sha", json.dumps({"seq": 1, "brief_sha256": 123})),
        )
        for case, raw in broken_contents:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                idir = _setup_intake(work)
                approval_path = idir / "approval.json"
                approval_path.write_text(raw, encoding="utf-8")

                p_approve = _run_cli(work, "intake", "approve", "--name", "demo")
                self.assertEqual(p_approve.returncode, 2, f"{case}: {p_approve.stdout}")
                self.assertIn("broken", p_approve.stdout.lower())
                self.assertEqual(approval_path.read_text(encoding="utf-8"), raw)

                p_check = _run_cli(work, "intake", "check", "--name", "demo")
                self.assertEqual(p_check.returncode, 3, f"{case}: {p_check.stdout}")
                errors = json.loads(p_check.stdout)["errors"]
                self.assertTrue(any("approval.json is broken" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
