"""Tests for INTAKE-5: auto-dev intake start --design, check verification, and review bundling."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

FINAL_DESIGN = """\
# My Product Design

Status: Approved

## Goals
- Provide greeting.

## Non-Functional Requirements
- Fast startup.

## Critical User Journeys
- User sees greeting.

## Verification Plan
- Unit tests.

## Technical Plan
- Single module.

## v1.1 Revision Notes (2026-12-10): Extra
- Keep output concise.

*Drafted with EGM*
"""

DRAFT_DESIGN = """\
# Draft

Status: Draft

## Goals
- g
## CUJ
- c
## Verification Plan
- v
## Technical Plan
- t
"""

VALID_BRIEF = "# Brief\n\n| S-1 | ユーザーが開いて挨拶を見る |\n"
VALID_SPEC = "# SPEC\n\n- [ ] **APP-1 挨拶を出す**（シナリオ: S-1）\n\n## 不変条件\n- なし\n"
VALID_PLAN = "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n- [ ] 1. 挨拶を出す（Red: 出ない）（APP-1）\n"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _read_events(repo_dir: Path) -> list[dict[str, Any]]:
    events_path = repo_dir / ".git" / "nightly_evidence" / "events.jsonl"
    if not events_path.is_file():
        return []
    return [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestIntake5DesignStart(unittest.TestCase):
    def test_rejects_outside_draft_missing_and_incomplete_without_creating_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as outside_dir:
            work = Path(tmp_dir)
            outside = Path(outside_dir) / "ext.md"
            outside.write_text(FINAL_DESIGN, encoding="utf-8")

            p_out = _run_cli(work, "intake", "start", "--name", "d1", "--design", str(outside))
            self.assertEqual(p_out.returncode, 2, p_out.stdout + p_out.stderr)
            self.assertFalse((work / ".dev" / "intake" / "d1").exists())

            draft = work / "design_draft.md"
            draft.write_text(DRAFT_DESIGN, encoding="utf-8")
            p_draft = _run_cli(
                work, "intake", "start", "--name", "d2", "--design", "design_draft.md"
            )
            self.assertEqual(p_draft.returncode, 2, p_draft.stdout + p_draft.stderr)
            self.assertEqual(json.loads(p_draft.stdout)["status"], "DESIGN_IS_DRAFT")
            self.assertFalse((work / ".dev" / "intake" / "d2").exists())

            incomplete = work / "incomplete.md"
            incomplete.write_text("Status: Approved\n\n## Goals\n- only goals\n", encoding="utf-8")
            p_inc = _run_cli(work, "intake", "start", "--name", "d3", "--design", "incomplete.md")
            self.assertEqual(p_inc.returncode, 2, p_inc.stdout + p_inc.stderr)
            self.assertEqual(json.loads(p_inc.stdout)["status"], "ERROR")
            self.assertTrue(json.loads(p_inc.stdout)["missing"])
            self.assertFalse((work / ".dev" / "intake" / "d3").exists())

            p_miss = _run_cli(work, "intake", "start", "--name", "d4", "--design", "nope.md")
            self.assertEqual(p_miss.returncode, 2, p_miss.stdout + p_miss.stderr)
            self.assertFalse((work / ".dev" / "intake" / "d4").exists())

    def test_start_records_design_idempotent_and_rejects_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            doc = work / "docs" / "my_product.md"
            doc.parent.mkdir(parents=True)
            doc.write_text(FINAL_DESIGN, encoding="utf-8")
            sha = hashlib.sha256(doc.read_bytes()).hexdigest()

            p1 = _run_cli(work, "intake", "start", "--name", "prod", "--design", "docs/my_product.md")
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            out1 = json.loads(p1.stdout)
            self.assertEqual(out1["status"], "STARTED")
            self.assertEqual(out1["design"]["path"], "docs/my_product.md")
            self.assertEqual(out1["design"]["sha256"], sha)
            self.assertEqual(out1["design"]["revisions_count"], 1)

            design_json_path = work / ".dev" / "intake" / "prod" / "design.json"
            saved_bytes = design_json_path.read_bytes()
            saved = json.loads(saved_bytes.decode("utf-8"))
            self.assertEqual(saved["path"], "docs/my_product.md")
            self.assertEqual(saved["sha256"], sha)
            self.assertEqual(len(saved["revisions"]), 1)
            self.assertTrue(saved["sections"])

            # Same path and sha -> idempotent, unchanged design.json
            p2 = _run_cli(work, "intake", "start", "--name", "prod", "--design", str(doc))
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            self.assertEqual(design_json_path.read_bytes(), saved_bytes)

            # Start without --design preserves existing design.json
            p3 = _run_cli(work, "intake", "start", "--name", "prod")
            self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
            self.assertEqual(design_json_path.read_bytes(), saved_bytes)

            # Different design path -> rejected exit 2
            other = work / "docs" / "other.md"
            other.write_text(FINAL_DESIGN, encoding="utf-8")
            p_diff = _run_cli(work, "intake", "start", "--name", "prod", "--design", "docs/other.md")
            self.assertEqual(p_diff.returncode, 2, p_diff.stdout + p_diff.stderr)

            # Changed content -> rejected exit 2
            doc.write_text(FINAL_DESIGN + "\nChanged\n", encoding="utf-8")
            p_chg = _run_cli(
                work, "intake", "start", "--name", "prod", "--design", "docs/my_product.md"
            )
            self.assertEqual(p_chg.returncode, 2, p_chg.stdout + p_chg.stderr)

            events = [e for e in _read_events(work) if e.get("event") == "intake_start"]
            self.assertEqual(events[0]["design_path"], "docs/my_product.md")
            self.assertEqual(events[0]["design_sha256"], sha)

    def test_check_and_review_bundle_design_and_leave_no_design_prompt_unchanged(self) -> None:
        from auto_developer.intake import intake_review

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            doc = work / "product.md"
            doc.write_text(FINAL_DESIGN, encoding="utf-8")
            sha = hashlib.sha256(doc.read_bytes()).hexdigest()

            self.assertEqual(
                _run_cli(work, "intake", "start", "--name", "prod", "--design", "product.md").returncode,
                0,
            )
            idir = work / ".dev" / "intake" / "prod"
            (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
            (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
            (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
            self.assertEqual(_run_cli(work, "intake", "approve", "--name", "prod").returncode, 0)

            self.assertEqual(_run_cli(work, "intake", "check", "--name", "prod").returncode, 0)

            prompts: list[str] = []

            def fake_call(**kwargs: Any) -> tuple[str, dict[str, Any]]:
                prompts.append(kwargs["prompt_text"])
                return (
                    "DECISION: APPROVE\n",
                    {
                        "model": "claude-sonnet-5-5",
                        "request_model": "claude-sonnet-5-5",
                        "response_model": "claude-sonnet-5-5",
                        "response_id": "msg_i5",
                        "input_tokens": 100,
                        "output_tokens": 20,
                    },
                )

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.intake.call_anthropic_messages", side_effect=fake_call),
            ):
                rec, rc = intake_review(work, name="prod")

            self.assertEqual(rc, 0)
            self.assertEqual(rec["design_path"], "product.md")
            self.assertEqual(rec["design_sha256"], sha)
            self.assertIn("--- design: product.md ---", prompts[0])
            self.assertIn("Provide greeting.", prompts[0])

            # Tamper design file -> check NG
            doc.write_text(FINAL_DESIGN + "\nmodified\n", encoding="utf-8")
            p_mod = _run_cli(work, "intake", "check", "--name", "prod")
            self.assertEqual(p_mod.returncode, 3, p_mod.stdout)

            # Delete design file -> check NG
            doc.unlink()
            p_del = _run_cli(work, "intake", "check", "--name", "prod")
            self.assertEqual(p_del.returncode, 3, p_del.stdout)

            # Broken design.json -> check NG
            (idir / "design.json").write_text("{bad", encoding="utf-8")
            p_bad = _run_cli(work, "intake", "check", "--name", "prod")
            self.assertEqual(p_bad.returncode, 3, p_bad.stdout)

        # Without design -> prompt has no design section and empty design_path/sha256
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            self.assertEqual(_run_cli(work, "intake", "start", "--name", "plain").returncode, 0)
            idir = work / ".dev" / "intake" / "plain"
            (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
            (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
            (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
            self.assertEqual(_run_cli(work, "intake", "approve", "--name", "plain").returncode, 0)

            prompts2: list[str] = []

            def fake_call2(**kwargs: Any) -> tuple[str, dict[str, Any]]:
                prompts2.append(kwargs["prompt_text"])
                return (
                    "DECISION: APPROVE\n",
                    {
                        "model": "claude-sonnet-5-5",
                        "request_model": "claude-sonnet-5-5",
                        "response_model": "claude-sonnet-5-5",
                        "response_id": "msg_plain",
                        "input_tokens": 50,
                        "output_tokens": 10,
                    },
                )

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.intake.call_anthropic_messages", side_effect=fake_call2),
            ):
                rec2, rc2 = intake_review(work, name="plain")

            self.assertEqual(rc2, 0)
            self.assertEqual(rec2["design_path"], "")
            self.assertEqual(rec2["design_sha256"], "")
            self.assertNotIn("--- design:", prompts2[0])


if __name__ == "__main__":
    unittest.main()
