"""TEAM-47: run 経路でチームの review_docs を Checker の標準入力に渡すテスト。"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.cli import main
from auto_developer.evidence import EvidenceStore
from auto_developer.models import Task
from auto_developer.runner import CommandRunnerAdapter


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


def _init_repo(
    repo: Path,
    *,
    teams_data: dict[str, object] | None = None,
    review_docs: dict[str, str] | None = None,
) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    (repo / ".gitignore").write_text(".dev/\nNIGHTLY_REPORT.md\n__pycache__/\n", encoding="utf-8")
    (repo / "SPEC.md").write_text("# SPEC\n\n## 1. Goal\nTeam 47 test\n", encoding="utf-8")
    (repo / "PLAN.md").write_text("# PLAN\n\n## ステップ\n- [ ] 1. Main task\n", encoding="utf-8")
    (repo / "plans").mkdir(parents=True, exist_ok=True)
    (repo / "plans" / "ui.md").write_text("# PLAN (ui)\n\n## ステップ\n- [ ] 1. Build UI\n", encoding="utf-8")
    (repo / "plans" / "core.md").write_text("# PLAN (core)\n\n## ステップ\n- [ ] 1. Build Core\n", encoding="utf-8")

    (repo / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "ui" / "app.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "src" / "core").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "core" / "mod.py").write_text("Y = 1\n", encoding="utf-8")
    (repo / "src" / "main.py").write_text("Z = 1\n", encoding="utf-8")

    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    local_sh = repo / "scripts" / "verify_local.sh"
    local_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    local_sh.chmod(0o755)

    for rel_path, content in (review_docs or {}).items():
        doc_path = repo / rel_path
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(content, encoding="utf-8")

    if teams_data is not None:
        (repo / "teams.json").write_text(
            json.dumps(teams_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


def _make_capturing_agents(base: Path, stdin_capture: Path) -> tuple[str, str]:
    maker_py = base / "maker_agent.py"
    maker_py.write_text(
        "from pathlib import Path\n"
        "import subprocess\n"
        "branch = subprocess.check_output(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], text=True).strip()\n"
        "if branch == 'team/core':\n"
        "    target = Path('src/core/mod.py')\n"
        "elif branch == 'team/ui':\n"
        "    target = Path('src/ui/app.py')\n"
        "else:\n"
        "    target = Path('src/main.py')\n"
        "target.write_text(target.read_text(encoding='utf-8') + '# updated\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    checker_py = base / "checker_agent.py"
    checker_py.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(stdin_capture)!r}).write_text(sys.stdin.read(), encoding='utf-8')\n"
        "print('Looks good.\\nDECISION: APPROVE')\n",
        encoding="utf-8",
    )
    return f"{sys.executable} {maker_py}", f"{sys.executable} {checker_py}"


class TestTeam47RunReviewDocsStdin(unittest.TestCase):
    """TEAM-47: チーム worktree の run が review_docs を Checker 標準入力に渡す。"""

    def test_worktree_run_passes_review_docs_to_checker_stdin(self) -> None:
        """Red: Checker の標準入力に --- TEAM REVIEW DOC: が渡されること。"""
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
                {
                    "id": "ui",
                    "plan": "plans/ui.md",
                    "owns": ["src/ui/**"],
                    "review_docs": ["docs/ui_review.md", "docs/a11y/rules.md"],
                },
            ],
        }
        doc1 = "# UI Review\nCheck layout and contrast.\n"
        doc2 = "# A11y Rules\nAll buttons must have labels.\n"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_repo(
                repo,
                teams_data=teams_data,
                review_docs={
                    "docs/ui_review.md": doc1,
                    "docs/a11y/rules.md": doc2,
                },
            )
            wt_ui = base / "wt_ui"
            _git(repo, "worktree", "add", "-b", "team/ui", str(wt_ui), "main")
            stdin_capture = base / "checker_stdin.txt"
            maker_cmd, checker_cmd = _make_capturing_agents(base, stdin_capture)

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

            captured = stdin_capture.read_text(encoding="utf-8")
            self.assertIn("--- DIFF ---", captured)
            self.assertIn("--- SPEC ---", captured)

            header1 = "--- TEAM REVIEW DOC: docs/ui_review.md ---"
            header2 = "--- TEAM REVIEW DOC: docs/a11y/rules.md ---"
            self.assertIn(header1, captured)
            self.assertIn(header2, captured)

            spec_idx = captured.index("--- SPEC ---")
            idx1 = captured.index(header1)
            idx2 = captured.index(header2)
            self.assertGreater(idx1, spec_idx)
            self.assertGreater(idx2, idx1)
            self.assertIn(f"{header1}\n{doc1}", captured)
            self.assertIn(f"{header2}\n{doc2}", captured)

            # GATE-6: spec_sha256 is computed from SPEC.md alone
            store = EvidenceStore(repo_dir=wt_ui)
            rev_data = json.loads((store.evidence_dir / "reviews" / "task_1.json").read_text(encoding="utf-8"))
            expected_spec_sha = hashlib.sha256((wt_ui / "SPEC.md").read_bytes()).hexdigest()
            self.assertEqual(rev_data["spec_sha256"], expected_spec_sha)

            expected_doc1_sha = hashlib.sha256((wt_ui / "docs" / "ui_review.md").read_bytes()).hexdigest()
            expected_doc2_sha = hashlib.sha256((wt_ui / "docs" / "a11y" / "rules.md").read_bytes()).hexdigest()
            self.assertEqual(
                rev_data["team_profile"]["review_docs"],
                [
                    {"path": "docs/ui_review.md", "sha256": expected_doc1_sha},
                    {"path": "docs/a11y/rules.md", "sha256": expected_doc2_sha},
                ],
            )

    def test_worktree_run_without_review_docs_preserves_stdin_format(self) -> None:
        """review_docs のないチームでは標準入力の形を変えないこと。"""
        teams_data = {
            "version": 1,
            "project": "demo",
            "teams": [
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
            _init_repo(repo, teams_data=teams_data)
            wt_core = base / "wt_core"
            _git(repo, "worktree", "add", "-b", "team/core", str(wt_core), "main")
            stdin_capture = base / "checker_stdin.txt"
            maker_cmd, checker_cmd = _make_capturing_agents(base, stdin_capture)

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(wt_core),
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

            captured = stdin_capture.read_text(encoding="utf-8")
            self.assertNotIn("--- TEAM REVIEW DOC:", captured)
            spec_text = (wt_core / "SPEC.md").read_text(encoding="utf-8")
            self.assertTrue(captured.endswith(f"\n--- SPEC ---\n{spec_text}"))

    def test_non_team_run_preserves_stdin_format(self) -> None:
        """チーム worktree の外では標準入力の形を変えないこと。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            _init_repo(repo, teams_data=None)
            stdin_capture = base / "checker_stdin.txt"
            maker_cmd, checker_cmd = _make_capturing_agents(base, stdin_capture)

            rc, out, err = _run_cli(
                [
                    "--work-dir",
                    str(repo),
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

            captured = stdin_capture.read_text(encoding="utf-8")
            self.assertNotIn("--- TEAM REVIEW DOC:", captured)
            spec_text = (repo / "SPEC.md").read_text(encoding="utf-8")
            self.assertTrue(captured.endswith(f"\n--- SPEC ---\n{spec_text}"))

    def test_command_runner_adapter_run_checker_appends_review_docs(self) -> None:
        """CommandRunnerAdapter.run_checker が review_docs を標準入力末尾に連結すること。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            stdin_capture = base / "unit_stdin.txt"
            checker_py = base / "unit_checker.py"
            checker_py.write_text(
                "import sys\n"
                "from pathlib import Path\n"
                f"Path({str(stdin_capture)!r}).write_text(sys.stdin.read(), encoding='utf-8')\n"
                "print('DECISION: APPROVE')\n",
                encoding="utf-8",
            )
            adapter = CommandRunnerAdapter(
                checker_cmd_template=f"{sys.executable} {checker_py}",
                cwd=base,
            )
            task = Task(
                task_id="1",
                title="Unit task",
                line_number=1,
                is_completed=False,
                is_failed=False,
            )

            ok, _ = adapter.run_checker(
                task,
                diff="diff-body",
                spec_content="spec-body",
                review_docs=[("docs/a.md", "content-a"), ("docs/b.md", "content-b")],
            )
            self.assertTrue(ok)
            self.assertEqual(
                stdin_capture.read_text(encoding="utf-8"),
                "--- DIFF ---\ndiff-body\n--- SPEC ---\nspec-body"
                "\n--- TEAM REVIEW DOC: docs/a.md ---\ncontent-a"
                "\n--- TEAM REVIEW DOC: docs/b.md ---\ncontent-b",
            )

            ok2, _ = adapter.run_checker(task, diff="diff-body", spec_content="spec-body")
            self.assertTrue(ok2)
            self.assertEqual(
                stdin_capture.read_text(encoding="utf-8"),
                "--- DIFF ---\ndiff-body\n--- SPEC ---\nspec-body",
            )


if __name__ == "__main__":
    unittest.main()
