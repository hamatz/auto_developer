"""GATE-30: Red-First の一時クローン実行で読み込み時の BaseException をエラーとして数えるテスト (Red-First)."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.verifier import verify_red_first_tests


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


class TestGate30RedFirstLoadBaseException(unittest.TestCase):
    """GATE-30: loadTestsFromName で起きた BaseException（SystemExit など）をエラーとして数える。"""

    def test_imported_module_system_exit_is_confirmed_as_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "src" / "app" / "calc.py").write_text(
                "raise SystemExit(2)\n",
                encoding="utf-8",
            )
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (repo / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
            (repo / "tests").mkdir(parents=True, exist_ok=True)
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "chore: initial module raising SystemExit")
            checkpoint = _git(repo, "rev-parse", "HEAD")

            (repo / "src" / "app" / "calc.py").write_text(
                "def ok() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_sysexit.py").write_text(
                "import unittest\n"
                "from app import calc\n\n"
                "class TestSysExit(unittest.TestCase):\n"
                "    def test_ok(self) -> None:\n"
                "        self.assertEqual(calc.ok(), 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_sysexit.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            self.assertEqual(len(res["file_results"]), 1)
            entry = res["file_results"][0]
            self.assertEqual(entry["result"], "CONFIRMED")
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("SystemExit", entry["reason_detail"])
            self.assertEqual(entry["current_result"], "PASSED")

    def test_imported_module_keyboard_interrupt_is_confirmed_as_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "src" / "app" / "calc.py").write_text(
                "raise KeyboardInterrupt('interrupted during import')\n",
                encoding="utf-8",
            )
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (repo / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
            (repo / "tests").mkdir(parents=True, exist_ok=True)
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "chore: initial module raising KeyboardInterrupt")
            checkpoint = _git(repo, "rev-parse", "HEAD")

            (repo / "src" / "app" / "calc.py").write_text(
                "def ok() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_kbd.py").write_text(
                "import unittest\n"
                "from app import calc\n\n"
                "class TestKbd(unittest.TestCase):\n"
                "    def test_ok(self) -> None:\n"
                "        self.assertEqual(calc.ok(), 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_kbd.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            self.assertEqual(len(res["file_results"]), 1)
            entry = res["file_results"][0]
            self.assertEqual(entry["result"], "CONFIRMED")
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("KeyboardInterrupt", entry["reason_detail"])
            self.assertEqual(entry["current_result"], "PASSED")


if __name__ == "__main__":
    unittest.main()
