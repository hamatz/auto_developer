"""Tests for RPT-23: Lite mode counts in `auto-dev land report`."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from auto_developer.land_report import build_land_report, format_land_report


def _write_events(repo: Path, events: list[dict[str, Any]]) -> None:
    ev_dir = repo / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(ev, ensure_ascii=False) for ev in events]
    (ev_dir / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestRpt23LandReportLite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()
        (self.repo / "PLAN.md").write_text(
            "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_lite_counts_and_mixed_modes(self) -> None:
        _write_events(
            self.repo,
            [
                {"event": "intake_adopt", "name": "a", "mode": "lite"},
                {"event": "intake_adopt", "name": "b", "mode": "full"},
                {"event": "land_begin", "phase": "Phase 1", "task_id": "1", "title": "Lite task", "ts": 10.0},
                {
                    "event": "land_finish",
                    "phase": "Phase 1",
                    "task_id": "1",
                    "status": "COMMITTED",
                    "checker_mode": "lite",
                    "decision": "SKIPPED",
                    "provenance": "NONE",
                    "failures": 0,
                    "ts": 12.0,
                    "gate_sha256": "abc",
                },
                {"event": "land_begin", "phase": "Phase 1", "task_id": "2", "title": "Upgraded", "ts": 20.0},
                {
                    "event": "land_finish",
                    "phase": "Phase 1",
                    "task_id": "2",
                    "status": "VERIFY_FAILED",
                    "checker_mode": "lite",
                    "failures": 1,
                    "ts": 22.0,
                    "gate_sha256": "abc",
                },
                {
                    "event": "land_finish",
                    "phase": "Phase 1",
                    "task_id": "2",
                    "status": "COMMITTED",
                    "checker_mode": "full",
                    "decision": "APPROVE",
                    "provenance": "VERIFIED",
                    "failures": 1,
                    "ts": 25.0,
                    "gate_sha256": "abc",
                },
            ],
        )

        report = build_land_report(self.repo, phase="Phase 1")
        self.assertEqual(report["summary"]["lite_commits"], 1)
        self.assertEqual(report["intake"]["adopted"], 2)
        self.assertEqual(report["intake"]["adopted_lite"], 1)

        by_id = {t["task_id"]: t for t in report["tasks"]}
        self.assertEqual(by_id["1"]["checker_modes"], ["lite"])
        self.assertEqual(by_id["2"]["checker_modes"], ["lite", "full"])

        text = format_land_report(report)
        lines = text.splitlines()
        summary_line = next(line for line in lines if line.startswith("Summary:"))
        intake_line = next(line for line in lines if line.startswith("Intake:"))
        self.assertTrue(summary_line.endswith(" lite=1"), msg=summary_line)
        self.assertTrue(intake_line.endswith(" lite=1"), msg=intake_line)

    def test_legacy_events_zero_lite_omits_text_suffix(self) -> None:
        _write_events(
            self.repo,
            [
                {"event": "intake_adopt", "name": "legacy"},
                {"event": "land_begin", "phase": "Phase 1", "task_id": "1", "title": "Full", "ts": 1.0},
                {
                    "event": "land_finish",
                    "phase": "Phase 1",
                    "task_id": "1",
                    "status": "COMMITTED",
                    "decision": "APPROVE",
                    "provenance": "VERIFIED",
                    "failures": 0,
                    "ts": 2.0,
                    "gate_sha256": "xyz",
                },
            ],
        )

        report = build_land_report(self.repo, phase="Phase 1")
        self.assertEqual(report["summary"]["lite_commits"], 0)
        self.assertEqual(report["intake"]["adopted_lite"], 0)
        self.assertEqual(report["tasks"][0]["checker_modes"], [])

        text = format_land_report(report)
        self.assertNotIn(" lite=", text)


if __name__ == "__main__":
    unittest.main()
