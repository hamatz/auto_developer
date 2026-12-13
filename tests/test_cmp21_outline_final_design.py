"""Tests for CMP-21: compile --outline final design mappings, revisions, and draft detection."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


FINAL_DESIGN = """\
# My Product Design

| **Status** | Approved |
| **Author** | Team |

## Goals
- Build something useful.

## Non-Functional Requirements
- Low latency.

### Rollout, Backward Compatibility & Rollback
- Safe rollout.

## Critical User Journeys
- User completes flow.

## Rollout & Acceptance Criteria
- All metrics green.

## Open Questions
- None left.

## Verification Plan
- Unit tests pass.

## Technical Plan
- Modular design.

## v1.1 Revision Notes (2026-12-09): Search
See [phase2](phase2_search.md#details), [dup](phase2_search.md#other), and [ext](https://example.com/a.md).

### Notes (2026-12-10) Nested Heading
Ignored because depth is 3.

## Notes Without Date
Ignored because no date.

## Phase 2 Notes (2026-12-12): Export
See [export](docs/export.md).

*Drafted with EGM*
"""


class TestCmp21OutlineFinalDesign(unittest.TestCase):
    def test_final_design_mappings_revisions_and_not_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            doc = work / "my_product.md"
            doc.write_text(FINAL_DESIGN, encoding="utf-8")

            proc = _run_cli(work, "compile", "--outline", str(doc), "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)

            self.assertEqual(payload["draft"], {"is_draft": False, "reasons": []})
            self.assertEqual(payload["missing"], [])

            by_title = {s["title"]: s for s in payload["sections"]}
            self.assertEqual(by_title["Open Questions"]["ir_element"], "open_questions")
            self.assertEqual(by_title["Non-Functional Requirements"]["ir_element"], "requirements")
            self.assertEqual(by_title["Rollout & Acceptance Criteria"]["ir_element"], "acceptance")
            self.assertIsNone(
                by_title["Rollout, Backward Compatibility & Rollback"]["ir_element"]
            )
            self.assertTrue(by_title["v1.1 Revision Notes (2026-12-09): Search"].get("revision"))
            self.assertIsNone(by_title["v1.1 Revision Notes (2026-12-09): Search"]["ir_element"])
            self.assertFalse(by_title["Notes (2026-12-10) Nested Heading"].get("revision", False))
            self.assertFalse(by_title["Notes Without Date"].get("revision", False))

            revs = payload["revisions"]
            self.assertEqual(len(revs), 2)
            self.assertEqual(revs[0]["date"], "2026-12-09")
            self.assertEqual(revs[0]["links"], ["phase2_search.md"])
            self.assertEqual(revs[1]["date"], "2026-12-12")
            self.assertEqual(revs[1]["links"], ["docs/export.md"])

            text_proc = _run_cli(work, "compile", "--outline", str(doc))
            self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
            self.assertIn("(revision)", text_proc.stdout)
            self.assertIn("REVISION: 2026-12-09", text_proc.stdout)
            self.assertIn("phase2_search.md", text_proc.stdout)

    def test_acceptance_criteria_heading_mapped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            doc = work / "product.md"
            doc.write_text(
                "## Goals\n- g\n\n## Acceptance Criteria\n- a\n\n"
                "## Verification Plan\n- v\n\n## Technical Plan\n- t\n",
                encoding="utf-8",
            )
            proc = _run_cli(work, "compile", "--outline", str(doc), "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            by_title = {s["title"]: s for s in payload["sections"]}
            self.assertEqual(by_title["Acceptance Criteria"]["ir_element"], "acceptance")

    def test_draft_detection_filename_and_header_status(self) -> None:
        draft_cases = {
            "filename_design_draft": (
                "design_draft.md",
                "Status: Approved\n\n## Goals\n- g\n",
            ),
            "filename_upper": (
                "Design_Draft_v1.md",
                "## Goals\n- g\n",
            ),
            "header_plain": (
                "product.md",
                "# Title\nStatus: Draft\n\n## Goals\n- g\n",
            ),
            "header_bullet": (
                "product.md",
                "# Title\n*   **Status:** DRAFT\n\n## Goals\n- g\n",
            ),
            "header_table": (
                "product.md",
                "# Title\n| **Status** | Draft |\n\n## Goals\n- g\n",
            ),
        }
        for label, (fname, content) in draft_cases.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                doc = work / fname
                doc.write_text(content, encoding="utf-8")

                jproc = _run_cli(work, "compile", "--outline", str(doc), "--json")
                self.assertEqual(jproc.returncode, 3, f"{label}: {jproc.stdout}")
                payload = json.loads(jproc.stdout)
                self.assertTrue(payload["draft"]["is_draft"])
                self.assertTrue(payload["draft"]["reasons"])

                tproc = _run_cli(work, "compile", "--outline", str(doc))
                self.assertEqual(tproc.returncode, 3)
                self.assertIn("ERROR:", tproc.stderr)

    def test_non_draft_statuses_and_late_status_not_flagged(self) -> None:
        non_draft_cases = (
            "Status: Proposed\n\n## Goals\n- g\n## CUJ\n- c\n## Verification Plan\n- v\n## Technical Plan\n- t\n",
            "Status: In Review\n\n## Goals\n- g\n## CUJ\n- c\n## Verification Plan\n- v\n## Technical Plan\n- t\n",
            "Status: Approved\n\nThis mentions draft in prose.\n\n## Goals\n- g\nStatus: Draft\n## CUJ\n- c\n## Verification Plan\n- v\n## Technical Plan\n- t\n",
        )
        for idx, content in enumerate(non_draft_cases):
            with self.subTest(idx=idx), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                doc = work / "final_product.md"
                doc.write_text(content, encoding="utf-8")
                proc = _run_cli(work, "compile", "--outline", str(doc), "--json")
                self.assertEqual(proc.returncode, 0, proc.stdout)
                self.assertFalse(json.loads(proc.stdout)["draft"]["is_draft"])


if __name__ == "__main__":
    unittest.main()
