"""TEAM-42: Checker のスキルの path が空のディレクトリのときの review-input のテスト。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import main

EMPTY_DIR_SHA256 = hashlib.sha256(b"").hexdigest()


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

    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 42 test\n", encoding="utf-8")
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


class TestTeam42EmptyDirSkill(unittest.TestCase):
    """TEAM-42: 空のディレクトリのスキルを team_skills/ に作成し SHA-256 を検証することを確かめる。"""

    def test_review_input_copies_empty_dir_skill_alongside_file_skill(self) -> None:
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
                    ],
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {
                        "model": "claude-sonnet-5-5",
                        "skills": [
                            {"name": "empty-checker-dir", "version": "0.1.0", "path": "skills/empty_dir"},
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
                extra_files={"skills/shared.md": "# Shared Skill\n"},
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            (wt_ui / "skills" / "empty_dir").mkdir(parents=True, exist_ok=True)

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

            copied_empty = out_dir / "team_skills" / "skills" / "empty_dir"
            self.assertTrue(copied_empty.is_dir())
            self.assertEqual(list(copied_empty.iterdir()), [])
            self.assertTrue((out_dir / "team_skills" / "skills" / "shared.md").is_file())

            profile = json.loads((out_dir / "team_profile.json").read_text(encoding="utf-8"))
            checker_skill = profile["checker"]["skills"][0]
            self.assertEqual(checker_skill["sha256"], EMPTY_DIR_SHA256)

    def test_review_input_copies_only_empty_dir_skill(self) -> None:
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
                        "skills": [
                            {"name": "empty-only", "version": "0.1.0", "path": "skills/empty_only"},
                        ],
                    },
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(repo, teams_data=teams_data)
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            (wt_ui / "skills" / "empty_only").mkdir(parents=True, exist_ok=True)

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

            copied_empty = out_dir / "team_skills" / "skills" / "empty_only"
            self.assertTrue(copied_empty.is_dir())
            self.assertEqual(list(copied_empty.iterdir()), [])

            profile = json.loads((out_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["checker"]["skills"][0]["sha256"], EMPTY_DIR_SHA256)

    def test_review_input_empty_dir_with_empty_subdir(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "plan": "plans/ui.md",
                    "skills": [
                        {"name": "empty-nested", "version": "0.1.0", "path": "skills/empty_nested"},
                    ],
                    "maker": {"model": "gemini-4-hydrogen-medium"},
                    "checker": {"model": "claude-sonnet-5-5"},
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(repo, teams_data=teams_data)
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            (wt_ui / "skills" / "empty_nested" / "sub").mkdir(parents=True, exist_ok=True)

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

            copied_empty = out_dir / "team_skills" / "skills" / "empty_nested"
            self.assertTrue(copied_empty.is_dir())
            self.assertEqual(list(copied_empty.iterdir()), [])

            profile = json.loads((out_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["skills"]["declared"][0]["sha256"], EMPTY_DIR_SHA256)


if __name__ == "__main__":
    unittest.main()
