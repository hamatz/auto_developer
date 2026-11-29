from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
NIGHTLY_COMPILE_SKILL = ROOT_DIR / "skills" / "nightly-compile" / "SKILL.md"
CHECK_DOC_COMMANDS = ROOT_DIR / "scripts" / "check_doc_commands.py"


class TestPhase89Step4Cmp19(unittest.TestCase):
    """CMP-19: /nightly-compile スキルにチームの分け方と持ち物の提案手順が含まれる。"""

    def setUp(self) -> None:
        self.text = NIGHTLY_COMPILE_SKILL.read_text(encoding="utf-8")

    def test_skill_requires_team_split_and_single_team_default(self) -> None:
        # 既定は単一チーム、team_split を必ず書く（単一でも "single" と理由）
        self.assertIn("team_split", self.text)
        self.assertIn('"single"', self.text)
        self.assertIn('"teams"', self.text)
        self.assertIn("team_split.source", self.text)
        self.assertIn("rationale", self.text)
        # 並列にしたいことだけを理由に分けない
        lower = self.text.lower()
        self.assertTrue(
            "single team" in lower or "単一チーム" in self.text,
            "Must state single team is the default",
        )
        self.assertTrue(
            "parallel" in lower or "並列" in self.text,
            "Must warn against splitting solely for parallel execution",
        )

    def test_skill_specifies_split_criteria_and_team_resources(self) -> None:
        # 違うスキル・違うモデル・違う査読の基準・違う検証
        for field in ("skills", "maker", "checker", "review_docs", "verify_script"):
            self.assertIn(
                field,
                self.text,
                f"Must document team resource field '{field}'",
            )

    def test_skill_independent_review_checks_team_split(self) -> None:
        # 独立した査読で、分け方の理由が設計書から読み取れるか、単一チームで足りないかを確かめさせる
        idx_review = self.text.index("5. **Independent Review**")
        idx_emit = self.text.index("6. **Emit Drafts & Human Handoff")
        review_section = self.text[idx_review:idx_emit]
        self.assertIn("team_split", review_section)
        lower = review_section.lower()
        self.assertTrue(
            "single team" in lower or "単一チーム" in review_section,
            "Independent review must check whether a single team is insufficient",
        )

    def test_skill_handoff_presents_teams_json_draft_and_proposal(self) -> None:
        # teams.json は書き換えない。下書きと契約書の「チームの分け方の提案」を人間に示し、決めるのは人間（INV-12）
        idx_emit = self.text.index("6. **Emit Drafts & Human Handoff")
        emit_section = self.text[idx_emit:]
        self.assertIn(".dev/compile/<name>/teams.json", emit_section)
        self.assertIn("チームの分け方の提案", emit_section)
        self.assertIn("INV-12", emit_section)
        self.assertIn("teams.json", emit_section)

    def test_check_doc_commands_passes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(CHECK_DOC_COMMANDS)],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"check_doc_commands.py failed:\nstdout={proc.stdout}\nstderr={proc.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
