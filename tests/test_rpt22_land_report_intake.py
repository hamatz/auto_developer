"""Tests for RPT-22: land report includes intake review and adopt summary."""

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


def _write_events(events_path: Path, rows: list[dict[str, Any]]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    events_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


class TestRpt22LandReportIntake(unittest.TestCase):
    def test_no_intake_events_returns_zero_intake_and_omits_text_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            (repo / "PLAN.md").write_text(
                "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n",
                encoding="utf-8",
            )
            jproc = _run_cli(repo, "land", "report", "--json")
            self.assertEqual(jproc.returncode, 0, jproc.stderr)
            report = json.loads(jproc.stdout)
            self.assertEqual(
                report["intake"],
                {
                    "reviews": 0,
                    "approve": 0,
                    "reject": 0,
                    "undecided": 0,
                    "adopted": 0,
                    "adopted_lite": 0,
                    "names": [],
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cost_usd": 0.0,
                },
            )
            tproc = _run_cli(repo, "land", "report")
            self.assertEqual(tproc.returncode, 0, tproc.stderr)
            self.assertNotIn("Intake:", tproc.stdout)

    def test_aggregates_intake_across_phases_without_mixing_into_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            (repo / "PLAN.md").write_text(
                "# PLAN\n\n## 現在の目標\n- Phase 118: demo\n",
                encoding="utf-8",
            )
            _write_events(
                repo / ".git" / "nightly_evidence" / "events.jsonl",
                [
                    {
                        "schema": 1,
                        "ts": 10,
                        "event": "intake_review",
                        "phase": "unknown",
                        "name": "app-a",
                        "decision": "REJECT",
                        "checker_model": "claude-sonnet-5-5",
                        "input_tokens": 500_000,
                        "output_tokens": 100_000,
                    },
                    {
                        "schema": 1,
                        "ts": 20,
                        "event": "intake_review",
                        "phase": "Phase 117",
                        "name": "app-a",
                        "decision": "APPROVE",
                        "checker_model": "claude-opus-5-5",
                        "input_tokens": 250_000,
                        "output_tokens": 50_000,
                    },
                    {
                        "schema": 1,
                        "ts": 30,
                        "event": "intake_review",
                        "phase": "Phase 118",
                        "name": "app-b",
                        "decision": "UNDECIDED",
                        "checker_model": "claude-sonnet-5-5",
                        "input_tokens": "bad",
                        "output_tokens": True,
                    },
                    {
                        "schema": 1,
                        "ts": 40,
                        "event": "intake_adopt",
                        "phase": "Phase 117",
                        "name": "app-a",
                    },
                ],
            )
            report = json.loads(_run_cli(repo, "land", "report", "--json").stdout)
            intake = report["intake"]
            self.assertEqual(intake["reviews"], 3)
            self.assertEqual(intake["approve"], 1)
            self.assertEqual(intake["reject"], 1)
            self.assertEqual(intake["undecided"], 1)
            self.assertEqual(intake["adopted"], 1)
            self.assertEqual(intake["names"], ["app-a", "app-b"])
            self.assertEqual(intake["input_tokens"], 750_000)
            self.assertEqual(intake["output_tokens"], 150_000)
            self.assertAlmostEqual(intake["cost_usd"], 4.0)
            # Land summary untouched
            self.assertEqual(report["summary"]["tasks_total"], 0)
            self.assertEqual(report["summary"]["input_tokens"], 0)

            human = _run_cli(repo, "land", "report").stdout
            self.assertIn(
                "Intake: reviews=3 approve=1 reject=1 undecided=1 adopted=1 tokens=750000/150000 cost=$4.0000",
                human,
            )

    def test_unknown_intake_model_sets_cost_usd_null(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            (repo / "PLAN.md").write_text(
                "# PLAN\n\n## 現在の目標\n- Phase 118: demo\n",
                encoding="utf-8",
            )
            _write_events(
                repo / ".git" / "nightly_evidence" / "events.jsonl",
                [
                    {
                        "schema": 1,
                        "ts": 10,
                        "event": "intake_review",
                        "phase": "unknown",
                        "name": "app-u",
                        "decision": "APPROVE",
                        "checker_model": "claude-opus-5-5-20260101",
                        "input_tokens": 1000,
                        "output_tokens": 100,
                    },
                ],
            )
            report = json.loads(_run_cli(repo, "land", "report", "--json").stdout)
            self.assertIsNone(report["intake"]["cost_usd"])
            human = _run_cli(repo, "land", "report").stdout
            self.assertIn("Intake:", human)
            self.assertIn("cost=n/a", human)


if __name__ == "__main__":
    unittest.main()
