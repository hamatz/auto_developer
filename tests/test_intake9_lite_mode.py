"""Tests for INTAKE-9: Lite mode approval, adoption, and /goal instructions."""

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


def _git_env(home: Path) -> dict[str, str]:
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
    return env


def _git(cwd: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_git_env(home),
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(cwd: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_git_env(home),
        capture_output=True,
        text=True,
        check=False,
    )


def _write_drafts(work: Path, name: str) -> Path:
    idir = work / ".dev" / "intake" / name
    (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
    (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
    (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
    return idir


class TestIntake9LiteMode(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.work = self.base / "work"
        self.home.mkdir()
        self.work.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _read_events(self) -> list[dict[str, Any]]:
        events_path = self.work / ".git" / "nightly_evidence" / "events.jsonl"
        if not events_path.is_file():
            return []
        return [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_approve_lite_mode_and_invalid_mode(self) -> None:
        res_start = _run_cli(self.work, self.home, "intake", "start", "--name", "demo")
        self.assertEqual(res_start.returncode, 0, msg=res_start.stdout + res_start.stderr)
        idir = _write_drafts(self.work, "demo")

        res_bad = _run_cli(
            self.work, self.home, "intake", "approve", "--name", "demo", "--mode", "invalid"
        )
        self.assertEqual(res_bad.returncode, 2)

        res_ok = _run_cli(
            self.work, self.home, "intake", "approve", "--name", "demo", "--mode", "lite"
        )
        self.assertEqual(res_ok.returncode, 0, msg=res_ok.stdout + res_ok.stderr)
        payload = json.loads(res_ok.stdout)
        self.assertEqual(payload["status"], "APPROVED")
        self.assertEqual(payload["mode"], "lite")

        approval = json.loads((idir / "approval.json").read_text(encoding="utf-8"))
        self.assertEqual(approval["mode"], "lite")

        events = [ev for ev in self._read_events() if ev.get("event") == "intake_approve"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["mode"], "lite")

    def test_broken_mode_in_approval_json_and_legacy_missing_mode(self) -> None:
        res_start = _run_cli(self.work, self.home, "intake", "start", "--name", "demo")
        self.assertEqual(res_start.returncode, 0)
        idir = _write_drafts(self.work, "demo")
        brief_sha = hashlib.sha256((idir / "brief.md").read_bytes()).hexdigest()

        # Legacy record without mode behaves as full
        (idir / "approval.json").write_text(
            json.dumps({"brief_sha256": brief_sha, "seq": 1, "approved_at": "2026-12-20T00:00:00+00:00"}),
            encoding="utf-8",
        )
        check_legacy = _run_cli(self.work, self.home, "intake", "check", "--name", "demo")
        self.assertEqual(check_legacy.returncode, 0, msg=check_legacy.stdout)
        adopt_legacy = _run_cli(self.work, self.home, "intake", "adopt", "--name", "demo")
        self.assertEqual(adopt_legacy.returncode, 3, msg=adopt_legacy.stdout)

        # Invalid mode string or non-string -> broken approval record
        for bad_mode in ("bogus", 123, None):
            with self.subTest(bad_mode=bad_mode):
                (idir / "approval.json").write_text(
                    json.dumps(
                        {
                            "brief_sha256": brief_sha,
                            "seq": 1,
                            "approved_at": "2026-12-20T00:00:00+00:00",
                            "mode": bad_mode,
                        }
                    ),
                    encoding="utf-8",
                )
                check_bad = _run_cli(self.work, self.home, "intake", "check", "--name", "demo")
                self.assertEqual(check_bad.returncode, 3)
                self.assertIn("approval.json is broken", check_bad.stdout)
                approve_bad = _run_cli(self.work, self.home, "intake", "approve", "--name", "demo")
                self.assertEqual(approve_bad.returncode, 2)

    def test_adopt_and_goal_lite_mode(self) -> None:
        _run_cli(self.work, self.home, "intake", "start", "--name", "demo")
        idir = _write_drafts(self.work, "demo")
        _run_cli(self.work, self.home, "intake", "approve", "--name", "demo", "--mode", "lite")

        adopt_res = _run_cli(self.work, self.home, "intake", "adopt", "--name", "demo")
        self.assertEqual(adopt_res.returncode, 0, msg=adopt_res.stdout + adopt_res.stderr)
        adopt_payload = json.loads(adopt_res.stdout)
        self.assertEqual(adopt_payload["status"], "ADOPTED")
        self.assertEqual(adopt_payload["mode"], "lite")

        verify_head = "\n".join(
            (self.work / "scripts" / "verify_local.sh").read_text(encoding="utf-8").splitlines()[:20]
        )
        self.assertIn("# auto-dev: red-first=enforce", verify_head)
        self.assertIn("# auto-dev: checker=optional", verify_head)

        docs_dir = self.work / "docs" / "intake" / "demo"
        self.assertFalse((docs_dir / "review.json").exists())
        self.assertFalse((docs_dir / "review.txt").exists())
        adopted = json.loads((docs_dir / "adopted.json").read_text(encoding="utf-8"))
        self.assertEqual(adopted["name"], "demo")
        self.assertEqual(adopted["mode"], "lite")
        self.assertEqual(adopted["approval_seq"], 1)
        self.assertEqual(
            adopted["spec_sha256"],
            hashlib.sha256((idir / "draft" / "SPEC.md").read_bytes()).hexdigest(),
        )

        msg = _git(self.work, self.home, "log", "-1", "--format=%s").stdout.strip()
        self.assertIn("Lite モード・査読なし", msg)

        adopt_events = [ev for ev in self._read_events() if ev.get("event") == "intake_adopt"]
        self.assertEqual(len(adopt_events), 1)
        self.assertEqual(adopt_events[0]["mode"], "lite")
        self.assertEqual(adopt_events[0]["review_seq"], 0)

        goal_res = _run_cli(self.work, self.home, "intake", "goal", "--name", "demo")
        self.assertEqual(goal_res.returncode, 0, msg=goal_res.stdout + goal_res.stderr)
        goal_payload = json.loads(goal_res.stdout)
        self.assertEqual(goal_payload["status"], "OK")
        self.assertEqual(goal_payload["mode"], "lite")
        self.assertIn("Lite モードで着地", goal_payload["goal"])
        self.assertIn("ALL_DONE", goal_payload["goal"])
        self.assertIn("NO_API_KEY", goal_payload["goal"])

        # Mismatched SPEC.md fails intake goal
        (self.work / "SPEC.md").write_text("# changed\n", encoding="utf-8")
        goal_bad = _run_cli(self.work, self.home, "intake", "goal", "--name", "demo")
        self.assertEqual(goal_bad.returncode, 3)

    def test_adopt_full_mode_writes_adopted_json_and_legacy_goal_fallback(self) -> None:
        _run_cli(self.work, self.home, "intake", "start", "--name", "full-demo")
        _write_drafts(self.work, "full-demo")
        _run_cli(self.work, self.home, "intake", "approve", "--name", "full-demo")

        fake_resp = (
            "問題ありません。\nDECISION: APPROVE\n",
            {
                "request_model": "claude-sonnet-5-5",
                "response_model": "claude-sonnet-5-5",
                "response_id": "msg_full_001",
                "input_tokens": 10,
                "output_tokens": 5,
            },
        )
        env_patch = {"ANTHROPIC_API_KEY": "sk-test-dummy"}
        with patch.dict(os.environ, env_patch), patch(
            "auto_developer.intake.call_anthropic_messages",
            return_value=fake_resp,
        ):
            from auto_developer.intake import intake_review

            rev_payload, rev_rc = intake_review(self.work, name="full-demo")
        self.assertEqual(rev_rc, 0, msg=rev_payload)

        adopt_res = _run_cli(self.work, self.home, "intake", "adopt", "--name", "full-demo")
        self.assertEqual(adopt_res.returncode, 0, msg=adopt_res.stdout + adopt_res.stderr)
        adopt_payload = json.loads(adopt_res.stdout)
        self.assertEqual(adopt_payload["mode"], "full")

        verify_head = "\n".join(
            (self.work / "scripts" / "verify_local.sh").read_text(encoding="utf-8").splitlines()[:20]
        )
        self.assertNotIn("checker=optional", verify_head)

        docs_dir = self.work / "docs" / "intake" / "full-demo"
        self.assertTrue((docs_dir / "review.json").is_file())
        self.assertTrue((docs_dir / "adopted.json").is_file())
        adopted = json.loads((docs_dir / "adopted.json").read_text(encoding="utf-8"))
        self.assertEqual(adopted["mode"], "full")

        # Legacy repo with only review.json (no adopted.json) still works
        (docs_dir / "adopted.json").unlink()
        goal_res = _run_cli(self.work, self.home, "intake", "goal", "--name", "full-demo")
        self.assertEqual(goal_res.returncode, 0, msg=goal_res.stdout + goal_res.stderr)
        goal_payload = json.loads(goal_res.stdout)
        self.assertEqual(goal_payload["mode"], "full")
        self.assertNotIn("Lite モードで着地", goal_payload["goal"])


if __name__ == "__main__":
    unittest.main()
