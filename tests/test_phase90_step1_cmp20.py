"""CMP-20 (Phase 90 Step 1): compile --emit の持ち物が指すパスの有無の判定のテスト。"""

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

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


def _make_ir(work_dir: Path, *, teams: list[dict[str, Any]]) -> dict[str, Any]:
    doc_rel = "docs/designs/sample.md"
    doc_path = work_dir / doc_rel
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_bytes = "".join(f"Line {i}: sample design\n" for i in range(1, 31)).encode("utf-8")
    doc_path.write_bytes(doc_bytes)
    lines = doc_bytes.splitlines(keepends=True)

    def _range_sha(start: int, end: int) -> str:
        return hashlib.sha256(b"".join(lines[start - 1 : end])).hexdigest()

    return {
        "schema": "auto-dev-ir/1",
        "source": [{"path": doc_rel, "sha256": hashlib.sha256(doc_bytes).hexdigest()}],
        "purpose": {
            "statement": "Verify path existence rules for team profiles.",
            "source": {"path": doc_rel, "lines": [1, 5], "sha256": _range_sha(1, 5)},
        },
        "requirements": [
            {
                "id": "CMP-20",
                "statement": "Treat skill directories as existing, and require regular files for review_docs and verify_script.",
                "kind": "modify",
                "acceptance": ["AC-1"],
                "source": {"path": doc_rel, "lines": [6, 10], "sha256": _range_sha(6, 10)},
            }
        ],
        "acceptance": [
            {
                "id": "AC-1",
                "given": "Team profiles referencing skill directories, skill files, and doc/script directories",
                "when": "compile --emit runs",
                "then": "Existing skill directories are not flagged as missing, while directory review_docs/verify_script are flagged",
                "observable": ["contract.md lists only genuinely missing paths"],
                "source": {"path": doc_rel, "lines": [11, 15], "sha256": _range_sha(11, 15)},
            }
        ],
        "steps": [
            {
                "n": 1,
                "title": "Alpha task",
                "requirements": ["CMP-20"],
                "files": ["src/alpha/a.py"],
            },
            {
                "n": 2,
                "title": "Beta task",
                "requirements": ["CMP-20"],
                "files": ["src/beta/b.py"],
            },
        ],
        "team_split": {
            "decision": "teams",
            "reason": "Different skills.",
            "source": {"path": doc_rel, "lines": [16, 20], "sha256": _range_sha(16, 20)},
        },
        "teams": teams,
        "verification": {
            "commands": ["python3 -m unittest tests/test_phase90_step1_cmp20.py"],
            "source": {"path": doc_rel, "lines": [21, 25], "sha256": _range_sha(21, 25)},
        },
    }


class TestPhase90Step1Cmp20(unittest.TestCase):
    def _run_cli(self, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        env = _clean_env()
        src_path = str(_REPO_ROOT / "src")
        env["PYTHONPATH"] = f"{src_path}{os.pathsep}{env['PYTHONPATH']}" if "PYTHONPATH" in env else src_path
        return subprocess.run(
            [sys.executable, "-m", "auto_developer.cli", *args],
            cwd=cwd or _REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_skill_directories_accepted_and_non_file_review_docs_or_verify_script_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Skill directories (team, maker, checker)
            (root / "skills" / "team_dir").mkdir(parents=True)
            (root / "skills" / "maker_dir").mkdir(parents=True)
            (root / "skills" / "checker_dir").mkdir(parents=True)

            # Skill regular file
            skill_file = root / "skills" / "file_skill" / "SKILL.md"
            skill_file.parent.mkdir(parents=True)
            skill_file.write_text("# Skill\n", encoding="utf-8")

            # Regular file review_doc and verify_script
            existing_doc = root / "docs" / "review.md"
            existing_doc.parent.mkdir(parents=True)
            existing_doc.write_text("# Review\n", encoding="utf-8")

            existing_verify = root / "scripts" / "verify_ok.sh"
            existing_verify.parent.mkdir(parents=True)
            existing_verify.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            # Directories mistakenly passed as review_docs / verify_script
            (root / "docs" / "dir_not_a_file").mkdir(parents=True)
            (root / "scripts" / "dir_verify").mkdir(parents=True)

            teams: list[dict[str, Any]] = [
                {
                    "id": "alpha",
                    "owns": ["src/alpha/**"],
                    "skills": [
                        {"name": "team-dir", "version": "1.0.0", "path": "skills/team_dir"},
                        {"name": "missing-skill", "version": "1.0.0", "path": "skills/missing_dir"},
                    ],
                    "maker": {
                        "model": "gpt-5",
                        "skills": [{"name": "maker-dir", "version": "1.0.0", "path": "skills/maker_dir"}],
                    },
                    "checker": {
                        "model": "claude-sonnet-5-5",
                        "skills": [{"name": "checker-dir", "version": "1.0.0", "path": "skills/checker_dir"}],
                    },
                    "review_docs": ["docs/review.md", "docs/dir_not_a_file"],
                    "verify_script": "scripts/dir_verify",
                    "rationale": "Alpha uses directory skills.",
                },
                {
                    "id": "beta",
                    "owns": ["src/beta/**"],
                    "skills": [
                        {"name": "file-skill", "version": "1.0.0", "path": "skills/file_skill/SKILL.md"}
                    ],
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {"model": "claude-sonnet-5-5"},
                    "verify_script": "scripts/verify_ok.sh",
                    "rationale": "Beta uses file skill.",
                },
            ]

            ir = _make_ir(root, teams=teams)
            ir_path = root / "phase90.json"
            ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            proc = self._run_cli(["--work-dir", str(root), "compile", "--emit", str(ir_path)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            contract_ja = (root / ".dev" / "compile" / "phase90" / "contract.md").read_text(encoding="utf-8")
            human_section = contract_ja[
                contract_ja.index("## 人間が判断すること") : contract_ja.index("## チームの分け方の提案")
            ]

            # Existing skill directories and skill file should NOT be flagged as missing
            self.assertNotIn("skills/team_dir", human_section)
            self.assertNotIn("skills/maker_dir", human_section)
            self.assertNotIn("skills/checker_dir", human_section)
            self.assertNotIn("skills/file_skill/SKILL.md", human_section)

            # Existing regular review_doc and verify_script should NOT be flagged as missing
            self.assertNotIn("docs/review.md", human_section)
            self.assertNotIn("scripts/verify_ok.sh", human_section)

            # Missing skill path and directory-typed review_docs / verify_script SHOULD be flagged
            self.assertIn("skills/missing_dir", human_section)
            self.assertIn("docs/dir_not_a_file", human_section)
            self.assertIn("scripts/dir_verify", human_section)


if __name__ == "__main__":
    unittest.main()
