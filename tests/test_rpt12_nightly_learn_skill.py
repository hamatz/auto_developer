from __future__ import annotations

import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
NIGHTLY_LEARN_SKILL = ROOT_DIR / "skills" / "nightly-learn" / "SKILL.md"


class TestRpt12NightlyLearnSkill(unittest.TestCase):
    """RPT-12: /nightly-learn スキルの解決済み失敗の扱いと新しい順の検証。"""

    def test_skill_reads_history_files_if_present(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("docs/history/LESSONS-mechanized.md", text)
        self.assertIn("docs/history/BACKLOG-done.md", text)
        self.assertTrue(
            "skip" in text.lower() or "if missing" in text.lower() or "なければ" in text,
            "Must instruct to skip history files if they do not exist",
        )

    def test_skill_records_latest_phase_and_existing_countermeasures(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertTrue(
            "latest phase" in text.lower() or "最後に起きたフェーズ" in text,
            "Must instruct to record the latest phase for each group",
        )
        self.assertIn("[x]", text)
        self.assertIn("【機械】", text)

    def test_skill_resolved_section_and_10_phase_threshold(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("10", text)
        self.assertIn("解決済みと見られるもの", text)

    def test_skill_orders_proposals_newest_first(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertTrue(
            "newest" in text.lower() or "descending" in text.lower() or "新しい順" in text,
            "Must instruct to order proposals newest-first by latest phase",
        )

    def test_skill_never_modifies_docs_history(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("docs/history/", text)
        never_modify_line = next(
            (line for line in text.splitlines() if "never modify" in line.lower()),
            "",
        )
        self.assertIn("docs/history/", never_modify_line)


if __name__ == "__main__":
    unittest.main()
