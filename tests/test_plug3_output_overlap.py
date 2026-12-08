"""Tests for PLUG-3: build_plugin.py rejects output paths overlapping source/repo trees."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_plugin


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return env


def _create_fake_repo(base: Path) -> Path:
    repo = base / "repo"
    (repo / "plugin" / "skills" / "demo").mkdir(parents=True)
    (repo / "plugin" / "plugin.json").write_text('{"name": "auto-developer"}\n', encoding="utf-8")
    (repo / "plugin" / "skills" / "demo" / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    (repo / "src" / "auto_developer").mkdir(parents=True)
    (repo / "src" / "auto_developer" / "__init__.py").write_text(
        '__version__ = "0.1.0-test"\n',
        encoding="utf-8",
    )
    (repo / "src" / "auto_developer" / "land.py").write_text(
        'def compute_gate_sha256(_path: object = None) -> str:\n    return "deadbeef"\n',
        encoding="utf-8",
    )
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPTS_DIR / "build_plugin.py", repo / "scripts" / "build_plugin.py")
    return repo


class TestPlug3OutputOverlap(unittest.TestCase):
    def test_rejects_overlapping_paths_even_with_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "outer"
            workspace.mkdir()
            repo = _create_fake_repo(workspace)
            sentinel_plugin = repo / "plugin" / "plugin.json"
            sentinel_pkg = repo / "src" / "auto_developer" / "__init__.py"

            dangerous_targets = [
                ("plugin_exact", repo / "plugin"),
                ("plugin_child", repo / "plugin" / "sub"),
                ("pkg_exact", repo / "src" / "auto_developer"),
                ("pkg_child", repo / "src" / "auto_developer" / "sub"),
                ("src_parent", repo / "src"),
                ("repo_root", repo),
                ("repo_parent", workspace),
                ("repo_grandparent", Path(tmp)),
            ]

            for label, target in dangerous_targets:
                for force in (False, True):
                    with self.subTest(target=label, force=force):
                        payload, rc = build_plugin.build_plugin(
                            out_dir=target,
                            force=force,
                            repo_root=repo,
                        )
                        self.assertEqual(rc, 2)
                        self.assertEqual(payload, {})
                        self.assertTrue(sentinel_plugin.is_file())
                        self.assertTrue(sentinel_pkg.is_file())

    def test_rejects_symlink_and_relative_overlaps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "outer"
            workspace.mkdir()
            repo = _create_fake_repo(workspace)

            link_plugin = Path(tmp) / "link_to_plugin"
            link_pkg = Path(tmp) / "link_to_pkg"
            link_root = Path(tmp) / "link_to_root"
            link_plugin.symlink_to(repo / "plugin")
            link_pkg.symlink_to(repo / "src" / "auto_developer")
            link_root.symlink_to(repo)

            targets = [
                link_plugin,
                link_plugin / "nested",
                link_pkg,
                link_pkg / "nested",
                link_root,
                link_root / "src",
                repo / "dist" / ".." / "plugin" / "sub",
                repo / "dist" / "..",
            ]

            for target in targets:
                for force in (False, True):
                    with self.subTest(target=str(target), force=force):
                        payload, rc = build_plugin.build_plugin(
                            out_dir=target,
                            force=force,
                            repo_root=repo,
                        )
                        self.assertEqual(rc, 2)
                        self.assertEqual(payload, {})
                        self.assertTrue((repo / "plugin" / "plugin.json").is_file())
                        self.assertTrue((repo / "src" / "auto_developer" / "__init__.py").is_file())

    def test_allows_non_overlapping_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "outer"
            workspace.mkdir()
            repo = _create_fake_repo(workspace)

            safe_targets = [
                None,
                repo / "dist" / "my-plugin",
                repo / "src" / "other_dir",
                workspace / "sibling_out",
            ]
            for target in safe_targets:
                with self.subTest(target=str(target)):
                    payload, rc = build_plugin.build_plugin(
                        out_dir=target,
                        force=True,
                        repo_root=repo,
                    )
                    self.assertEqual(rc, 0)
                    dest = Path(payload["out"])
                    self.assertTrue((dest / "plugin.json").is_file())
                    self.assertTrue((dest / "lib" / "auto_developer" / "__init__.py").is_file())

    def test_cli_rejects_overlap_with_exit_code_2_and_allows_safe_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _create_fake_repo(Path(tmp))
            bad = subprocess.run(
                [sys.executable, "scripts/build_plugin.py", "--out", "plugin/sub", "--force"],
                cwd=repo,
                capture_output=True,
                text=True,
                env=_clean_env(),
                check=False,
            )
            self.assertEqual(bad.returncode, 2, bad.stderr)
            self.assertIn("plugin", bad.stderr.lower())
            self.assertTrue((repo / "plugin" / "plugin.json").is_file())

            good = subprocess.run(
                [sys.executable, "scripts/build_plugin.py", "--out", "dist/plugin"],
                cwd=repo,
                capture_output=True,
                text=True,
                env=_clean_env(),
                check=False,
            )
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertTrue((repo / "dist" / "plugin" / "plugin.json").is_file())


if __name__ == "__main__":
    unittest.main()
