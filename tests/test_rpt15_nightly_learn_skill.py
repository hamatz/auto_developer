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


class TestRpt15NightlyLearnSkill(unittest.TestCase):
    """RPT-15: /nightly-learn スキルにおける監査の指摘（audit_findings）の扱いの検証。"""

    def test_skill_treats_real_audit_findings_as_failure_material(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "Include `audit_findings` from `.dev/learn/failures.json` according to their `verdict`:",
            norm_body,
        )
        self.assertIn("- **`real`**: Treat as failure material alongside other failures", norm_body)
        self.assertIn("If `fixed_in` (or `note`) indicates an omission in preparation", norm_body)
        self.assertIn("preparation-side failure (準備の側の失敗)", norm_body)

    def test_skill_proposes_auditor_request_for_repeated_false_positives(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "- **`false_positive`**: If findings of the same kind occur across **two or more (2つ以上)** distinct phases",
            norm_body,
        )
        self.assertIn(
            "auditor instructions/scope (監査役への依頼: 監査の範囲・依頼の文)",
            norm_body,
        )

    def test_skill_lists_unjudged_findings_and_requests_audit_verdict(self) -> None:
        norm_body = _normalize_ws(_strip_frontmatter(NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")))
        self.assertIn(
            "- **Unjudged (`verdict` is `null` / 判定のない指摘)**: Do **not** use as proposal material.",
            norm_body,
        )
        self.assertIn("(`finding_id`, `phase`, `location`)", norm_body)
        self.assertIn(
            "under the `判定のない監査の指摘` section in `.dev/learn/proposals.md`",
            norm_body,
        )
        self.assertIn("record verdicts with `auto-dev audit-verdict`", norm_body)


if __name__ == "__main__":
    unittest.main()
