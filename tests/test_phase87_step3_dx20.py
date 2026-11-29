"""Phase 87 Step 3 (DX-20): Red-First tests for *.egg-info/ and .venv/ in init .gitignore."""

from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import DEFAULT_GITIGNORE_ENTRIES
from auto_developer.cli import main as cli_main

_REPO_ROOT = Path(__file__).resolve().parent.parent
_EXAMPLE_GITIGNORE = _REPO_ROOT / "examples" / "two-teams" / ".gitignore"


class TestPhase87Step3Dx20(unittest.TestCase):
    """DX-20: init .gitignore template and example .gitignore include *.egg-info/ and .venv/."""

    def test_default_gitignore_entries_include_egg_info_and_venv(self) -> None:
        self.assertIn("*.egg-info/", DEFAULT_GITIGNORE_ENTRIES)
        self.assertIn(".venv/", DEFAULT_GITIGNORE_ENTRIES)

    def test_init_creates_gitignore_ignoring_egg_info_and_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["--work-dir", str(repo), "init"])
            self.assertEqual(rc, 0)

            gitignore = repo / ".gitignore"
            self.assertTrue(gitignore.is_file())
            lines = {line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()}
            self.assertIn("*.egg-info/", lines)
            self.assertIn(".venv/", lines)

            # Verify git actually ignores untracked files under *.egg-info/ and .venv/
            egg_dir = repo / "src" / "sample.egg-info"
            egg_dir.mkdir(parents=True)
            (egg_dir / "PKG-INFO").write_text("Name: sample\n", encoding="utf-8")
            venv_dir = repo / ".venv"
            venv_dir.mkdir()
            (venv_dir / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")

            status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertNotIn("sample.egg-info", status)
            self.assertNotIn(".venv", status)

    def test_init_appends_only_missing_entries_to_existing_gitignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            gitignore = repo / ".gitignore"
            gitignore.write_text(".dev/\n.venv/\n", encoding="utf-8")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["--work-dir", str(repo), "init"])
            self.assertEqual(rc, 0)

            lines = [line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()]
            self.assertIn("*.egg-info/", lines)
            self.assertEqual(lines.count(".venv/"), 1)
            self.assertEqual(lines.count(".dev/"), 1)

    def test_examples_two_teams_gitignore_includes_egg_info_and_venv(self) -> None:
        self.assertTrue(_EXAMPLE_GITIGNORE.is_file())
        lines = {line.strip() for line in _EXAMPLE_GITIGNORE.read_text(encoding="utf-8").splitlines()}
        self.assertIn("*.egg-info/", lines)
        self.assertIn(".venv/", lines)


if __name__ == "__main__":
    unittest.main()
