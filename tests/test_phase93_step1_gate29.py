"""GATE-29: 振る舞いを保つステップ (Refactor:) のテストの比べ方のテスト。"""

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


def _init_repo(repo: Path, *, plan_text: str) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")

    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(plan_text, encoding="utf-8")
    (repo / "LESSONS.md").write_text("# LESSONS\n", encoding="utf-8")
    (repo / "README.md").write_text("# App\n", encoding="utf-8")
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    verify_script = repo / "scripts" / "verify_local.sh"
    verify_script.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_script.chmod(0o755)
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "calc.py").write_text(
        "def func_a() -> int:\n    return 1\n\ndef func_b() -> int:\n    return 2\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "test_calc.py").write_text(
        "import unittest\n"
        "from unittest.mock import patch\n"
        "import app.calc as calc_mod\n"
        "from app.calc import func_a\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_patch_str(self):\n"
        '        with patch("app.calc.func_a", return_value=10):\n'
        "            self.assertEqual(func_a(), 1)\n\n"
        "    def test_patch_obj(self):\n"
        '        with patch.object(calc_mod, "func_a", return_value=10):\n'
        "            self.assertEqual(calc_mod.func_a(), 10)\n\n"
        "    def test_expected_str(self):\n"
        '        self.assertEqual("app.calc.NightlyOrchestrator", "app.calc.NightlyOrchestrator")\n',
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


class TestGate29RefactorComparison(unittest.TestCase):
    """GATE-29 のテスト比較規則を検証する。"""

    def test_patch_target_function_name_change_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: split calc\n")
            test_file = repo / "tests" / "test_calc.py"
            orig = test_file.read_text(encoding="utf-8")
            test_file.write_text(
                orig.replace('"app.calc.func_a"', '"app.calc.func_b"'),
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc.stderr)

    def test_pkg_prefixed_expected_string_change_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: split calc\n")
            test_file = repo / "tests" / "test_calc.py"
            orig = test_file.read_text(encoding="utf-8")
            test_file.write_text(
                orig.replace(
                    '"app.calc.NightlyOrchestrator"',
                    '"app.calc.OtherOrchestrator"',
                ),
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc.stderr)

    def test_from_import_non_module_name_or_alias_change_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: split calc\n")
            test_file = repo / "tests" / "test_calc.py"
            orig = test_file.read_text(encoding="utf-8")

            test_file.write_text(
                orig.replace("from app.calc import func_a", "from app.calc import func_b"),
                encoding="utf-8",
            )
            proc_name = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_name.returncode, 1, proc_name.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc_name.stderr)

            test_file.write_text(
                orig.replace("from app.calc import func_a", "from app.calc import func_a as fn_alias"),
                encoding="utf-8",
            )
            proc_alias = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc_alias.returncode, 1, proc_alias.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc_alias.stderr)

    def test_add_product_module_import_and_redirect_patch_object_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: move func_a to ops\n")
            (repo / "src" / "app" / "ops.py").write_text(
                "def func_a() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_calc.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import app.calc as calc_mod\n"
                "import app.ops as ops_mod\n"
                "from app.ops import func_a\n\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_patch_str(self):\n"
                '        with patch("app.ops.func_a", return_value=10):\n'
                "            self.assertEqual(func_a(), 1)\n\n"
                "    def test_patch_obj(self):\n"
                '        with patch.object(ops_mod, "func_a", return_value=10):\n'
                "            self.assertEqual(ops_mod.func_a(), 10)\n\n"
                "    def test_expected_str(self):\n"
                '        self.assertEqual("app.ops.NightlyOrchestrator", "app.ops.NightlyOrchestrator")\n',
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ev_data = json.loads(
                (repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ev_data["refactor"]["result"], "PRESERVED")

    def test_from_package_import_module_redirect_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: move func_a to ops\n")
            (repo / "src" / "app" / "ops.py").write_text(
                "def func_a() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_calc.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "from app import ops\n"
                "from app.calc import func_a\n\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_patch_str(self):\n"
                '        with patch("app.calc.func_a", return_value=10):\n'
                "            self.assertEqual(func_a(), 1)\n\n"
                "    def test_patch_obj(self):\n"
                '        with patch.object(ops, "func_a", return_value=10):\n'
                "            self.assertEqual(ops.func_a(), 10)\n\n"
                "    def test_expected_str(self):\n"
                '        self.assertEqual("app.calc.NightlyOrchestrator", "app.calc.NightlyOrchestrator")\n',
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ev_data = json.loads(
                (repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ev_data["refactor"]["result"], "PRESERVED")
