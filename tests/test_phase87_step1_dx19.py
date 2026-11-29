"""DX-19: scripts/run_tests_parallel.py がテスト0件のモジュールを失敗にしないことを検証する。"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_tests_parallel

PYTHON_312_NO_TESTS_OUTPUT = (
    "\n"
    "----------------------------------------------------------------------\n"
    "Ran 0 tests in 0.000s\n"
    "\n"
    "NO TESTS RAN\n"
)


def _clean_subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


class TestDX19ZeroTestModule(unittest.TestCase):
    """Python 3.12 の exit code 5 (NO TESTS RAN) の扱いを検証する。"""

    def test_parse_unittest_output_allows_exit_code_5_no_tests_ran(self) -> None:
        tests_run, failures, errors, skipped = run_tests_parallel.parse_unittest_output(
            PYTHON_312_NO_TESTS_OUTPUT,
            returncode=5,
        )
        self.assertEqual((tests_run, failures, errors, skipped), (0, 0, 0, 0))

    def test_parse_unittest_output_treats_exit_code_5_without_no_tests_ran_as_error(self) -> None:
        tests_run, failures, errors, skipped = run_tests_parallel.parse_unittest_output(
            "Traceback (most recent call last):\nSystemExit: 5\n",
            returncode=5,
        )
        self.assertEqual((tests_run, failures, errors, skipped), (0, 0, 1, 0))

    def test_module_result_passed_for_exit_code_5_zero_tests(self) -> None:
        mod = run_tests_parallel.TestModule(
            name="test_helper_only",
            path=Path("tests/test_helper_only.py"),
            size_bytes=10,
        )
        ok_zero = run_tests_parallel.ModuleResult(
            module=mod,
            returncode=5,
            tests_run=0,
            failures=0,
            errors=0,
            skipped=0,
            elapsed_sec=0.01,
            output=PYTHON_312_NO_TESTS_OUTPUT,
        )
        self.assertTrue(ok_zero.passed)

        nonzero_tests_exit_5 = run_tests_parallel.ModuleResult(
            module=mod,
            returncode=5,
            tests_run=1,
            failures=0,
            errors=0,
            skipped=0,
            elapsed_sec=0.01,
            output="Ran 1 test in 0.001s\n",
        )
        self.assertFalse(nonzero_tests_exit_5.passed)

        err_zero = run_tests_parallel.ModuleResult(
            module=mod,
            returncode=5,
            tests_run=0,
            failures=0,
            errors=1,
            skipped=0,
            elapsed_sec=0.01,
            output="SystemExit: 5\n",
        )
        self.assertFalse(err_zero.passed)

        exit_1_zero = run_tests_parallel.ModuleResult(
            module=mod,
            returncode=1,
            tests_run=0,
            failures=0,
            errors=0,
            skipped=0,
            elapsed_sec=0.01,
            output="",
        )
        self.assertFalse(exit_1_zero.passed)

    def test_main_passes_when_zero_test_module_returns_exit_code_5(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_ok.py").write_text("import unittest\n", encoding="utf-8")
            (tests_dir / "test_empty.py").write_text("import unittest\n", encoding="utf-8")

            def fake_subprocess_run(cmd, **kwargs):
                mod_name = cmd[-1]
                if mod_name == "test_empty":
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=5,
                        stdout=PYTHON_312_NO_TESTS_OUTPUT,
                        stderr=None,
                    )
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout=".\n----------------------------------------------------------------------\nRan 1 test in 0.001s\n\nOK\n",
                    stderr=None,
                )

            buf = io.StringIO()
            with (
                mock.patch.object(
                    run_tests_parallel.subprocess, "run", side_effect=fake_subprocess_run
                ),
                contextlib.redirect_stdout(buf),
            ):
                rc = run_tests_parallel.main(["--start-dir", str(tests_dir), "--jobs", "1"])

            out = buf.getvalue()
            self.assertEqual(rc, 0, msg=out)
            self.assertIn("PASS test_empty (0 tests,", out)
            self.assertIn("2 modules, 1 tests, failures=0, errors=0", out)

    def test_main_still_fails_when_total_tests_is_zero_with_exit_code_5(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_empty.py").write_text("import unittest\n", encoding="utf-8")

            def fake_subprocess_run(cmd, **kwargs):
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=5,
                    stdout=PYTHON_312_NO_TESTS_OUTPUT,
                    stderr=None,
                )

            buf = io.StringIO()
            with (
                mock.patch.object(
                    run_tests_parallel.subprocess, "run", side_effect=fake_subprocess_run
                ),
                contextlib.redirect_stdout(buf),
            ):
                rc = run_tests_parallel.main(["--start-dir", str(tests_dir), "--jobs", "1"])

            out = buf.getvalue()
            self.assertEqual(rc, 1, msg=out)
            self.assertIn("PASS test_empty (0 tests,", out)
            self.assertIn("ERROR: No tests were executed.", out)

    def test_subprocess_with_empty_and_passing_modules_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp)
            (tests_dir / "test_ok.py").write_text(
                "import unittest\n"
                "class OkTest(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            (tests_dir / "test_helper_only.py").write_text(
                "def helper() -> int:\n"
                "    return 42\n",
                encoding="utf-8",
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "run_tests_parallel.py"),
                    "--start-dir",
                    str(tests_dir),
                    "--jobs",
                    "2",
                ],
                cwd=str(REPO_ROOT),
                env=_clean_subprocess_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout)
            self.assertIn("PASS test_helper_only (0 tests,", proc.stdout)
            self.assertIn("2 modules, 1 tests, failures=0, errors=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
