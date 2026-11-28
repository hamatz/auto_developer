"""TEAM-39: team_profile.json と Evidence / 査読記録の team_profile の owns / plan、およびスキル記載のテスト。"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import main
from auto_developer.evidence import EvidenceStore


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_team_repo(repo: Path, *, owns: list[str], plan_rel: str = "plans/ui.md") -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 39 test\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n- [ ] 1. Root task\n", encoding="utf-8")
    plan_path = repo / plan_rel
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text("# PLAN (ui)\n\n## ステップ\n- [ ] 1. Build UI\n", encoding="utf-8")
    (repo / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "ui" / "app.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    local_sh = repo / "scripts" / "verify_local.sh"
    local_sh.write_text("#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit 0\n", encoding="utf-8")
    local_sh.chmod(0o755)

    teams_data = {
        "version": 1,
        "project": "demo",
        "teams": [
            {
                "id": "ui",
                "owns": owns,
                "plan": plan_rel,
                "maker": {"model": "gemini-4-hydrogen-medium"},
                "checker": {"model": "claude-sonnet-5-5"},
            }
        ],
    }
    (repo / "teams.json").write_text(
        json.dumps(teams_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


class TestTeam39TeamProfileOwnsAndPlan(unittest.TestCase):
    """TEAM-39: BoundaryGuard が使う owns と plan が team_profile に含まれることを検証する。"""

    def test_team_profile_includes_effective_owns_with_plan_and_plan_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(repo, owns=["src/ui/**"], plan_rel="plans/ui.md")

            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            (wt_ui / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "verify-step", "--checkpoint", chk, "--task-id", "1"]),
                0,
            )

            review_dir = Path(review_tmp) / "review_out"
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "review-input", "--task-id", "1", "--out-dir", str(review_dir)]),
                0,
            )

            profile = json.loads((review_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile.get("plan"), "plans/ui.md")
            self.assertEqual(profile.get("owns"), ["src/ui/**", "plans/ui.md"])

            checker_out = review_dir / "checker_output.txt"
            checker_out.write_text("Looks good.\nDECISION: APPROVE\n", encoding="utf-8")
            spec_excerpt = review_dir / "spec_excerpt.md"
            spec_excerpt.write_text("# SPEC\n", encoding="utf-8")

            self.assertEqual(
                main(
                    [
                        "--work-dir",
                        str(wt_ui),
                        "record-review",
                        "--task-id",
                        "1",
                        "--checker-output",
                        str(checker_out),
                        "--diff-file",
                        str(review_dir / "diff.patch"),
                        "--spec-file",
                        str(spec_excerpt),
                        "--maker-model",
                        "gemini-4-hydrogen-medium",
                        "--checker-model",
                        "claude-sonnet-5-5",
                        "--reason",
                        "ok",
                    ]
                ),
                0,
            )

            self.assertEqual(
                main(
                    [
                        "--work-dir",
                        str(wt_ui),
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
                    ]
                ),
                0,
            )

            store = EvidenceStore(wt_ui)
            ev_record = store.get_record("1")
            rev_record = store.get_review_record("1")
            self.assertIsNotNone(ev_record)
            self.assertIsNotNone(rev_record)
            assert ev_record is not None
            assert rev_record is not None

            self.assertEqual(ev_record.get("team_profile"), profile)
            self.assertEqual(rev_record.get("team_profile"), profile)
            self.assertEqual(ev_record["team_profile"].get("plan"), "plans/ui.md")
            self.assertEqual(ev_record["team_profile"].get("owns"), ["src/ui/**", "plans/ui.md"])
            self.assertEqual(rev_record["team_profile"].get("plan"), "plans/ui.md")
            self.assertEqual(rev_record["team_profile"].get("owns"), ["src/ui/**", "plans/ui.md"])

    def test_team_profile_does_not_duplicate_plan_when_owns_already_matches_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as review_tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            chk = _init_team_repo(repo, owns=["src/ui/**", "plans/**"], plan_rel="plans/ui.md")

            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            (wt_ui / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "verify-step", "--checkpoint", chk, "--task-id", "1"]),
                0,
            )

            review_dir = Path(review_tmp) / "review_out"
            self.assertEqual(
                main(["--work-dir", str(wt_ui), "review-input", "--task-id", "1", "--out-dir", str(review_dir)]),
                0,
            )

            profile = json.loads((review_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile.get("plan"), "plans/ui.md")
            self.assertEqual(profile.get("owns"), ["src/ui/**", "plans/**"])

    def test_nightly_run_skill_documents_plan_completion_mark_within_owns(self) -> None:
        skill_path = Path(__file__).resolve().parent.parent / "skills" / "nightly-run" / "SKILL.md"
        content = skill_path.read_text(encoding="utf-8")
        self.assertIn("team_profile.json", content)
        self.assertIn("owns", content)
        self.assertIn("[x]", content)
        self.assertIn("BoundaryGuard", content)


if __name__ == "__main__":
    unittest.main()
