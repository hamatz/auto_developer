"""Acceptance and unit tests for PLUG-1: plugin tree and scripts/build_plugin.py."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from auto_developer import __version__
from auto_developer.land import compute_gate_sha256

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_plugin.py"


def _clean_env(
    *,
    pythonpath: str | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    if pythonpath is None:
        env.pop("PYTHONPATH", None)
    else:
        env["PYTHONPATH"] = pythonpath
    if extra:
        env.update(extra)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=True,
    )


class TestPlug1BuildPlugin(unittest.TestCase):
    def test_build_to_out_bundles_lib_updates_manifest_and_sets_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "built_plugin"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(BUILD_SCRIPT),
                    "--name",
                    "auto-dev-test",
                    "--out",
                    str(out_dir),
                ],
                cwd=REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            info = json.loads(proc.stdout)
            self.assertEqual(info["name"], "auto-dev-test")
            self.assertEqual(info["version"], __version__)
            self.assertEqual(info["out"], str(out_dir.resolve()))
            self.assertEqual(
                info["gate_sha256"],
                compute_gate_sha256(out_dir / "lib" / "auto_developer"),
            )
            self.assertGreater(info["files"], 10)
            self.assertNotIn("moved_old_to", info)

            manifest = json.loads((out_dir / "plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], "auto-dev-test")
            self.assertEqual(manifest["version"], __version__)
            self.assertTrue((out_dir / "README.md").is_file())
            self.assertTrue((out_dir / "skills" / "ad-land" / "SKILL.md").is_file())
            self.assertTrue((out_dir / "skills" / "ad-smoke" / "SKILL.md").is_file())

            for script_rel in (
                "skills/ad-land/scripts/auto_dev.py",
                "skills/ad-smoke/scripts/smoke.py",
            ):
                script_path = out_dir / script_rel
                self.assertTrue(script_path.is_file())
                mode = script_path.stat().st_mode
                self.assertTrue(bool(mode & stat.S_IXUSR), f"{script_rel} must be executable")

            # Existing output without --force exits 1; with --force replaces cleanly
            no_force = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--out", str(out_dir)],
                cwd=REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(no_force.returncode, 1)

            with_force = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--out", str(out_dir), "--force"],
                cwd=REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(with_force.returncode, 0, with_force.stderr)

    def test_build_excludes_caches_and_rejects_invalid_args(self) -> None:
        from scripts.build_plugin import build_plugin

        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            fake_repo = base / "repo"
            shutil.copytree(REPO_ROOT / "plugin", fake_repo / "plugin")
            shutil.copytree(REPO_ROOT / "src" / "auto_developer", fake_repo / "src" / "auto_developer")
            # Inject cache/junk files into both plugin/ and src/auto_developer/
            (fake_repo / "plugin" / ".DS_Store").write_bytes(b"junk")
            (fake_repo / "plugin" / "skills" / "ad-land" / "scripts" / "__pycache__").mkdir(
                parents=True, exist_ok=True
            )
            (
                fake_repo / "plugin" / "skills" / "ad-land" / "scripts" / "__pycache__" / "a.pyc"
            ).write_bytes(b"pyc")
            (fake_repo / "src" / "auto_developer" / ".DS_Store").write_bytes(b"junk")

            out_dir = base / "out"
            payload, rc = build_plugin(out_dir=out_dir, repo_root=fake_repo)
            self.assertEqual(rc, 0)
            self.assertGreater(payload["files"], 0)
            self.assertFalse(list(out_dir.rglob("__pycache__")))
            self.assertFalse(list(out_dir.rglob(".DS_Store")))
            self.assertFalse(list(out_dir.rglob("*.pyc")))

        for bad_args in (
            ["--name", "bad/name"],
            ["--name", ""],
            ["--install", "--out", "/tmp/somewhere"],
        ):
            proc = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), *bad_args],
                cwd=REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2, bad_args)

    def test_install_uses_home_plugins_dir_and_moves_old_outside_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            fake_home = Path(tmp_dir) / "home"
            fake_home.mkdir()
            env = _clean_env(extra={"HOME": str(fake_home)})

            first = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--install"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            info1 = json.loads(first.stdout)
            expected_dest = (fake_home / ".gemini" / "config" / "plugins" / "auto-developer").resolve()
            self.assertEqual(info1["out"], str(expected_dest))
            self.assertNotIn("moved_old_to", info1)
            self.assertTrue(expected_dest.is_dir())

            second = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--install"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            info2 = json.loads(second.stdout)
            self.assertEqual(info2["out"], str(expected_dest))
            moved = Path(info2["moved_old_to"])
            self.assertTrue(moved.is_dir())
            self.assertEqual(moved.parent, (fake_home / ".gemini").resolve())
            self.assertTrue(moved.name.startswith("auto-developer.old."))
            self.assertEqual(
                [p.name for p in (fake_home / ".gemini" / "config" / "plugins").iterdir()],
                ["auto-developer"],
            )

    def test_bundled_auto_dev_runs_without_installed_package_using_bundled_lib(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            built = base / "plugin"
            build_proc = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--out", str(built)],
                cwd=REPO_ROOT,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(build_proc.returncode, 0)

            # Mutate bundled __init__.py benignly so bundled gate_sha256 != repo src gate_sha256
            bundled_init = built / "lib" / "auto_developer" / "__init__.py"
            bundled_init.write_text(
                bundled_init.read_text(encoding="utf-8") + "\n# bundled marker\n",
                encoding="utf-8",
            )
            bundled_gate_sha = compute_gate_sha256(built / "lib" / "auto_developer")
            self.assertNotEqual(bundled_gate_sha, compute_gate_sha256())

            ws = base / "ws"
            ws.mkdir()
            _git(ws, "init", "-b", "main")
            _git(ws, "config", "user.name", "Tester")
            _git(ws, "config", "user.email", "tester@example.com")
            (ws / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (ws / "PLAN.md").write_text("# PLAN\n\n## ステップ\n- [ ] 1. Step one\n", encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "init")

            auto_dev_py = built / "skills" / "ad-land" / "scripts" / "auto_dev.py"
            # Run with -S (no site-packages) and no PYTHONPATH so only bundled lib/ is used
            proc = subprocess.run(
                [sys.executable, "-S", str(auto_dev_py), "land", "begin"],
                cwd=ws,
                env=_clean_env(pythonpath=None),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "BEGUN")
            self.assertEqual(payload["gate_sha256"], bundled_gate_sha)

    def test_bundled_smoke_script_reports_diagnostics_without_leaking_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            fake_home = base / "home"
            user_cfg = fake_home / ".config" / "auto-developer"
            user_cfg.mkdir(parents=True)
            secret_value = "sk-ant-secret-do-not-print"
            (user_cfg / ".env").write_text(f"ANTHROPIC_API_KEY={secret_value}\n", encoding="utf-8")

            tmpdir_for_logs = base / "tmp"
            tmpdir_for_logs.mkdir()
            (tmpdir_for_logs / "auto_developer_hooks.log").write_text(
                "2026-12-08\tPreToolUse\tread_file\tallow\t\n",
                encoding="utf-8",
            )

            env_install = _clean_env(extra={"HOME": str(fake_home), "TMPDIR": str(tmpdir_for_logs)})
            install_proc = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), "--install"],
                cwd=REPO_ROOT,
                env=env_install,
                capture_output=True,
                text=True,
                check=True,
            )
            built = Path(json.loads(install_proc.stdout)["out"])

            ws = base / "ws"
            ws.mkdir()
            _git(ws, "init", "-b", "main")
            _git(ws, "config", "user.name", "Tester")
            _git(ws, "config", "user.email", "tester@example.com")
            (ws / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
            (ws / "PLAN.md").write_text("# PLAN\n", encoding="utf-8")
            (ws / "scripts").mkdir()
            (ws / "scripts" / "verify_local.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            _git(ws, "add", ".")
            _git(ws, "commit", "-m", "init")

            smoke_py = built / "skills" / "ad-smoke" / "scripts" / "smoke.py"
            import importlib.util

            spec = importlib.util.spec_from_file_location("bundled_smoke_test", smoke_py)
            assert spec is not None and spec.loader is not None
            smoke_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(smoke_mod)

            import contextlib
            import io

            stdout_buf = io.StringIO()
            old_cwd = Path.cwd()
            clean_vars = {
                k: v
                for k, v in _clean_env(
                    extra={"HOME": str(fake_home), "TMPDIR": str(tmpdir_for_logs)}
                ).items()
                if k != "ANTHROPIC_API_KEY"
            }
            try:
                os.chdir(ws)
                with (
                    patch.dict(os.environ, clean_vars, clear=True),
                    patch(
                        "urllib.request.urlopen",
                        side_effect=urllib.error.HTTPError(
                            "https://api.anthropic.com/v1/models", 401, "Unauthorized", {}, None  # type: ignore[arg-type]
                        ),
                    ),
                    contextlib.redirect_stdout(stdout_buf),
                ):
                    rc = smoke_mod.main()
            finally:
                os.chdir(old_cwd)

            self.assertEqual(rc, 0)
            out_text = stdout_buf.getvalue()
            self.assertNotIn(secret_value, out_text)
            report = json.loads(out_text)
            self.assertTrue(report["python_ok"])
            self.assertTrue(report["bundled_auto_dev"]["importable"])
            self.assertEqual(report["bundled_auto_dev"]["version"], __version__)
            self.assertEqual(report["plugin_installed"], "global")
            self.assertTrue(report["workspace_ready"]["all_ready"])
            self.assertEqual(
                report["api_key_found_in"],
                ["user_config (~/.config/auto-developer/.env)"],
            )
            self.assertIn("HTTP 401", report["anthropic_api"])
            self.assertEqual(len(report["hook_log_last_lines"]), 1)
            self.assertEqual(_git(ws, "status", "--porcelain").stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
