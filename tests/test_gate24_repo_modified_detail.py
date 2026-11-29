"""GATE-24: REPO_MODIFIED の reason_detail に変わったパスと変わり方だけを重複なく示すテスト。"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.verifier import RedTestVerifier, verify_red_first_tests


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _init_repo(repo: Path) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "tracked.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "to_delete.txt").write_text("bye\n", encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
    _git(repo, "add", "tracked.py", "to_delete.txt", "tests/__init__.py")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD").strip()


class TestGate24RepoModifiedDetail(unittest.TestCase):
    """GATE-24: REPO_MODIFIED の reason_detail の整形と重複排除を検証する。"""

    def test_repo_modified_reason_detail_lists_only_changed_paths_once_in_order_with_kinds(
        self,
    ) -> None:
        """未変更の未追跡ファイルを含まず、変わったパスだけが重複なくパス順・変わり方付きで出ること。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)

            # テスト実行前から存在する未追跡ファイル（テストはこれらに触らない）
            (repo / "src").mkdir(exist_ok=True)
            (repo / "src" / "m.py").write_text("val = 1\n", encoding="utf-8")

            pwned = repo / "PWNED.txt"
            tracked = repo / "tracked.py"
            to_delete = repo / "to_delete.txt"

            test_file = repo / "tests" / "test_evil.py"
            test_file.write_text(
                "import unittest\n"
                "from pathlib import Path\n\n"
                "class TestEvil(unittest.TestCase):\n"
                "    def test_modify_parent_repo(self):\n"
                f"        Path({str(pwned)!r}).write_text('pwned', encoding='utf-8')\n"
                f"        Path({str(tracked)!r}).write_text('x = 2\\n', encoding='utf-8')\n"
                f"        Path({str(to_delete)!r}).unlink()\n"
                "        self.fail('red')\n",
                encoding="utf-8",
            )

            res = verify_red_first_tests(repo, checkpoint, ["tests/test_evil.py"])
            self.assertEqual(res["result"], "REPO_MODIFIED")
            entry = res["file_results"][0]
            self.assertEqual(entry["result"], "REPO_MODIFIED")

            detail = entry["reason_detail"]
            # 未変更の未追跡ファイルは含まれない
            self.assertNotIn("src/m.py", detail)
            self.assertNotIn("tests/test_evil.py", detail)

            # 変わったパスだけが1回ずつ、パス順に、変わり方付きで含まれる
            self.assertEqual(detail.count("PWNED.txt"), 1, detail)
            self.assertEqual(detail.count("to_delete.txt"), 1, detail)
            self.assertEqual(detail.count("tracked.py"), 1, detail)

            self.assertIn("PWNED.txt (added)", detail)
            self.assertIn("to_delete.txt (deleted)", detail)
            self.assertIn("tracked.py (modified)", detail)

            pos_pwned = detail.index("PWNED.txt (added)")
            pos_delete = detail.index("to_delete.txt (deleted)")
            pos_tracked = detail.index("tracked.py (modified)")
            self.assertLess(pos_pwned, pos_delete)
            self.assertLess(pos_delete, pos_tracked)

    def test_snapshot_changes_for_spaces_non_ascii_and_tree_mode(self) -> None:
        """空白・非ASCIIファイル名と非Gitツリーの前後比較でも重複なく変わり方を返すこと。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_repo(repo)
            verifier = RedTestVerifier(repo_dir=repo)

            (repo / "keep me.txt").write_text("same\n", encoding="utf-8")
            (repo / "my dir").mkdir()
            (repo / "my dir" / "削除対象.txt").write_text("del\n", encoding="utf-8")

            before = verifier._capture_repo_snapshot()

            (repo / "my dir" / "追加 テスト.txt").write_text("add\n", encoding="utf-8")
            (repo / "my dir" / "削除対象.txt").unlink()
            (repo / "tracked.py").write_text("x = 99\n", encoding="utf-8")

            after = verifier._capture_repo_snapshot()

            changes = verifier._compare_repo_snapshots_with_changes(before, after)
            self.assertEqual(
                changes,
                [
                    ("my dir/削除対象.txt", "deleted"),
                    ("my dir/追加 テスト.txt", "added"),
                    ("tracked.py", "modified"),
                ],
            )
            paths_only = verifier._compare_repo_snapshots(before, after)
            self.assertEqual(
                paths_only,
                ["my dir/削除対象.txt", "my dir/追加 テスト.txt", "tracked.py"],
            )

        with tempfile.TemporaryDirectory() as tmp2:
            non_git = Path(tmp2)
            (non_git / "a_del.txt").write_text("1", encoding="utf-8")
            (non_git / "b_mod.txt").write_text("1", encoding="utf-8")
            (non_git / "c_same.txt").write_text("1", encoding="utf-8")
            v2 = RedTestVerifier(repo_dir=non_git)
            before_tree = v2._capture_repo_snapshot()

            (non_git / "a_del.txt").unlink()
            (non_git / "b_mod.txt").write_text("2", encoding="utf-8")
            (non_git / "d_add.txt").write_text("3", encoding="utf-8")
            after_tree = v2._capture_repo_snapshot()

            tree_changes = v2._compare_repo_snapshots_with_changes(before_tree, after_tree)
            self.assertEqual(
                tree_changes,
                [
                    ("a_del.txt", "deleted"),
                    ("b_mod.txt", "modified"),
                    ("d_add.txt", "added"),
                ],
            )
