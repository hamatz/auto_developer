from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
PLUGIN_JSON = ROOT_DIR / "plugin.json"
README_JA = ROOT_DIR / "README.md"
README_EN = ROOT_DIR / "README.en.md"
NIGHTLY_LEARN_SKILL = ROOT_DIR / "skills" / "nightly-learn" / "SKILL.md"
CHECK_DOC_COMMANDS = ROOT_DIR / "scripts" / "check_doc_commands.py"


def _extract_frontmatter(text: str) -> str:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return ""
    return match.group(1)


class TestRpt10NightlyLearnSkill(unittest.TestCase):
    """RPT-10: /nightly-learn スキル、plugin.json、README の検証。"""

    def test_plugin_json_suggests_nightly_learn(self) -> None:
        data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
        prompts = data.get("suggestedPrompts", [])
        self.assertIsInstance(prompts, list)
        for existing in (
            "/nightly-run",
            "/nightly-setup",
            "/nightly-compile",
            "/nightly-bundle",
            "/nightly-verify",
        ):
            self.assertIn(existing, prompts)
        self.assertIn("/nightly-learn", prompts)

    def test_readme_skill_tables_include_nightly_learn(self) -> None:
        for readme in (README_JA, README_EN):
            text = readme.read_text(encoding="utf-8")
            self.assertRegex(
                text,
                r"(?m)^\|\s*`/nightly-learn`\s*\|",
                f"{readme.name} skill table must include `/nightly-learn`",
            )

    def test_skill_frontmatter_and_inputs(self) -> None:
        self.assertTrue(
            NIGHTLY_LEARN_SKILL.is_file(),
            f"Missing skill file: {NIGHTLY_LEARN_SKILL}",
        )
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        fm = _extract_frontmatter(text)
        self.assertIn("name: nightly-learn", fm)
        self.assertIn("description:", fm)

        # 台帳生成コマンドと合わせて読むファイル
        self.assertIn("auto-dev failures --json --out .dev/learn/failures.json", text)
        for required_doc in ("LESSONS.md", "PLAN.md", "BACKLOG.md", "【手順】"):
            self.assertIn(required_doc, text)

    def test_skill_grouping_priority_and_outputs(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")

        # 2つ以上の別タスク/フェーズでの繰り返しと根拠
        self.assertTrue(
            "2つ以上" in text or "two or more" in text.lower(),
            "Must specify grouping failures across 2 or more distinct tasks or phases",
        )

        # 対策の優先順位: 構造 -> 型 -> 機械の検査 -> テスト -> 文書
        idx_structure = text.lower().index("structure")
        idx_types = text.lower().index("type")
        idx_mechanical = text.lower().index("mechanical check")
        idx_tests = text.lower().index("test")
        idx_docs = text.lower().index("documentation")
        self.assertLess(idx_structure, idx_types)
        self.assertLess(idx_types, idx_mechanical)
        self.assertLess(idx_mechanical, idx_tests)
        self.assertLess(idx_tests, idx_docs)

        # 【手順】から【機械】への移行時の検証方法と文書の位置づけ
        self.assertIn("【機械】", text)

        # 出力先と変えないもの
        self.assertIn(".dev/learn/proposals.md", text)
        for untouched in ("SPEC.md", "PLAN.md", "LESSONS.md", "BACKLOG.md"):
            self.assertIn(untouched, text)
        self.assertTrue(
            "do not modify" in text.lower() or "never modify" in text.lower(),
            "Must state which files must not be modified",
        )

    def test_check_doc_commands_verifies_nightly_learn_skill(self) -> None:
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
        self.assertIn("OK:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
