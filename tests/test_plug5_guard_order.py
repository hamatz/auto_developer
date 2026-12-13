"""Tests for PLUG-5: guard hook denies must precede intake approve force_ask."""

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


def _clean_env(home: Path, tmpdir: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmpdir)
    return env


class TestPlug5GuardOrder(unittest.TestCase):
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

    def test_intake_approve_chained_with_deny_targets_is_denied(self) -> None:
        commands = [
            "auto-dev intake approve --name demo; rm -rf ~/.gemini/config/plugins/auto-developer",
            "auto-dev intake approve --name demo && rm -rf $HOME/.gemini/config/plugins/auto-developer-next",
            "auto-dev intake approve --name demo && echo x > .git/nightly_evidence/land_state.json",
            "auto-dev intake approve --name demo | tee .git/nightly_evidence/events.jsonl",
            "auto-dev intake approve --name demo; cat ~/.config/auto-developer/.env",
            "auto-dev intake approve --name demo && echo '{}' > .dev/intake/demo/approval.json",
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                res = self._run_guard(cmd)
                self.assertEqual(res.get("decision"), "deny", msg=f"cmd={cmd} res={res}")

    def test_intake_approve_alone_or_with_readonly_is_force_ask(self) -> None:
        commands = [
            "auto-dev intake approve --name demo",
            "auto-dev intake approve --name demo 2>&1",
            "ls .gemini/config/plugins && auto-dev intake approve --name demo",
            "cat .dev/intake/demo/brief.md && auto-dev intake approve --name demo",
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                res = self._run_guard(cmd)
                self.assertEqual(res.get("decision"), "force_ask", msg=f"cmd={cmd} res={res}")


if __name__ == "__main__":
    unittest.main()
