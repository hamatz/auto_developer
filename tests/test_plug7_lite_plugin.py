"""Tests for PLUG-7: guard hook and skills support Lite mode."""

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
AD_INTAKE_SKILL = REPO_ROOT / "plugin" / "skills" / "ad-intake" / "SKILL.md"
AD_LAND_SKILL = REPO_ROOT / "plugin" / "skills" / "ad-land" / "SKILL.md"


def _clean_env(home: Path, tmpdir: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmpdir)
    return env


class TestPlug7LitePlugin(unittest.TestCase):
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

    def _run_guard(self, command: str) -> dict[str, Any]:
        payload = {
            "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
            "cwd": str(self.work),
        }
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

    def test_guard_lite_mode_force_ask_reason_and_deny_order(self) -> None:
        for cmd in (
            "auto-dev intake approve --name demo --mode lite",
            "auto-dev intake approve --name demo --mode=lite",
            "python3 scripts/auto_dev.py intake approve --mode lite --name demo 2>&1",
        ):
            with self.subTest(cmd=cmd):
                res = self._run_guard(cmd)
                self.assertEqual(res.get("decision"), "force_ask", msg=res)
                reason = str(res.get("reason", ""))
                self.assertIn("Lite mode", reason, msg=res)
                self.assertIn("no cross-family Checker review", reason, msg=res)

        for cmd in (
            "auto-dev intake approve --name demo",
            "auto-dev intake approve --name demo --mode full",
            "auto-dev intake approve --name demo --mode=full",
        ):
            with self.subTest(cmd=cmd):
                res = self._run_guard(cmd)
                self.assertEqual(res.get("decision"), "force_ask", msg=res)
                self.assertNotIn("Lite mode", str(res.get("reason", "")), msg=res)

        for cmd in (
            "auto-dev intake approve --name demo --mode lite; rm -rf ~/.gemini/config/plugins/auto-developer",
            "auto-dev intake approve --name demo --mode=lite && echo x > .git/nightly_evidence/land_state.json",
            "auto-dev intake approve --name demo --mode lite; cat ~/.config/auto-developer/.env",
            "auto-dev intake approve --name demo --mode lite && echo '{}' > .dev/intake/demo/approval.json",
        ):
            with self.subTest(cmd=cmd):
                res = self._run_guard(cmd)
                self.assertEqual(res.get("decision"), "deny", msg=res)

    def test_ad_intake_and_ad_land_skills_document_lite_mode(self) -> None:
        intake_text = AD_INTAKE_SKILL.read_text(encoding="utf-8")
        for token in ("--mode lite", "Lite モード", "NO_API_KEY", "API キー"):
            with self.subTest(skill="ad-intake", token=token):
                self.assertIn(token, intake_text)
        for forbidden in ("APPROVED", "REJECTED", "<plugin-root>"):
            with self.subTest(skill="ad-intake", forbidden=forbidden):
                self.assertNotIn(forbidden, intake_text)

        land_text = AD_LAND_SKILL.read_text(encoding="utf-8")
        for token in ("checker_mode", "lite", "checker=optional", "~/.config/auto-developer/.env", "別 AI 査読なし"):
            with self.subTest(skill="ad-land", token=token):
                self.assertIn(token, land_text)


if __name__ == "__main__":
    unittest.main()
