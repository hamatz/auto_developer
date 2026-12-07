"""Tests for GATE-33: Checker NOTE instructions require reporting only issues."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_code_block(content: str, heading_pattern: str) -> str:
    match = re.search(
        heading_pattern + r".*?```text\n(.*?)\n```",
        content,
        re.DOTALL,
    )
    assert match is not None, f"Code block not found for {heading_pattern}"
    return match.group(1)


class TestGate33NoteProblemOnly(unittest.TestCase):
    def test_prompts_md_note_instruction_is_problem_only(self) -> None:
        content = (REPO_ROOT / "PROMPTS.md").read_text(encoding="utf-8")
        review_block = _extract_code_block(content, r"## 5\. 差分を査読する（Checker）")
        memoryless_block = _extract_code_block(content, r"### Checker 無記憶査読プロンプト")
        for label, block in (
            ("PROMPTS.md review section", review_block),
            ("PROMPTS.md memoryless prompt", memoryless_block),
        ):
            self.assertIn("問題だと思う点", block, label)
            self.assertIn("問題でないことは NOTE に書きません", block, label)
            self.assertNotIn("気づいた点があれば", block, label)

    def test_checker_client_note_instruction_is_problem_only(self) -> None:
        text = (REPO_ROOT / "src" / "auto_developer" / "checker_client.py").read_text(encoding="utf-8")
        self.assertIn("問題だと思う点", text)
        self.assertIn("問題でないことは NOTE に書きません", text)
        self.assertNotIn("気づいた点があれば", text)

    def test_prompts_en_md_note_instruction_is_problem_only(self) -> None:
        content = (REPO_ROOT / "PROMPTS.en.md").read_text(encoding="utf-8")
        review_block = _extract_code_block(content, r"## 5\. Review the diff \(Checker\)")
        self.assertIn("any issue", review_block)
        self.assertIn("do not write non-issues in NOTE", review_block)
        self.assertNotIn("notice anything", review_block)

    def test_nightly_run_skill_note_instruction_is_problem_only(self) -> None:
        content = (REPO_ROOT / "skills" / "nightly-run" / "SKILL.md").read_text(encoding="utf-8")
        self.assertGreaterEqual(content.count("do not write non-issues in NOTE"), 2)
        self.assertGreaterEqual(content.count("any issue not severe enough to block approval"), 2)
        self.assertNotIn("notices anything", content)


if __name__ == "__main__":
    unittest.main()
