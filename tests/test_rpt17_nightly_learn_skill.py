from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
NIGHTLY_LEARN_SKILL = ROOT_DIR / "skills" / "nightly-learn" / "SKILL.md"


def _strip_frontmatter(text: str) -> str:
    return re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text)


class TestRpt17NightlyLearnSkill(unittest.TestCase):
    """RPT-17: /nightly-learn スキルにおける BACKLOG の「見送り」項目の扱いの検証。"""

    def test_skill_reads_deferred_backlog_items_marked_miokuri(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "- `BACKLOG.md` (including items marked `見送り` in leading parentheses `（）`, i.e., human-deferred proposals)",
            norm_body,
        )

    def test_skill_lists_deferred_matches_under_human_deferred_section(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "marked `見送り` in leading parentheses `（）`, **do not emit a proposal** for it",
            norm_body,
        )
        self.assertIn(
            "(group name / まとめの名前, BACKLOG ID, latest phase / 最後に起きたフェーズ)",
            norm_body,
        )
        self.assertIn("under the `人間が見送ったもの` section in `.dev/learn/proposals.md`", norm_body)

    def test_skill_notes_new_records_after_deferral_without_proposing(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "If there is a new record after the deferral reason (`見送り` reason), note that on the same line without turning it into a proposal (the human decides).",
            norm_body,
        )


if __name__ == "__main__":
    unittest.main()
