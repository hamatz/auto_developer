from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from auto_developer.models import Task
from auto_developer.runner import CommandRunnerAdapter


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}:{existing_pp}" if existing_pp else SRC_DIR
    return env


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(repo), *args],
        cwd=repo,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _init_single_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "TestUser")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / ".gitignore").write_text(
        ".dev/\nlogs/\nNIGHTLY_REPORT.md\n__pycache__/\n*.py[cod]\n",
        encoding="utf-8",
    )
    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(
        "## ステップ\n- [ ] 1. Create module\n",
        encoding="utf-8",
    )
    scripts_dir = repo / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    verify_sh = scripts_dir / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_sh.chmod(0o755)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")


def _init_teams_repo(repo: Path, *, declare_models: bool = True) -> None:
    _init_single_repo(repo)
    (repo / "src" / "core").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "core" / "__init__.py").write_text("CORE = 1\n", encoding="utf-8")
    (repo / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "ui" / "__init__.py").write_text("UI = 1\n", encoding="utf-8")
    (repo / "plans").mkdir(parents=True, exist_ok=True)
    (repo / "plans" / "core.md").write_text("## ステップ\n- [ ] 1. Core task\n", encoding="utf-8")
    (repo / "plans" / "ui.md").write_text("## ステップ\n- [ ] 1. UI task\n", encoding="utf-8")
    core_team: dict[str, object] = {
        "id": "core",
        "plan": "plans/core.md",
        "owns": ["src/core/**"],
        "depends_on": [],
    }
    ui_team: dict[str, object] = {
        "id": "ui",
        "plan": "plans/ui.md",
        "owns": ["src/ui/**"],
        "depends_on": [],
    }
    if declare_models:
        core_team["maker"] = {"model": "gemini-4-hydrogen-medium"}
        core_team["checker"] = {"model": "claude-sonnet-5-5"}
        ui_team["maker"] = {"model": "gpt-5.4"}
        ui_team["checker"] = {"model": "claude-opus-5-5"}
    teams_json = {
        "version": 1,
        "project": "sample",
        "base": {"ref": "main"},
        "teams": [core_team, ui_team],
    }
    (repo / "teams.json").write_text(json.dumps(teams_json, indent=2) + "\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init teams")


class TestTeam45ModelPlaceholderUnit(unittest.TestCase):
    """TEAM-45: CommandRunnerAdapter replaces {model} for Maker and Checker."""

    def test_command_runner_adapter_replaces_model_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            maker_out = work / "maker_model.txt"
            checker_out = work / "checker_model.txt"
            adapter = CommandRunnerAdapter(
                maker_cmd_template=f"printf '%s' '{{model}}' > {shlex.quote(str(maker_out))}",
                checker_cmd_template=(
                    f"printf '%s' '{{model}}' > {shlex.quote(str(checker_out))}; "
                    "printf 'DECISION: APPROVE\\n'"
                ),
                cwd=work,
                maker_model="gemini-4-hydrogen-medium",
                checker_model="claude-sonnet-5-5",
            )
            task = Task(
                task_id="1",
                title="Test task",
                line_number=1,
                is_completed=False,
                is_failed=False,
            )
            rc, out = adapter.run_maker(task, {"attempt": 1})
            self.assertEqual(rc, 0, out)
            self.assertEqual(maker_out.read_text(encoding="utf-8"), "gemini-4-hydrogen-medium")

            ok, reason = adapter.run_checker(task, "diff", "spec")
            self.assertTrue(ok, reason)
            self.assertEqual(checker_out.read_text(encoding="utf-8"), "claude-sonnet-5-5")


