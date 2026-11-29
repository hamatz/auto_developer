#!/usr/bin/env python3
"""Run unittest modules in parallel subprocesses (DX-18)."""

from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_RAN_RE = re.compile(r"^Ran (\d+) tests? in [\d.]+s$", re.MULTILINE)
_SUMMARY_STATUS_RE = re.compile(r"^(?:OK|FAILED)(?: \(([^)]+)\))?$", re.MULTILINE)
_NO_TESTS_RAN_RE = re.compile(r"^NO TESTS RAN$", re.MULTILINE)
_NO_TESTS_EXIT_CODE = 5


@dataclass(frozen=True)
class TestModule:
    """Discovered test module metadata."""

    name: str
    path: Path
    size_bytes: int


@dataclass(frozen=True)
class ModuleResult:
    """Execution result for a single test module subprocess."""

    module: TestModule
    returncode: int
    tests_run: int
    failures: int
    errors: int
    skipped: int
    elapsed_sec: float
    output: str

    @property
    def passed(self) -> bool:
        if self.failures != 0 or self.errors != 0:
            return False
        if self.returncode == 0:
            return True
        # Python 3.12+ unittest exits with 5 (NO TESTS RAN) for 0-test modules.
        return self.returncode == _NO_TESTS_EXIT_CODE and self.tests_run == 0


def discover_test_modules(start_dir: Path, pattern: str = "test_*.py") -> list[TestModule]:
    """Discover test modules matching `unittest discover` rules, sorted largest-first."""
    if not start_dir.is_dir():
        return []

    discovered: list[TestModule] = []

    def _walk(directory: Path, package_parts: tuple[str, ...]) -> None:
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if entry.is_file():
                if fnmatch.fnmatch(entry.name, pattern) and entry.stem.isidentifier():
                    mod_name = ".".join((*package_parts, entry.stem))
                    discovered.append(
                        TestModule(
                            name=mod_name,
                            path=entry,
                            size_bytes=entry.stat().st_size,
                        )
                    )
            elif (
                entry.is_dir()
                and entry.name.isidentifier()
                and (entry / "__init__.py").is_file()
            ):
                _walk(entry, (*package_parts, entry.name))

    _walk(start_dir, ())
    discovered.sort(key=lambda mod: (-mod.size_bytes, mod.name))
    return discovered


def resolve_jobs(jobs_arg: int | None) -> int:
    """Resolve parallelism from --jobs, AUTO_DEV_TEST_JOBS, or CPU count."""
    if jobs_arg is not None:
        if jobs_arg < 1:
            raise ValueError(f"--jobs must be >= 1, got {jobs_arg}")
        return jobs_arg

    env_jobs = os.environ.get("AUTO_DEV_TEST_JOBS", "").strip()
    if env_jobs:
        try:
            parsed = int(env_jobs)
        except ValueError as exc:
            raise ValueError(f"AUTO_DEV_TEST_JOBS must be an integer, got {env_jobs!r}") from exc
        if parsed < 1:
            raise ValueError(f"AUTO_DEV_TEST_JOBS must be >= 1, got {parsed}")
        return parsed

    return os.cpu_count() or 1


def parse_unittest_output(output: str, returncode: int) -> tuple[int, int, int, int]:
    """Extract (tests_run, failures, errors, skipped) from unittest output."""
    ran_matches = _RAN_RE.findall(output)
    tests_run = int(ran_matches[-1]) if ran_matches else 0

    failures = 0
    errors = 0
    skipped = 0

    status_matches = _SUMMARY_STATUS_RE.findall(output)
    if status_matches:
        details = status_matches[-1]
        for item in details.split(","):
            key, sep, raw_value = item.strip().partition("=")
            if not sep or not raw_value.isdigit():
                continue
            count = int(raw_value)
            if key == "failures":
                failures += count
            elif key == "errors":
                errors += count
            elif key == "skipped":
                skipped += count
            elif key == "unexpected successes":
                failures += count

    is_no_tests_ran = (
        returncode == _NO_TESTS_EXIT_CODE
        and tests_run == 0
        and bool(_NO_TESTS_RAN_RE.search(output))
    )
    if returncode != 0 and not is_no_tests_ran and failures == 0 and errors == 0:
        errors = 1

    return tests_run, failures, errors, skipped


