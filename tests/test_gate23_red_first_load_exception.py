"""GATE-23: Red-First の一時クローン実行で読み込み例外をエラーとして数えるテスト (Red-First)."""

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


def _init_repo(repo: Path) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")
    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "calc.py").write_text(
        "def existing_fn() -> int:\n    return 1\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: initial commit")
    return _git(repo, "rev-parse", "HEAD")


class TestGate23RedFirstLoadException(unittest.TestCase):
    """GATE-23: loadTestsFromName で起きた読み込み例外を種類を問わずエラーとして数える。"""

    def test_module_top_level_attribute_error_is_confirmed_as_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            # モジュール先頭でまだない属性 (calc.new_api) を参照するテスト
            (repo / "tests" / "test_attr.py").write_text(
                "import unittest\n"
                "from app import calc\n\n"
                "TARGET_FN = calc.new_api\n\n"
                "class TestAttr(unittest.TestCase):\n"
                "    def test_new_api(self) -> None:\n"
                "        self.assertEqual(TARGET_FN(), 42)\n",
                encoding="utf-8",
            )
            (repo / "src" / "app" / "calc.py").write_text(
                "def existing_fn() -> int:\n    return 1\n\n"
                "def new_api() -> int:\n    return 42\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_attr.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            self.assertEqual(len(res["file_results"]), 1)
            entry = res["file_results"][0]
            self.assertEqual(entry["result"], "CONFIRMED")
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("AttributeError", entry["reason_detail"])
            self.assertEqual(entry["current_result"], "PASSED")

    def test_module_top_level_name_error_is_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            (repo / "tests" / "test_name.py").write_text(
                "import unittest\n\n"
                "VAL = undefined_symbol\n\n"
                "class TestName(unittest.TestCase):\n"
                "    def test_val(self) -> None:\n"
                "        self.assertEqual(VAL, 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_name.py"])
            self.assertEqual(res["result"], "NOT_GREEN")
            self.assertEqual(len(res["file_results"]), 1)
            entry = res["file_results"][0]
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("NameError", entry["reason_detail"])

    def test_imported_module_runtime_error_is_confirmed_as_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "src" / "app" / "calc.py").write_text(
                "raise RuntimeError('not ready')\n",
                encoding="utf-8",
            )
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (repo / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
            (repo / "tests").mkdir(parents=True, exist_ok=True)
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "chore: initial broken calc")
            checkpoint = _git(repo, "rev-parse", "HEAD")

            (repo / "src" / "app" / "calc.py").write_text(
                "def ok() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_rt.py").write_text(
                "import unittest\n"
                "from app import calc\n\n"
                "class TestRt(unittest.TestCase):\n"
                "    def test_ok(self) -> None:\n"
                "        self.assertEqual(calc.ok(), 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_rt.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            entry = res["file_results"][0]
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("RuntimeError", entry["reason_detail"])
            self.assertEqual(entry["current_result"], "PASSED")

    def test_imported_module_syntax_error_is_confirmed_as_unhandled_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "src" / "app" / "calc.py").write_text(
                "def broken(:\n    pass\n",
                encoding="utf-8",
            )
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (repo / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
            (repo / "tests").mkdir(parents=True, exist_ok=True)
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "chore: initial syntax error calc")
            checkpoint = _git(repo, "rev-parse", "HEAD")

            (repo / "src" / "app" / "calc.py").write_text(
                "def fixed() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_syn.py").write_text(
                "import unittest\n"
                "from app import calc\n\n"
                "class TestSyn(unittest.TestCase):\n"
                "    def test_fixed(self) -> None:\n"
                "        self.assertEqual(calc.fixed(), 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_syn.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            entry = res["file_results"][0]
            self.assertEqual(entry["reason"], "UNHANDLED_EXCEPTION")
            self.assertIn("SyntaxError", entry["reason_detail"])
            self.assertEqual(entry["current_result"], "PASSED")

    def test_import_error_still_reports_import_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            (repo / "src" / "app" / "new_mod.py").write_text(
                "def fn() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_imp.py").write_text(
                "import unittest\n"
                "from app.new_mod import fn\n\n"
                "class TestImp(unittest.TestCase):\n"
                "    def test_fn(self) -> None:\n"
                "        self.assertEqual(fn(), 1)\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_imp.py"])
            self.assertEqual(res["result"], "CONFIRMED")
            entry = res["file_results"][0]
            self.assertEqual(entry["reason"], "IMPORT_ERROR")
            self.assertEqual(entry["current_result"], "PASSED")

    def test_empty_test_file_without_exception_still_reports_no_tests_ran(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            (repo / "tests" / "test_empty.py").write_text(
                "import unittest\n\n"
                "class TestEmpty(unittest.TestCase):\n"
                "    pass\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_empty.py"])
            self.assertEqual(res["result"], "NOT_RED")
            entry = res["file_results"][0]
            self.assertEqual(entry["reason"], "NO_TESTS_RAN")


if __name__ == "__main__":
    unittest.main()
