"""SBX-12: 一時クローンへの削除と名前の変更の同期および空ディレクトリ削除のテスト."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

src_dir = str(Path(__file__).resolve().parent.parent / "src")
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

from auto_developer.verifier import RedTestVerifier, verify_red_first_tests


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

    (repo / ".gitignore").write_text("ignored_dir/\n.env\n", encoding="utf-8")
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (repo / "src" / "oldpkg").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "oldpkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "oldpkg" / "mod.py").write_text(
        "VALUE = 42\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "test_existing.py").write_text(
        "import unittest\n"
        "from app.calc import add\n\n"
        "class TestExisting(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(1, 2), 3)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: initial commit")
    return _git(repo, "rev-parse", "HEAD")


class TestSbx12DeletedAndRenamedSync(unittest.TestCase):
    """SBX-12: 削除・名前の変更の元パスと空ディレクトリが一時クローンから消えること。"""

    def test_staged_deletion_removes_file_and_empty_namespace_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            _git(repo, "rm", "-r", "src/oldpkg")
            (repo / "tests" / "test_removed.py").write_text(
                "import importlib\n"
                "import unittest\n\n"
                "class TestRemoved(unittest.TestCase):\n"
                "    def test_oldpkg_cannot_be_imported(self):\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('oldpkg')\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_removed.py"])
            self.assertEqual(res["result"], "CONFIRMED", f"Expected CONFIRMED, got {res}")
            entry = res["file_results"][0]
            self.assertEqual(entry["current_result"], "PASSED")
            self.assertEqual(entry["current_reason"], "ALREADY_GREEN")

    def test_unstaged_deletion_removes_file_and_empty_namespace_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            shutil.rmtree(repo / "src" / "oldpkg")
            (repo / "tests" / "test_removed.py").write_text(
                "import importlib\n"
                "import unittest\n\n"
                "class TestRemoved(unittest.TestCase):\n"
                "    def test_oldpkg_cannot_be_imported(self):\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('oldpkg')\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_removed.py"])
            self.assertEqual(res["result"], "CONFIRMED", f"Expected CONFIRMED, got {res}")
            entry = res["file_results"][0]
            self.assertEqual(entry["current_result"], "PASSED")

    def test_staged_rename_copies_new_path_and_removes_old_path_and_empty_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            (repo / "src" / "newpkg").mkdir(parents=True, exist_ok=True)
            _git(repo, "mv", "src/oldpkg/__init__.py", "src/newpkg/__init__.py")
            _git(repo, "mv", "src/oldpkg/mod.py", "src/newpkg/mod.py")
            (repo / "tests" / "test_moved.py").write_text(
                "import importlib\n"
                "import unittest\n"
                "from newpkg.mod import VALUE\n\n"
                "class TestMoved(unittest.TestCase):\n"
                "    def test_moved_module(self):\n"
                "        self.assertEqual(VALUE, 42)\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('oldpkg')\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_moved.py"])
            self.assertEqual(res["result"], "CONFIRMED", f"Expected CONFIRMED, got {res}")
            entry = res["file_results"][0]
            self.assertEqual(entry["result"], "CONFIRMED")
            self.assertEqual(entry["reason"], "IMPORT_ERROR")
            self.assertEqual(entry["current_result"], "PASSED")

    def test_candidate_verifier_sees_deletion_in_isolated_clone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_repo(repo)
            shutil.rmtree(repo / "src" / "oldpkg")

            verifier = RedTestVerifier(repo_dir=repo)
            code = (
                "import importlib\n"
                "import unittest\n\n"
                "class TestCandidate(unittest.TestCase):\n"
                "    def test_oldpkg_missing(self):\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('oldpkg')\n"
            )
            res = verifier.verify_candidate_test(code)
            self.assertFalse(res.is_reproduced, f"Expected ALREADY_GREEN, got {res.reason}: {res.output}")
            self.assertEqual(res.reason, "ALREADY_GREEN")


if __name__ == "__main__":
    unittest.main()