def run_module(module: TestModule, start_dir: Path, cwd: Path) -> ModuleResult:
    """Run a single test module in an isolated subprocess."""
    env = os.environ.copy()
    start_dir_str = str(start_dir.resolve())
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{start_dir_str}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else start_dir_str
    )

    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", module.name],
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    elapsed_sec = time.monotonic() - t0

    output = proc.stdout or ""
    tests_run, failures, errors, skipped = parse_unittest_output(output, proc.returncode)
    return ModuleResult(
        module=module,
        returncode=proc.returncode,
        tests_run=tests_run,
        failures=failures,
        errors=errors,
        skipped=skipped,
        elapsed_sec=elapsed_sec,
        output=output,
    )


def _format_module_line(result: ModuleResult) -> str:
    status = "PASS" if result.passed else "FAIL"
    details: list[str] = [f"{result.tests_run} tests"]
    if result.failures:
        details.append(f"failures={result.failures}")
    if result.errors:
        details.append(f"errors={result.errors}")
    if result.skipped:
        details.append(f"skipped={result.skipped}")
    details.append(f"{result.elapsed_sec:.2f}s")
    return f"{status} {result.module.name} ({', '.join(details)})"


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Run unittest modules in parallel subprocesses."
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=None,
        help="Number of parallel worker processes (default: AUTO_DEV_TEST_JOBS or CPU count).",
    )
    parser.add_argument(
        "-s",
        "--start-dir",
        type=Path,
        default=REPO_ROOT / "tests",
        help="Directory to start discovery (default: tests/).",
    )
    parser.add_argument(
        "-p",
        "--pattern",
        default="test_*.py",
        help="Pattern to match test files (default: test_*.py).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for parallel test runner."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        jobs = resolve_jobs(args.jobs)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    start_dir: Path = args.start_dir
    modules = discover_test_modules(start_dir, args.pattern)
    if not modules:
        print(f"ERROR: No test modules found in {start_dir} matching {args.pattern!r}.")
        return 1

    total_t0 = time.monotonic()
    results_by_name: dict[str, ModuleResult] = {}

    if jobs == 1:
        for mod in modules:
            res = run_module(mod, start_dir=start_dir, cwd=REPO_ROOT)
            results_by_name[mod.name] = res
            print(_format_module_line(res), flush=True)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as executor:
            futures = {
                executor.submit(run_module, mod, start_dir, REPO_ROOT): mod
                for mod in modules
            }
            for future in concurrent.futures.as_completed(futures):
                res = future.result()
                results_by_name[res.module.name] = res
                print(_format_module_line(res), flush=True)

    total_elapsed = time.monotonic() - total_t0
    ordered_results = [results_by_name[mod.name] for mod in modules]
    failed_results = [res for res in ordered_results if not res.passed]

    for res in failed_results:
        print("=" * 70)
        print(f"FAIL OUTPUT: {res.module.name}")
        print("=" * 70)
        print(res.output, end="" if res.output.endswith("\n") else "\n")

    total_tests = sum(res.tests_run for res in ordered_results)
    total_failures = sum(res.failures for res in ordered_results)
    total_errors = sum(res.errors for res in ordered_results)
    total_skipped = sum(res.skipped for res in ordered_results)

    print("-" * 70)
    print(
        f"Summary: {len(ordered_results)} modules, {total_tests} tests, "
        f"failures={total_failures}, errors={total_errors}, skipped={total_skipped}, "
        f"elapsed={total_elapsed:.2f}s"
    )

    if failed_results or total_tests < 1:
        if total_tests < 1:
            print("ERROR: No tests were executed.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
