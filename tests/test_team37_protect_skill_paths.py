from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import main
from auto_developer.guard import GitGuard


def _clean_env() -> dict[str, str]:
    return {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")
    }


def _git(repo_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    )


def _default_teams_json() -> str:
    data = {
        "version": 1,
        "project": "demo",
        "teams": [
            {
                "id": "ui",
                "plan": "PLAN.md",
                "owns": ["src/ui/**"],
                "skills": [
                    {"name": "shared-ext", "version": "1.0.0"},
                    {"name": "shared-file", "version": "1.0.0", "path": "skills/shared.md"},
                    {"name": "shared-future", "version": "1.0.0", "path": "skills/future_日本語.md"},
                ],
                "maker": {
                    "model": "gemini-4-hydrogen-medium",
                    "skills": [
                        {"name": "maker-skill", "version": "1.0.0", "path": "skills/maker.md"},
                    ],
                },
                "checker": {
                    "model": "claude-sonnet-5-5",
                    "skills": [
                        {"name": "checker-dir", "version": "1.0.0", "path": "skills/checker_dir"},
                    ],
                },
            }
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _init_repo_with_skill_paths(repo_dir: Path) -> str:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.email", "test@example.com")
    _git(repo_dir, "config", "user.name", "Test User")
    (repo_dir / "SPEC.md").write_text("# Spec\n", encoding="utf-8")
    (repo_dir / "PLAN.md").write_text("# Plan\n- [ ] 1. Task\n", encoding="utf-8")
    (repo_dir / "scripts").mkdir(parents=True, exist_ok=True)
    verify_sh = repo_dir / "scripts" / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_sh.chmod(0o755)
    (repo_dir / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "ui" / "app.py").write_text("X = 1\n", encoding="utf-8")

    # Skill files and directory
    (repo_dir / "skills" / "checker_dir" / "sub").mkdir(parents=True, exist_ok=True)
    (repo_dir / "skills" / "shared.md").write_text("# Shared\n", encoding="utf-8")
    (repo_dir / "skills" / "maker.md").write_text("# Maker\n", encoding="utf-8")
    (repo_dir / "skills" / "checker_dir" / "SKILL.md").write_text("# Checker\n", encoding="utf-8")
    (repo_dir / "skills" / "checker_dir" / "sub" / "rule.md").write_text("# Rule\n", encoding="utf-8")

    # Sibling directory with similar prefix (must NOT be protected)
    (repo_dir / "skills" / "checker_dir_other").mkdir(parents=True, exist_ok=True)
    (repo_dir / "skills" / "checker_dir_other" / "note.md").write_text("# Other\n", encoding="utf-8")

    (repo_dir / "teams.json").write_text(_default_teams_json(), encoding="utf-8")

    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "init")
    return _git(repo_dir, "rev-parse", "HEAD").stdout.strip()


class TestTeam37ProtectSkillPaths(unittest.TestCase):
    """TEAM-37: チーム・役ごとのスキルの path（ファイルとディレクトリ配下）を保護ファイルとして扱う。"""

    def test_guard_rejects_modify_delete_and_add_for_skill_files_and_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo_with_skill_paths(repo)
            guard = GitGuard(repo_dir=repo)

            # 1. チームの skills のファイル変更を検知
            shared_file = repo / "skills" / "shared.md"
            shared_file.write_text("# Tampered\n", encoding="utf-8")
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertFalse(guard.check_protected_files_untouched(chk, allow_immunity_additions=True))
            self.assertIn("skills/shared.md", guard.get_modified_protected_files(chk))
            _git(repo, "checkout", "--", "skills/shared.md")

            # 2. チェックポイント時点で未作成のスキルファイルの新規追加（非ASCII含む）を検知
            future_file = repo / "skills" / "future_日本語.md"
            future_file.write_text("# Added\n", encoding="utf-8")
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertFalse(guard.check_protected_files_untouched(chk, allow_immunity_additions=True))
            self.assertIn("skills/future_日本語.md", guard.get_modified_protected_files(chk))
            future_file.unlink()

            # 3. maker.skills のファイル削除を検知
            maker_file = repo / "skills" / "maker.md"
            maker_file.unlink()
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertFalse(guard.check_protected_files_untouched(chk, allow_immunity_additions=True))
            self.assertIn("skills/maker.md", guard.get_modified_protected_files(chk))
            _git(repo, "checkout", "--", "skills/maker.md")

            # 4. checker.skills のディレクトリ配下ファイルの変更・削除・新規追加を検知
            checker_rule = repo / "skills" / "checker_dir" / "sub" / "rule.md"
            checker_rule.write_text("# Tampered rule\n", encoding="utf-8")
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertFalse(guard.check_protected_files_untouched(chk, allow_immunity_additions=True))
            self.assertIn("skills/checker_dir/sub/rule.md", guard.get_modified_protected_files(chk))
            _git(repo, "checkout", "--", "skills/checker_dir/sub/rule.md")

            checker_skill = repo / "skills" / "checker_dir" / "SKILL.md"
            checker_skill.unlink()
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertIn("skills/checker_dir/SKILL.md", guard.get_modified_protected_files(chk))
            _git(repo, "checkout", "--", "skills/checker_dir/SKILL.md")

            new_in_dir = repo / "skills" / "checker_dir" / "extra.md"
            new_in_dir.write_text("# Extra\n", encoding="utf-8")
            self.assertFalse(guard.check_protected_files_untouched(chk))
            self.assertIn("skills/checker_dir/extra.md", guard.get_modified_protected_files(chk))
            new_in_dir.unlink()

            # 5. 同接頭辞の別ディレクトリや通常ファイルの変更は許可
            (repo / "skills" / "checker_dir_other" / "note.md").write_text("# Ok\n", encoding="utf-8")
            (repo / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertTrue(guard.check_protected_files_untouched(chk))
            self.assertEqual(guard.get_modified_protected_files(chk), [])

    def test_verify_step_rejects_modified_checker_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo_with_skill_paths(repo)

            (repo / "skills" / "checker_dir" / "SKILL.md").write_text("# Tampered\n", encoding="utf-8")
            rc = main(["--work-dir", str(repo), "verify-step", "--checkpoint", chk, "--task-id", "1"])
            self.assertEqual(rc, 10)

            _git(repo, "checkout", "--", "skills/checker_dir/SKILL.md")
            (repo / "skills" / "maker.md").write_text("# Tampered maker\n", encoding="utf-8")
            rc2 = main(["--work-dir", str(repo), "verify-step", "--checkpoint", chk, "--task-id", "1"])
            self.assertEqual(rc2, 10)

    def test_commit_step_rejects_modified_checker_skill_with_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            repo = Path(tmp)
            chk = _init_repo_with_skill_paths(repo)

            (repo / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            v_rc = main(["--work-dir", str(repo), "verify-step", "--checkpoint", chk, "--task-id", "1"])
            self.assertEqual(v_rc, 0)

            diff_dir = Path(review_tmp)
            ri_rc = main(
                [
                    "--work-dir",
                    str(repo),
                    "review-input",
                    "--task-id",
                    "1",
                    "--out-dir",
                    str(diff_dir),
                ]
            )
            self.assertEqual(ri_rc, 0)

            checker_out = diff_dir / "checker.txt"
            checker_out.write_text("DECISION: APPROVE\n", encoding="utf-8")
            rr_rc = main(
                [
                    "--work-dir",
                    str(repo),
                    "record-review",
                    "--task-id",
                    "1",
                    "--checker-output",
                    str(checker_out),
                    "--diff-file",
                    str(diff_dir / "diff.patch"),
                    "--spec-file",
                    str(repo / "SPEC.md"),
                    "--maker-model",
                    "gemini-4-hydrogen-medium",
                    "--checker-model",
                    "claude-sonnet-5-5",
                    "--reason",
                    "ok",
                ]
            )
            self.assertEqual(rr_rc, 0)

            # record-review 後に checker.skills のディレクトリ配下を改ざんして commit-step を呼ぶ -> exit 10
            (repo / "skills" / "checker_dir" / "SKILL.md").write_text("# Tampered\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "auto_developer.cli",
                    "--work-dir",
                    str(repo),
                    "commit-step",
                    "--task-id",
                    "1",
                    "--checkpoint",
                    chk,
                    "--maker-model",
                    "gemini-4-hydrogen-medium",
                    "--checker-model",
                    "claude-sonnet-5-5",
                    "--checker-reason",
                    "ok",
                ],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                env=_clean_env(),
            )
            self.assertEqual(proc.returncode, 10, proc.stdout + proc.stderr)
            self.assertIn("CIRCUIT BREAKER", proc.stderr)
            self.assertEqual(_git(repo, "rev-parse", "HEAD").stdout.strip(), chk)


if __name__ == "__main__":
    unittest.main()
