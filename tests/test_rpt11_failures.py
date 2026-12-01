"""RPT-11: auto-dev failures 台帳の精度向上の受入・単体テスト。"""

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

from auto_developer.cli import main
from auto_developer.learning import collect_failures, format_failures_summary


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


class TestRPT11Failures(unittest.TestCase):
    """RPT-11: _FailedTest・failed_section/kind・recency・by_phase 順の仕様テスト。"""

    def test_failed_test_loader_records_last_component_not_unittest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 97: RPT-11\n",
                encoding="utf-8",
            )
            log_file = ev_dir / "verify_logs" / "task_1" / "attempt_1.txt"
            log_file.parent.mkdir(parents=True)
            log_file.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "=== [4/4] Running Python unit and acceptance tests ===\n"
                "ERROR: test_foo (unittest.loader._FailedTest.test_foo)\n"
                "FAIL: test_one (test_beta.TestBeta.test_one)\n"
                "FAIL: test_two (tests.test_gamma.TestGamma.test_two)\n",
                encoding="utf-8",
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            log_failures = ledger["verify_log_failures"]
            self.assertEqual(len(log_failures), 1)
            mods = log_failures[0]["failing_modules"]
            self.assertNotIn("unittest", mods)
            self.assertEqual(mods, ["test_foo", "test_beta", "test_gamma"])
            self.assertEqual(
                log_failures[0]["failed_section"],
                "[4/4] Running Python unit and acceptance tests",
            )
            self.assertEqual(log_failures[0]["kind"], "tests")

    def test_verify_log_failed_section_and_kind_for_non_test_and_no_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 97: RPT-11\n",
                encoding="utf-8",
            )

            # Ruff failure with [2/4] header and a non-[k/n] === ... === banner after it
            ruff_log = ev_dir / "archive" / "phase87" / "verify_logs" / "task_1" / "attempt_1.txt"
            ruff_log.parent.mkdir(parents=True)
            ruff_log.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "=== [1/4] Checking protected file invariants ===\n"
                "=== [2/4] Running Ruff linter (if available) ===\n"
                "=== Starting custom diagnostic ===\n"
                "src/foo.py:1:1: F401 unused import\n",
                encoding="utf-8",
            )

            # Log without any [k/n] section header, only generic === ... ===
            plain_log = ev_dir / "archive" / "phase88" / "verify_logs" / "task_2" / "attempt_1.txt"
            plain_log.parent.mkdir(parents=True)
            plain_log.write_text(
                "task_id: 2\nexit_code: 1\n\n"
                "=== Some Test Output Banner ===\n"
                "mypy failed with exit code 1\n",
                encoding="utf-8",
            )

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            by_path = {item["path"]: item for item in ledger["verify_log_failures"]}
            ruff_item = by_path[".git/nightly_evidence/archive/phase87/verify_logs/task_1/attempt_1.txt"]
            self.assertEqual(ruff_item["failed_section"], "[2/4] Running Ruff linter (if available)")
            self.assertEqual(ruff_item["kind"], "other")

            plain_item = by_path[".git/nightly_evidence/archive/phase88/verify_logs/task_2/attempt_1.txt"]
            self.assertIsNone(plain_item["failed_section"])
            self.assertEqual(plain_item["kind"], "other")

    def test_recency_and_phase_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 97: RPT-11\n",
                encoding="utf-8",
            )

            events = [
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "checker_review",
                        "phase": "Phase 91",
                        "task_id": "1",
                        "decision": "REJECT",
                        "reason": "old reject",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 101,
                        "event": "checker_review",
                        "phase": "Phase 80",
                        "task_id": "2",
                        "decision": "REJECT",
                        "reason": "older reject",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 102,
                        "event": "verify_step",
                        "phase": "Phase 88",
                        "task_id": "1",
                        "result": "FAILED",
                        "attempt": 1,
                        "exit_code": 1,
                    }
                ),
            ]
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

            hist_90 = ev_dir / "archive" / "phase90" / "reviews" / "task_1" / "history" / "1"
            hist_90.mkdir(parents=True)
            (hist_90 / "review.json").write_text(
                json.dumps({"task_id": "1", "decision": "REJECT", "reason": "hist-90"}),
                encoding="utf-8",
            )

            log_95 = ev_dir / "archive" / "phase95" / "verify_logs" / "task_1" / "attempt_1.txt"
            log_95.parent.mkdir(parents=True)
            log_95.write_text("task_id: 1\nexit_code: 1\n\nboom\n", encoding="utf-8")

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)

            recency = ledger["recency"]
            self.assertEqual(
                recency["checker_reject"],
                {"last_phase": "Phase 91", "phases_since_last": 6},
            )
            self.assertEqual(
                recency["verify_failure"],
                {"last_phase": "Phase 88", "phases_since_last": 9},
            )
            self.assertEqual(
                recency["rollback"],
                {"last_phase": None, "phases_since_last": None},
            )
            self.assertEqual(
                recency["review_history_reject"],
                {"last_phase": "Phase 90", "phases_since_last": 7},
            )
            self.assertEqual(
                recency["failing_verify_log"],
                {"last_phase": "Phase 95", "phases_since_last": 2},
            )

            # With --phase 80, recency only reflects filtered records
            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                filtered = collect_failures(root, phase="80")
            self.assertEqual(
                filtered["recency"]["checker_reject"],
                {"last_phase": "Phase 80", "phases_since_last": 17},
            )
            self.assertEqual(
                filtered["recency"]["failing_verify_log"],
                {"last_phase": None, "phases_since_last": None},
            )

    def test_recency_when_current_phase_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (ev_dir / "events.jsonl").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "rollback_step",
                        "phase": "Phase 50",
                        "task_id": "1",
                        "reason": "rb",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            ledger = collect_failures(root)
            self.assertEqual(
                ledger["recency"]["rollback"],
                {"last_phase": "Phase 50", "phases_since_last": None},
            )

    def test_by_phase_sorted_numerically_and_summary_includes_recency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 100: RPT-11\n",
                encoding="utf-8",
            )
            # Intentionally out-of-order phases, including 8 vs 12 and unknown
            events = [
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 1,
                        "event": "checker_review",
                        "phase": "Phase 95",
                        "task_id": "1",
                        "decision": "REJECT",
                        "reason": "r95",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 2,
                        "event": "checker_review",
                        "phase": None,
                        "task_id": "2",
                        "decision": "REJECT",
                        "reason": "r-unknown",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 3,
                        "event": "checker_review",
                        "phase": "Phase 12",
                        "task_id": "3",
                        "decision": "REJECT",
                        "reason": "r12",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 4,
                        "event": "checker_review",
                        "phase": "Phase 8",
                        "task_id": "4",
                        "decision": "REJECT",
                        "reason": "r8",
                    }
                ),
            ]
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                rc = main(["--work-dir", str(root), "failures", "--json"])
            self.assertEqual(rc, 0)

            ledger = collect_failures(root)
            self.assertEqual(
                list(ledger["by_phase"].keys()),
                ["Phase 8", "Phase 12", "Phase 95", "unknown"],
            )

            summary = format_failures_summary(ledger)
            by_phase_section = summary.split("By Phase:\n", 1)[1].split("\n\n", 1)[0]
            phase_lines = [line.strip() for line in by_phase_section.splitlines()]
            self.assertTrue(phase_lines[0].startswith("- Phase 8:"))
            self.assertTrue(phase_lines[1].startswith("- Phase 12:"))
            self.assertTrue(phase_lines[2].startswith("- Phase 95:"))
            self.assertTrue(phase_lines[3].startswith("- unknown:"))

            self.assertIn("Recency:", summary)
            self.assertIn("checker_reject: Phase 95", summary)
            self.assertIn("5", summary)


if __name__ == "__main__":
    unittest.main()
