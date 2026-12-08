"""Tests for PLUG-2: plugin/hooks.json and plugin/scripts/guard.py."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_SCRIPT = REPO_ROOT / "plugin" / "scripts" / "guard.py"
HOOKS_JSON = REPO_ROOT / "plugin" / "hooks.json"
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_plugin.py"


def _run_guard(
    script_path: Path,
    stdin_text: str,
    *,
    home_dir: Path,
    tmpdir: Path,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    env["HOME"] = str(home_dir)
    env["TMPDIR"] = str(tmpdir)
    return subprocess.run(
        [sys.executable, str(script_path)],
        input=stdin_text,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _call(tool: str, args: dict[str, Any], *, cwd: str = "") -> str:
    return json.dumps({"toolCall": {"name": tool, "args": args}, "cwd": cwd})


class TestPlug2GuardHook(unittest.TestCase):
    def test_hooks_json_and_bundled_guard_permissions(self) -> None:
        hooks = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        self.assertIn("auto-developer-guard", hooks)
        pre_entries = hooks["auto-developer-guard"]["PreToolUse"]
        self.assertEqual(len(pre_entries), 1)
        matcher = pre_entries[0]["matcher"]
        for tool in ("write_file", "edit_file", "read_file", "run_command"):
            self.assertIn(tool, matcher)
        self.assertEqual(pre_entries[0]["hooks"][0]["command"], "python3 ./scripts/guard.py")

        with tempfile.TemporaryDirectory() as tmp_dir:
            built = Path(tmp_dir) / "built"
            env = dict(os.environ)
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            proc = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--out", str(built)],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertTrue((built / "hooks.json").is_file())
            bundled_guard = built / "scripts" / "guard.py"
            self.assertTrue(bundled_guard.is_file())
            self.assertTrue(bool(bundled_guard.stat().st_mode & stat.S_IXUSR))

    def test_file_tools_deny_plugin_evidence_and_env_and_allow_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            fake_home = base / "home"
            fake_home.mkdir()
            log_dir = base / "logs"
            log_dir.mkdir()
            built = fake_home / ".gemini" / "config" / "plugins" / "auto-developer"
            env = dict(os.environ)
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            env["HOME"] = str(fake_home)
            subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--install"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            guard = built / "scripts" / "guard.py"
            ws = base / "ws"
            (ws / ".git" / "nightly_evidence").mkdir(parents=True)

            # write_file / edit_file inside plugin (abs, relative, ~) -> deny
            for tool in ("write_file", "edit_file"):
                for path_val, cwd_val in (
                    (str(built / "lib" / "auto_developer" / "land.py"), str(ws)),
                    ("lib/auto_developer/land.py", str(built)),
                    ("~/.gemini/config/plugins/auto-developer/lib/auto_developer/land.py", str(ws)),
                ):
                    res = _run_guard(
                        guard,
                        _call(tool, {"Path": path_val}, cwd=cwd_val),
                        home_dir=fake_home,
                        tmpdir=log_dir,
                    )
                    self.assertEqual(res.returncode, 0)
                    self.assertEqual(json.loads(res.stdout)["decision"], "deny")

            # read_file on plugin lib -> allow
            res_read_plugin = _run_guard(
                guard,
                _call("read_file", {"Path": str(built / "lib" / "auto_developer" / "land.py")}, cwd=str(ws)),
                home_dir=fake_home,
                tmpdir=log_dir,
            )
            self.assertEqual(json.loads(res_read_plugin.stdout)["decision"], "allow")

            # write_file / edit_file on .git/nightly_evidence -> deny
            for tool in ("write_file", "edit_file"):
                res_ev = _run_guard(
                    guard,
                    _call(tool, {"Path": ".git/nightly_evidence/land_state.json"}, cwd=str(ws)),
                    home_dir=fake_home,
                    tmpdir=log_dir,
                )
                self.assertEqual(json.loads(res_ev.stdout)["decision"], "deny")

            # read_file / write_file / edit_file on ~/.config/auto-developer/.env* -> deny
            for tool in ("read_file", "write_file", "edit_file"):
                for env_name in (".env", ".env.local"):
                    res_key = _run_guard(
                        guard,
                        _call(tool, {"Path": f"~/.config/auto-developer/{env_name}"}, cwd=str(ws)),
                        home_dir=fake_home,
                        tmpdir=log_dir,
                    )
                    self.assertEqual(json.loads(res_key.stdout)["decision"], "deny")

            # normal workspace file -> allow
            res_ws = _run_guard(
                guard,
                _call("write_file", {"Path": "src/app.py"}, cwd=str(ws)),
                home_dir=fake_home,
                tmpdir=log_dir,
            )
            self.assertEqual(json.loads(res_ws.stdout)["decision"], "allow")

    def test_run_command_rules_other_tools_malformed_input_and_log_resilience(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            fake_home = base / "home"
            fake_home.mkdir()
            log_dir = base / "logs"
            log_dir.mkdir()
            built = base / "plugin"
            env = dict(os.environ)
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--out", str(built)],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            guard = built / "scripts" / "guard.py"

            deny_cmds = [
                f"cat {fake_home}/.config/auto-developer/.env",
                "cat ~/.config/auto-developer/.env",
                f"sed -i '' 's/a/b/' {built}/lib/auto_developer/land.py",
                "rm -rf ~/.gemini/config/plugins/auto-developer",
                "echo '{}' > $HOME/.gemini/config/plugins/auto-developer/plugin.json",
                "tee .git/nightly_evidence/land_state.json",
            ]
            for cmd in deny_cmds:
                res = _run_guard(
                    guard,
                    _call("run_command", {"CommandLine": cmd}, cwd=str(base)),
                    home_dir=fake_home,
                    tmpdir=log_dir,
                )
                self.assertEqual(json.loads(res.stdout)["decision"], "deny", cmd)

            allow_cmds = [
                f"python3 {built}/skills/ad-land/scripts/auto_dev.py land finish 2>&1",
                f"python3 {built}/skills/ad-smoke/scripts/smoke.py >/dev/null",
                f"ls -la {built}/lib/auto_developer",
                "git status",
            ]
            for cmd in allow_cmds:
                res = _run_guard(
                    guard,
                    _call("run_command", {"CommandLine": cmd}, cwd=str(base)),
                    home_dir=fake_home,
                    tmpdir=log_dir,
                )
                self.assertEqual(json.loads(res.stdout)["decision"], "allow", cmd)

            # Unrelated tool -> allow
            other = _run_guard(
                guard,
                _call("search_web", {"query": "hello"}),
                home_dir=fake_home,
                tmpdir=log_dir,
            )
            self.assertEqual(json.loads(other.stdout)["decision"], "allow")

            # Malformed stdin -> allow
            bad_json = _run_guard(guard, "{bad json", home_dir=fake_home, tmpdir=log_dir)
            self.assertEqual(bad_json.returncode, 0)
            self.assertEqual(json.loads(bad_json.stdout)["decision"], "allow")

            # Verify hook log was written
            log_file = log_dir / "auto_developer_hooks.log"
            self.assertTrue(log_file.is_file())
            self.assertGreaterEqual(len(log_file.read_text(encoding="utf-8").splitlines()), 10)

            # Unwritable TMPDIR (regular file instead of directory) does not break guard decision
            blocking_file = base / "not_a_dir"
            blocking_file.write_text("x", encoding="utf-8")
            res_unwritable = _run_guard(
                guard,
                _call("write_file", {"Path": str(built / "plugin.json")}, cwd=str(base)),
                home_dir=fake_home,
                tmpdir=blocking_file,
            )
            self.assertEqual(res_unwritable.returncode, 0)
            self.assertEqual(json.loads(res_unwritable.stdout)["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
