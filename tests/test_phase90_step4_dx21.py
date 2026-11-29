"""DX-21: docs/skill_collections.md と README.md / README.en.md の案内を検証する。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DOC_PATH = _REPO_ROOT / "docs" / "skill_collections.md"
_README_JA = _REPO_ROOT / "README.md"
_README_EN = _REPO_ROOT / "README.en.md"
_CHECK_DOC_SCRIPT = _REPO_ROOT / "scripts" / "check_doc_commands.py"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


class TestDX21SkillCollectionsGuide(unittest.TestCase):
    """DX-21: スキル集と組み合わせるときの指針の文書と README の案内。"""

    def test_skill_collections_doc_exists_and_covers_requirements(self) -> None:
        self.assertTrue(_DOC_PATH.is_file(), "docs/skill_collections.md must exist")
        text = _DOC_PATH.read_text(encoding="utf-8")
        self.assertGreater(len(text.strip()), 200)

        # 役ごとの割り当て・path・SHA-256・Evidence
        self.assertIn("teams.json", text)
        self.assertIn("maker", text)
        self.assertIn("checker", text)
        self.assertIn("skills", text)
        self.assertIn("path", text)
        self.assertIn("SHA-256", text)
        self.assertIn("Evidence", text)

        # 渡さないもの・ぶつかる規則
        self.assertIn("入口", text)
        self.assertIn("働き方", text)
        self.assertIn("プレイブック", text)
        self.assertIn("PR", text)

        # 互換一覧を持たない
        self.assertIn("互換", text)

        # 特定のスキル集の名前を出さない (phase90.md 3.4)
        lowered = text.lower()
        for forbidden in ("pstack", "poteto-mode", "superpowers"):
            self.assertNotIn(forbidden, lowered, f"Must not name specific skill collection: {forbidden}")

    def test_readme_ja_and_en_link_to_skill_collections_doc(self) -> None:
        ja_text = _README_JA.read_text(encoding="utf-8")
        en_text = _README_EN.read_text(encoding="utf-8")

        self.assertIn("docs/skill_collections.md", ja_text)
        self.assertIn("docs/skill_collections.md", en_text)
        self.assertIn("teams.json", ja_text)
        self.assertIn("teams.json", en_text)

    def test_check_doc_commands_checks_skill_collections_doc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("`auto-dev init`\n", encoding="utf-8")
            docs_dir = root / "docs"
            docs_dir.mkdir(parents=True)
            (docs_dir / "skill_collections.md").write_text(
                "# Skill Collections\n\n```bash\nauto-dev no-such-skill-cmd\n```\n",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, str(_CHECK_DOC_SCRIPT), "--root", str(root)],
                cwd=_REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            combined = proc.stdout + proc.stderr
            self.assertIn("docs/skill_collections.md:4:", combined)
            self.assertIn("no-such-skill-cmd", combined)


if __name__ == "__main__":
    unittest.main()
