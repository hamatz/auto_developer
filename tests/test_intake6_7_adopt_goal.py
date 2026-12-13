"""Tests for INTAKE-6 (intake adopt) and INTAKE-7 (intake goal)."""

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
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

VALID_BRIEF = """\
# Brief

| ID | シナリオ |
| --- | --- |
| S-1 | ユーザーが開いて挨拶を見る |
"""

VALID_SPEC = """\
# SPEC

## 要件
- [ ] **APP-1 挨拶を表示する**（シナリオ: S-1）: Hello を表示する。

## 不変条件
- 外部通信を行わない。
"""

VALID_PLAN = """\
# PLAN

## 現在の目標
- Phase 1: demo

## ステップ
- [ ] 1. 挨拶表示を実装する（Red: Hello が出ない）（APP-1）
"""

FINAL_DESIGN = """\
# Demo Design

Status: Approved

## Goals
- Greeting

## CUJ
- User sees greeting

## Verification Plan
- Unit tests

## Technical Plan
- Single module
"""


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env["GIT_AUTHOR_NAME"] = "Tester"
    env["GIT_AUTHOR_EMAIL"] = "tester@example.com"
    env["GIT_COMMITTER_NAME"] = "Tester"
    env["GIT_COMMITTER_EMAIL"] = "tester@example.com"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _prepare_reviewed_intake(
    work: Path,
    *,
    name: str = "demo",
    with_design: bool = False,
    decision: str = "APPROVE",
    request_model: str = "claude-sonnet-5-5",
    response_model: str = "claude-sonnet-5-5",
) -> Path:
    from auto_developer.intake import intake_review

    start_args = ["intake", "start", "--name", name]
    if with_design:
        (work / "demo_design.md").write_text(FINAL_DESIGN, encoding="utf-8")
        start_args.extend(["--design", "demo_design.md"])
    assert _run_cli(work, *start_args).returncode == 0
    idir = work / ".dev" / "intake" / name
    (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
    (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
    (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
    assert _run_cli(work, "intake", "approve", "--name", name).returncode == 0

    def fake_call(**kwargs: Any) -> tuple[str, dict[str, Any]]:
        return (
            f"DECISION: {decision}\n",
            {
                "model": response_model,
                "request_model": request_model,
                "response_model": response_model,
                "response_id": "msg_adopt_1",
                "input_tokens": 120,
                "output_tokens": 30,
            },
        )

    with (
        patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
        patch("auto_developer.intake.call_anthropic_messages", side_effect=fake_call),
    ):
        intake_review(work, name=name, model=request_model)
    return idir


class TestIntake6And7AdoptGoal(unittest.TestCase):
    def test_adopt_commits_only_adopted_files_with_design_and_goal_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            idir = _prepare_reviewed_intake(work, with_design=True)
            # Untracked and pre-staged unrelated files must NOT be committed by adopt
            (work / "scratch.txt").write_text("do not commit\n", encoding="utf-8")
            (work / "pre_staged.txt").write_text("already staged\n", encoding="utf-8")
            _git(work, "add", "pre_staged.txt")

            proc = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "ADOPTED")
            self.assertEqual(out["steps"], 1)
            self.assertTrue((work / "SPEC.md").is_file())
            self.assertTrue((work / "PLAN.md").is_file())
            verify_sh = work / "scripts" / "verify_local.sh"
            self.assertTrue(verify_sh.is_file())
            self.assertIn("# auto-dev: red-first=enforce", verify_sh.read_text(encoding="utf-8"))
            self.assertTrue(os.access(verify_sh, os.X_OK))
            self.assertTrue((work / "tests" / "test_smoke.py").is_file())
            self.assertTrue((work / "docs" / "intake" / "demo" / "design.json").is_file())
            self.assertTrue((work / "docs" / "intake" / "demo" / "review.txt").is_file())

            brief_prefix = hashlib.sha256((idir / "brief.md").read_bytes()).hexdigest()[:12]
            commit_msg = _git(work, "log", "-1", "--pretty=%s").stdout.strip()
            self.assertEqual(commit_msg, f"受付: demo（承認 1・brief {brief_prefix}、査読 msg_adopt_1）")
            committed_files = _git(work, "show", "--name-only", "--pretty=").stdout.splitlines()
            self.assertNotIn("scratch.txt", committed_files)
            self.assertNotIn("pre_staged.txt", committed_files)
            self.assertIn("SPEC.md", committed_files)
            staged_after = _git(work, "diff", "--cached", "--name-only").stdout.splitlines()
            self.assertIn("pre_staged.txt", staged_after)

            # Retry with identical files succeeds without creating a new commit (even with staged file)
            head_before = _git(work, "rev-parse", "HEAD").stdout.strip()
            retry = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(retry.returncode, 0, retry.stdout + retry.stderr)
            self.assertEqual(_git(work, "rev-parse", "HEAD").stdout.strip(), head_before)

            # Event recorded
            events = [
                json.loads(line)
                for line in (work / ".git" / "nightly_evidence" / "events.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            adopt_events = [e for e in events if e.get("event") == "intake_adopt"]
            self.assertEqual(len(adopt_events), 2)
            self.assertEqual(adopt_events[0]["design_path"], "demo_design.md")
            self.assertEqual(adopt_events[0]["steps"], 1)

            # INTAKE-7: goal
            g_proc = _run_cli(work, "intake", "goal", "--name", "demo")
            self.assertEqual(g_proc.returncode, 0, g_proc.stdout + g_proc.stderr)
            g_out = json.loads(g_proc.stdout)
            self.assertEqual(g_out["status"], "OK")
            self.assertEqual(g_out["steps_total"], 1)
            self.assertEqual(g_out["steps_open"], 1)
            for phrase in ("land begin", "land finish", "ALL_DONE", "HALTED", "NO_API_KEY", "SPEC.md"):
                self.assertIn(phrase, g_out["goal"])

            # Mark step done -> steps_open becomes 0
            (work / "PLAN.md").write_text(VALID_PLAN.replace("- [ ] 1.", "- [x] 1."), encoding="utf-8")
            g2 = json.loads(_run_cli(work, "intake", "goal", "--name", "demo").stdout)
            self.assertEqual(g2["steps_total"], 1)
            self.assertEqual(g2["steps_open"], 0)

            # Modify SPEC.md -> goal returns NOT_ADOPTED (3)
            (work / "SPEC.md").write_text(VALID_SPEC + "\ntampered\n", encoding="utf-8")
            g_bad = _run_cli(work, "intake", "goal", "--name", "demo")
            self.assertEqual(g_bad.returncode, 3)
            self.assertEqual(json.loads(g_bad.stdout)["status"], "NOT_ADOPTED")

    def test_adopt_rejects_invalid_preconditions_and_existing_diff(self) -> None:
        # 1. Invalid name / not started -> exit 2
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            self.assertEqual(_run_cli(work, "intake", "adopt", "--name", "BAD").returncode, 2)
            self.assertEqual(_run_cli(work, "intake", "adopt", "--name", "nope").returncode, 2)
            self.assertEqual(_run_cli(work, "intake", "goal", "--name", "nope").returncode, 3)

        # 2. REJECT review -> NOT_ADOPTED (3)
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _prepare_reviewed_intake(work, decision="REJECT")
            p = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(p.returncode, 3, p.stdout)
            self.assertEqual(json.loads(p.stdout)["status"], "NOT_ADOPTED")
            self.assertFalse((work / "SPEC.md").exists())

        # 3. Mismatched response model family -> NOT_ADOPTED (3)
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _prepare_reviewed_intake(
                work,
                request_model="claude-sonnet-5-5",
                response_model="gemini-4-hydrogen-medium",
            )
            p = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(p.returncode, 3, p.stdout)
            self.assertEqual(json.loads(p.stdout)["status"], "NOT_ADOPTED")

        # 4. Tampered review.txt -> NOT_ADOPTED (3)
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            idir = _prepare_reviewed_intake(work)
            (idir / "reviews" / "1" / "review.txt").write_text("tampered\n", encoding="utf-8")
            p = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(p.returncode, 3, p.stdout)

        # 5. Re-approved after review -> NOT_ADOPTED (3)
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _prepare_reviewed_intake(work)
            self.assertEqual(_run_cli(work, "intake", "approve", "--name", "demo").returncode, 0)
            p = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(p.returncode, 3, p.stdout)

        # 6. Existing differing SPEC.md -> ALREADY_EXISTS (2)
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _prepare_reviewed_intake(work)
            (work / "SPEC.md").write_text("# Other SPEC\n", encoding="utf-8")
            p = _run_cli(work, "intake", "adopt", "--name", "demo")
            self.assertEqual(p.returncode, 2, p.stdout)
            self.assertEqual(json.loads(p.stdout)["status"], "ALREADY_EXISTS")


if __name__ == "__main__":
    unittest.main()
