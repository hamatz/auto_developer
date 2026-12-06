"""Tests for GATE-36: /nightly-run skill and PROMPTS document scripts/checker_client.py."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_PATH = REPO_ROOT / "skills" / "nightly-run" / "SKILL.md"
PROMPTS_JA_PATH = REPO_ROOT / "PROMPTS.md"
PROMPTS_EN_PATH = REPO_ROOT / "PROMPTS.en.md"


def _extract_section(content: str, start_pattern: str, end_pattern: str | None) -> str:
    if end_pattern is None:
        match = re.search(start_pattern + r".*", content, re.DOTALL)
    else:
        match = re.search(start_pattern + r".*?(?=" + end_pattern + r")", content, re.DOTALL)
    assert match is not None, f"Section not found for {start_pattern}"
    return match.group(0)


class TestGate36CheckerClientDocs(unittest.TestCase):
    def _assert_checker_client_tokens(self, section: str, label: str) -> None:
        for token in (
            "scripts/checker_client.py",
            "--model",
            "--spec-file",
            "<review_dir>/spec_excerpt.md",
            "--diff-file",
            "<review_dir>/diff.patch",
            "--extra-file",
            "<review_dir>/red_first.json",
            "--out",
            "ABSENT",
        ):
            self.assertIn(token, section, f"{label} missing {token!r}")

    def test_nightly_run_skill_single_and_multi_team_document_checker_client(self) -> None:
        content = SKILL_PATH.read_text(encoding="utf-8")
        single_step_d = _extract_section(
            content,
            r"- \*\*Step D \(Stateless Checker Review\)\*\*:",
            r"- \*\*Step E \(Evidence-gated Commit & Advance\)\*\*:",
        )
        multi_team_review = _extract_section(
            content,
            r"- \*\*Stateless Checker Review & Record\*\*:",
            r"- \*\*Evidence-Gated Commit\*\*:",
        )
        self._assert_checker_client_tokens(single_step_d, "Single-Workspace Step D")
        self._assert_checker_client_tokens(multi_team_review, "Multi-Team Stateless Checker Review & Record")

    def test_prompts_md_review_section_documents_checker_client(self) -> None:
        content = PROMPTS_JA_PATH.read_text(encoding="utf-8")
        section = _extract_section(
            content,
            r"## 5\. 差分を査読する（Checker）",
            r"## 6\. 不具合を直す",
        )
        self._assert_checker_client_tokens(section, "PROMPTS.md section 5")

    def test_prompts_en_md_review_section_documents_checker_client(self) -> None:
        content = PROMPTS_EN_PATH.read_text(encoding="utf-8")
        section = _extract_section(
            content,
            r"## 5\. Review the diff \(Checker\)",
            r"## 6\. Fix a defect",
        )
        self._assert_checker_client_tokens(section, "PROMPTS.en.md section 5")


if __name__ == "__main__":
    unittest.main()
