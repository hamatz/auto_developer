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


def _strip_frontmatter(text: str) -> str:
    return re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text)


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

        body = _strip_frontmatter(text)
        norm_body = _normalize_ws(body)

        # 台帳生成コマンドと合わせて読むファイル（本文の Step 1 で確認する）
        self.assertIn("auto-dev failures --json --out .dev/learn/failures.json", norm_body)
        self.assertIn("Read `.dev/learn/failures.json` together with:", norm_body)
        self.assertIn("- `LESSONS.md`", norm_body)
        self.assertIn(
            "workflow procedure section (`PLAN.md` or `plans/*.md` `## 作業手順`, especially `【手順】` lines)",
            norm_body,
        )
        self.assertIn("- `BACKLOG.md`", norm_body)

    def test_skill_grouping_priority_and_outputs(self) -> None:
        text = NIGHTLY_LEARN_SKILL.read_text(encoding="utf-8")
        body = _strip_frontmatter(text)
        norm_body = _normalize_ws(body)

        # 2つ以上の別タスク/フェーズでの繰り返しと根拠
        self.assertIn("**two or more (2つ以上)** distinct tasks or phases", norm_body)

        # 対策の優先順位: frontmatter を除いた本文で語の順を見る
        priority_markers = [
            "1. **Structure**",
            "2. **Types**",
            "3. **Mechanical checks**",
            "4. **Tests**",
            "5. **Documentation**",
        ]
        for marker in priority_markers:
            self.assertIn(marker, norm_body)
        indices = [norm_body.index(marker) for marker in priority_markers]
        self.assertEqual(indices, sorted(indices))

        # 【手順】から【機械】への移行時の検証方法
        self.assertIn("promote a `【手順】` line to `【機械】`", norm_body)
        self.assertIn("explicitly quote the `【手順】` line", norm_body)
        self.assertIn("fails on an actual recorded deviation", norm_body)

        # 出力先と変えないもの（本文で確認する）
        self.assertIn("Write the resulting proposals to `.dev/learn/proposals.md`", norm_body)
        never_modify_line = next(
            (line for line in body.splitlines() if "never modify" in line.lower()),
            "",
        )
        self.assertTrue(never_modify_line, "Must have a Never modify instruction in body")
        for untouched in ("SPEC.md", "PLAN.md", "LESSONS.md", "BACKLOG.md"):
            self.assertIn(untouched, never_modify_line)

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
