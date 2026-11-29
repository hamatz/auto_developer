"""CMP-18 (Phase 89 Step 3): compile --emit の teams.json 下書きと contract.md チームの分け方の提案のテスト。"""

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

from auto_developer.manifest import load_teams_manifest

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


def _make_ir(
    work_dir: Path,
    *,
    teams: list[dict[str, Any]] | None = None,
    team_split: dict[str, Any] | None = None,
) -> dict[str, Any]:
    doc_rel = "docs/designs/sample.md"
    doc_path = work_dir / doc_rel
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_bytes = "".join(f"Line {i}: sample design\n" for i in range(1, 41)).encode("utf-8")
    doc_path.write_bytes(doc_bytes)
    lines = doc_bytes.splitlines(keepends=True)

    def _range_sha(start: int, end: int) -> str:
        return hashlib.sha256(b"".join(lines[start - 1 : end])).hexdigest()

    steps: list[dict[str, Any]] = (
        [
            {
                "n": 1,
                "title": "Alpha task",
                "requirements": ["CMP-18"],
                "files": ["src/alpha/a.py"],
            },
            {
                "n": 2,
                "title": "Beta task",
                "requirements": ["CMP-18"],
                "files": ["src/beta/b.py"],
            },
        ]
        if teams and len(teams) >= 2
        else [
            {
                "n": 1,
                "title": "Single task",
                "requirements": ["CMP-18"],
                "files": ["src/app.py"],
            }
        ]
    )

    ir: dict[str, Any] = {
        "schema": "auto-dev-ir/1",
        "source": [{"path": doc_rel, "sha256": hashlib.sha256(doc_bytes).hexdigest()}],
        "purpose": {
            "statement": "Reflect team split and profiles in emitted drafts.",
            "source": {"path": doc_rel, "lines": [1, 5], "sha256": _range_sha(1, 5)},
        },
        "requirements": [
            {
                "id": "CMP-18",
                "statement": "Include team profiles in teams.json draft and proposal in contract.md.",
                "kind": "modify",
                "acceptance": ["AC-1"],
                "source": {"path": doc_rel, "lines": [6, 10], "sha256": _range_sha(6, 10)},
            }
        ],
        "acceptance": [
            {
                "id": "AC-1",
                "given": "An IR with team_split and team profiles",
                "when": "compile --emit runs",
                "then": "teams.json and contract.md reflect the team split proposal",
                "observable": ["teams.json is readable by load_teams_manifest"],
                "source": {"path": doc_rel, "lines": [11, 15], "sha256": _range_sha(11, 15)},
            }
        ],
        "steps": steps,
        "verification": {
            "commands": ["python3 -m unittest tests/test_phase89_step3_cmp18.py"],
            "source": {"path": doc_rel, "lines": [16, 20], "sha256": _range_sha(16, 20)},
        },
    }
    if team_split is not None:
        if "source" not in team_split:
            team_split = {
                **team_split,
                "source": {"path": doc_rel, "lines": [21, 25], "sha256": _range_sha(21, 25)},
            }
        ir["team_split"] = team_split
    if teams is not None:
        ir["teams"] = teams
    return ir


