"""RPT-9: auto-dev failures（失敗の台帳）の受入・単体テスト。"""

from __future__ import annotations

import json
import subprocess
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


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


class TestRPT9Failures(unittest.TestCase):
    """RPT-9: auto-dev failures の仕様テスト。"""

    def test_empty_repo_returns_zero_without_git_or_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                rc = main(["--work-dir", str(root), "failures", "--json"])
            self.assertEqual(rc, 0)
            self.assertFalse((root / ".dev").exists())
            self.assertFalse((root / ".git").exists())

    def test_collects_events_review_history_verify_logs_and_procedure_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)

            # PLAN.md with Phase 96 and 作業手順
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n"
                "## 現在の目標\n"
                "- Phase 96: 失敗の台帳\n\n"
                "## 作業手順\n"
                "<!-- - 【手順】 コメント内の行は数えない -->\n"
                "- 【機械: INV-6】 異系統\n"
                "- 【機械: GATE-15】 Fail-Fast\n"
                "- 【手順】 設計の指針に従う\n\n"
                "## ステップ\n"
                "- 【手順】 別の節は数えない\n",
                encoding="utf-8",
            )

            # events.jsonl (including invalid line, APPROVE, PASSED, and 12 REJECTs)
            events: list[str] = [
                "{invalid json",
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "checker_review",
                        "phase": "Phase 95",
                        "task_id": "1",
                        "decision": "APPROVE",
                        "reason": "looks good",
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 101,
                        "event": "verify_step",
                        "phase": "Phase 95",
                        "task_id": "1",
                        "result": "PASSED",
                        "attempt": 1,
                        "exit_code": 0,
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 102,
                        "event": "verify_step",
                        "phase": "Phase 95",
                        "task_id": "2",
                        "result": "RED_FIRST_NOT_CONFIRMED",
                        "attempt": 1,
                        "exit_code": 2,
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 103,
                        "event": "rollback_step",
                        "phase": "Phase 95",
                        "task_id": "2",
                        "reason": "Strict Fail-Fast",
                    }
                ),
            ]
            for i in range(1, 13):
                ev: dict[str, object] = {
                    "schema": 1,
                    "ts": 200 + i,
                    "event": "checker_review",
                    "phase": "Phase 96" if i >= 11 else "Phase 95",
                    "task_id": str(i),
                    "decision": "REJECT",
                    "reason": f"reject-reason-{i}",
                }
                if i == 12:
                    ev["reproduction_results"] = [
                        {"command": "pytest", "result": "FAIL", "exit_code": 1}
                    ]
                events.append(json.dumps(ev))
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

            # GATE-12 review history: archive/phase95 (REJECT) and direct (APPROVE + REJECT)
            hist_arch = ev_dir / "archive" / "phase95" / "reviews" / "task_2" / "history" / "1"
            hist_arch.mkdir(parents=True)
            (hist_arch / "review.json").write_text(
                json.dumps({"task_id": "2", "decision": "REJECT", "reason": "arch-reject"}),
                encoding="utf-8",
            )
            long_prefix = "A" * 1600
            (hist_arch / "checker_output.txt").write_text(
                f"IGNORE_START\n{long_prefix}\nDETAIL_END\nDECISION: REJECT\nTRAILING\n",
                encoding="utf-8",
            )

            hist_direct_ok = ev_dir / "reviews" / "task_1" / "history" / "1"
            hist_direct_ok.mkdir(parents=True)
            (hist_direct_ok / "review.json").write_text(
                json.dumps({"task_id": "1", "decision": "APPROVE", "reason": "ok"}),
                encoding="utf-8",
            )

            hist_direct_bad = ev_dir / "reviews" / "task_1" / "history" / "2"
            hist_direct_bad.mkdir(parents=True)
            (hist_direct_bad / "review.json").write_text("{corrupt", encoding="utf-8")

            # DX-17 verify_logs:
            # - archive/phase95/task_1/attempt_1.txt (exit_code 1, test_alpha via parallel, test_beta via unittest)
            # - archive/phase95/task_1/attempt_2.txt (exit_code 1, test_gamma twice in same task -> NOT repeated!)
            # - archive/phase95/task_2/attempt_1.txt (exit_code 0 -> ignored even if FAIL text appears)
            # - direct verify_logs/task_1/attempt_1.txt (exit_code 1, test_alpha via unittest ERROR:)
            log1 = ev_dir / "archive" / "phase95" / "verify_logs" / "task_1" / "attempt_1.txt"
            log1.parent.mkdir(parents=True)
            log1.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "ERROR: some fixture message (not a unittest line)\n"
                "FAIL test_alpha (10 tests, failures=1, 1.23s)\n"
                "FAIL: test_one (test_beta.TestBeta.test_one)\n",
                encoding="utf-8",
            )

            log1_retry = ev_dir / "archive" / "phase95" / "verify_logs" / "task_1" / "attempt_2.txt"
            log1_retry.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "FAIL test_gamma (5 tests, failures=1, 0.50s)\n",
                encoding="utf-8",
            )

            log2_ok = ev_dir / "archive" / "phase95" / "verify_logs" / "task_2" / "attempt_1.txt"
            log2_ok.parent.mkdir(parents=True)
            log2_ok.write_text(
                "task_id: 2\nexit_code: 0\n\nFAIL test_gamma (1 tests, failures=1, 0.10s)\n",
                encoding="utf-8",
            )

            log_direct = ev_dir / "verify_logs" / "task_1" / "attempt_1.txt"
            log_direct.parent.mkdir(parents=True)
            log_direct.write_text(
                "task_id: 1\nexit_code: 1\n\n"
                "ERROR: test_err (test_alpha.TestAlpha.test_err)\n",
                encoding="utf-8",
            )

            out_file = root / ".dev" / "learn" / "failures.json"
            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                rc = main(
                    ["--work-dir", str(root), "failures", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.is_file())

            data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(data["counts"]["checker_reject"], 12)
            self.assertEqual(data["counts"]["verify_failure"], 1)
            self.assertEqual(data["counts"]["rollback"], 1)
            self.assertEqual(data["procedure_lines"]["mechanical"], 2)
            self.assertEqual(data["procedure_lines"]["procedure"], 1)

            # Check reproduction_results preserved on event 12
            rejects_with_repro = [
                r for r in data["events"]["checker_rejects"] if r.get("reproduction_results")
            ]
            self.assertEqual(len(rejects_with_repro), 1)

            # Check GATE-12 review history excerpt: before last DECISION line, max 1500 chars
            self.assertEqual(len(data["review_history_rejects"]), 1)
            excerpt = data["review_history_rejects"][0]["checker_output_excerpt"]
            self.assertLessEqual(len(excerpt), 1500)
            self.assertTrue(excerpt.endswith("DETAIL_END"))
            self.assertNotIn("DECISION: REJECT", excerpt)
            self.assertNotIn("TRAILING", excerpt)

            # Check repeated_failing_test_modules: only test_alpha (in archive/phase95/task_1 AND direct/task_1)
            repeated_mods = [m["module"] for m in data["repeated_failing_test_modules"]]
            self.assertEqual(repeated_mods, ["test_alpha"])

    def test_phase_filter_and_human_summary_via_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 96: test\n\n## 作業手順\n- 【手順】 x\n",
                encoding="utf-8",
            )
            events = [
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100 + i,
                        "event": "checker_review",
                        "phase": "Phase 95" if i <= 11 else "Phase 96",
                        "task_id": str(i),
                        "decision": "REJECT",
                        "reason": f"reason-{i}",
                    }
                )
                for i in range(1, 13)
            ]
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

            # archive/phase95 reject + direct (Phase 96) reject
            h95 = ev_dir / "archive" / "phase95" / "reviews" / "task_1" / "history" / "1"
            h95.mkdir(parents=True)
            (h95 / "review.json").write_text(
                json.dumps({"task_id": "1", "decision": "REJECT", "reason": "p95"}),
                encoding="utf-8",
            )
            h96 = ev_dir / "reviews" / "task_1" / "history" / "1"
            h96.mkdir(parents=True)
            (h96 / "review.json").write_text(
                json.dumps({"task_id": "1", "decision": "REJECT", "reason": "p96"}),
                encoding="utf-8",
            )

            # Test --phase 95 (must NOT include direct h96)
            proc95 = subprocess.run(
                [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(root), "failures", "--phase", "95", "--json"],
                cwd=_REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc95.returncode, 0, proc95.stderr)
            d95 = json.loads(proc95.stdout)
            self.assertEqual(d95["counts"]["checker_reject"], 11)
            self.assertEqual([r["reason"] for r in d95["review_history_rejects"]], ["p95"])

            # Test --phase 96 (MUST include direct h96 since current_phase is 96)
            proc96 = subprocess.run(
                [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(root), "failures", "--phase", "96", "--json"],
                cwd=_REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc96.returncode, 0, proc96.stderr)
            d96 = json.loads(proc96.stdout)
            self.assertEqual(d96["counts"]["checker_reject"], 1)
            self.assertEqual([r["reason"] for r in d96["review_history_rejects"]], ["p96"])

            # Test default human-readable summary (recent 10 REJECT reasons)
            proc_sum = subprocess.run(
                [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(root), "failures"],
                cwd=_REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_sum.returncode, 0, proc_sum.stderr)
            self.assertIn("reason-12", proc_sum.stdout)
            self.assertIn("reason-3", proc_sum.stdout)
            self.assertNotIn("reason-1\n", proc_sum.stdout)


if __name__ == "__main__":
    unittest.main()
