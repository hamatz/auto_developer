"""Tests for RPT-20: auto-dev land report [--phase <name>|all] [--json]."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _write_plan(repo_dir: Path, phase: str = "Phase 113") -> None:
    (repo_dir / "PLAN.md").write_text(
        f"# PLAN\n\n## 現在の目標\n- {phase}: demo\n\n## ステップ\n- [ ] 1. Task\n",
        encoding="utf-8",
    )


def _write_events(events_path: Path, rows: list[dict[str, Any] | str]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for row in rows:
        if isinstance(row, str):
            lines.append(row)
        else:
            lines.append(json.dumps(row, ensure_ascii=False))
    events_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


class TestRpt20LandReport(unittest.TestCase):
    def test_missing_and_empty_events_exit_0_and_write_nothing(self) -> None:
        # 1. Non-git directory without .dev/
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _write_plan(work, "Phase 113")
            proc = _run_cli(work, "land", "report", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["phase"], "Phase 113")
            self.assertEqual(payload["tasks"], [])
            self.assertEqual(payload["summary"]["tasks_total"], 0)
            self.assertEqual(payload["summary"]["committed"], 0)
            self.assertEqual(payload["summary"]["cost_usd"], 0.0)
            self.assertTrue(payload["summary"]["gate_consistent"])
            self.assertFalse((work / ".dev").exists())

        # 2. Git repo without events.jsonl: does not create .dev/ or touch .git/info/exclude
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            _write_plan(repo, "Phase 113")
            exclude_path = repo / ".git" / "info" / "exclude"
            exclude_before = exclude_path.read_text(encoding="utf-8")

            human_proc = _run_cli(repo, "land", "report")
            self.assertEqual(human_proc.returncode, 0, human_proc.stderr)
            self.assertIn("Phase 113", human_proc.stdout)
            self.assertFalse((repo / ".dev").exists())
            self.assertFalse((repo / ".git" / "nightly_evidence").exists())
            self.assertEqual(exclude_path.read_text(encoding="utf-8"), exclude_before)

    def test_aggregates_tasks_phase_filter_cost_and_gate_consistency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            _write_plan(repo, "Phase 113")
            events_path = repo / ".git" / "nightly_evidence" / "events.jsonl"

            events: list[dict[str, Any] | str] = [
                "not valid json {{{",
                {"schema": 1, "ts": 100, "event": "verify_step", "phase": "Phase 113"},
                # Phase 112 task (should be excluded by default)
                {
                    "schema": 1,
                    "ts": 50,
                    "event": "land_begin",
                    "phase": "Phase 112",
                    "task_id": "1",
                    "title": "Old task",
                    "gate_sha256": "oldhash",
                },
                {
                    "schema": 1,
                    "ts": 70,
                    "event": "land_finish",
                    "phase": "Phase 112",
                    "task_id": "1",
                    "status": "COMMITTED",
                    "failures": 0,
                    "elapsed_sec": 12.0,
                    "decision": "APPROVE",
                    "provenance": "VERIFIED",
                    "checker_model": "claude-opus-5-5-20260101",
                    "input_tokens": 500_000,
                    "output_tokens": 100_000,
                    "notes_count": 0,
                    "note_confirmations_count": 2,
                    "gate_sha256": "oldhash",
                },
                # Phase 113 Task 1: first-pass COMMITTED with sonnet
                {
                    "schema": 1,
                    "ts": 100,
                    "event": "land_begin",
                    "phase": "Phase 113",
                    "task_id": "1",
                    "title": "Task One",
                    "gate_sha256": "sha_aaa",
                },
                {
                    "schema": 1,
                    "ts": 130,
                    "event": "land_finish",
                    "phase": "Phase 113",
                    "task_id": "1",
                    "status": "COMMITTED",
                    "failures": 0,
                    "elapsed_sec": 20.5,
                    "decision": "APPROVE",
                    "provenance": "VERIFIED",
                    "checker_model": "claude-sonnet-5-5",
                    "input_tokens": 1_000_000,
                    "output_tokens": 200_000,
                    "notes_count": 1,
                    "note_confirmations_count": 3,
                    "gate_sha256": "sha_aaa",
                    "gate_sha256_at_begin": "sha_aaa",
                },
                # Phase 113 Task 2: VERIFY_FAILED -> REJECTED -> COMMITTED (not first_pass)
                {
                    "schema": 1,
                    "ts": 200,
                    "event": "land_begin",
                    "phase": "Phase 113",
                    "task_id": "2",
                    "title": "Task Two",
                    "gate_sha256": "sha_aaa",
                },
                {
                    "schema": 1,
                    "ts": 210,
                    "event": "land_finish",
                    "phase": "Phase 113",
                    "task_id": "2",
                    "status": "VERIFY_FAILED",
                    "failures": 1,
                    "gate_sha256": "sha_aaa",
                },
                {
                    "schema": 1,
                    "ts": 230,
                    "event": "land_finish",
                    "phase": "Phase 113",
                    "task_id": "2",
                    "status": "REJECTED",
                    "failures": 2,
                    "elapsed_sec": 15.0,
                    "decision": "REJECT",
                    "provenance": "VERIFIED",
                    "checker_model": "claude-sonnet-5-5",
                    "input_tokens": 500_000,
                    "output_tokens": 100_000,
                    "notes_count": 2,
                    "note_confirmations_count": 1,
                    "gate_sha256": "sha_aaa",
                },
                {
                    "schema": 1,
                    "ts": 260,
                    "event": "land_finish",
                    "phase": "Phase 113",
                    "task_id": "2",
                    "status": "COMMITTED",
                    "failures": 2,
                    "elapsed_sec": 18.0,
                    "decision": "APPROVE",
                    "provenance": "VERIFIED",
                    "checker_model": "claude-opus-5-5",
                    "input_tokens": 250_000,
                    "output_tokens": 50_000,
                    "notes_count": 0,
                    "note_confirmations_count": 2,
                    "gate_sha256": "sha_aaa",
                },
                # Phase 113 Task 3: HALTED with hash mismatch
                {
                    "schema": 1,
                    "ts": 300,
                    "event": "land_begin",
                    "phase": "Phase 113",
                    "task_id": "3",
                    "title": "Task Three",
                    "gate_sha256": "sha_aaa",
                },
                {
                    "schema": 1,
                    "ts": 325,
                    "event": "land_finish",
                    "phase": "Phase 113",
                    "task_id": "3",
                    "status": "HALTED",
                    "failures": 1,
                    "gate_sha256": "sha_tampered",
                },
                # Phase 113 Task 4: in-progress (land_begin only)
                {
                    "schema": 1,
                    "ts": 350,
                    "event": "land_begin",
                    "phase": "Phase 113",
                    "task_id": "4",
                    "title": "Task Four",
                    "gate_sha256": "sha_aaa",
                },
            ]
            _write_events(events_path, events)

            proc = _run_cli(repo, "land", "report", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["phase"], "Phase 113")
            tasks = {t["task_id"]: t for t in report["tasks"]}
            self.assertEqual(list(tasks.keys()), ["1", "2", "3", "4"])

            t1 = tasks["1"]
            self.assertEqual(t1["title"], "Task One")
            self.assertEqual(t1["finish_count"], 1)
            self.assertEqual(t1["statuses"], ["COMMITTED"])
            self.assertEqual(t1["last_status"], "COMMITTED")
            self.assertEqual(t1["wall_sec"], 30.0)
            self.assertEqual(t1["finish_elapsed_sec"], 20.5)
            self.assertEqual(t1["failures"], 0)
            self.assertEqual(t1["decisions"], ["APPROVE"])
            self.assertEqual(t1["provenances"], ["VERIFIED"])
            self.assertEqual(t1["notes_count"], 1)
            self.assertEqual(t1["note_confirmations_count"], 3)
            self.assertEqual(t1["input_tokens"], 1_000_000)
            self.assertEqual(t1["output_tokens"], 200_000)
            self.assertAlmostEqual(t1["cost_usd"], 4.0)
            self.assertTrue(t1["gate_consistent"])

            t2 = tasks["2"]
            self.assertEqual(t2["finish_count"], 3)
            self.assertEqual(t2["statuses"], ["VERIFY_FAILED", "REJECTED", "COMMITTED"])
            self.assertEqual(t2["last_status"], "COMMITTED")
            self.assertEqual(t2["wall_sec"], 60.0)
            self.assertEqual(t2["finish_elapsed_sec"], 33.0)
            self.assertEqual(t2["failures"], 2)
            self.assertEqual(t2["decisions"], ["REJECT", "APPROVE"])
            self.assertEqual(t2["notes_count"], 2)
            self.assertEqual(t2["note_confirmations_count"], 3)
            self.assertAlmostEqual(t2["cost_usd"], 4.0)  # sonnet 2.0 + opus 2.0

            t3 = tasks["3"]
            self.assertEqual(t3["last_status"], "HALTED")
            self.assertFalse(t3["gate_consistent"])
            self.assertEqual(t3["gate_hashes"], ["sha_aaa", "sha_tampered"])

            t4 = tasks["4"]
            self.assertEqual(t4["finish_count"], 0)
            self.assertIsNone(t4["last_status"])
            self.assertEqual(t4["wall_sec"], 0.0)

            s = report["summary"]
            self.assertEqual(s["tasks_total"], 4)
            self.assertEqual(s["committed"], 2)
            self.assertEqual(s["halted"], 1)
            self.assertEqual(s["first_pass"], 1)
            self.assertEqual(s["finish_count"], 5)
            self.assertEqual(s["wall_sec"], 250.0)
            self.assertEqual(s["notes_count"], 3)
            self.assertEqual(s["note_confirmations_count"], 6)
            self.assertEqual(s["input_tokens"], 1_750_000)
            self.assertEqual(s["output_tokens"], 350_000)
            self.assertAlmostEqual(s["cost_usd"], 8.0)
            self.assertFalse(s["gate_consistent"])

            # Filter --phase 112 and --phase all
            p112 = json.loads(_run_cli(repo, "land", "report", "--phase", "112", "--json").stdout)
            self.assertEqual(p112["phase"], "Phase 112")
            self.assertEqual(len(p112["tasks"]), 1)
            self.assertAlmostEqual(p112["summary"]["cost_usd"], 4.0)
            self.assertTrue(p112["summary"]["gate_consistent"])

            pall = json.loads(_run_cli(repo, "land", "report", "--phase", "all", "--json").stdout)
            self.assertEqual(pall["phase"], "all")
            self.assertEqual(pall["summary"]["committed"], 3)
            self.assertAlmostEqual(pall["summary"]["cost_usd"], 12.0)

            # Human output
            human = _run_cli(repo, "land", "report")
            self.assertEqual(human.returncode, 0, human.stderr)
            self.assertIn("Task One", human.stdout)
            self.assertIn("$8.0000", human.stdout)

    def test_unknown_model_sets_cost_null(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            _write_plan(repo, "Phase 113")
            _write_events(
                repo / ".git" / "nightly_evidence" / "events.jsonl",
                [
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "land_begin",
                        "phase": "Phase 113",
                        "task_id": "1",
                        "title": "Unknown model task",
                        "gate_sha256": "sha1",
                    },
                    {
                        "schema": 1,
                        "ts": 110,
                        "event": "land_finish",
                        "phase": "Phase 113",
                        "task_id": "1",
                        "status": "COMMITTED",
                        "failures": 0,
                        "decision": "APPROVE",
                        "provenance": "VERIFIED",
                        "checker_model": "custom-model-x",
                        "input_tokens": 10_000,
                        "output_tokens": 1_000,
                        "notes_count": 0,
                        "note_confirmations_count": 0,
                        "gate_sha256": "sha1",
                    },
                ],
            )
            proc = _run_cli(repo, "land", "report", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIsNone(report["tasks"][0]["cost_usd"])
            self.assertIsNone(report["summary"]["cost_usd"])

            human = _run_cli(repo, "land", "report")
            self.assertEqual(human.returncode, 0, human.stderr)
            self.assertIn("n/a", human.stdout.lower())


if __name__ == "__main__":
    unittest.main()
