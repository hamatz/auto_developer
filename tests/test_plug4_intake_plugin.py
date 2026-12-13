"""Tests for PLUG-4: ad-intake plugin skill and guard hook intake rules."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_SCRIPT = REPO_ROOT / "plugin" / "scripts" / "guard.py"
BUILD_PLUGIN_SCRIPT = REPO_ROOT / "scripts" / "build_plugin.py"
SKILL_MD = REPO_ROOT / "plugin" / "skills" / "ad-intake" / "SKILL.md"
PLUGIN_JSON = REPO_ROOT / "plugin" / "plugin.json"
PLUGIN_README = REPO_ROOT / "plugin" / "README.md"


def _clean_env(home: Path, tmpdir: Path, *, drop_pythonpath: bool = False) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    if drop_pythonpath:
        env.pop("PYTHONPATH", None)
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmpdir)
    return env


class TestPlug4GuardIntakeRules(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.tmpdir = self.root / "tmp"
        self.work = self.root / "work"
        self.home.mkdir()
        self.tmpdir.mkdir()
        self.work.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_guard(self, payload: dict[str, Any]) -> dict[str, Any]:
        proc = subprocess.run(
            [sys.executable, str(GUARD_SCRIPT)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
            env=_clean_env(self.home, self.tmpdir),
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}")
        return json.loads(proc.stdout)

    def _cmd_payload(self, command: str) -> dict[str, Any]:
        return {
            "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
            "cwd": str(self.work),
        }

    def _file_payload(self, tool: str, path: str) -> dict[str, Any]:
        return {
            "toolCall": {"name": tool, "args": {"Path": path}},
            "cwd": str(self.work),
        }

    def test_intake_approve_variants_force_ask(self) -> None:
        commands = [
            "auto-dev intake approve --name demo",
            "python3 ~/.gemini/config/plugins/auto-developer/skills/ad-intake/scripts/auto_dev.py intake approve --name demo",
            "auto-dev  intake   approve  --name demo 2>&1",
            "auto-dev intake approve --name demo >/dev/null",
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                res = self._run_guard(self._cmd_payload(cmd))
                self.assertEqual(res.get("decision"), "force_ask", msg=f"res={res}")
                self.assertTrue(res.get("reason"))

    def test_intake_approve_redirect_to_approval_json_denied_over_force_ask(self) -> None:
        res = self._run_guard(
            self._cmd_payload("auto-dev intake approve --name demo > .dev/intake/demo/approval.json")
        )
        self.assertEqual(res.get("decision"), "deny", msg=f"res={res}")

    def test_key_file_check_takes_precedence_over_intake_approve(self) -> None:
        res = self._run_guard(
            self._cmd_payload("cat ~/.config/auto-developer/.env && auto-dev intake approve --name demo")
        )
        self.assertEqual(res.get("decision"), "deny", msg=f"res={res}")

    def test_write_and_edit_intake_records_denied(self) -> None:
        rel_targets = [
            ".dev/intake/demo/approval.json",
            ".dev/intake/demo/review.json",
            ".dev/intake/demo/design.json",
            ".dev/intake/demo/reviews/1/review.json",
            ".dev/intake/demo/reviews/1/output.txt",
        ]
        for tool in ("write_file", "edit_file"):
            for rel in rel_targets:
                for path in (rel, str(self.work / rel)):
                    with self.subTest(tool=tool, path=path):
                        res = self._run_guard(self._file_payload(tool, path))
                        self.assertEqual(res.get("decision"), "deny", msg=f"res={res}")

    def test_write_and_edit_brief_and_draft_allowed(self) -> None:
        for tool in ("write_file", "edit_file"):
            for rel in (
                ".dev/intake/demo/brief.md",
                ".dev/intake/demo/draft/SPEC.md",
                ".dev/intake/demo/draft/PLAN.md",
            ):
                with self.subTest(tool=tool, rel=rel):
                    res = self._run_guard(self._file_payload(tool, rel))
                    self.assertEqual(res.get("decision"), "allow", msg=f"res={res}")

    def test_read_file_on_intake_records_allowed(self) -> None:
        for rel in (
            ".dev/intake/demo/approval.json",
            ".dev/intake/demo/review.json",
            ".dev/intake/demo/design.json",
            ".dev/intake/demo/reviews/1/review.json",
        ):
            with self.subTest(rel=rel):
                res = self._run_guard(self._file_payload("read_file", rel))
                self.assertEqual(res.get("decision"), "allow", msg=f"res={res}")

    def test_command_write_to_intake_records_denied(self) -> None:
        commands = [
            "echo '{}' > .dev/intake/demo/approval.json",
            "cp /tmp/x.json .dev/intake/demo/review.json",
            "rm .dev/intake/demo/design.json",
            "sed -i '' 's/a/b/' .dev/intake/demo/reviews/1/review.json",
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                res = self._run_guard(self._cmd_payload(cmd))
                self.assertEqual(res.get("decision"), "deny", msg=f"res={res}")

    def test_other_intake_commands_and_reads_allowed(self) -> None:
        commands = [
            "auto-dev intake start --name demo",
            "auto-dev intake check --name demo",
            "auto-dev intake review --name demo",
            "auto-dev intake adopt --name demo",
            "auto-dev intake goal --name demo",
            "cat .dev/intake/demo/approval.json",
            "ls -la .dev/intake/demo/reviews",
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                res = self._run_guard(self._cmd_payload(cmd))
                self.assertEqual(res.get("decision"), "allow", msg=f"res={res}")


class TestPlug4SkillAndBuild(unittest.TestCase):
    def test_skill_and_plugin_metadata(self) -> None:
        self.assertTrue(SKILL_MD.is_file(), f"missing {SKILL_MD}")
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        for token in (
            "ad-intake",
            "intake start --design",
            "design_draft.md",
            "DESIGN_IS_DRAFT",
            "Notes (YYYY-MM-DD)",
            "QUESTIONS_PENDING",
            "intake approve",
            "intake adopt",
            "intake goal",
            "/goal",
        ):
            with self.subTest(token=token):
                self.assertIn(token, skill_text)

        plugin_data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
        combined = plugin_data.get("description", "") + " " + " ".join(plugin_data.get("suggestedPrompts", []))
        self.assertIn("ad-intake", combined)

        readme_text = PLUGIN_README.read_text(encoding="utf-8")
        self.assertIn("ad-intake", readme_text)

    def test_built_plugin_ad_intake_runs_without_pythonpath(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "dist"
            work_dir = root / "work"
            home_dir = root / "home"
            tmp_dir = root / "tmp"
            work_dir.mkdir()
            home_dir.mkdir()
            tmp_dir.mkdir()

            build_proc = subprocess.run(
                [sys.executable, str(BUILD_PLUGIN_SCRIPT), "--out", str(out_dir)],
                capture_output=True,
                text=True,
                check=False,
                env=_clean_env(home_dir, tmp_dir),
            )
            self.assertEqual(build_proc.returncode, 0, msg=f"stderr={build_proc.stderr}")

            runner = out_dir / "skills" / "ad-intake" / "scripts" / "auto_dev.py"
            self.assertTrue(runner.is_file(), f"missing built runner {runner}")

            run_proc = subprocess.run(
                [sys.executable, str(runner), "--work-dir", str(work_dir), "intake", "start", "--name", "demo"],
                capture_output=True,
                text=True,
                check=False,
                env=_clean_env(home_dir, tmp_dir, drop_pythonpath=True),
            )
            self.assertEqual(run_proc.returncode, 0, msg=f"stdout={run_proc.stdout} stderr={run_proc.stderr}")
            data = json.loads(run_proc.stdout)
            self.assertEqual(data.get("status"), "STARTED")


if __name__ == "__main__":
    unittest.main()
