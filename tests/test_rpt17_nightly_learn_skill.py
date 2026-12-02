from __future__ import annotations

import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
NIGHTLY_LEARN_SKILL = ROOT_DIR / "skills" / "nightly-learn" / "SKILL.md"


class TestRpt17NightlyLearnSkill(unittest.TestCase):
    """RPT-17: /nightly-learn スキルにおける BACKLOG の「見送り」項目の扱いの検証。"""

    def test_skill_reads_deferred_backlog_items_marked_miokuri(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("BACKLOG.md", text)
        self.assertIn("見送り", text)
        self.assertTrue(
            "（）" in text or "()" in text or "parenthes" in text.lower(),
            "Must describe reading the leading parentheses () marker in BACKLOG.md",
        )

    def test_skill_lists_deferred_matches_under_human_deferred_section(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("人間が見送ったもの", text)
        self.assertIn(".dev/learn/proposals.md", text)
        # 1行ずつ（まとめの名前、BACKLOG の ID、最後に起きたフェーズ）挙げる
        self.assertTrue(
            "group name" in text.lower() or "まとめの名前" in text,
            "Must specify listing group name under 人間が見送ったもの",
        )
        self.assertTrue(
            "backlog" in text.lower() and "id" in text.lower(),
            "Must specify listing BACKLOG ID under 人間が見送ったもの",
        )
        self.assertTrue(
            "latest phase" in text.lower() or "最後に起きたフェーズ" in text,
            "Must specify listing latest phase under 人間が見送ったもの",
        )

    def test_skill_notes_new_records_after_deferral_without_proposing(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertTrue(
            "新しい記録" in text or "new record" in text.lower(),
            "Must instruct to note on the line when a new record exists after deferral",
        )


if __name__ == "__main__":
    unittest.main()
