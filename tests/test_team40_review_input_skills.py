"""TEAM-40: チームの worktree の review-input による team_skills/ へのスキル写しと検証のテスト。"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from auto_developer.cli import main
from auto_developer.commands import review as cli_mod


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_team_repo(
    repo: Path,
    *,
    teams_data: dict[str, object],
    extra_files: dict[str, str] | None = None,
) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 40 test\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n- [ ] 1. Root task\n", encoding="utf-8")
    (repo / "plans").mkdir(parents=True, exist_ok=True)
    (repo / "plans" / "ui.md").write_text("# PLAN (ui)\n\n## ステップ\n- [ ] 1. Build UI\n", encoding="utf-8")
    (repo / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "ui" / "app.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    local_sh = repo / "scripts" / "verify_local.sh"
    local_sh.write_text("#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit 0\n", encoding="utf-8")
    local_sh.chmod(0o755)

    for rel_path, content in (extra_files or {}).items():
        target = repo / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    (repo / "teams.json").write_text(
        json.dumps(teams_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


class TestTeam40ReviewInputSkills(unittest.TestCase):
    """TEAM-40: review-input が Checker のスキルを team_skills/ に写し sha256 を検証することを確かめる。"""

    def test_worktree_review_input_copies_checker_and_shared_skills_with_path(self) -> None:
        shared_skill_text = "# Shared Review Checklist\nCheck invariants.\n"
        checker_skill_md = "# Checker Skill\nVerify boundaries.\n"
        checker_ref_md = "# Reference\nDetails.\n"
        maker_skill_text = "# Maker Only Skill\nDo not copy to team_skills.\n"

        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "plan": "plans/ui.md",
                    "skills": [
                        {"name": "shared-checklist", "version": "1.0.0", "path": "skills/shared.md"},
                        {"name": "external-shared", "version": "2.0.0"},
                    ],
                    "maker": {
                        "model": "gemini-4-hydrogen-medium",
                        "skills": [
                            {"name": "maker-only", "version": "0.1.0", "path": "skills/maker_only.md"},
                        ],
                    },
                    "checker": {
                        "model": "claude-sonnet-5-5",
                        "skills": [
                            {"name": "checker-dir", "version": "0.2.0", "path": "skills/checker_dir"},
                            {"name": "external-checker", "version": "0.3.0"},
                        ],
                    },
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(
                repo,
                teams_data=teams_data,
                extra_files={
                    "skills/shared.md": shared_skill_text,
                    "skills/maker_only.md": maker_skill_text,
                    "skills/checker_dir/SKILL.md": checker_skill_md,
                    "skills/checker_dir/refs/guide.md": checker_ref_md,
                },
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            (wt_ui / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "verify-step", "--checkpoint", chk, "--task-id", "1"]),
                0,
            )

            out_dir = Path(review_tmp) / "review_out"
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "review-input", "--task-id", "1", "--out-dir", str(out_dir)]),
                0,
            )

            skills_root = out_dir / "team_skills"
            self.assertTrue(skills_root.is_dir(), "team_skills/ must be created when Checker skills have path")

            copied_shared = skills_root / "skills" / "shared.md"
            copied_checker_md = skills_root / "skills" / "checker_dir" / "SKILL.md"
            copied_checker_ref = skills_root / "skills" / "checker_dir" / "refs" / "guide.md"
            self.assertTrue(copied_shared.is_file())
            self.assertTrue(copied_checker_md.is_file())
            self.assertTrue(copied_checker_ref.is_file())
            self.assertEqual(copied_shared.read_text(encoding="utf-8"), shared_skill_text)
            self.assertEqual(copied_checker_md.read_text(encoding="utf-8"), checker_skill_md)
            self.assertEqual(copied_checker_ref.read_text(encoding="utf-8"), checker_ref_md)

            # maker.skills only must not be copied into team_skills/
            self.assertFalse((skills_root / "skills" / "maker_only.md").exists())

            # sha256 in team_profile.json matches copied files
            profile = json.loads((out_dir / "team_profile.json").read_text(encoding="utf-8"))
            shared_entry = profile["skills"]["declared"][0]
            self.assertEqual(
                shared_entry["sha256"],
                hashlib.sha256(copied_shared.read_bytes()).hexdigest(),
            )

    def test_worktree_review_input_omits_team_skills_when_no_checker_skill_has_path(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "plan": "plans/ui.md",
                    "skills": [{"name": "external-shared", "version": "1.0.0"}],
                    "maker": {
                        "model": "gemini-4-hydrogen-medium",
                        "skills": [{"name": "maker-only", "version": "0.1.0", "path": "skills/maker_only.md"}],
                    },
                    "checker": {
                        "model": "claude-sonnet-5-5",
                        "skills": [{"name": "external-checker", "version": "0.2.0"}],
                    },
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(
                repo,
                teams_data=teams_data,
                extra_files={"skills/maker_only.md": "# Maker only\n"},
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            (wt_ui / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "verify-step", "--checkpoint", chk, "--task-id", "1"]),
                0,
            )

            out_dir = Path(review_tmp) / "review_out"
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "review-input", "--task-id", "1", "--out-dir", str(out_dir)]),
                0,
            )
            self.assertFalse((out_dir / "team_skills").exists())

    def test_worktree_review_input_fails_on_skill_sha256_mismatch(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "plan": "plans/ui.md",
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {
                        "model": "claude-sonnet-5-5",
                        "skills": [{"name": "checker-skill", "version": "1.0.0", "path": "skills/checker.md"}],
                    },
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(
                repo,
                teams_data=teams_data,
                extra_files={"skills/checker.md": "# Checker\nOriginal.\n"},
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            (wt_ui / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "verify-step", "--checkpoint", chk, "--task-id", "1"]),
                0,
            )

            real_builder = cli_mod.build_team_profile_payload

            def _tampered_profile(repo_dir: Path, team_ctx: object) -> tuple[dict[str, object], list[tuple[str, bytes]]]:
                payload, doc_copies = real_builder(repo_dir, team_ctx)  # type: ignore[arg-type]
                checker_cfg = payload.get("checker")
                if isinstance(checker_cfg, dict) and isinstance(checker_cfg.get("skills"), list):
                    checker_cfg["skills"][0]["sha256"] = "0" * 64
                return payload, doc_copies

            out_dir = Path(review_tmp) / "review_out"
            stderr_buf = io.StringIO()
            with (
                patch.object(cli_mod, "build_team_profile_payload", side_effect=_tampered_profile),
                redirect_stderr(stderr_buf),
            ):
                rc = main(["--work-dir", str(wt_ui), "review-input", "--task-id", "1", "--out-dir", str(out_dir)])
            self.assertNotEqual(rc, 0)
            self.assertIn("TEAM_PROFILE_ERROR:", stderr_buf.getvalue())

    def test_nightly_run_skill_documents_team_skills_for_checker(self) -> None:
        skill_path = Path(__file__).resolve().parent.parent / "skills" / "nightly-run" / "SKILL.md"
        content = skill_path.read_text(encoding="utf-8")
        self.assertIn("team_skills/", content)


if __name__ == "__main__":
    unittest.main()
