"""SBX-13: XY に D を含んでも作業ツリーにファイル/シンボリックリンクがあれば消さずに写すテスト."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

src_dir = str(Path(__file__).resolve().parent.parent / "src")
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

from auto_developer.verifier import RedTestVerifier


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=check,
    )


def _init_base_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "target.py").write_text('VAL = "base"\n', encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: base")


class TestSbx13SyncConflictFiles(unittest.TestCase):
    """SBX-13: 衝突中の DU / UD やシンボリックリンク、ディレクトリ化、通常削除の同期."""

    def test_du_conflict_preserves_and_copies_worktree_file(self) -> None:
        """DU（自分側で削除・相手側で変更）では作業ツリーのファイルを消さずに写す."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_base_repo(repo)

            _git(repo, "checkout", "-b", "other")
            (repo / "src" / "app" / "target.py").write_text('VAL = "theirs"\n', encoding="utf-8")
            _git(repo, "add", "src/app/target.py")
            _git(repo, "commit", "-m", "feat: theirs update")

            _git(repo, "checkout", "main")
            _git(repo, "rm", "src/app/target.py")
            _git(repo, "commit", "-m", "chore: ours delete")

            merge_res = _git(repo, "merge", "other", check=False)
            self.assertNotEqual(merge_res.returncode, 0)
            status = _git(repo, "status", "--porcelain").stdout
            self.assertIn("DU src/app/target.py", status)
            self.assertTrue((repo / "src" / "app" / "target.py").is_file())

            verifier = RedTestVerifier(repo_dir=repo)
            code = (
                "import unittest\n"
                "from app.target import VAL\n\n"
                "class TestDu(unittest.TestCase):\n"
                "    def test_val_is_theirs(self):\n"
                "        self.assertEqual(VAL, 'theirs')\n"
            )
            res = verifier.verify_candidate_test(code)
            self.assertFalse(res.is_reproduced, f"Expected ALREADY_GREEN, got {res.reason}: {res.output}")
            self.assertEqual(res.reason, "ALREADY_GREEN")

    def test_ud_conflict_preserves_and_copies_worktree_file(self) -> None:
        """UD（自分側で変更・相手側で削除）では作業ツリーのファイルを消さずに写す."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_base_repo(repo)

            _git(repo, "checkout", "-b", "other")
            _git(repo, "rm", "src/app/target.py")
            _git(repo, "commit", "-m", "chore: theirs delete")

            _git(repo, "checkout", "main")
            (repo / "src" / "app" / "target.py").write_text('VAL = "ours"\n', encoding="utf-8")
            _git(repo, "add", "src/app/target.py")
            _git(repo, "commit", "-m", "feat: ours update")

            merge_res = _git(repo, "merge", "other", check=False)
            self.assertNotEqual(merge_res.returncode, 0)
            status = _git(repo, "status", "--porcelain").stdout
            self.assertIn("UD src/app/target.py", status)
            self.assertTrue((repo / "src" / "app" / "target.py").is_file())

            verifier = RedTestVerifier(repo_dir=repo)
            code = (
                "import unittest\n"
                "from app.target import VAL\n\n"
                "class TestUd(unittest.TestCase):\n"
                "    def test_val_is_ours(self):\n"
                "        self.assertEqual(VAL, 'ours')\n"
            )
            res = verifier.verify_candidate_test(code)
            self.assertFalse(res.is_reproduced, f"Expected ALREADY_GREEN, got {res.reason}: {res.output}")
            self.assertEqual(res.reason, "ALREADY_GREEN")

    def test_staged_and_unstaged_deletion_still_remove_from_clone(self) -> None:
        """D  および  D で作業ツリーにファイルがないときは一時クローンから消える."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_base_repo(repo)
            (repo / "src" / "app" / "unstaged.py").write_text("X = 1\n", encoding="utf-8")
            _git(repo, "add", "src/app/unstaged.py")
            _git(repo, "commit", "-m", "chore: add unstaged")

            _git(repo, "rm", "src/app/target.py")
            (repo / "src" / "app" / "unstaged.py").unlink()

            verifier = RedTestVerifier(repo_dir=repo)
            code = (
                "import importlib\n"
                "import unittest\n\n"
                "class TestDeleted(unittest.TestCase):\n"
                "    def test_both_deleted(self):\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('app.target')\n"
                "        with self.assertRaises(ModuleNotFoundError):\n"
                "            importlib.import_module('app.unstaged')\n"
            )
            res = verifier.verify_candidate_test(code)
            self.assertFalse(res.is_reproduced, f"Expected ALREADY_GREEN, got {res.reason}: {res.output}")
            self.assertEqual(res.reason, "ALREADY_GREEN")

    def test_path_replaced_by_directory_removes_old_file_and_copies_new_children(self) -> None:
        """ファイルが消えて同名のディレクトリになったパスは、旧ファイルを消して新しい中身を写す."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_base_repo(repo)
            (repo / "src" / "app" / "became_dir").write_text("old file", encoding="utf-8")
            _git(repo, "add", "src/app/became_dir")
            _git(repo, "commit", "-m", "chore: add file to become dir")

            _git(repo, "rm", "src/app/became_dir")
            (repo / "src" / "app" / "became_dir").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "app" / "became_dir" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "src" / "app" / "became_dir" / "mod.py").write_text("Z = 99\n", encoding="utf-8")

            verifier = RedTestVerifier(repo_dir=repo)
            code = (
                "import unittest\n"
                "from app.became_dir.mod import Z\n\n"
                "class TestDir(unittest.TestCase):\n"
                "    def test_z(self):\n"
                "        self.assertEqual(Z, 99)\n"
            )
            res = verifier.verify_candidate_test(code)
            self.assertFalse(res.is_reproduced, f"Expected ALREADY_GREEN, got {res.reason}: {res.output}")
            self.assertEqual(res.reason, "ALREADY_GREEN")

    def test_ud_conflict_with_symlink_does_not_delete_target_path(self) -> None:
        """UD で作業ツリーがシンボリックリンクのとき、一時クローンからそのパスを消さない."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_base_repo(repo)

            _git(repo, "checkout", "-b", "other")
            _git(repo, "rm", "src/app/target.py")
            _git(repo, "commit", "-m", "chore: theirs delete")

            _git(repo, "checkout", "main")
            (repo / "src" / "app" / "target.py").unlink()
            try:
                (repo / "src" / "app" / "target.py").symlink_to("other_missing.py")
            except OSError as exc:
                self.skipTest(f"symlink not supported: {exc}")
            _git(repo, "add", "src/app/target.py")
            _git(repo, "commit", "-m", "feat: ours symlink")

            merge_res = _git(repo, "merge", "other", check=False)
            self.assertNotEqual(merge_res.returncode, 0)
            self.assertTrue((repo / "src" / "app" / "target.py").is_symlink())

            verifier = RedTestVerifier(repo_dir=repo)
            target_clone = Path(tmp) / "clone_out"
            _git(repo, "clone", "--local", "--no-hardlinks", str(repo), str(target_clone))
            verifier._sync_uncommitted_files(repo, target_clone)
            self.assertTrue(
                (target_clone / "src" / "app" / "target.py").is_symlink(),
                "Symlink path in UD conflict should not be deleted from clone",
            )


if __name__ == "__main__":
    unittest.main()
