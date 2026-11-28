"""TEAM-36: 役ごとの skills 宣言と path つきスキルの SHA-256 記録のテスト。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = str(REPO_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from auto_developer.evidence import EvidenceStore
from auto_developer.manifest import ManifestValidationError, TeamManifest


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing}" if existing else SRC_DIR
    return env


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    )
    return proc.stdout.strip()


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(cwd), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env=_clean_env(),
        timeout=120,
    )


def _init_team_repo(
    repo: Path,
    *,
    teams_data: dict[str, object],
    extra_files: dict[str, str] | None = None,
) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "TestUser")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / ".gitignore").write_text(
        ".dev/\nlogs/\nNIGHTLY_REPORT.md\n__pycache__/\n*.py[cod]\n",
        encoding="utf-8",
    )
    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 36 test\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n- [ ] 1. Root task\n", encoding="utf-8")
    (repo / "plans").mkdir(parents=True, exist_ok=True)
    (repo / "plans" / "ui.md").write_text(
        "# PLAN (ui)\n\n## ステップ\n- [ ] 1. Build UI\n",
        encoding="utf-8",
    )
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


class TestTeam36RoleSkillsManifest(unittest.TestCase):
    """TEAM-36: teams.json の役ごとの skills と path 検証テスト。"""

    def test_valid_team_and_role_skills_with_and_without_path(self) -> None:
        data = {
            "version": 1,
            "project": "team36-manifest",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "skills": [
                        {"name": "shared-skill", "version": "1.0.0", "path": "skills/shared.md"},
                        {"name": "external-skill", "version": "2.0.0"},
                    ],
                    "maker": {
                        "model": "gemini-2.5-pro",
                        "skills": [{"name": "maker-skill", "version": "0.1.0", "path": "skills/maker_dir"}],
                    },
                    "checker": {
                        "model": "claude-sonnet-4",
                        "skills": [{"name": "checker-skill", "version": "0.2.0"}],
                    },
                }
            ],
        }
        manifest = TeamManifest.from_dict(data, allow_depends_on=False)
        profile = manifest.teams[0].to_profile_dict()
        self.assertEqual(
            profile["skills"],
            [
                {"name": "shared-skill", "version": "1.0.0", "path": "skills/shared.md"},
                {"name": "external-skill", "version": "2.0.0"},
            ],
        )
        self.assertEqual(
            profile["maker"],
            {
                "model": "gemini-2.5-pro",
                "family": "gemini",
                "skills": [{"name": "maker-skill", "version": "0.1.0", "path": "skills/maker_dir"}],
            },
        )
        self.assertEqual(
            profile["checker"],
            {
                "model": "claude-sonnet-4",
                "family": "claude",
                "skills": [{"name": "checker-skill", "version": "0.2.0"}],
            },
        )
        # profile outside worktree must not contain sha256
        for s in profile["skills"]:
            self.assertNotIn("sha256", s)
        for s in profile["maker"]["skills"]:
            self.assertNotIn("sha256", s)
        for s in profile["checker"]["skills"]:
            self.assertNotIn("sha256", s)

    def test_role_without_skills_keeps_existing_profile_shape(self) -> None:
        data = {
            "version": 1,
            "project": "team36-no-role-skills",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "maker": {"model": "gemini-2.5-pro"},
                    "checker": {"model": "claude-sonnet-4"},
                }
            ],
        }
        manifest = TeamManifest.from_dict(data, allow_depends_on=False)
        profile = manifest.teams[0].to_profile_dict()
        self.assertEqual(profile["maker"], {"model": "gemini-2.5-pro", "family": "gemini"})
        self.assertEqual(profile["checker"], {"model": "claude-sonnet-4", "family": "claude"})

    def test_invalid_skill_paths_and_role_skills_raise(self) -> None:
        bad_paths: list[object] = [
            "",
            "   ",
            "/abs/skill.md",
            "../outside.md",
            "skills/../secret.md",
            "skills/*.md",
            "skills/a?.md",
            "skills/[a].md",
            "skills/dir/",
            ".",
            123,
        ]
        for bad_path in bad_paths:
            for target in ("team", "maker", "checker"):
                skill_item = {"name": "s", "version": "1.0", "path": bad_path}
                team_obj: dict[str, object] = {"id": "ui", "owns": ["src/ui/**"]}
                if target == "team":
                    team_obj["skills"] = [skill_item]
                elif target == "maker":
                    team_obj["maker"] = {"model": "gemini-2.5-pro", "skills": [skill_item]}
                else:
                    team_obj["checker"] = {"model": "claude-sonnet-4", "skills": [skill_item]}
                data = {"version": 1, "project": "bad-skill-path", "teams": [team_obj]}
                with self.subTest(target=target, path=bad_path), self.assertRaises(ManifestValidationError):
                    TeamManifest.from_dict(data, allow_depends_on=False)

        for role in ("maker", "checker"):
            model_name = "gemini-2.5-pro" if role == "maker" else "claude-sonnet-4"
            for bad_skills in ("not-a-list", ["not-a-dict"], [{"name": "", "version": "1.0"}]):
                data = {
                    "version": 1,
                    "project": "bad-role-skills",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            role: {"model": model_name, "skills": bad_skills},
                        }
                    ],
                }
                with self.subTest(role=role, skills=bad_skills), self.assertRaises(ManifestValidationError):
                    TeamManifest.from_dict(data, allow_depends_on=False)


class TestTeam36ProfileSha256AndCli(unittest.TestCase):
    """TEAM-36: team_profile の sha256 計算、prepare/status --json、エラー処理のテスト。"""

    def test_role_skills_and_path_sha256_in_team_profile_and_cli_json(self) -> None:
        shared_content = "# Shared Skill\nRule 1\n"
        maker_a = "Maker A\n"
        maker_b = "Maker B\n"
        checker_content = "# Checker Skill\nCheck 1\n"

        expected_shared_sha = hashlib.sha256(shared_content.encode("utf-8")).hexdigest()
        expected_checker_sha = hashlib.sha256(checker_content.encode("utf-8")).hexdigest()
        dir_lines = (
            f"a.md\0{hashlib.sha256(maker_a.encode('utf-8')).hexdigest()}\n"
            f"sub/b.md\0{hashlib.sha256(maker_b.encode('utf-8')).hexdigest()}\n"
        ).encode()
        expected_maker_dir_sha = hashlib.sha256(dir_lines).hexdigest()

        teams_data = {
            "version": 1,
            "project": "team36-sha256",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "skills": [
                        {"name": "shared-file", "version": "1.0", "path": "skills/shared.md"},
                        {"name": "shared-ext", "version": "2.0"},
                    ],
                    "maker": {
                        "model": "gemini-2.5-pro",
                        "skills": [
                            {"name": "maker-dir", "version": "1.1", "path": "skills/maker_dir"},
                        ],
                    },
                    "checker": {
                        "model": "claude-sonnet-4",
                        "skills": [
                            {"name": "checker-file", "version": "1.2", "path": "skills/checker.md"},
                            {"name": "checker-ext", "version": "3.0"},
                        ],
                    },
                }
            ],
        }
        extra_files = {
            "skills/shared.md": shared_content,
            "skills/maker_dir/sub/b.md": maker_b,
            "skills/maker_dir/a.md": maker_a,
            "skills/checker.md": checker_content,
        }

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_team_repo(repo, teams_data=teams_data, extra_files=extra_files)

            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-t36-ok", "--json")
            self.assertEqual(prep.returncode, 0, f"prepare failed: {prep.stderr}")
            prep_data = json.loads(prep.stdout)
            prep_profile = prep_data["teams"][0]["profile"]
            self.assertEqual(
                prep_profile["maker"]["skills"],
                [{"name": "maker-dir", "version": "1.1", "path": "skills/maker_dir"}],
            )
            self.assertEqual(
                prep_profile["checker"]["skills"],
                [
                    {"name": "checker-file", "version": "1.2", "path": "skills/checker.md"},
                    {"name": "checker-ext", "version": "3.0"},
                ],
            )
            self.assertNotIn("sha256", prep_profile["maker"]["skills"][0])

            status = _run_cli(repo, "teams", "status", "--job-id", "job-t36-ok", "--json")
            self.assertEqual(status.returncode, 0, f"status failed: {status.stderr}")
            status_data = json.loads(status.stdout)
            status_profile = status_data["teams"][0]["profile"]
            self.assertEqual(status_profile["maker"]["skills"], prep_profile["maker"]["skills"])
            self.assertEqual(status_profile["checker"]["skills"], prep_profile["checker"]["skills"])

            wt_dir = Path(prep_data["teams"][0]["worktree_path"])
            chk = _git(wt_dir, "rev-parse", "HEAD")
            (wt_dir / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")

            v_res = _run_cli(wt_dir, "verify-step", "--checkpoint", chk, "--task-id", "1")
            self.assertEqual(v_res.returncode, 0, f"verify-step failed: {v_res.stderr}")

            review_dir = Path(tmp) / "review_out"
            ri_res = _run_cli(
                wt_dir,
                "review-input",
                "--task-id",
                "1",
                "--out-dir",
                str(review_dir),
            )
            self.assertEqual(ri_res.returncode, 0, f"review-input failed: {ri_res.stderr}")

            team_profile = json.loads((review_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(
                team_profile["skills"]["declared"],
                [
                    {
                        "name": "shared-file",
                        "version": "1.0",
                        "path": "skills/shared.md",
                        "sha256": expected_shared_sha,
                    },
                    {"name": "shared-ext", "version": "2.0"},
                ],
            )
            self.assertEqual(
                team_profile["maker"]["skills"],
                [
                    {
                        "name": "maker-dir",
                        "version": "1.1",
                        "path": "skills/maker_dir",
                        "sha256": expected_maker_dir_sha,
                    }
                ],
            )
            self.assertEqual(
                team_profile["checker"]["skills"],
                [
                    {
                        "name": "checker-file",
                        "version": "1.2",
                        "path": "skills/checker.md",
                        "sha256": expected_checker_sha,
                    },
                    {"name": "checker-ext", "version": "3.0"},
                ],
            )

            checker_out = Path(tmp) / "checker.txt"
            checker_out.write_text("Looks good.\n\nDECISION: APPROVE\n", encoding="utf-8")
            spec_file = Path(tmp) / "spec.md"
            spec_file.write_text("# SPEC\n", encoding="utf-8")
            rr_res = _run_cli(
                wt_dir,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(checker_out),
                "--diff-file",
                str(review_dir / "diff.patch"),
                "--spec-file",
                str(spec_file),
                "--maker-model",
                "gemini-2.5-pro",
                "--checker-model",
                "claude-sonnet-4",
                "--reason",
                "ok",
            )
            self.assertEqual(rr_res.returncode, 0, f"record-review failed: {rr_res.stderr}")

            c_res = _run_cli(
                wt_dir,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk,
                "--maker-model",
                "gemini-2.5-pro",
                "--checker-model",
                "claude-sonnet-4",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(c_res.returncode, 0, f"commit-step failed: {c_res.stderr}")

            store = EvidenceStore(wt_dir)
            ev_record = store.get_record("1")
            assert ev_record is not None
            self.assertEqual(ev_record.get("team_profile"), team_profile)

            rev_record = store.get_review_record("1")
            assert rev_record is not None
            self.assertEqual(rev_record.get("team_profile"), team_profile)

    def test_missing_skill_path_or_symlink_in_dir_fails_with_team_profile_error(self) -> None:
        teams_data = {
            "version": 1,
            "project": "team36-missing",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "maker": {
                        "model": "gemini-2.5-pro",
                        "skills": [{"name": "missing", "version": "1.0", "path": "skills/missing.md"}],
                    },
                    "checker": {"model": "claude-sonnet-4"},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_team_repo(repo, teams_data=teams_data)
            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-t36-miss", "--json")
            self.assertEqual(prep.returncode, 0, f"prepare failed: {prep.stderr}")
            wt_dir = Path(json.loads(prep.stdout)["teams"][0]["worktree_path"])
            chk = _git(wt_dir, "rev-parse", "HEAD")
            (wt_dir / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            v_res = _run_cli(wt_dir, "verify-step", "--checkpoint", chk, "--task-id", "1")
            self.assertEqual(v_res.returncode, 0, f"verify-step failed: {v_res.stderr}")

            review_dir = Path(tmp) / "review_out"
            ri_res = _run_cli(wt_dir, "review-input", "--task-id", "1", "--out-dir", str(review_dir))
            self.assertNotEqual(ri_res.returncode, 0)
            self.assertIn("TEAM_PROFILE_ERROR:", ri_res.stderr)

    def test_symlink_inside_skill_dir_fails_with_team_profile_error(self) -> None:
        teams_data = {
            "version": 1,
            "project": "team36-symlink",
            "teams": [
                {
                    "id": "ui",
                    "owns": ["src/ui/**"],
                    "maker": {
                        "model": "gemini-2.5-pro",
                        "skills": [{"name": "dir-sym", "version": "1.0", "path": "skills/sym_dir"}],
                    },
                    "checker": {"model": "claude-sonnet-4"},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_team_repo(
                repo,
                teams_data=teams_data,
                extra_files={"skills/sym_dir/real.md": "hello\n", "other.md": "secret\n"},
            )
            (repo / "skills" / "sym_dir" / "link.md").symlink_to(repo / "other.md")
            _git(repo, "add", "skills/sym_dir/link.md")
            _git(repo, "commit", "-m", "add symlink")

            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-t36-sym", "--json")
            self.assertEqual(prep.returncode, 0, f"prepare failed: {prep.stderr}")
            wt_dir = Path(json.loads(prep.stdout)["teams"][0]["worktree_path"])
            chk = _git(wt_dir, "rev-parse", "HEAD")
            (wt_dir / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            v_res = _run_cli(wt_dir, "verify-step", "--checkpoint", chk, "--task-id", "1")
            self.assertEqual(v_res.returncode, 0, f"verify-step failed: {v_res.stderr}")

            review_dir = Path(tmp) / "review_out"
            ri_res = _run_cli(wt_dir, "review-input", "--task-id", "1", "--out-dir", str(review_dir))
            self.assertNotEqual(ri_res.returncode, 0)
            self.assertIn("TEAM_PROFILE_ERROR:", ri_res.stderr)

    def test_nightly_run_skill_documents_role_and_team_skills(self) -> None:
        skill_text = (REPO_ROOT / "skills" / "nightly-run" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("maker.skills", skill_text)
        self.assertIn("checker.skills", skill_text)


if __name__ == "__main__":
    unittest.main()