class TestPhase89Step3Cmp18(unittest.TestCase):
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

    def _write_ir(self, directory: Path, payload: dict[str, Any], name: str = "phase89.json") -> Path:
        path = directory / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def test_teams_json_draft_includes_profile_fields_and_excludes_rationale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            teams: list[dict[str, Any]] = [
                {
                    "id": "alpha",
                    "owns": ["src/alpha/**"],
                    "skills": [
                        {"name": "alpha-skill", "version": "1.0.0", "path": "skills/alpha/SKILL.md"}
                    ],
                    "maker": {"model": "gpt-5"},
                    "checker": {"model": "claude-sonnet-5-5"},
                    "review_docs": ["docs/review_alpha.md"],
                    "verify_script": "scripts/verify_alpha.sh",
                    "rationale": "Alpha handles core API with dedicated review docs.",
                },
                {
                    "id": "beta",
                    "owns": ["src/beta/**"],
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {"model": "claude-sonnet-5-5"},
                    "rationale": "Beta handles CLI with Gemini maker.",
                },
            ]
            ir = _make_ir(
                root,
                teams=teams,
                team_split={"decision": "teams", "reason": "Different models and review docs."},
            )
            ir_path = self._write_ir(root, ir)
            proc = self._run_cli(["--work-dir", str(root), "compile", "--emit", str(ir_path)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            teams_json_path = root / ".dev" / "compile" / "phase89" / "teams.json"
            self.assertTrue(teams_json_path.is_file())
            raw_manifest = json.loads(teams_json_path.read_text(encoding="utf-8"))
            by_id = {t["id"]: t for t in raw_manifest["teams"]}

            self.assertEqual(
                by_id["alpha"]["skills"],
                [{"name": "alpha-skill", "version": "1.0.0", "path": "skills/alpha/SKILL.md"}],
            )
            self.assertEqual(by_id["alpha"]["maker"], {"model": "gpt-5"})
            self.assertEqual(by_id["alpha"]["checker"], {"model": "claude-sonnet-5-5"})
            self.assertEqual(by_id["alpha"]["review_docs"], ["docs/review_alpha.md"])
            self.assertEqual(by_id["alpha"]["verify_script"], "scripts/verify_alpha.sh")
            self.assertNotIn("rationale", by_id["alpha"])

            self.assertEqual(by_id["beta"]["maker"], {"model": "gemini-4-hydrogen-medium"})
            self.assertEqual(by_id["beta"]["checker"], {"model": "claude-sonnet-5-5"})
            self.assertNotIn("skills", by_id["beta"])
            self.assertNotIn("review_docs", by_id["beta"])
            self.assertNotIn("verify_script", by_id["beta"])
            self.assertNotIn("rationale", by_id["beta"])

            manifest = load_teams_manifest(teams_json_path.parent)
            self.assertEqual(len(manifest.teams), 2)
            self.assertIsNotNone(manifest.teams[0].maker)
            assert manifest.teams[0].maker is not None
            self.assertEqual(manifest.teams[0].maker["model"], "gpt-5")
            self.assertEqual(manifest.teams[0].verify_script, "scripts/verify_alpha.sh")

    def test_contract_md_team_split_proposal_and_missing_files_ja_and_en(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Create one of the referenced files, leave the others missing.
            existing_doc = root / "docs" / "existing_review.md"
            existing_doc.parent.mkdir(parents=True, exist_ok=True)
            existing_doc.write_text("# Existing Review Doc\n", encoding="utf-8")

            teams: list[dict[str, Any]] = [
                {
                    "id": "alpha",
                    "owns": ["src/alpha/**"],
                    "skills": [
                        {"name": "alpha-skill", "version": "1.0.0", "path": "skills/missing_skill/SKILL.md"}
                    ],
                    "maker": {"model": "gpt-5"},
                    "checker": {"model": "claude-sonnet-5-5"},
                    "review_docs": ["docs/existing_review.md", "docs/missing_review.md"],
                    "verify_script": "scripts/missing_verify.sh",
                    "rationale": "Alpha owns API.",
                },
                {
                    "id": "beta",
                    "owns": ["src/beta/**"],
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {"model": "claude-sonnet-5-5"},
                    "rationale": "Beta owns CLI.",
                },
            ]
            ir = _make_ir(
                root,
                teams=teams,
                team_split={"decision": "teams", "reason": "Different skills and verification scripts."},
            )
            ir_path = self._write_ir(root, ir, name="split_ja.json")
            proc = self._run_cli(["--work-dir", str(root), "compile", "--emit", str(ir_path)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            contract_ja = (root / ".dev" / "compile" / "split_ja" / "contract.md").read_text(encoding="utf-8")
            self.assertLess(contract_ja.index("## 人間が判断すること"), contract_ja.index("## チームの分け方の提案"))
            self.assertLess(contract_ja.index("## チームの分け方の提案"), contract_ja.index("## 要件の一覧"))

            self.assertIn(
                "チームの分け方と持ち物を確かめ、`teams.json` を人間が書いてコミットする（保護ファイル）",
                contract_ja,
            )
            # Missing files listed under 人間が判断すること, existing file NOT listed as missing
            human_section = contract_ja[
                contract_ja.index("## 人間が判断すること") : contract_ja.index("## チームの分け方の提案")
            ]
            self.assertIn("docs/missing_review.md", human_section)
            self.assertIn("scripts/missing_verify.sh", human_section)
            self.assertIn("skills/missing_skill/SKILL.md", human_section)
            self.assertNotIn("docs/existing_review.md", human_section)

            proposal_section = contract_ja[
                contract_ja.index("## チームの分け方の提案") : contract_ja.index("## 要件の一覧")
            ]
            self.assertIn("teams", proposal_section)
            self.assertIn("Different skills and verification scripts.", proposal_section)
            self.assertIn("docs/designs/sample.md:L21-L25", proposal_section)
            self.assertIn("alpha", proposal_section)
            self.assertIn("Alpha owns API.", proposal_section)
            self.assertIn("gpt-5", proposal_section)
            self.assertIn("claude-sonnet-5-5", proposal_section)
            self.assertIn("alpha-skill", proposal_section)
            self.assertIn("docs/existing_review.md", proposal_section)
            self.assertIn("scripts/missing_verify.sh", proposal_section)
            self.assertIn("beta", proposal_section)
            self.assertIn("Beta owns CLI.", proposal_section)

            # English emit
            proc_en = self._run_cli(
                [
                    "--work-dir",
                    str(root),
                    "compile",
                    "--emit",
                    str(ir_path),
                    "--out-dir",
                    str(root / ".dev" / "compile" / "split_en"),
                    "--lang",
                    "en",
                ]
            )
            self.assertEqual(proc_en.returncode, 0, proc_en.stdout + proc_en.stderr)
            contract_en = (root / ".dev" / "compile" / "split_en" / "contract.md").read_text(encoding="utf-8")
            self.assertLess(contract_en.index("## Human Decisions Required"), contract_en.index("## Team Split Proposal"))
            self.assertLess(contract_en.index("## Team Split Proposal"), contract_en.index("## Requirements"))
            self.assertIn("Different skills and verification scripts.", contract_en)
            self.assertIn("docs/missing_review.md", contract_en)

    def test_contract_md_single_team_default_when_omitted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ir = _make_ir(root, teams=None, team_split=None)
            ir_path = self._write_ir(root, ir, name="single_default.json")
            proc = self._run_cli(["--work-dir", str(root), "compile", "--emit", str(ir_path)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            contract_ja = (root / ".dev" / "compile" / "single_default" / "contract.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("## チームの分け方の提案", contract_ja)
            self.assertIn("単一チーム（IR にチームの分け方の判断がない）", contract_ja)
            self.assertNotIn("teams.json` を人間が書いてコミットする（保護ファイル）", contract_ja)


if __name__ == "__main__":
    unittest.main()
