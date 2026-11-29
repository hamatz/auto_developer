"""TEAM-46: run 経路のチーム verify_script、モデル一致確認、team_profile 記録のテスト。"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import main
from auto_developer.evidence import EvidenceStore


def _clean_env() -> dict[str, str]:
    return {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")
    }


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


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _init_team_repo(
    repo: Path,
    *,
    teams_data: dict[str, object],
    local_script: str = "#!/usr/bin/env bash\nexit 0\n",
    ui_script: str | None = None,
    review_docs: dict[str, str] | None = None,
) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    (repo / ".gitignore").write_text(".dev/\nNIGHTLY_REPORT.md\n__pycache__/\n", encoding="utf-8")
    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 46 test\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n\n## ステップ\n- [ ] 1. Main task\n", encoding="utf-8")
    (repo / "plans").mkdir(parents=True, exist_ok=True)
    (repo / "plans" / "ui.md").write_text("# PLAN (ui)\n\n## ステップ\n- [ ] 1. Build UI\n", encoding="utf-8")
    (repo / "plans" / "core.md").write_text("# PLAN (core)\n\n## ステップ\n- [ ] 1. Build Core\n", encoding="utf-8")

    (repo / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "ui" / "app.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "src" / "core").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "core" / "mod.py").write_text("Y = 1\n", encoding="utf-8")

    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    local_sh = repo / "scripts" / "verify_local.sh"
    local_sh.write_text(local_script, encoding="utf-8")
    local_sh.chmod(0o755)

    if ui_script is not None:
        ui_sh = repo / "scripts" / "verify_ui.sh"
        ui_sh.write_text(ui_script, encoding="utf-8")
        ui_sh.chmod(0o755)

    for rel_path, content in (review_docs or {}).items():
        doc_path = repo / rel_path
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(content, encoding="utf-8")

    (repo / "teams.json").write_text(
        json.dumps(teams_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


def _make_agent_scripts(base: Path) -> tuple[str, str]:
    maker_py = base / "maker_agent.py"
    maker_py.write_text(
        "from pathlib import Path\n"
        "import subprocess\n"
        "branch = subprocess.check_output(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], text=True).strip()\n"
        "target = Path('src/core/mod.py') if branch == 'team/core' else Path('src/ui/app.py')\n"
        "target.write_text(target.read_text(encoding='utf-8') + '# updated\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    checker_py = base / "checker_agent.py"
    checker_py.write_text(
        "import sys\n"
        "sys.stdin.read()\n"
        "print('Looks good.\\nDECISION: APPROVE')\n",
        encoding="utf-8",
    )
    import sys

    return f"{sys.executable} {maker_py}", f"{sys.executable} {checker_py}"


class TestTeam46RunVerifyScriptAndProfile(unittest.TestCase):
    """TEAM-46: run 経路での verify_script 選択、モデル一致確認、team_profile 記録。"""

    def test_worktree_run_uses_team_verify_script_instead_of_verify_local(self) -> None:
        """Red: verify_script を宣言したチームの worktree の run が scripts/verify_local.sh を使う。"""
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "verify_script": "scripts/verify_ui.sh",
                },
                {
                    "id": "core",
                    "plan": "plans/core.md",
                    "owns": ["src/core/**"],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_team_repo(
                repo,
                teams_data=teams_data,
                local_script="#!/usr/bin/env bash\necho LOCAL_SHOULD_NOT_RUN >&2\nexit 1\n",
                ui_script="#!/usr/bin/env bash\necho UI_VERIFY_OK\nexit 0\n",
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            maker_cmd, checker_cmd = _make_agent_scripts(base)

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(wt_ui),
                    "run",
                    "--maker-cmd",
                    maker_cmd,
                    "--checker-cmd",
                    checker_cmd,
                    "--maker-model",
                    "gemini-2.5-pro",
                    "--checker-model",
                    "claude-sonnet-4-5",
                ]
            )
            self.assertEqual(rc, 0, f"stdout:\n{out}\nstderr:\n{err}")
            self.assertIn("scripts/verify_ui.sh", out)

    def test_worktree_run_explicit_verify_script_overrides_team_verify_script(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "verify_script": "scripts/verify_ui.sh",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_team_repo(
                repo,
                teams_data=teams_data,
                local_script="#!/usr/bin/env bash\nexit 0\n",
                ui_script="#!/usr/bin/env bash\necho UI_SHOULD_NOT_RUN >&2\nexit 1\n",
            )
            custom_sh = base / "custom_verify.sh"
            custom_sh.write_text("#!/usr/bin/env bash\necho CUSTOM_OK\nexit 0\n", encoding="utf-8")
            custom_sh.chmod(0o755)

            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            maker_cmd, checker_cmd = _make_agent_scripts(base)

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(wt_ui),
                    "--verify-script",
                    str(custom_sh),
                    "run",
                    "--maker-cmd",
                    maker_cmd,
                    "--checker-cmd",
                    checker_cmd,
                    "--maker-model",
                    "gemini-2.5-pro",
                    "--checker-model",
                    "claude-sonnet-4-5",
                ]
            )
            self.assertEqual(rc, 0, f"stdout:\n{out}\nstderr:\n{err}")
            self.assertIn(str(custom_sh), out)

    def test_teams_run_does_not_pass_global_verify_script_to_team_with_verify_script(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "verify_script": "scripts/verify_ui.sh",
                },
                {
                    "id": "core",
                    "plan": "plans/core.md",
                    "owns": ["src/core/**"],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_team_repo(
                repo,
                teams_data=teams_data,
                local_script="#!/usr/bin/env bash\nexit 0\n",
                ui_script="#!/usr/bin/env bash\nexit 0\n",
            )
            global_sh = base / "global_verify.sh"
            global_sh.write_text(
                "#!/usr/bin/env bash\n"
                "BRANCH=$(git rev-parse --abbrev-ref HEAD)\n"
                "if [[ \"$BRANCH\" == \"team/ui\" ]]; then\n"
                "  echo GLOBAL_PASSED_TO_UI >&2\n"
                "  exit 1\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            global_sh.chmod(0o755)

            maker_cmd, checker_cmd = _make_agent_scripts(base)
            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(repo),
                    "--verify-script",
                    str(global_sh),
                    "teams",
                    "run",
                    "--maker-cmd",
                    maker_cmd,
                    "--checker-cmd",
                    checker_cmd,
                    "--maker-model",
                    "gemini-2.5-pro",
                    "--checker-model",
                    "claude-sonnet-4-5",
                ]
            )
            self.assertEqual(rc, 0, f"stdout:\n{out}\nstderr:\n{err}")

    def test_worktree_run_exits_4_on_declared_model_mismatch_without_side_effects(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "maker": {"model": "gemini-2.5-pro"},
                    "checker": {"model": "claude-sonnet-4-5"},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_team_repo(repo, teams_data=teams_data)
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")

            head_before = _git(wt_ui, "rev-parse", "HEAD")
            plan_before = (wt_ui / "plans" / "ui.md").read_text(encoding="utf-8")

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(wt_ui),
                    "run",
                    "--mock",
                    "--maker-model",
                    "gemini-2.5-flash",
                    "--checker-model",
                    "claude-sonnet-4-5",
                ]
            )
            self.assertEqual(rc, 4, f"stdout:\n{out}\nstderr:\n{err}")
            self.assertIn("TEAM_PROFILE_MISMATCH:", err)
            self.assertIn("gemini-2.5-pro", err)
            self.assertIn("gemini-2.5-flash", err)
            self.assertEqual(_git(wt_ui, "rev-parse", "HEAD"), head_before)
            self.assertEqual((wt_ui / "plans" / "ui.md").read_text(encoding="utf-8"), plan_before)
            self.assertFalse((wt_ui / ".git" / "nightly_evidence" / "latest.json").exists())
            archive_dir = wt_ui / ".git" / "nightly_evidence" / "archive"
            self.assertFalse(archive_dir.exists() and any(archive_dir.iterdir()))

    def test_worktree_run_records_team_profile_in_evidence_and_review(self) -> None:
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "skills": [{"name": "ui-skill", "version": "1.0"}],
                    "maker": {"model": "gemini-2.5-pro", "family": "gemini"},
                    "checker": {"model": "claude-sonnet-4-5", "family": "claude"},
                    "review_docs": ["docs/ui_review.md"],
                    "verify_script": "scripts/verify_ui.sh",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_team_repo(
                repo,
                teams_data=teams_data,
                ui_script="#!/usr/bin/env bash\nexit 0\n",
                review_docs={"docs/ui_review.md": "# UI Review\nCheck layout.\n"},
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            maker_cmd, checker_cmd = _make_agent_scripts(base)

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(wt_ui),
                    "run",
                    "--maker-cmd",
                    maker_cmd,
                    "--checker-cmd",
                    checker_cmd,
                    "--maker-model",
                    "gemini-2.5-pro",
                    "--checker-model",
                    "claude-sonnet-4-5",
                ]
            )
            self.assertEqual(rc, 0, f"stdout:\n{out}\nstderr:\n{err}")

            store = EvidenceStore(repo_dir=wt_ui)
            ev_file = store.evidence_dir / "task_1.json"
            self.assertTrue(ev_file.exists(), f"missing {ev_file}")
            ev_data = json.loads(ev_file.read_text(encoding="utf-8"))

            rev_file = store.evidence_dir / "reviews" / "task_1.json"
            self.assertTrue(rev_file.exists(), f"missing {rev_file}")
            rev_data = json.loads(rev_file.read_text(encoding="utf-8"))

            expected_doc_sha = hashlib.sha256(
                (wt_ui / "docs" / "ui_review.md").read_bytes()
            ).hexdigest()
            expected_vs_sha = hashlib.sha256(
                (wt_ui / "scripts" / "verify_ui.sh").read_bytes()
            ).hexdigest()

            for rec in (ev_data, rev_data):
                tp = rec.get("team_profile")
                self.assertIsInstance(tp, dict, rec)
                assert isinstance(tp, dict)
                self.assertEqual(tp.get("team_id"), "ui")
                self.assertEqual(tp.get("plan"), "plans/ui.md")
                self.assertEqual(tp.get("owns"), ["src/ui/**", "plans/ui.md"])
                self.assertEqual(tp.get("maker"), {"model": "gemini-2.5-pro", "family": "gemini"})
                self.assertEqual(tp.get("checker"), {"model": "claude-sonnet-4-5", "family": "claude"})
                self.assertEqual(
                    tp.get("review_docs"),
                    [{"path": "docs/ui_review.md", "sha256": expected_doc_sha}],
                )
                self.assertEqual(
                    tp.get("verify_script"),
                    {"path": "scripts/verify_ui.sh", "sha256": expected_vs_sha},
                )
                self.assertEqual(
                    tp.get("skills"),
                    {"declared": [{"name": "ui-skill", "version": "1.0"}]},
                )


if __name__ == "__main__":
    unittest.main()
