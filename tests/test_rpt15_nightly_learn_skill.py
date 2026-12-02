from __future__ import annotations

import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
NIGHTLY_LEARN_SKILL = ROOT_DIR / "skills" / "nightly-learn" / "SKILL.md"


class TestRpt15NightlyLearnSkill(unittest.TestCase):
    """RPT-15: /nightly-learn スキルにおける監査の指摘（audit_findings）の扱いの検証。"""

    def test_skill_treats_real_audit_findings_as_failure_material(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("audit_findings", text)
        self.assertIn("real", text)
        self.assertIn("fixed_in", text)
        self.assertTrue(
            "準備" in text or "preparation" in text.lower(),
            "Must instruct to group preparation omissions indicated by fixed_in",
        )

    def test_skill_proposes_auditor_request_for_repeated_false_positives(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("false_positive", text)
        self.assertTrue(
            "監査役への依頼" in text or "auditor" in text.lower(),
            "Must instruct to propose updates to auditor instructions/scope for repeated false_positive",
        )

    def test_skill_lists_unjudged_findings_and_requests_audit_verdict(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        self.assertIn("判定のない監査の指摘", text)
        self.assertIn("auto-dev audit-verdict", text)
        for detail in ("finding_id", "phase", "location"):
            self.assertIn(detail, text)


if __name__ == "__main__":
    unittest.main()
