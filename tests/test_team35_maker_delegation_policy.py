"""TEAM-35: teams.json の maker.delegation 宣言と commit-step での委任ポリシー検証テスト。"""

from __future__ import annotations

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


def _init_team_repo(repo: Path, *, teams_data: dict[str, object]) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "TestUser")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / ".gitignore").write_text(
        ".dev/\nlogs/\nNIGHTLY_REPORT.md\n__pycache__/\n*.py[cod]\n",
        encoding="utf-8",
    )
    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 35 test\n", encoding="utf-8")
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
    (repo / "teams.json").write_text(
        json.dumps(teams_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _prepare_worktree_and_review(
    repo: Path,
    *,
    job_id: str,
    maker_model: str,
    checker_model: str,
    delegate_models: list[str] | None = None,
) -> tuple[Path, str, Path]:
    prep = _run_cli(repo, "teams", "prepare", "--job-id", job_id, "--json")
    assert prep.returncode == 0, f"teams prepare failed: {prep.stderr}"
    prep_data = json.loads(prep.stdout)
    wt_dir = Path(prep_data["teams"][0]["worktree_path"])
    chk = _git(wt_dir, "rev-parse", "HEAD")

    (wt_dir / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
    v_res = _run_cli(wt_dir, "verify-step", "--checkpoint", chk, "--task-id", "1")
    assert v_res.returncode == 0, f"verify-step failed: {v_res.stderr}"

    review_dir = wt_dir / ".dev" / "review_tmp"
    ri_res = _run_cli(wt_dir, "review-input", "--task-id", "1", "--out-dir", str(review_dir))
    assert ri_res.returncode == 0, f"review-input failed: {ri_res.stderr}"

    checker_out = review_dir / "checker.txt"
    checker_out.write_text("Looks good.\nDECISION: APPROVE\n", encoding="utf-8")

    rr_args = [
        "record-review",
        "--task-id",
        "1",
        "--checker-output",
        str(checker_out),
        "--diff-file",
        str(review_dir / "diff.patch"),
        "--spec-file",
        str(wt_dir / "SPEC.md"),
        "--maker-model",
        maker_model,
        "--checker-model",
        checker_model,
        "--reason",
        "ok",
    ]
    for dm in delegate_models or []:
        rr_args.extend(["--maker-delegate-model", dm])
    rr_res = _run_cli(wt_dir, *rr_args)
    assert rr_res.returncode == 0, f"record-review failed: {rr_res.stderr}"
    return wt_dir, chk, review_dir


class TestTeam35MakerDelegationPolicy(unittest.TestCase):
    """TEAM-35: maker.delegation の宣言・記録・commit-step での検証。"""

    def test_forbidden_delegation_rejected_at_commit_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_team_repo(
                repo,
                teams_data={
                    "version": 1,
                    "project": "team35-forbidden",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "forbidden",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            wt_dir, chk, _ = _prepare_worktree_and_review(
                repo,
                job_id="job-forbidden",
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
                delegate_models=["gemini-2.5-flash"],
            )
            plan_before = (wt_dir / "plans" / "ui.md").read_text(encoding="utf-8")

            cs = _run_cli(
                wt_dir,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk,
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
                "--maker-delegate-model",
                "gemini-2.5-flash",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs.returncode, 4, f"stdout={cs.stdout}\nstderr={cs.stderr}")
            self.assertIn("TEAM_PROFILE_MISMATCH:", cs.stderr)
            self.assertIn("forbidden", cs.stderr)
            self.assertIn("gemini-2.5-flash", cs.stderr)
            self.assertEqual(_git(wt_dir, "rev-parse", "HEAD"), chk)
            self.assertEqual((wt_dir / "plans" / "ui.md").read_text(encoding="utf-8"), plan_before)
            self.assertIsNotNone(EvidenceStore(wt_dir).get_evidence("1"))

    def test_same_family_delegation_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_team_repo(
                repo,
                teams_data={
                    "version": 1,
                    "project": "team35-same-family",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "same-family",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            wt_dir, chk, _ = _prepare_worktree_and_review(
                repo,
                job_id="job-same-bad",
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
                delegate_models=["openai-gpt-5"],
            )
            plan_before = (wt_dir / "plans" / "ui.md").read_text(encoding="utf-8")

            cs_bad = _run_cli(
                wt_dir,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk,
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
                "--maker-delegate-model",
                "openai-gpt-5",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs_bad.returncode, 4, f"stdout={cs_bad.stdout}\nstderr={cs_bad.stderr}")
            self.assertIn("TEAM_PROFILE_MISMATCH:", cs_bad.stderr)
            self.assertIn("same-family", cs_bad.stderr)
            self.assertIn("openai-gpt-5", cs_bad.stderr)
            self.assertEqual(_git(wt_dir, "rev-parse", "HEAD"), chk)
            self.assertEqual((wt_dir / "plans" / "ui.md").read_text(encoding="utf-8"), plan_before)
            self.assertIsNotNone(EvidenceStore(wt_dir).get_evidence("1"))

        with tempfile.TemporaryDirectory() as tmp2:
            repo2 = Path(tmp2)
            _init_team_repo(
                repo2,
                teams_data={
                    "version": 1,
                    "project": "team35-same-family-ok",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "same-family",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            wt_dir2, chk2, _ = _prepare_worktree_and_review(
                repo2,
                job_id="job-same-ok",
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
                delegate_models=["gemini-2.5-flash"],
            )
            cs_ok = _run_cli(
                wt_dir2,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk2,
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
                "--maker-delegate-model",
                "gemini-2.5-flash",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs_ok.returncode, 0, f"stdout={cs_ok.stdout}\nstderr={cs_ok.stderr}")
            self.assertNotEqual(_git(wt_dir2, "rev-parse", "HEAD"), chk2)

    def test_any_delegation_matches_default_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_team_repo(
                repo,
                teams_data={
                    "version": 1,
                    "project": "team35-any",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "any",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            wt_dir, chk, _ = _prepare_worktree_and_review(
                repo,
                job_id="job-any-bad-checker",
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
                delegate_models=["claude-opus-5-5"],
            )
            cs_bad = _run_cli(
                wt_dir,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk,
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
                "--maker-delegate-model",
                "claude-opus-5-5",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs_bad.returncode, 4, cs_bad.stderr)
            self.assertIn("CHECKER_POLICY_VIOLATION:", cs_bad.stderr)

        with tempfile.TemporaryDirectory() as tmp2:
            repo2 = Path(tmp2)
            _init_team_repo(
                repo2,
                teams_data={
                    "version": 1,
                    "project": "team35-any-ok",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "any",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            wt_dir2, chk2, _ = _prepare_worktree_and_review(
                repo2,
                job_id="job-any-ok",
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
                delegate_models=["openai-gpt-5"],
            )
            cs_ok = _run_cli(
                wt_dir2,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                chk2,
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
                "--maker-delegate-model",
                "openai-gpt-5",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs_ok.returncode, 0, cs_ok.stderr)

    def test_invalid_maker_delegation_raises_and_exits_2(self) -> None:
        bad_values: list[object] = ["invalid", "", "FORBIDDEN", " same-family ", None, 123, True, [], {}]
        for bad in bad_values:
            data = {
                "version": 1,
                "project": "bad-delegation",
                "teams": [
                    {
                        "id": "ui",
                        "owns": ["src/ui/**"],
                        "maker": {"model": "gemini-4-hydrogen-medium", "delegation": bad},
                        "checker": {"model": "claude-sonnet-5-5"},
                    }
                ],
            }
            with self.subTest(delegation=bad), self.assertRaises(ManifestValidationError) as ctx:
                TeamManifest.from_dict(data, allow_depends_on=False)
            self.assertIn("delegation", str(ctx.exception))

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_team_repo(
                repo,
                teams_data={
                    "version": 1,
                    "project": "bad-delegation-cli",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {"model": "gemini-4-hydrogen-medium", "delegation": "bogus"},
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            st = _run_cli(repo, "teams", "status", "--json")
            self.assertEqual(st.returncode, 2, st.stderr)
            self.assertIn("TEAMS_CONFIG_ERROR", st.stderr)

            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-bad-del")
            self.assertEqual(prep.returncode, 2, prep.stderr)
            self.assertIn("TEAMS_CONFIG_ERROR", prep.stderr)

    def test_profile_and_team_profile_include_delegation_only_when_declared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_team_repo(
                repo,
                teams_data={
                    "version": 1,
                    "project": "team35-profile",
                    "teams": [
                        {
                            "id": "ui",
                            "owns": ["src/ui/**"],
                            "maker": {
                                "model": "gemini-4-hydrogen-medium",
                                "delegation": "forbidden",
                            },
                            "checker": {"model": "claude-sonnet-5-5"},
                        }
                    ],
                },
            )
            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-prof", "--json")
            self.assertEqual(prep.returncode, 0, prep.stderr)
            prep_data = json.loads(prep.stdout)
            self.assertEqual(
                prep_data["teams"][0]["profile"]["maker"],
                {
                    "model": "gemini-4-hydrogen-medium",
                    "family": "gemini",
                    "delegation": "forbidden",
                },
            )
            st = _run_cli(repo, "teams", "status", "--job-id", "job-prof", "--json")
            self.assertEqual(st.returncode, 0, st.stderr)
            st_data = json.loads(st.stdout)
            self.assertEqual(
                st_data["teams"][0]["profile"]["maker"],
                {
                    "model": "gemini-4-hydrogen-medium",
                    "family": "gemini",
                    "delegation": "forbidden",
                },
            )

            wt_dir = Path(prep_data["teams"][0]["worktree_path"])
            chk = _git(wt_dir, "rev-parse", "HEAD")
            (wt_dir / "src" / "ui" / "app.py").write_text("X = 2\n", encoding="utf-8")
            self.assertEqual(
                _run_cli(wt_dir, "verify-step", "--checkpoint", chk, "--task-id", "1").returncode,
                0,
            )
            review_dir = wt_dir / ".dev" / "review_tmp"
            self.assertEqual(
                _run_cli(wt_dir, "review-input", "--task-id", "1", "--out-dir", str(review_dir)).returncode,
                0,
            )
            team_profile = json.loads((review_dir / "team_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(
                team_profile["maker"],
                {
                    "model": "gemini-4-hydrogen-medium",
                    "family": "gemini",
                    "delegation": "forbidden",
                },
            )

    def test_skill_documents_forbidden_delegation(self) -> None:
        skill_text = (REPO_ROOT / "skills" / "nightly-run" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("forbidden", skill_text)


if __name__ == "__main__":
    unittest.main()
