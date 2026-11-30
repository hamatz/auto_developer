"""GATE-27: 振る舞いを保つステップ (Refactor:) の検査のテスト。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _clean_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_path = str(REPO_ROOT / "src")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}{os.pathsep}{existing_pp}" if existing_pp else src_path
    return env


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(
    repo: Path,
    *,
    plan_text: str,
    verify_script_text: str = "#!/usr/bin/env bash\nexit 0\n",
) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")

    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(plan_text, encoding="utf-8")
    (repo / "LESSONS.md").write_text("# LESSONS\n", encoding="utf-8")
    (repo / "README.md").write_text("# App\n", encoding="utf-8")
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    verify_script = repo / "scripts" / "verify_local.sh"
    verify_script.write_text(verify_script_text, encoding="utf-8")
    verify_script.chmod(0o755)
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "test_calc.py").write_text(
        "import unittest\n"
        "from unittest.mock import patch\n"
        "import app.calc as calc_mod\n"
        "from app.calc import add\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(1, 2), 3)\n\n"
        "    def test_patch(self):\n"
        '        with patch("app.calc.add", return_value=10):\n'
        "            self.assertEqual(calc_mod.add(1, 2), 10)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: initial commit")
    return _git(repo, "rev-parse", "HEAD")


def _run_cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(repo), *args],
        cwd=repo,
        env=_clean_subprocess_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _read_events(repo: Path) -> list[dict[str, object]]:
    events_path = repo / ".git" / "nightly_evidence" / "events.jsonl"
    if not events_path.exists():
        return []
    return [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestGate27RefactorCheck(unittest.TestCase):
    """GATE-27 の振る舞いを保つステップ検査を検証する。"""

    def test_new_test_file_rejected_before_verify_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            marker = repo / "verify_ran.txt"
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: split calc module\n",
                verify_script_text=f"#!/usr/bin/env bash\ntouch {marker}\nexit 0\n",
            )
            (repo / "tests" / "test_extra.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n",
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("tests/test_extra.py", proc.stderr)
            self.assertIn("NEW_TEST_FILE", proc.stderr)
            self.assertFalse(marker.exists(), "verify script must not run on violation")
            self.assertFalse((repo / ".git" / "nightly_evidence" / "task_1.json").exists())

            events = _read_events(repo)
            rc_events = [e for e in events if e.get("event") == "refactor_check"]
            self.assertEqual(len(rc_events), 1)
            self.assertEqual(rc_events[0]["result"], "VIOLATION")
            self.assertEqual(
                rc_events[0]["violations"],
                [{"file": "tests/test_extra.py", "kind": "NEW_TEST_FILE"}],
            )
            vs_events = [e for e in events if e.get("event") == "verify_step"]
            self.assertEqual(len(vs_events), 1)
            self.assertEqual(vs_events[0]["result"], "REFACTOR_CHECK_FAILED")

    def test_deleted_test_file_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: remove dead code\n",
            )
            (repo / "tests" / "test_calc.py").unlink()
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("DELETED_TEST_FILE", proc.stderr)

    def test_test_semantics_changed_rejected_and_import_path_rewrite_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: move add to ops\n",
            )
            (repo / "src" / "app" / "ops.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n",
                encoding="utf-8",
            )
            # 1) Only package import path & patch target string changed -> PRESERVED
            (repo / "tests" / "test_calc.py").write_text(
                "# comment added\n"
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import app.ops as calc_mod\n"
                "from app.ops import add\n\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n\n"
                "    def test_patch(self):\n"
                '        with patch("app.ops.add", return_value=10):\n'
                "            self.assertEqual(calc_mod.add(1, 2), 10)\n",
                encoding="utf-8",
            )
            (repo / "LESSONS.md").write_text("# LESSONS\n- note\n", encoding="utf-8")

            proc_ok = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            ev_path = repo / ".git" / "nightly_evidence" / "task_1.json"
            self.assertTrue(ev_path.exists())
            ev_data = json.loads(ev_path.read_text(encoding="utf-8"))
            self.assertEqual(ev_data["refactor"]["result"], "PRESERVED")
            self.assertEqual(ev_data["refactor"]["violations"], [])
            self.assertEqual(ev_data["refactor"]["changed_test_files"], ["tests/test_calc.py"])

            # 2) Changing assertion -> TEST_SEMANTICS_CHANGED
            (repo / "tests" / "test_calc.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import app.ops as calc_mod\n"
                "from app.ops import add\n\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 4)\n\n"
                "    def test_patch(self):\n"
                '        with patch("app.ops.add", return_value=10):\n'
                "            self.assertEqual(calc_mod.add(1, 2), 10)\n",
                encoding="utf-8",
            )
            proc_bad = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_bad.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc_bad.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc_bad.stderr)

    def test_import_alias_change_allowed_and_syntax_error_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: rename module\n",
            )
            # Change alias calc_mod -> ops_mod (allowed under GATE-29)
            (repo / "tests" / "test_calc.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import app.calc as ops_mod\n"
                "from app.calc import add\n\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n\n"
                "    def test_patch(self):\n"
                '        with patch("app.calc.add", return_value=10):\n'
                "            self.assertEqual(ops_mod.add(1, 2), 10)\n",
                encoding="utf-8",
            )
            proc_alias = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_alias.returncode, 0, proc_alias.stderr)
            self.assertNotIn("REFACTOR_CHECK_FAILED", proc_alias.stderr)

            # Syntax error in test file
            (repo / "tests" / "test_calc.py").write_text("def broken(:\n", encoding="utf-8")
            proc_syn = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_syn.returncode, 1)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc_syn.stderr)

    def test_other_file_changed_rejected_even_when_red_first_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: split\n",
                verify_script_text="#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit 0\n",
            )
            (repo / "README.md").write_text("# Updated\n", encoding="utf-8")
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("README.md", proc.stderr)
            self.assertIn("OTHER_FILE_CHANGED", proc.stderr)

    def test_mixed_declaration_rejected_even_with_red_first_enforce(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: Red-First split\n",
                verify_script_text="#!/usr/bin/env bash\n# auto-dev: red-first=enforce\nexit 0\n",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("MIXED_DECLARATION", proc.stderr)
            self.assertNotIn("RED_FIRST_NOT_CONFIRMED:", proc.stderr)

    def test_non_refactor_step_unaffected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Add feature\n",
            )
            (repo / "README.md").write_text("# Updated\n", encoding="utf-8")
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ev_data = json.loads((repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8"))
            self.assertNotIn("refactor", ev_data)

    def test_inv8_event_write_failure_does_not_change_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: split\n",
            )
            # Make events.jsonl a directory so MetricsLog.record_event fails
            events_dir = repo / ".git" / "nightly_evidence" / "events.jsonl"
            events_dir.mkdir(parents=True, exist_ok=True)
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("METRICS_WARNING:", proc.stderr)

    def test_inv4_counts_refactor_check_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: split\n",
            )
            (repo / "README.md").write_text("# Updated\n", encoding="utf-8")
            p1 = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(p1.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", p1.stderr)
            p2 = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(p2.returncode, 1)
            self.assertIn("REFACTOR_CHECK_FAILED:", p2.stderr)
            p3 = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(p3.returncode, 1)
            self.assertIn("INV4_FAIL_FAST:", p3.stderr)


if __name__ == "__main__":
    unittest.main()
