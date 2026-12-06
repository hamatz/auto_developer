"""RPT-19: 履歴のあるタスクの最新の記録を読まず、同じ査読を二度数えないことの検証。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from auto_developer.learning import collect_failures, format_failures_summary


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


def _write_review(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class TestRPT19CheckerNotesDedup(unittest.TestCase):
    """RPT-19: 履歴のあるタスクでは履歴だけを読み、最新の記録を読まない。"""

    def test_history_only_latest_only_and_both_direct(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 104: rpt19\n",
                encoding="utf-8",
            )

            # 1. 履歴だけ (task_1)
            _write_review(
                ev_dir / "reviews" / "task_1" / "history" / "1" / "review.json",
                {"task_id": "1", "decision": "APPROVE", "checker_notes": ["hist-only-note"]},
            )

            # 2. 最新の記録だけ (task_2, GATE-12 より前の形式)
            _write_review(
                ev_dir / "reviews" / "task_2.json",
                {"task_id": "2", "decision": "APPROVE", "checker_notes": ["latest-only-note"]},
            )

            # 3. 両方 (task_3: history/1, history/2 と task_3.json) -> 履歴だけ読む
            _write_review(
                ev_dir / "reviews" / "task_3" / "history" / "1" / "review.json",
                {"task_id": "3", "decision": "REJECT", "checker_notes": ["both-hist-1"]},
            )
            _write_review(
                ev_dir / "reviews" / "task_3" / "history" / "2" / "review.json",
                {"task_id": "3", "decision": "APPROVE", "checker_notes": ["both-hist-2"]},
            )
            _write_review(
                ev_dir / "reviews" / "task_3.json",
                {"task_id": "3", "decision": "APPROVE", "checker_notes": ["both-hist-2", "latest-dup-note"]},
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            self.assertEqual(ledger["counts"]["checker_notes"], 4)
            paths = [entry["path"] for entry in ledger["checker_notes"]]
            self.assertEqual(
                paths,
                [
                    ".git/nightly_evidence/reviews/task_1/history/1/review.json",
                    ".git/nightly_evidence/reviews/task_2.json",
                    ".git/nightly_evidence/reviews/task_3/history/1/review.json",
                    ".git/nightly_evidence/reviews/task_3/history/2/review.json",
                ],
            )
            summary = format_failures_summary(ledger)
            self.assertIn("checker_notes=4", summary)
            self.assertIn("hist-only-note", summary)
            self.assertIn("latest-only-note", summary)
            self.assertIn("both-hist-1", summary)
            self.assertIn("both-hist-2", summary)
            self.assertNotIn("latest-dup-note", summary)

    def test_corrupt_history_does_not_fallback_to_latest_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 104: rpt19\n",
                encoding="utf-8",
            )

            corrupt_hist = ev_dir / "reviews" / "task_4" / "history" / "1" / "review.json"
            corrupt_hist.parent.mkdir(parents=True, exist_ok=True)
            corrupt_hist.write_bytes(b"\xff\xfe{not-json")

            _write_review(
                ev_dir / "reviews" / "task_4.json",
                {"task_id": "4", "decision": "APPROVE", "checker_notes": ["should-not-read"]},
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            self.assertEqual(ledger["counts"]["checker_notes"], 0)
            self.assertEqual(ledger["checker_notes"], [])

    def test_archive_and_direct_scope_independently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 104: rpt19\n",
                encoding="utf-8",
            )

            # archive/phase101: task_1 には履歴と最新の両方がある -> 履歴だけ読む
            _write_review(
                ev_dir / "archive" / "phase101" / "reviews" / "task_1" / "history" / "1" / "review.json",
                {"task_id": "1", "decision": "APPROVE", "checker_notes": ["arch-hist-note"]},
            )
            _write_review(
                ev_dir / "archive" / "phase101" / "reviews" / "task_1.json",
                {"task_id": "1", "decision": "APPROVE", "checker_notes": ["arch-latest-dup"]},
            )

            # direct: 同じ task_1 だが履歴はない -> 最新の記録を読む
            _write_review(
                ev_dir / "reviews" / "task_1.json",
                {"task_id": "1", "decision": "APPROVE", "checker_notes": ["direct-latest-only"]},
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            self.assertEqual(ledger["counts"]["checker_notes"], 2)
            paths = [entry["path"] for entry in ledger["checker_notes"]]
            self.assertEqual(
                paths,
                [
                    ".git/nightly_evidence/archive/phase101/reviews/task_1/history/1/review.json",
                    ".git/nightly_evidence/reviews/task_1.json",
                ],
            )


if __name__ == "__main__":
    unittest.main()
