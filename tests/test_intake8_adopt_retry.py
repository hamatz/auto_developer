"""Tests for INTAKE-8: include uncommited verify_local.sh / test_smoke.py on adopt retry."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auto_developer.intake import intake_approve, intake_review, intake_start
from auto_developer.intake_adopt import intake_adopt

BRIEF_TEXT = """# Brief

| ID | シナリオ | 期待結果 |
| --- | --- | --- |
| S-1 | 起動する | 正常終了する |
"""

SPEC_TEXT = """# SPEC.md

## 要件
- [ ] **DEMO-1 起動**: 起動して正常終了する。（シナリオ: S-1）

## 不変条件
- 既存データを壊さない。
"""

PLAN_TEXT = """# PLAN.md

## 現在の目標
- DEMO-1 を実装する。

## ステップ
- [ ] 1. 起動処理を実装する（Red: 起動テストが失敗する）（DEMO-1）
"""

APPROVE_TEXT = "DECISION: APPROVE\n"
APPROVE_USAGE = {
    "request_model": "claude-sonnet-5-5",
    "response_model": "claude-sonnet-5-5",
    "response_id": "msg_intake8_01",
    "stop_reason": "end_turn",
    "input_tokens": 100,
    "output_tokens": 20,
}


def _git_env(*, with_author: bool, home: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env["HOME"] = str(home)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = str(home / ".gitconfig")
    if with_author:
        env["GIT_AUTHOR_NAME"] = "Test Author"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test Author"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    else:
        env["GIT_AUTHOR_NAME"] = ""
        env["GIT_AUTHOR_EMAIL"] = ""
        env["GIT_COMMITTER_NAME"] = ""
        env["GIT_COMMITTER_EMAIL"] = ""
    return env


def _ls_tree_names(work: Path, env: dict[str, str]) -> set[str]:
    proc = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"],
        cwd=work,
        capture_output=True,
        check=True,
        env=env,
    )
    return {item.decode("utf-8") for item in proc.stdout.split(b"\0") if item}


class TestIntake8AdoptRetry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.work = self.root / "work"
        self.home.mkdir()
        self.work.mkdir()
        self.author_env = _git_env(with_author=True, home=self.home)
        self.no_author_env = _git_env(with_author=False, home=self.home)
        subprocess.run(
            ["git", "init", "-b", "main"],
            cwd=self.work,
            check=True,
            capture_output=True,
            env=self.author_env,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _prepare_reviewed_intake(self, name: str = "demo") -> None:
        payload, rc = intake_start(self.work, name=name)
        self.assertEqual(rc, 0, msg=payload)
        idir = self.work / ".dev" / "intake" / name
        (idir / "brief.md").write_text(BRIEF_TEXT, encoding="utf-8")
        (idir / "draft" / "SPEC.md").write_text(SPEC_TEXT, encoding="utf-8")
        (idir / "draft" / "PLAN.md").write_text(PLAN_TEXT, encoding="utf-8")
        _, rc = intake_approve(self.work, name=name)
        self.assertEqual(rc, 0)
        with (
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-dummy"}, clear=False),
            mock.patch(
                "auto_developer.intake.call_anthropic_messages",
                return_value=(APPROVE_TEXT, APPROVE_USAGE),
            ),
        ):
            payload, rc = intake_review(self.work, name=name)
        self.assertEqual(rc, 0, msg=payload)
        self.assertEqual(payload.get("decision"), "APPROVE")

    def test_retry_after_commit_failure_commits_verify_and_smoke(self) -> None:
        self._prepare_reviewed_intake("demo")

        with mock.patch.dict(os.environ, self.no_author_env, clear=True):
            fail_payload, fail_rc = intake_adopt(self.work, name="demo")
        self.assertEqual(fail_rc, 1, msg=fail_payload)
        self.assertTrue((self.work / "scripts" / "verify_local.sh").is_file())
        self.assertTrue((self.work / "tests" / "test_smoke.py").is_file())

        with mock.patch.dict(os.environ, self.author_env, clear=True):
            ok_payload, ok_rc = intake_adopt(self.work, name="demo")
        self.assertEqual(ok_rc, 0, msg=ok_payload)
        self.assertEqual(ok_payload.get("status"), "ADOPTED")
        files = set(ok_payload.get("files", []))
        self.assertIn("scripts/verify_local.sh", files)
        self.assertIn("tests/test_smoke.py", files)

        head_files = _ls_tree_names(self.work, self.author_env)
        self.assertIn("scripts/verify_local.sh", head_files)
        self.assertIn("tests/test_smoke.py", head_files)

    def test_preexisting_untracked_verify_and_smoke_are_committed(self) -> None:
        self._prepare_reviewed_intake("demo")
        verify_path = self.work / "scripts" / "verify_local.sh"
        smoke_path = self.work / "tests" / "test_smoke.py"
        verify_path.parent.mkdir(parents=True, exist_ok=True)
        smoke_path.parent.mkdir(parents=True, exist_ok=True)
        verify_path.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        smoke_path.write_text("import unittest\n", encoding="utf-8")

        with mock.patch.dict(os.environ, self.author_env, clear=True):
            ok_payload, ok_rc = intake_adopt(self.work, name="demo")
        self.assertEqual(ok_rc, 0, msg=ok_payload)
        files = set(ok_payload.get("files", []))
        self.assertIn("scripts/verify_local.sh", files)
        self.assertIn("tests/test_smoke.py", files)
        head_files = _ls_tree_names(self.work, self.author_env)
        self.assertIn("scripts/verify_local.sh", head_files)
        self.assertIn("tests/test_smoke.py", head_files)

    def test_already_committed_verify_and_smoke_are_untouched(self) -> None:
        verify_path = self.work / "scripts" / "verify_local.sh"
        smoke_path = self.work / "tests" / "test_smoke.py"
        verify_path.parent.mkdir(parents=True, exist_ok=True)
        smoke_path.parent.mkdir(parents=True, exist_ok=True)
        custom_verify = "#!/usr/bin/env bash\n# custom\nexit 0\n"
        custom_smoke = "# custom smoke\n"
        verify_path.write_text(custom_verify, encoding="utf-8")
        smoke_path.write_text(custom_smoke, encoding="utf-8")
        subprocess.run(
            ["git", "add", "scripts/verify_local.sh", "tests/test_smoke.py"],
            cwd=self.work,
            check=True,
            capture_output=True,
            env=self.author_env,
        )
        subprocess.run(
            ["git", "commit", "-m", "initial"],
            cwd=self.work,
            check=True,
            capture_output=True,
            env=self.author_env,
        )

        self._prepare_reviewed_intake("demo")
        with mock.patch.dict(os.environ, self.author_env, clear=True):
            ok_payload, ok_rc = intake_adopt(self.work, name="demo")
        self.assertEqual(ok_rc, 0, msg=ok_payload)
        files = set(ok_payload.get("files", []))
        self.assertNotIn("scripts/verify_local.sh", files)
        self.assertNotIn("tests/test_smoke.py", files)
        self.assertEqual(verify_path.read_text(encoding="utf-8"), custom_verify)
        self.assertEqual(smoke_path.read_text(encoding="utf-8"), custom_smoke)


if __name__ == "__main__":
    unittest.main()