class TestTeam45TeamsRunValidationAndExecution(unittest.TestCase):
    """TEAM-45: --team-maker-cmd / --team-checker-cmd validation, overrides, and {model}."""

    def test_rejects_invalid_team_cmd_specs_with_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_teams_repo(repo)

            cases = [
                ["--team-maker-cmd", "core_without_equals", "--mock"],
                ["--team-checker-cmd", "ui_without_equals", "--mock"],
                ["--team-maker-cmd", "=echo hi", "--mock"],
                ["--team-maker-cmd", "core=", "--mock"],
                ["--team-checker-cmd", "ui=   ", "--mock"],
                ["--team-maker-cmd", "unknown_team=echo hi", "--mock"],
                ["--team-checker-cmd", "unknown_team=echo hi", "--mock"],
            ]
            for extra_args in cases:
                with self.subTest(extra_args=extra_args):
                    res = _run_cli(repo, "teams", "run", *extra_args)
                    self.assertEqual(res.returncode, 2, res.stderr)
                    self.assertIn("TEAMS_RUN_ERROR:", res.stderr)

    def test_production_mode_rejects_missing_team_role_cmd_with_team_and_role(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_teams_repo(repo)

            # core has maker cmd, ui does NOT (no global --maker-cmd)
            res_missing_maker = _run_cli(
                repo,
                "teams",
                "run",
                "--team-maker-cmd",
                "core=echo maker",
                "--checker-cmd",
                "printf 'DECISION: APPROVE\\n'",
            )
            self.assertEqual(res_missing_maker.returncode, 2, res_missing_maker.stderr)
            self.assertIn("ui", res_missing_maker.stderr)
            self.assertIn("maker", res_missing_maker.stderr.lower())

            # ui has checker cmd, core does NOT (no global --checker-cmd)
            res_missing_checker = _run_cli(
                repo,
                "teams",
                "run",
                "--maker-cmd",
                "echo maker",
                "--team-checker-cmd",
                "ui=printf 'DECISION: APPROVE\\n'",
            )
            self.assertEqual(res_missing_checker.returncode, 2, res_missing_checker.stderr)
            self.assertIn("core", res_missing_checker.stderr)
            self.assertIn("checker", res_missing_checker.stderr.lower())

    def test_run_replaces_model_placeholder_in_maker_and_checker_cmds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_single_repo(repo)
            record_dir = Path(tmp) / "records"
            record_dir.mkdir()
            maker_script = Path(tmp) / "maker.py"
            checker_script = Path(tmp) / "checker.py"
            maker_script.write_text(
                "import sys\n"
                "from pathlib import Path\n"
                f"Path({str(record_dir / 'maker.txt')!r}).write_text(sys.argv[1], encoding='utf-8')\n"
                "Path('feature.txt').write_text('hello\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            checker_script.write_text(
                "import sys\n"
                "from pathlib import Path\n"
                f"Path({str(record_dir / 'checker.txt')!r}).write_text(sys.argv[1], encoding='utf-8')\n"
                "print('DECISION: APPROVE')\n",
                encoding="utf-8",
            )
            py_q = shlex.quote(sys.executable)
            res = _run_cli(
                repo,
                "run",
                "--maker-cmd",
                f"{py_q} {shlex.quote(str(maker_script))} {{model}}",
                "--checker-cmd",
                f"{py_q} {shlex.quote(str(checker_script))} {{model}}",
                "--maker-model",
                "gemini-4-hydrogen-medium",
                "--checker-model",
                "claude-sonnet-5-5",
            )
            self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")
            self.assertEqual(
                (record_dir / "maker.txt").read_text(encoding="utf-8"),
                "gemini-4-hydrogen-medium",
            )
            self.assertEqual(
                (record_dir / "checker.txt").read_text(encoding="utf-8"),
                "claude-sonnet-5-5",
            )

    def test_teams_run_per_team_cmds_and_model_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_teams_repo(repo, declare_models=True)
            log_dir = Path(tmp) / "logs"
            log_dir.mkdir()

            maker_script = Path(tmp) / "maker.py"
            checker_script = Path(tmp) / "checker.py"
            maker_script.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "tag, model = sys.argv[1], sys.argv[2]\n"
                "cwd = Path.cwd()\n"
                "if (cwd / 'plans' / 'core.md').exists() and 'core' in cwd.name:\n"
                "    (cwd / 'src' / 'core' / 'mod.py').write_text('X = 1\\n', encoding='utf-8')\n"
                "    team = 'core'\n"
                "else:\n"
                "    (cwd / 'src' / 'ui' / 'mod.py').write_text('Y = 1\\n', encoding='utf-8')\n"
                "    team = 'ui'\n"
                f"Path({str(log_dir)!r}, f'maker_{{team}}.json').write_text("
                "json.dumps({'tag': tag, 'model': model}), encoding='utf-8')\n",
                encoding="utf-8",
            )
            checker_script.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "tag, model = sys.argv[1], sys.argv[2]\n"
                "cwd = Path.cwd()\n"
                "team = 'core' if 'core' in cwd.name else 'ui'\n"
                f"Path({str(log_dir)!r}, f'checker_{{team}}.json').write_text("
                "json.dumps({'tag': tag, 'model': model}), encoding='utf-8')\n"
                "print('DECISION: APPROVE')\n",
                encoding="utf-8",
            )
            py_q = shlex.quote(sys.executable)
            m_q = shlex.quote(str(maker_script))
            c_q = shlex.quote(str(checker_script))

            res = _run_cli(
                repo,
                "teams",
                "run",
                "--maker-cmd",
                f"{py_q} {m_q} global_maker {{model}}",
                "--team-maker-cmd",
                f"core={py_q} {m_q} core_maker {{model}}",
                "--checker-cmd",
                f"{py_q} {c_q} global_checker {{model}}",
                "--team-checker-cmd",
                f"ui={py_q} {c_q} ui_checker {{model}}",
                "--json",
            )
            self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")

            core_m = json.loads((log_dir / "maker_core.json").read_text(encoding="utf-8"))
            ui_m = json.loads((log_dir / "maker_ui.json").read_text(encoding="utf-8"))
            core_c = json.loads((log_dir / "checker_core.json").read_text(encoding="utf-8"))
            ui_c = json.loads((log_dir / "checker_ui.json").read_text(encoding="utf-8"))

            self.assertEqual(core_m, {"tag": "core_maker", "model": "gemini-4-hydrogen-medium"})
            self.assertEqual(ui_m, {"tag": "global_maker", "model": "gpt-5.4"})
            self.assertEqual(core_c, {"tag": "global_checker", "model": "claude-sonnet-5-5"})
            self.assertEqual(ui_c, {"tag": "ui_checker", "model": "claude-opus-5-5"})

    def test_teams_run_without_global_cmds_when_all_teams_have_team_cmds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_teams_repo(repo, declare_models=True)
            maker_script = Path(tmp) / "maker.py"
            checker_script = Path(tmp) / "checker.py"
            maker_script.write_text(
                "import sys\n"
                "from pathlib import Path\n"
                "team = sys.argv[1]\n"
                "Path('src', team, 'done.py').write_text('OK = True\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            checker_script.write_text("print('DECISION: APPROVE')\n", encoding="utf-8")
            py_q = shlex.quote(sys.executable)
            m_q = shlex.quote(str(maker_script))
            c_q = shlex.quote(str(checker_script))

            res = _run_cli(
                repo,
                "teams",
                "run",
                "--team-maker-cmd",
                f"core={py_q} {m_q} core",
                "--team-maker-cmd",
                f"ui={py_q} {m_q} ui",
                "--team-checker-cmd",
                f"core={py_q} {c_q}",
                "--team-checker-cmd",
                f"ui={py_q} {c_q}",
                "--json",
            )
            self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
