"""GATE-28: 移動の対応表・refactor.json・Checker の指示のテスト。"""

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
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    verify_script = repo / "scripts" / "verify_local.sh"
    verify_script.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_script.chmod(0o755)
    (repo / "src" / "app").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "app" / "calc.py").write_text(
        "CONST = 1\n\n"
        "def stay(x: int) -> int:\n"
        "    return x\n\n"
        "def helper(x: int) -> int:\n"
        "    return x + 1\n\n"
        "def to_modify(x: int) -> int:\n"
        "    return x * 2\n\n"
        "def to_remove(x: int) -> int:\n"
        "    return x - 1\n\n"
        "class Box:\n"
        "    tag = 'v1'\n"
        "    def keep_method(self) -> int:\n"
        "        return 1\n"
        "    def move_method(self, v: int) -> int:\n"
        "        return v + 10\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "helper.py").write_text("VAL = 1\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import unittest\n"
        "from app.calc import stay\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_stay(self):\n"
        "        self.assertEqual(stay(1), 1)\n",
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


class TestGate28RefactorMap(unittest.TestCase):
    """GATE-28 の定義対応表・refactor.json・文書更新を検証する。"""

    def test_definition_correspondence_table_and_refactor_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: split calc into ops\n",
            )
            # Modify calc.py:
            # - CONST unchanged (module_level_changed should NOT include calc.py)
            # - stay: shifted line / comment added -> unchanged
            # - helper: moved to ops.py -> moved
            # - to_modify: body changed -> modified
            # - to_remove: removed -> removed
            # - Box: unchanged (class attr 'v1' unchanged, even though move_method removed)
            # - Box.keep_method: unchanged
            # - Box.move_method: moved to Ops.move_method -> moved
            # - new_func: added -> added
            (repo / "src" / "app" / "calc.py").write_text(
                "CONST = 1\n\n\n"
                "# comment does not change AST\n"
                "def stay(x: int) -> int:\n"
                "    return x\n\n"
                "def to_modify(x: int) -> int:\n"
                "    return x * 3\n\n"
                "def new_func() -> str:\n"
                "    return 'hi'\n\n"
                "class Box:\n"
                "    tag = 'v1'\n"
                "    def keep_method(self) -> int:\n"
                "        return 1\n",
                encoding="utf-8",
            )
            # Add ops.py with module-level import + moved helper + new class Ops + moved method
            (repo / "src" / "app" / "ops.py").write_text(
                "from __future__ import annotations\n\n"
                "def helper(x: int) -> int:\n"
                "    return x + 1\n\n"
                "class Ops:\n"
                "    def move_method(self, v: int) -> int:\n"
                "        return v + 10\n",
                encoding="utf-8",
            )
            # tests/helper.py changed -> must NOT appear in correspondence table
            (repo / "tests" / "helper.py").write_text("VAL = 2\n", encoding="utf-8")

            vs = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(vs.returncode, 0, vs.stderr)

            ev_data = json.loads(
                (repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8")
            )
            ref = ev_data["refactor"]
            self.assertEqual(ref["result"], "PRESERVED")
            # unchanged: stay, Box, Box.keep_method => 3
            self.assertEqual(ref["counts"]["unchanged"], 3)
            self.assertEqual(ref["counts"]["modified"], 1)
            self.assertEqual(ref["counts"]["moved"], 2)
            self.assertEqual(ref["counts"]["added"], 2)
            self.assertEqual(ref["counts"]["removed"], 1)
            self.assertEqual(ref["counts"]["module_level_changed"], 1)

            self.assertEqual(ref["modified"], ["src/app/calc.py::to_modify"])
            self.assertEqual(
                ref["moved"],
                [
                    {"from": "src/app/calc.py::Box.move_method", "to": "src/app/ops.py::Ops.move_method"},
                    {"from": "src/app/calc.py::helper", "to": "src/app/ops.py::helper"},
                ],
            )
            self.assertEqual(
                ref["added"],
                ["src/app/calc.py::new_func", "src/app/ops.py::Ops"],
            )
            self.assertEqual(ref["removed"], ["src/app/calc.py::to_remove"])
            self.assertEqual(ref["module_level_changed"], ["src/app/ops.py"])

            rc_events = [e for e in _read_events(repo) if e.get("event") == "refactor_check"]
            self.assertEqual(len(rc_events), 1)
            self.assertEqual(rc_events[0]["counts"], ref["counts"])

            out_dir = repo / ".dev" / "review_out"
            ri = _run_cli(repo, "review-input", "--task-id", "1", "--out-dir", str(out_dir))
            self.assertEqual(ri.returncode, 0, ri.stderr)
            ref_json_path = out_dir / "refactor.json"
            self.assertTrue(ref_json_path.exists(), "review-input must write refactor.json")
            self.assertEqual(json.loads(ref_json_path.read_text(encoding="utf-8")), ref)

    def test_class_attribute_change_marks_class_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Refactor: update class attr\n",
            )
            text = (repo / "src" / "app" / "calc.py").read_text(encoding="utf-8")
            (repo / "src" / "app" / "calc.py").write_text(
                text.replace("tag = 'v1'", "tag = 'v2'"),
                encoding="utf-8",
            )
            vs = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(vs.returncode, 0, vs.stderr)
            ev_data = json.loads(
                (repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8")
            )
            ref = ev_data["refactor"]
            self.assertEqual(ref["modified"], ["src/app/calc.py::Box"])
            # stay, helper, to_modify, to_remove, Box.keep_method, Box.move_method => 6 unchanged
            self.assertEqual(ref["counts"]["unchanged"], 6)

    def test_non_refactor_step_writes_skipped_refactor_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_repo(
                repo,
                plan_text="# PLAN\n- [ ] 1. Add feature\n",
            )
            (repo / "src" / "app" / "calc.py").write_text(
                "def add(a: int, b: int) -> int:\n    return a + b\n",
                encoding="utf-8",
            )
            vs = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(vs.returncode, 0, vs.stderr)
            out_dir = repo / ".dev" / "review_out"
            ri = _run_cli(repo, "review-input", "--task-id", "1", "--out-dir", str(out_dir))
            self.assertEqual(ri.returncode, 0, ri.stderr)
            ref_json_path = out_dir / "refactor.json"
            self.assertTrue(ref_json_path.exists(), "review-input must write refactor.json")
            self.assertEqual(
                json.loads(ref_json_path.read_text(encoding="utf-8")),
                {"result": "SKIPPED"},
            )

    def test_docs_include_refactor_json_instructions(self) -> None:
        for rel in ("skills/nightly-run/SKILL.md", "PROMPTS.md", "PROMPTS.en.md"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("refactor.json", text, f"{rel} must mention refactor.json")
            self.assertIn("moved", text, f"{rel} must mention moved")
            self.assertIn("modified", text, f"{rel} must mention modified")
            self.assertIn("module_level_changed", text, f"{rel} must mention module_level_changed")


if __name__ == "__main__":
    unittest.main()
