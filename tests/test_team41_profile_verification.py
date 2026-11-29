"""TEAM-41: teams status --json / teams prepare --json の profile.verification 表示テスト。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

src_dir = str(Path(__file__).resolve().parents[1] / "src")
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing}" if existing else src_dir
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(cwd), *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )


def _init_repo(
    repo_dir: Path,
    teams_data: dict[str, object],
    scripts: dict[str, str],
) -> None:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test")
    _git(repo_dir, "config", "user.email", "test@example.com")
    (repo_dir / ".gitignore").write_text(".dev/\n", encoding="utf-8")
    (repo_dir / "plans").mkdir(parents=True, exist_ok=True)
    teams_list = teams_data.get("teams")
    if isinstance(teams_list, list):
        for team in teams_list:
            if isinstance(team, dict) and isinstance(team.get("id"), str):
                tid = team["id"]
                (repo_dir / "plans" / f"{tid}.md").write_text(
                    "# PLAN\n- [ ] 1. Task\n",
                    encoding="utf-8",
                )
    (repo_dir / "scripts").mkdir(parents=True, exist_ok=True)
    for rel_path, content in scripts.items():
        target = repo_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (repo_dir / "teams.json").write_text(json.dumps(teams_data, indent=2), encoding="utf-8")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "init")


class TestTeam41ProfileVerification(unittest.TestCase):
    def test_prepare_and_status_include_verification_for_repo_and_team_scripts(self) -> None:
        teams_data: dict[str, object] = {
            "version": 1,
            "project": "team41-test",
            "teams": [
                {
                    "id": "core",
                    "owns": ["src/core/**"],
                    "maker": {"model": "gemini-2.5-pro"},
                    "checker": {"model": "claude-sonnet-4"},
                },
                {
                    "id": "cli",
                    "owns": ["src/cli/**"],
                    "maker": {"model": "claude-opus-4"},
                    "checker": {"model": "gemini-2.5-pro"},
                    "verify_script": "scripts/verify_cli.sh",
                },
                {
                    "id": "docs",
                    "owns": ["docs/**"],
                    "verify_script": "scripts/verify_docs.sh",
                },
            ],
        }
        scripts = {
            "scripts/verify_local.sh": (
                "#!/bin/sh\n"
                "# auto-dev: red-first=warn\n"
                "# auto-dev: verify-timeout=600\n"
                "exit 0\n"
            ),
            "scripts/verify_cli.sh": (
                "#!/bin/sh\n"
                "# auto-dev: red-first=enforce\n"
                "# auto-dev: verify-timeout=900\n"
                "exit 0\n"
            ),
            "scripts/verify_docs.sh": (
                "#!/bin/sh\n"
                "# auto-dev: red-first=off\n"
                "exit 0\n"
            ),
        }

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo, teams_data, scripts)

            # NO_JOB 状態の status でも verification が返ること
            pre_st = _run_cli(repo, "teams", "status", "--json")
            self.assertEqual(pre_st.returncode, 0, pre_st.stderr)
            pre_data = json.loads(pre_st.stdout)
            pre_by_id = {t["team_id"]: t for t in pre_data["teams"]}
            self.assertEqual(
                pre_by_id["core"]["profile"]["verification"],
                {
                    "verify_script": "scripts/verify_local.sh",
                    "source": "repo",
                    "red_first": "warn",
                    "verify_timeout": 600,
                },
            )

            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-t41", "--json")
            self.assertEqual(prep.returncode, 0, prep.stderr)
            prep_data = json.loads(prep.stdout)
            prep_by_id = {t["team_id"]: t for t in prep_data["teams"]}

            self.assertEqual(
                prep_by_id["core"]["profile"]["verification"],
                {
                    "verify_script": "scripts/verify_local.sh",
                    "source": "repo",
                    "red_first": "warn",
                    "verify_timeout": 600,
                },
            )
            self.assertEqual(
                prep_by_id["cli"]["profile"]["verification"],
                {
                    "verify_script": "scripts/verify_cli.sh",
                    "source": "team",
                    "red_first": "enforce",
                    "verify_timeout": 900,
                },
            )
            self.assertEqual(
                prep_by_id["docs"]["profile"]["verification"],
                {
                    "verify_script": "scripts/verify_docs.sh",
                    "source": "team",
                    "red_first": "off",
                    "verify_timeout": 300,
                },
            )
            # 既存 profile 項目が維持されていること
            self.assertIsNone(prep_by_id["core"]["profile"]["verify_script"])
            self.assertEqual(
                prep_by_id["cli"]["profile"]["verify_script"],
                "scripts/verify_cli.sh",
            )

            st = _run_cli(repo, "teams", "status", "--job-id", "job-t41", "--json")
            self.assertEqual(st.returncode, 0, st.stderr)
            st_data = json.loads(st.stdout)
            st_by_id = {t["team_id"]: t for t in st_data["teams"]}
            for tid in ("core", "cli", "docs"):
                self.assertEqual(st_by_id[tid]["profile"], prep_by_id[tid]["profile"])

    def test_invalid_directive_in_verify_script_sets_null_and_error_without_failing(self) -> None:
        teams_data: dict[str, object] = {
            "version": 1,
            "project": "team41-bad-directive",
            "teams": [
                {
                    "id": "bad_rf",
                    "owns": ["src/a/**"],
                    "verify_script": "scripts/verify_bad_rf.sh",
                },
                {
                    "id": "bad_to",
                    "owns": ["src/b/**"],
                    "verify_script": "scripts/verify_bad_to.sh",
                },
            ],
        }
        scripts = {
            "scripts/verify_local.sh": "#!/bin/sh\nexit 0\n",
            "scripts/verify_bad_rf.sh": (
                "#!/bin/sh\n"
                "# auto-dev: red-first=bogus\n"
                "# auto-dev: verify-timeout=120\n"
                "exit 0\n"
            ),
            "scripts/verify_bad_to.sh": (
                "#!/bin/sh\n"
                "# auto-dev: red-first=enforce\n"
                "# auto-dev: verify-timeout=abc\n"
                "exit 0\n"
            ),
        }

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo, teams_data, scripts)

            prep = _run_cli(repo, "teams", "prepare", "--job-id", "job-t41-err", "--json")
            self.assertEqual(prep.returncode, 0, prep.stderr)
            prep_data = json.loads(prep.stdout)
            prep_by_id = {t["team_id"]: t for t in prep_data["teams"]}

            for tid, expected_script in (
                ("bad_rf", "scripts/verify_bad_rf.sh"),
                ("bad_to", "scripts/verify_bad_to.sh"),
            ):
                ver = prep_by_id[tid]["profile"]["verification"]
                self.assertEqual(ver["verify_script"], expected_script)
                self.assertEqual(ver["source"], "team")
                self.assertIsNone(ver["red_first"])
                self.assertIsNone(ver["verify_timeout"])
                self.assertIsInstance(ver.get("error"), str)
                self.assertTrue(ver["error"])

            st = _run_cli(repo, "teams", "status", "--job-id", "job-t41-err", "--json")
            self.assertEqual(st.returncode, 0, st.stderr)
            st_data = json.loads(st.stdout)
            st_by_id = {t["team_id"]: t for t in st_data["teams"]}
            for tid in ("bad_rf", "bad_to"):
                self.assertEqual(
                    st_by_id[tid]["profile"]["verification"],
                    prep_by_id[tid]["profile"]["verification"],
                )


if __name__ == "__main__":
    unittest.main()
