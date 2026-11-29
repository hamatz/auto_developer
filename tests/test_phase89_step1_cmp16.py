"""CMP-16 (Phase 89 Step 1): IR teams[] profile fields & rationale validation."""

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
from auto_developer.compiler import validate_ir_schema


def _make_base_ir_dict(team: dict[str, Any], work_dir: Path | None = None) -> dict[str, Any]:
    doc_rel = "docs/designs/sample.md"
    if work_dir is not None:
        doc_path = work_dir / doc_rel
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_bytes = "".join(f"Line {i}: sample design\n" for i in range(1, 26)).encode("utf-8")
        doc_path.write_bytes(doc_bytes)
        lines = doc_bytes.splitlines(keepends=True)

        def _range_sha(start: int, end: int) -> str:
            return hashlib.sha256(b"".join(lines[start - 1 : end])).hexdigest()

        file_sha = hashlib.sha256(doc_bytes).hexdigest()
        req_sha = _range_sha(1, 8)
        ac_sha = _range_sha(9, 16)
        ver_sha = _range_sha(17, 25)
    else:
        file_sha = "a" * 64
        req_sha = "b" * 64
        ac_sha = "c" * 64
        ver_sha = "d" * 64

    return {
        "schema": "auto-dev-ir/1",
        "source": [{"path": doc_rel, "sha256": file_sha}],
        "requirements": [
            {
                "id": "REQ-1",
                "statement": "System must validate team profiles.",
                "kind": "new",
                "acceptance": ["AC-1"],
                "source": {"path": doc_rel, "lines": [1, 8], "sha256": req_sha},
            }
        ],
        "acceptance": [
            {
                "id": "AC-1",
                "given": "An IR with teams[]",
                "when": "compile --check runs",
                "then": "Team profiles are validated",
                "observable": ["exit_code"],
                "source": {"path": doc_rel, "lines": [9, 16], "sha256": ac_sha},
            }
        ],
        "teams": [team],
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
            "source": {"path": doc_rel, "lines": [17, 25], "sha256": ver_sha},
        },
    }


def _run_compile_check(work_dir: Path, team: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ir = _make_base_ir_dict(team, work_dir=work_dir)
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


class TestPhase89Step1Cmp16(unittest.TestCase):
    def test_valid_team_profile_and_rationale_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, payload = _run_compile_check(
                Path(tmp),
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "rationale": "Core requires domain-specific verification.",
                    "skills": [
                        {
                            "name": "python-strict",
                            "version": "1.0.0",
                            "path": "skills/python-strict/SKILL.md",
                        }
                    ],
                    "maker": {"model": "gemini-2.5-pro", "delegation": "forbidden"},
                    "checker": {"model": "claude-sonnet-4-5"},
                    "review_docs": ["docs/design-system.md"],
                    "verify_script": "scripts/verify_core.sh",
                },
            )
            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["errors"], [])
            self.assertEqual(payload["warnings"], [])

    def test_same_family_maker_and_checker_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, payload = _run_compile_check(
                Path(tmp),
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "maker": {"model": "claude-sonnet-4-5"},
                    "checker": {"model": "claude-opus-4-6"},
                },
            )
            self.assertNotEqual(rc, 0)
            self.assertTrue(
                any(
                    e["rule"] == "F-1" and e["location"].startswith("teams[0]")
                    for e in payload["errors"]
                ),
                payload["errors"],
            )

    def test_unknown_model_family_pair_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, payload = _run_compile_check(
                Path(tmp),
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "maker": {"model": "custom-model-a"},
                    "checker": {"model": "claude-sonnet-4-5"},
                },
            )
            self.assertNotEqual(rc, 0)
            self.assertTrue(
                any(
                    e["rule"] == "F-1" and e["location"].startswith("teams[0]")
                    for e in payload["errors"]
                ),
                payload["errors"],
            )

    def test_invalid_skills_returns_error(self) -> None:
        bad_skills_cases: list[Any] = [
            "not-a-list",
            [{"name": "", "version": "1.0"}],
            [{"name": "s1", "version": "1.0", "path": "../outside.md"}],
            [{"name": "s1", "version": "1.0", "path": "/abs/path.md"}],
            [{"name": "s1", "version": "1.0", "path": "skills/*.md"}],
        ]
        for bad_skills in bad_skills_cases:
            with self.subTest(bad_skills=bad_skills):
                errors, _ = validate_ir_schema(
                    _make_base_ir_dict({"id": "core", "owns": ["src/**"], "skills": bad_skills})
                )
                self.assertTrue(
                    any(e.rule == "F-1" and e.location == "teams[0].skills" for e in errors),
                    errors,
                )

    def test_invalid_maker_and_checker_returns_error(self) -> None:
        errors, _ = validate_ir_schema(
            _make_base_ir_dict(
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "maker": {"model": "gemini-2.5-pro", "delegation": "invalid-mode"},
                    "checker": "not-a-dict",
                }
            )
        )
        locs = {e.location for e in errors if e.rule == "F-1"}
        self.assertIn("teams[0].maker", locs)
        self.assertIn("teams[0].checker", locs)

    def test_invalid_review_docs_and_verify_script_returns_error(self) -> None:
        errors, _ = validate_ir_schema(
            _make_base_ir_dict(
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "review_docs": ["../secret.md", "docs/*.md"],
                    "verify_script": "/usr/bin/verify.sh",
                }
            )
        )
        locs = {e.location for e in errors if e.rule == "F-1"}
        self.assertIn("teams[0].review_docs[0]", locs)
        self.assertIn("teams[0].review_docs[1]", locs)
        self.assertIn("teams[0].verify_script", locs)

    def test_invalid_review_docs_type_returns_error(self) -> None:
        errors, _ = validate_ir_schema(
            _make_base_ir_dict(
                {
                    "id": "core",
                    "owns": ["src/**"],
                    "review_docs": "docs/guide.md",
                }
            )
        )
        locs = {e.location for e in errors if e.rule == "F-1"}
        self.assertIn("teams[0].review_docs", locs)

    def test_invalid_rationale_returns_error(self) -> None:
        for bad_rationale in ("", "   ", 123, None):
            with self.subTest(bad_rationale=bad_rationale):
                errors, _ = validate_ir_schema(
                    _make_base_ir_dict(
                        {
                            "id": "core",
                            "owns": ["src/**"],
                            "rationale": bad_rationale,
                        }
                    )
                )
                self.assertTrue(
                    any(e.rule == "F-1" and e.location == "teams[0].rationale" for e in errors),
                    errors,
                )


if __name__ == "__main__":
    unittest.main()
