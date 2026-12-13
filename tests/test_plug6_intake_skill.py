"""Tests for PLUG-6: ad-intake SKILL.md templates pass intake check and document outcomes."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.intake import intake_approve, intake_check, intake_start

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = REPO_ROOT / "plugin" / "skills" / "ad-intake" / "SKILL.md"

_TEMPLATE_RE = re.compile(
    r"<!--\s*template:\s*(brief|spec|plan)\s*-->\s*\n```markdown\n(.*?)\n```",
    re.DOTALL,
)
_PLACEHOLDER_RE = re.compile(r"<[^>\n]+>")


def _extract_templates(skill_text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for match in _TEMPLATE_RE.finditer(skill_text):
        found[match.group(1)] = match.group(2)
    return found


def _fill_template(text: str) -> str:
    filled = text.replace("<PREFIX>", "APP")
    return _PLACEHOLDER_RE.sub("sample", filled)


class TestPlug6IntakeSkill(unittest.TestCase):
    def setUp(self) -> None:
        self.skill_text = SKILL_MD.read_text(encoding="utf-8")

    def test_templates_exist_and_pass_intake_check_when_filled(self) -> None:
        templates = _extract_templates(self.skill_text)
        self.assertEqual(
            set(templates.keys()),
            {"brief", "spec", "plan"},
            msg=f"expected brief/spec/plan templates, got {sorted(templates.keys())}",
        )
        for kind, raw in templates.items():
            for marker in ("TBD", "TODO", "FIXME", "未決", "未定", "???"):
                with self.subTest(kind=kind, marker=marker):
                    self.assertNotIn(marker, raw)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            work = root / "work"
            home.mkdir()
            work.mkdir()
            env = dict(os.environ)
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            env["HOME"] = str(home)
            subprocess.run(
                ["git", "init", "-b", "main"],
                cwd=work,
                check=True,
                capture_output=True,
                env=env,
            )

            start_payload, start_rc = intake_start(work, name="demo")
            self.assertEqual(start_rc, 0, msg=start_payload)

            idir = work / ".dev" / "intake" / "demo"
            (idir / "brief.md").write_text(_fill_template(templates["brief"]) + "\n", encoding="utf-8")
            (idir / "draft" / "SPEC.md").write_text(_fill_template(templates["spec"]) + "\n", encoding="utf-8")
            (idir / "draft" / "PLAN.md").write_text(_fill_template(templates["plan"]) + "\n", encoding="utf-8")

            approve_payload, approve_rc = intake_approve(work, name="demo")
            self.assertEqual(approve_rc, 0, msg=approve_payload)

            check_payload, check_rc = intake_check(work, name="demo")
            self.assertEqual(check_rc, 0, msg=check_payload)
            self.assertEqual(check_payload.get("status"), "OK", msg=check_payload)

    def test_outcomes_and_forbidden_names(self) -> None:
        required_tokens = (
            "DESIGN_IS_DRAFT",
            "ERROR",
            "OK",
            "NG",
            "APPROVE",
            "REJECT",
            "QUESTIONS_PENDING",
            "NO_API_KEY",
            "ADOPTED",
            "NOT_ADOPTED",
            "ALREADY_EXISTS",
            "intake goal",
            "/goal",
            "python3 scripts/auto_dev.py",
            "60",
            "design_draft.md",
            "Notes (YYYY-MM-DD)",
            "intake start --design",
        )
        for token in required_tokens:
            with self.subTest(token=token):
                self.assertIn(token, self.skill_text)

        for forbidden in ("APPROVED", "REJECTED", "<plugin-root>"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.skill_text)


if __name__ == "__main__":
    unittest.main()
