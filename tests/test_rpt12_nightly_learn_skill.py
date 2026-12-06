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


class TestRpt12NightlyLearnSkill(unittest.TestCase):
    """RPT-12: /nightly-learn スキルの解決済み失敗の扱いと新しい順の検証。"""

    def test_skill_reads_history_files_if_present(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "`docs/history/LESSONS-mechanized.md` (lessons now enforced mechanically; skip if missing)",
            norm_body,
        )
        self.assertIn(
            "`docs/history/BACKLOG-done.md` (completed backlog items; skip if missing)",
            norm_body,
        )

    def test_skill_records_latest_phase_and_existing_countermeasures(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "including the **latest phase** (`phase` of the most recent record in the ledger for this group)",
            norm_body,
        )
        self.assertIn("**Existing countermeasures** already in place", norm_body)
        self.assertIn("completed `[x]` requirements in `SPEC.md`", norm_body)
        self.assertIn("`【機械】` lines in plan files", norm_body)

    def test_skill_resolved_section_and_10_phase_threshold(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn("10 or more phases older", norm_body)
        self.assertIn("do not emit a proposal", norm_body)
        self.assertIn("under the `解決済みと見られるもの` section in `.dev/learn/proposals.md`", norm_body)

    def test_skill_orders_proposals_newest_first(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "Write the resulting proposals to `.dev/learn/proposals.md`, ordered **newest-first** by each group's latest phase.",
            norm_body,
        )

    def test_skill_never_modifies_docs_history(self) -> None:
        body = _strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8"))
        never_modify_line = next(
            (line for line in body.splitlines() if "never modify" in line.lower()),
            "",
        )
        self.assertTrue(never_modify_line, "Must have a Never modify instruction in body")
        self.assertIn("docs/history/", never_modify_line)


if __name__ == "__main__":
    unittest.main()
