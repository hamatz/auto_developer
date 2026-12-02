"""RPT-13: Python 3.10 の unittest.loader._FailedTest 読み込み失敗行の単体テスト。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from auto_developer.learning import collect_failures


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


class TestRPT13Python310FailedTest(unittest.TestCase):
    """RPT-13: Python 3.10 形式と 3.11+ 形式の _FailedTest 行の扱い。"""

    def test_python310_failed_test_records_name_before_parens_not_unittest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 98: RPT-13\n",
                encoding="utf-8",
            )
            log_file = ev_dir / "verify_logs" / "task_1" / "attempt_1.txt"
            log_file.parent.mkdir(parents=True)
            log_file.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "=== [4/4] Running Python unit and acceptance tests ===\n"
                "ERROR: test_foo (unittest.loader._FailedTest)\n"
                "ERROR: test_bar (unittest.loader._FailedTest.test_bar)\n"
                "FAIL: test_one (tests.test_baz.TestBaz.test_one)\n"
                "FAIL test_q (test_q.TestQ)\n"
                "FAIL: test_two (test_qux.TestQux.test_two)\n",
                encoding="utf-8",
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            log_failures = ledger["verify_log_failures"]
            self.assertEqual(len(log_failures), 1)
            mods = log_failures[0]["failing_modules"]
            self.assertNotIn("unittest", mods)
            self.assertEqual(mods, ["test_foo", "test_bar", "test_baz", "test_q", "test_qux"])
