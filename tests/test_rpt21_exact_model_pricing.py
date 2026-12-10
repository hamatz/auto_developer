"""Tests for RPT-21: exact model name matching (strip + lower) for land report pricing."""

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

from auto_developer.land_report import estimate_cost_usd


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
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    events_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestRpt21ExactModelPricing(unittest.TestCase):
    def test_estimate_cost_usd_requires_exact_model_name(self) -> None:
        self.assertAlmostEqual(estimate_cost_usd("claude-sonnet-5-5", 1_000_000, 100_000) or 0.0, 3.0)
        self.assertAlmostEqual(estimate_cost_usd("claude-opus-5-5", 1_000_000, 100_000) or 0.0, 6.0)
        self.assertAlmostEqual(
            estimate_cost_usd("  Claude-Sonnet-5-5  ", 500_000, 100_000) or 0.0,
            2.0,
        )
        self.assertAlmostEqual(
            estimate_cost_usd(" CLAUDE-OPUS-5-5\n", 250_000, 50_000) or 0.0,
            2.0,
        )

        for unknown in (
            "claude-opus-5-5-20260101",
            "claude-sonnet-5-5-20260501",
            "claude-sonnet-5-5-latest",
            "unknown-model",
            "",
            "   ",
            None,
        ):
            with self.subTest(model=unknown):
                self.assertIsNone(estimate_cost_usd(unknown, 500_000, 100_000))

    def test_land_report_cli_sets_null_cost_for_dated_model_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _git(repo, "init", "-b", "main")
            (repo / "PLAN.md").write_text(
                "# PLAN\n\n## 現在の目標\n- Phase 114: demo\n\n## ステップ\n- [ ] 1. Task\n",
                encoding="utf-8",
            )
            _write_events(
                repo / ".git" / "nightly_evidence" / "events.jsonl",
                [
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "land_begin",
                        "phase": "Phase 114",
                        "task_id": "1",
                        "title": "Exact sonnet",
                        "gate_sha256": "sha1",
                    },
                    {
                        "schema": 1,
                        "ts": 120,
                        "event": "land_finish",
                        "phase": "Phase 114",
                        "task_id": "1",
                        "status": "COMMITTED",
                        "failures": 0,
                        "decision": "APPROVE",
                        "provenance": "VERIFIED",
                        "checker_model": "claude-sonnet-5-5",
                        "input_tokens": 500_000,
                        "output_tokens": 100_000,
                        "notes_count": 0,
                        "note_confirmations_count": 0,
                        "gate_sha256": "sha1",
                    },
                    {
                        "schema": 1,
                        "ts": 200,
                        "event": "land_begin",
                        "phase": "Phase 114",
                        "task_id": "2",
                        "title": "Dated opus",
                        "gate_sha256": "sha1",
                    },
                    {
                        "schema": 1,
                        "ts": 220,
                        "event": "land_finish",
                        "phase": "Phase 114",
                        "task_id": "2",
                        "status": "COMMITTED",
                        "failures": 0,
                        "decision": "APPROVE",
                        "provenance": "VERIFIED",
                        "checker_model": "claude-opus-5-5-20260101",
                        "input_tokens": 500_000,
                        "output_tokens": 100_000,
                        "notes_count": 0,
                        "note_confirmations_count": 0,
                        "gate_sha256": "sha1",
                    },
                ],
            )

            proc = _run_cli(repo, "land", "report", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            tasks = {t["task_id"]: t for t in report["tasks"]}
            self.assertAlmostEqual(tasks["1"]["cost_usd"], 2.0)
            self.assertIsNone(tasks["2"]["cost_usd"])
            self.assertIsNone(report["summary"]["cost_usd"])

            human = _run_cli(repo, "land", "report")
            self.assertEqual(human.returncode, 0, human.stderr)
            self.assertIn("n/a", human.stdout.lower())


if __name__ == "__main__":
    unittest.main()
