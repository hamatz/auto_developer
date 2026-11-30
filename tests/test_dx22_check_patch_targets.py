"""DX-22: scripts/check_patch_targets.py の検証テスト。"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO_ROOT / "scripts" / "check_patch_targets.py"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


def _run_checker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *args],
        cwd=_REPO_ROOT,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _write_repo_files(root: Path, files: dict[str, str]) -> None:
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


class TestDX22CheckPatchTargets(unittest.TestCase):
    """DX-22: テストの mock.patch / patch.object 差し替え先の静的検査。"""

    def test_repo_patch_targets_pass(self) -> None:
        self.assertTrue(_SCRIPT.is_file(), "scripts/check_patch_targets.py must exist")
        proc = _run_checker()
        self.assertEqual(
            proc.returncode,
            0,
            f"Expected exit 0 for repo, got {proc.returncode}:\n{proc.stdout}\n{proc.stderr}",
        )
        match = re.search(r"OK:\s*(\d+)\s+patch target\(s\)\s+checked\.", proc.stdout)
        self.assertIsNotNone(match, f"Expected OK summary in stdout:\n{proc.stdout}")
        assert match is not None
        self.assertGreaterEqual(int(match.group(1)), 1)

    def test_patch_string_not_looked_up_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/cli.py": "def main() -> int:\n    return 0\n",
                    "tests/test_sample.py": (
                        "from unittest.mock import patch\n"
                        "\n"
                        "def test_it() -> None:\n"
                        "    with patch('auto_developer.cli.missing_fn'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn(
                "PATCH_TARGET: tests/test_sample.py:4: auto_developer.cli.missing_fn: NOT_LOOKED_UP",
                proc.stdout,
            )

    def test_mock_patch_and_unittest_mock_patch_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/cli.py": "VALUE = 1\n",
                    "tests/test_variants.py": (
                        "import unittest.mock\n"
                        "from unittest import mock\n"
                        "\n"
                        "def test_variants() -> None:\n"
                        "    with mock.patch('auto_developer.cli.gone_a'):\n"
                        "        pass\n"
                        "    with unittest.mock.patch('auto_developer.cli.gone_b'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn(
                "PATCH_TARGET: tests/test_variants.py:5: auto_developer.cli.gone_a: NOT_LOOKED_UP",
                proc.stdout,
            )
            self.assertIn(
                "PATCH_TARGET: tests/test_variants.py:7: auto_developer.cli.gone_b: NOT_LOOKED_UP",
                proc.stdout,
            )

    def test_patch_object_imported_module_not_looked_up_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/cli.py": "def run() -> None:\n    pass\n",
                    "tests/test_obj.py": (
                        "from unittest import mock\n"
                        "from unittest.mock import patch\n"
                        "import auto_developer.cli as cli_mod\n"
                        "from auto_developer import cli\n"
                        "\n"
                        "def test_obj() -> None:\n"
                        "    with patch.object(cli_mod, 'unused_a'):\n"
                        "        pass\n"
                        "    with mock.patch.object(cli, 'unused_b'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn(
                "PATCH_TARGET: tests/test_obj.py:7: auto_developer.cli.unused_a: NOT_LOOKED_UP",
                proc.stdout,
            )
            self.assertIn(
                "PATCH_TARGET: tests/test_obj.py:9: auto_developer.cli.unused_b: NOT_LOOKED_UP",
                proc.stdout,
            )

    def test_module_not_found_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "tests/test_missing_mod.py": (
                        "from unittest.mock import patch\n"
                        "\n"
                        "def test_missing() -> None:\n"
                        "    with patch('auto_developer.old_module.helper'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn(
                "PATCH_TARGET: tests/test_missing_mod.py:4: auto_developer.old_module.helper: MODULE_NOT_FOUND",
                proc.stdout,
            )

    def test_nested_attribute_patch_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/cli.py": (
                        "import subprocess\n"
                        "class MyClass:\n"
                        "    def method(self) -> None:\n"
                        "        subprocess.run(['echo'])\n"
                    ),
                    "tests/test_nested.py": (
                        "from unittest.mock import patch\n"
                        "import auto_developer.cli as cli_mod\n"
                        "\n"
                        "def test_nested() -> None:\n"
                        "    with patch('auto_developer.cli.MyClass.method'):\n"
                        "        pass\n"
                        "    with patch('auto_developer.cli.subprocess.run'):\n"
                        "        pass\n"
                        "    with patch.object(cli_mod.subprocess, 'run'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 0, f"Expected exit 0:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn("OK: 0 patch target(s) checked.", proc.stdout)

    def test_defined_or_imported_only_without_load_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/other.py": "def moved_fn() -> int:\n    return 1\n",
                    "src/auto_developer/cli.py": (
                        "from auto_developer.other import moved_fn\n"
                        "\n"
                        "def defined_only() -> int:\n"
                        "    return 2\n"
                    ),
                    "tests/test_no_load.py": (
                        "from unittest.mock import patch\n"
                        "\n"
                        "def test_no_load() -> None:\n"
                        "    with patch('auto_developer.cli.moved_fn'):\n"
                        "        pass\n"
                        "    with patch('auto_developer.cli.defined_only'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 1, f"Expected exit 1:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn(
                "PATCH_TARGET: tests/test_no_load.py:4: auto_developer.cli.moved_fn: NOT_LOOKED_UP",
                proc.stdout,
            )
            self.assertIn(
                "PATCH_TARGET: tests/test_no_load.py:6: auto_developer.cli.defined_only: NOT_LOOKED_UP",
                proc.stdout,
            )

    def test_looked_up_in_module_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_repo_files(
                root,
                {
                    "src/auto_developer/__init__.py": "",
                    "src/auto_developer/cli.py": (
                        "def helper() -> int:\n"
                        "    return 42\n"
                        "\n"
                        "def entry() -> int:\n"
                        "    return helper()\n"
                    ),
                    "tests/test_ok.py": (
                        "from unittest.mock import patch\n"
                        "import auto_developer.cli as cli_mod\n"
                        "\n"
                        "def test_ok() -> None:\n"
                        "    with patch('auto_developer.cli.helper'):\n"
                        "        pass\n"
                        "    with patch.object(cli_mod, 'helper'):\n"
                        "        pass\n"
                    ),
                },
            )
            proc = _run_checker("--root", str(root))
            self.assertEqual(proc.returncode, 0, f"Expected exit 0:\n{proc.stdout}\n{proc.stderr}")
            self.assertIn("OK: 2 patch target(s) checked.", proc.stdout)


if __name__ == "__main__":
    unittest.main()
