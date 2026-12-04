"""RPT-18: auto-dev failures 台帳の checker_notes と /nightly-learn 連携テスト。"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from auto_developer.cli import main
from auto_developer.learning import collect_failures, format_failures_summary

NIGHTLY_LEARN_SKILL = _REPO_ROOT / "skills" / "nightly-learn" / "SKILL.md"


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


class TestRPT18FailuresCheckerNotes(unittest.TestCase):
    """RPT-18: checker_notes の収集・件数・要約・--phase 絞り込みの仕様テスト。"""

    def test_collects_checker_notes_from_direct_and_archive_records_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 103: checker_notes\n",
                encoding="utf-8",
            )

            # 1. archive/phase101: history/1 (APPROVE with notes) + task_1.json (no checker_notes)
            arch_hist = ev_dir / "archive" / "phase101" / "reviews" / "task_1" / "history" / "1"
            arch_hist.mkdir(parents=True)
            (arch_hist / "review.json").write_text(
                json.dumps(
                    {
                        "task_id": "1",
                        "decision": "APPROVE",
                        "checker_notes": ["arch-note-1", "arch-note-2"],
                    }
                ),
                encoding="utf-8",
            )
            arch_latest = ev_dir / "archive" / "phase101" / "reviews" / "task_2.json"
            arch_latest.write_text(
                json.dumps({"task_id": "2", "decision": "APPROVE"}),
                encoding="utf-8",
            )

            # 2. direct (Phase 103): history/1 (undecided "" with note), task_3.json (REJECT with note)
            dir_hist = ev_dir / "reviews" / "task_3" / "history" / "1"
            dir_hist.mkdir(parents=True)
            (dir_hist / "review.json").write_text(
                json.dumps(
                    {
                        "task_id": "3",
                        "decision": "",
                        "checker_notes": ["direct-hist-note"],
                    }
                ),
                encoding="utf-8",
            )
            dir_latest = ev_dir / "reviews" / "task_3.json"
            dir_latest.write_text(
                json.dumps(
                    {
                        "task_id": "3",
                        "decision": "REJECT",
                        "checker_notes": ["direct-latest-note-1", "direct-latest-note-2"],
                    }
                ),
                encoding="utf-8",
            )

            # 3. Records with empty / invalid / corrupt checker_notes or non-UTF-8 bytes
            empty_notes = ev_dir / "reviews" / "task_4.json"
            empty_notes.write_text(
                json.dumps({"task_id": "4", "decision": "APPROVE", "checker_notes": []}),
                encoding="utf-8",
            )
            corrupt_hist = ev_dir / "reviews" / "task_4" / "history" / "1"
            corrupt_hist.mkdir(parents=True)
            (corrupt_hist / "review.json").write_bytes(b"\xff\xfe{not-json")

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            self.assertEqual(ledger["counts"]["checker_notes"], 5)
            notes_entries = ledger["checker_notes"]
            self.assertEqual(len(notes_entries), 3)

            by_path = {entry["path"]: entry for entry in notes_entries}
            arch_entry = by_path[".git/nightly_evidence/archive/phase101/reviews/task_1/history/1/review.json"]
            self.assertEqual(arch_entry["phase"], "Phase 101")
            self.assertEqual(arch_entry["task_id"], "1")
            self.assertEqual(arch_entry["decision"], "APPROVE")
            self.assertEqual(arch_entry["notes"], ["arch-note-1", "arch-note-2"])

            hist_entry = by_path[".git/nightly_evidence/reviews/task_3/history/1/review.json"]
            self.assertEqual(hist_entry["phase"], "Phase 103")
            self.assertEqual(hist_entry["task_id"], "3")
            self.assertEqual(hist_entry["decision"], "")
            self.assertEqual(hist_entry["notes"], ["direct-hist-note"])

            latest_entry = by_path[".git/nightly_evidence/reviews/task_3.json"]
            self.assertEqual(latest_entry["phase"], "Phase 103")
            self.assertEqual(latest_entry["task_id"], "3")
            self.assertEqual(latest_entry["decision"], "REJECT")
            self.assertEqual(latest_entry["notes"], ["direct-latest-note-1", "direct-latest-note-2"])

    def test_phase_filter_scopes_checker_notes_and_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 103: test\n",
                encoding="utf-8",
            )
            p101 = ev_dir / "archive" / "phase101" / "reviews" / "task_1.json"
            p101.parent.mkdir(parents=True)
            p101.write_text(
                json.dumps({"task_id": "1", "decision": "APPROVE", "checker_notes": ["p101-note"]}),
                encoding="utf-8",
            )
            p103 = ev_dir / "reviews" / "task_2.json"
            p103.parent.mkdir(parents=True)
            p103.write_text(
                json.dumps({"task_id": "2", "decision": "APPROVE", "checker_notes": ["p103-note-a", "p103-note-b"]}),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with (
                mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")),
                redirect_stdout(buf),
            ):
                rc = main(["--work-dir", str(root), "failures", "--phase", "101", "--json"])
            self.assertEqual(rc, 0)
            d101 = json.loads(buf.getvalue())
            self.assertEqual(d101["counts"]["checker_notes"], 1)
            self.assertEqual(len(d101["checker_notes"]), 1)
            self.assertEqual(d101["checker_notes"][0]["notes"], ["p101-note"])

            buf_103 = io.StringIO()
            with (
                mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")),
                redirect_stdout(buf_103),
            ):
                rc_103 = main(["--work-dir", str(root), "failures", "--phase", "103", "--json"])
            self.assertEqual(rc_103, 0)
            d103 = json.loads(buf_103.getvalue())
            self.assertEqual(d103["counts"]["checker_notes"], 2)
            self.assertEqual(len(d103["checker_notes"]), 1)
            self.assertEqual(d103["checker_notes"][0]["notes"], ["p103-note-a", "p103-note-b"])

    def test_format_failures_summary_shows_up_to_10_newest_checker_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 103: summary\n",
                encoding="utf-8",
            )

            # Archive phase 100: 3 notes (note-1..note-3)
            p100 = ev_dir / "archive" / "phase100" / "reviews" / "task_1.json"
            p100.parent.mkdir(parents=True)
            p100.write_text(
                json.dumps(
                    {
                        "task_id": "1",
                        "decision": "APPROVE",
                        "checker_notes": ["note-1", "note-2", "note-3"],
                    }
                ),
                encoding="utf-8",
            )

            # Direct phase 103: 9 notes across tasks 1..9 (note-4..note-12) -> total 12 notes
            reviews_dir = ev_dir / "reviews"
            reviews_dir.mkdir(parents=True)
            for idx in range(1, 10):
                (reviews_dir / f"task_{idx}.json").write_text(
                    json.dumps(
                        {
                            "task_id": str(idx),
                            "decision": "APPROVE",
                            "checker_notes": [f"note-{idx + 3}"],
                        }
                    ),
                    encoding="utf-8",
                )

            ledger = collect_failures(root)
            self.assertEqual(ledger["counts"]["checker_notes"], 12)
            summary = format_failures_summary(ledger)

            self.assertIn("Recent Checker Notes (up to 10):", summary)
            self.assertIn("[Phase 103 task 9] note-12", summary)
            self.assertIn("[Phase 100 task 1] note-3", summary)
            self.assertNotIn("note-1\n", summary)
            self.assertNotIn("note-2\n", summary)

            # Verify ordering: Phase 103 task 9 appears before Phase 100 task 1
            self.assertLess(
                summary.index("[Phase 103 task 9] note-12"),
                summary.index("[Phase 100 task 1] note-3"),
            )


class TestRPT18NightlyLearnSkill(unittest.TestCase):
    """RPT-18: /nightly-learn スキルが checker_notes を読む対象に含めることを検証。"""

    def test_nightly_learn_skill_includes_checker_notes(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("checker_notes", text)


if __name__ == "__main__":
    unittest.main()
