"""CMP-17 (Phase 89 Step 2): IR team_split validation, L-10, and L-11 lints."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

from auto_developer.cli import main


def _make_base_ir_dict(
    teams: list[dict[str, Any]] | None,
    work_dir: Path,
    *,
    team_split: Any = None,
    include_team_split: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    doc_rel = "docs/designs/sample.md"
    doc_path = work_dir / doc_rel
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_bytes = "".join(f"Line {i}: sample design\n" for i in range(1, 33)).encode("utf-8")
    doc_path.write_bytes(doc_bytes)
    lines = doc_bytes.splitlines(keepends=True)

    def _range_sha(start: int, end: int) -> str:
        return hashlib.sha256(b"".join(lines[start - 1 : end])).hexdigest()

    file_sha = hashlib.sha256(doc_bytes).hexdigest()
    req_sha = _range_sha(1, 8)
    ac_sha = _range_sha(9, 16)
    ver_sha = _range_sha(17, 24)
    split_source = {"path": doc_rel, "lines": [25, 32], "sha256": _range_sha(25, 32)}

    ir: dict[str, Any] = {
        "schema": "auto-dev-ir/1",
        "source": [{"path": doc_rel, "sha256": file_sha}],
        "requirements": [
            {
                "id": "REQ-1",
                "statement": "System must validate team_split.",
                "kind": "new",
                "acceptance": ["AC-1"],
                "source": {"path": doc_rel, "lines": [1, 8], "sha256": req_sha},
            }
        ],
        "acceptance": [
            {
                "id": "AC-1",
                "given": "An IR with team_split",
                "when": "compile --check runs",
                "then": "L-10 and L-11 are enforced",
                "observable": ["exit_code"],
                "source": {"path": doc_rel, "lines": [9, 16], "sha256": ac_sha},
            }
        ],
        "steps": [
            {
                "n": 1,
                "title": "Implement core module",
                "requirements": ["REQ-1"],
                "files": ["src/core.py"],
            }
        ],
        "verification": {
            "commands": ["python3 -m unittest"],
            "source": {"path": doc_rel, "lines": [17, 24], "sha256": ver_sha},
        },
    }
    if teams is not None:
        ir["teams"] = teams
    if include_team_split:
        ir["team_split"] = team_split
    return ir, split_source


def _run_compile_check(work_dir: Path, ir: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ir_path = work_dir / "ir.json"
    ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = main(
            [
                "--work-dir",
                str(work_dir),
                "compile",
                "--check",
                str(ir_path),
                "--json",
            ]
        )
    return rc, json.loads(buf.getvalue())


class TestPhase89Step2Cmp17(unittest.TestCase):
    def test_l10_error_when_decision_teams_with_fewer_than_two_teams(self) -> None:
        """Red case: decision='teams' with 1 team in teams[] must be L-10 ERROR."""
        for teams_val in ([{"id": "core", "owns": ["src/**"]}], []):
            with self.subTest(teams_count=len(teams_val)), tempfile.TemporaryDirectory() as tmp:
                work_dir = Path(tmp)
                ir, _ = _make_base_ir_dict(
                    teams_val,
                    work_dir,
                    team_split={"decision": "teams", "reason": "Split needed"},
                    include_team_split=True,
                )
                rc, payload = _run_compile_check(work_dir, ir)
                self.assertEqual(rc, 1, payload)
                self.assertTrue(
                    any(
                        e["rule"] == "L-10" and e["location"] == "team_split.decision"
                        for e in payload["errors"]
                    ),
                    payload["errors"],
                )

    def test_l10_error_when_decision_single_with_two_or_more_teams(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, _ = _make_base_ir_dict(
                [
                    {"id": "core", "owns": ["src/core.py"]},
                    {"id": "cli", "owns": ["src/cli.py"]},
                ],
                work_dir,
                team_split={"decision": "single", "reason": "Single team suffices"},
                include_team_split=True,
            )
            ir["steps"][0]["files"] = ["src/core.py"]
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 1, payload)
            self.assertTrue(
                any(
                    e["rule"] == "L-10" and e["location"] == "team_split.decision"
                    for e in payload["errors"]
                ),
                payload["errors"],
            )

    def test_l10_error_on_invalid_team_split_shapes(self) -> None:
        bad_cases: list[tuple[Any, str]] = [
            ("single", "team_split"),
            ({"decision": "multi", "reason": "Two teams"}, "team_split.decision"),
            ({"decision": "single", "reason": ""}, "team_split.reason"),
            ({"decision": "single", "reason": "   "}, "team_split.reason"),
            ({"decision": "single"}, "team_split.reason"),
        ]
        for bad_split, expected_loc in bad_cases:
            with self.subTest(bad_split=bad_split), tempfile.TemporaryDirectory() as tmp:
                work_dir = Path(tmp)
                ir, _ = _make_base_ir_dict(
                    [{"id": "core", "owns": ["src/**"]}],
                    work_dir,
                    team_split=bad_split,
                    include_team_split=True,
                )
                rc, payload = _run_compile_check(work_dir, ir)
                self.assertEqual(rc, 1, payload)
                self.assertTrue(
                    any(
                        e["rule"] == "L-10" and e["location"] == expected_loc
                        for e in payload["errors"]
                    ),
                    payload["errors"],
                )

    def test_valid_single_team_split_with_source_passes_without_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, split_source = _make_base_ir_dict(
                [{"id": "core", "owns": ["src/**"]}],
                work_dir,
            )
            ir["team_split"] = {
                "decision": "single",
                "reason": "All files share the same verification and skills.",
                "source": split_source,
            }
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            self.assertEqual(payload["warnings"], [])

    def test_single_team_without_team_split_emits_no_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, _ = _make_base_ir_dict(
                [{"id": "core", "owns": ["src/**"]}],
                work_dir,
            )
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            self.assertEqual(payload["warnings"], [])

    def test_l10_warn_when_two_teams_without_team_split_or_rationale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, _ = _make_base_ir_dict(
                [
                    {
                        "id": "core",
                        "owns": ["src/core.py"],
                        "rationale": "Core logic",
                        "verify_script": "scripts/verify_core.sh",
                    },
                    {
                        "id": "cli",
                        "owns": ["src/cli.py"],
                        "verify_script": "scripts/verify_cli.sh",
                    },
                ],
                work_dir,
            )
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            l10_locs = {w["location"] for w in payload["warnings"] if w["rule"] == "L-10"}
            self.assertIn("team_split", l10_locs)
            self.assertIn("teams[1].rationale", l10_locs)

    def test_l11_warn_when_all_teams_have_identical_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, split_source = _make_base_ir_dict(
                [
                    {
                        "id": "core",
                        "owns": ["src/core.py"],
                        "rationale": "Core module",
                        "maker": {"model": "gemini-2.5-pro"},
                        "checker": {"model": "claude-sonnet-4-5"},
                    },
                    {
                        "id": "cli",
                        "owns": ["src/cli.py"],
                        "rationale": "CLI module",
                        "maker": {"model": "gemini-2.5-pro"},
                        "checker": {"model": "claude-sonnet-4-5"},
                    },
                ],
                work_dir,
            )
            ir["team_split"] = {
                "decision": "teams",
                "reason": "Separated by module boundary.",
                "source": split_source,
            }
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            self.assertTrue(
                any(w["rule"] == "L-11" and w["location"] == "teams" for w in payload["warnings"]),
                payload["warnings"],
            )

    def test_valid_two_teams_with_distinct_profiles_and_rationale_has_no_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            ir, split_source = _make_base_ir_dict(
                [
                    {
                        "id": "core",
                        "owns": ["src/core.py"],
                        "rationale": "Core uses strict verification script.",
                        "verify_script": "scripts/verify_core.sh",
                    },
                    {
                        "id": "cli",
                        "owns": ["src/cli.py"],
                        "rationale": "CLI uses UI review doc.",
                        "review_docs": ["docs/cli-ux.md"],
                    },
                ],
                work_dir,
            )
            ir["team_split"] = {
                "decision": "teams",
                "reason": "Core and CLI require distinct verification and review docs.",
                "source": split_source,
            }
            rc, payload = _run_compile_check(work_dir, ir)
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            self.assertEqual(payload["warnings"], [])


if __name__ == "__main__":
    unittest.main()
