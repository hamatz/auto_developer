"""DX-18: scripts/run_tests_parallel.py の受け入れテスト。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "run_tests_parallel.py"


def _clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """テスト用サブプロセスからバイトコードキャッシュ系の環境変数を外した環境を返す。"""
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    if extra:
        env.update(extra)
    return env


def _run_parallel_script(
    args: list[str],
    *,
    env_extra: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=str(cwd or REPO_ROOT),
        env=_clean_subprocess_env(env_extra),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )


class TestRunTestsParallel(unittest.TestCase):
    """scripts/run_tests_parallel.py の動作を検証する。"""

    def test_script_exists(self) -> None:
        self.assertTrue(SCRIPT_PATH.is_file(), f"Missing script: {SCRIPT_PATH}")

    def test_discovers_same_modules_as_unittest_and_runs_in_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_alpha.py").write_text(
                "import unittest\n"
                "class AlphaTest(unittest.TestCase):\n"
                "    def test_one(self):\n"
                "        self.assertEqual(1, 1)\n"
                "    @unittest.skip('skip reason')\n"
                "    def test_skip(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            subpkg = tests_dir / "subpkg"
            subpkg.mkdir()
            (subpkg / "__init__.py").write_text("", encoding="utf-8")
            (subpkg / "test_sub.py").write_text(
                "import unittest\n"
                "class SubTest(unittest.TestCase):\n"
                "    def test_sub(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            # __init__.py がないディレクトリは unittest discover と同様に無視される
            not_pkg = tests_dir / "not_pkg"
            not_pkg.mkdir()
            (not_pkg / "test_ignored.py").write_text(
                "import unittest\n"
                "class IgnoredTest(unittest.TestCase):\n"
                "    def test_fail(self):\n"
                "        self.fail('should not run')\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "2"])
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("test_alpha", proc.stdout)
            self.assertIn("subpkg.test_sub", proc.stdout)
            self.assertNotIn("test_ignored", proc.stdout)
            self.assertIn("2 modules", proc.stdout)
            self.assertIn("3 tests", proc.stdout)
            self.assertIn("skipped=1", proc.stdout)

    def test_runs_largest_files_first_when_jobs_is_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_small.py").write_text(
                "import unittest\n"
                "class SmallTest(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            padding = "# " + ("x" * 2000) + "\n"
            (tests_dir / "test_large.py").write_text(
                padding
                + "import unittest\n"
                + "class LargeTest(unittest.TestCase):\n"
                + "    def test_ok(self):\n"
                + "        pass\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "1"])
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)
            large_pos = proc.stdout.find("test_large")
            small_pos = proc.stdout.find("test_small")
            self.assertGreaterEqual(large_pos, 0, msg=proc.stdout)
            self.assertGreaterEqual(small_pos, 0, msg=proc.stdout)
            self.assertLess(large_pos, small_pos, msg=proc.stdout)

    def test_inherits_parent_env_and_respects_env_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_env.py").write_text(
                "import os\n"
                "import sys\n"
                "import unittest\n"
                "class EnvTest(unittest.TestCase):\n"
                "    def test_env_and_sys_path(self):\n"
                "        self.assertEqual(os.environ.get('AUTO_DEV_REQUIRE_SANDBOX'), '1')\n"
                "        self.assertEqual(os.environ.get('DX18_CUSTOM_VAR'), 'ok')\n"
                "        expected_dir = os.path.realpath(os.path.dirname(__file__))\n"
                "        pythonpath_head = os.environ.get('PYTHONPATH', '').split(os.pathsep)[0]\n"
                "        self.assertEqual(os.path.realpath(pythonpath_head), expected_dir)\n"
                "        self.assertIn(expected_dir, [os.path.realpath(p) for p in sys.path])\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(
                ["--start-dir", str(tests_dir)],
                env_extra={
                    "AUTO_DEV_REQUIRE_SANDBOX": "1",
                    "DX18_CUSTOM_VAR": "ok",
                    "AUTO_DEV_TEST_JOBS": "1",
                },
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)

    def test_failure_and_import_error_return_one_and_print_full_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_ok.py").write_text(
                "import unittest\n"
                "class OkTest(unittest.TestCase):\n"
                "    def test_pass(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            (tests_dir / "test_fail.py").write_text(
                "import unittest\n"
                "class FailTest(unittest.TestCase):\n"
                "    def test_boom(self):\n"
                "        self.fail('DX18_FAILURE_MARKER')\n",
                encoding="utf-8",
            )
            (tests_dir / "test_broken.py").write_text(
                "import nonexistent_dx18_module_xyz\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "2"])
            self.assertEqual(proc.returncode, 1, msg=proc.stdout)
            self.assertIn("DX18_FAILURE_MARKER", proc.stdout)
            self.assertIn("nonexistent_dx18_module_xyz", proc.stdout)
            self.assertIn("failures=1", proc.stdout)
            self.assertIn("errors=1", proc.stdout)

    def test_zero_tests_executed_returns_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_empty.py").write_text("import unittest\n", encoding="utf-8")

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "1"])
            self.assertEqual(proc.returncode, 1, msg=proc.stdout)

    def test_invalid_jobs_returns_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_parallel_script(
                ["--start-dir", tmp],
                env_extra={"AUTO_DEV_TEST_JOBS": "not_an_int"},
            )
            self.assertEqual(proc.returncode, 1, msg=proc.stdout)

    def test_expected_failure_passes_with_zero_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_xfail.py").write_text(
                "import unittest\n"
                "class XFailTest(unittest.TestCase):\n"
                "    @unittest.expectedFailure\n"
                "    def test_expected_fail(self):\n"
                "        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "1"])
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("PASS test_xfail", proc.stdout)
            self.assertIn("failures=0, errors=0", proc.stdout)

    def test_unexpected_success_returns_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_xpass.py").write_text(
                "import unittest\n"
                "class XPassTest(unittest.TestCase):\n"
                "    @unittest.expectedFailure\n"
                "    def test_unexpected_pass(self):\n"
                "        self.assertEqual(1, 1)\n",
                encoding="utf-8",
            )

            proc = _run_parallel_script(["--start-dir", str(tests_dir), "--jobs", "1"])
            self.assertEqual(proc.returncode, 1, msg=proc.stdout)
            self.assertIn("FAIL test_xpass", proc.stdout)


if __name__ == "__main__":
    unittest.main()
