"""候補テストの隔離実行（一時クローン、サンドボックスでの実行、結果の分類）。"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]
from auto_developer.guard import validate_test_ast
from auto_developer.verifier.config import RED_FIRST_FILE_TIMEOUT_SEC
from auto_developer.verifier.sandbox import (
    _SANDBOX_PROBE_CACHE,
    _count_linux_user_threads,
    _format_sandbox_unavailable_message,
    _macos_symlink_traversal_rules,
    _ProbeCacheKey,
    _run_sandbox_probe,
)
from auto_developer.verifier.trivial_red import check_trivial_red_ast


@dataclass
class RedVerificationResult:
    """再現テスト検証結果。"""

    is_reproduced: bool  # 真正な Red (アサーション失敗等) の場合のみ True
    exit_code: int
    reason: str  # GENUINE_RED, ALREADY_GREEN, SYNTAX_ERROR, IMPORT_ERROR, NO_TESTS_FOUND, TIMEOUT, EXECUTION_ERROR
    output: str = ""
    reason_detail: str = ""
    tests_run: int = 0
    failures: int = 0
    errors: int = 0
    process_limit_status: str = ""


class CommitCheckoutError(RuntimeError):
    """指定されたコミットのチェックアウトに失敗した際のエラー (Fail-Closed) (III.1)。"""


class RedTestVerifier:
    """監査役や外部から提示されたテスト候補が、現在のコードベースで確実に Red になるかを判定するハーネス。"""

    SECRET_ENV_PATTERN = re.compile(
        r"(TOKEN|SECRET|KEY|AUTH|CREDENTIAL|PASSWORD|PASS|API|PRIVATE)", re.IGNORECASE
    )
    DANGEROUS_ENV_PREFIXES = (
        "LD_",
        "DYLD_",
        "PYTHON",
        "GIT_",
    )

    def __init__(self, repo_dir: Path | None = None) -> None:
        self.repo_dir = repo_dir or Path.cwd()

    def verify_candidate_test(
        self, test_code: str, timeout_sec: int = 30, commit: str | None = None
    ) -> RedVerificationResult:
        """テストコード文字列を検証する。"""
        # 1. 構文チェック (SyntaxError の即時検出)
        try:
            tree = ast.parse(test_code)
        except SyntaxError as e:
            return RedVerificationResult(
                is_reproduced=False,
                exit_code=1,
                reason="SYNTAX_ERROR",
                output=str(e),
                reason_detail=f"SyntaxError: {e}",
            )

        # 2. トップレベル AST 検査 (モンキーパッチ・実行文の遮断)
        if not validate_test_ast(tree):
            return RedVerificationResult(
                is_reproduced=False,
                exit_code=1,
                reason="TOP_LEVEL_EXEC_FORBIDDEN",
                output="Top-level executable statements, monkeypatching, or forbidden module hooks detected in candidate test.",
                reason_detail="Candidate test contains top-level executable statements or forbidden hooks (AST validation failed).",
            )

        # 3. テストケースの存在確認
        has_test_class = any(
            isinstance(node, ast.ClassDef)
            and any(
                (isinstance(base, ast.Name) and "TestCase" in base.id)
                or (isinstance(base, ast.Attribute) and base.attr == "TestCase")
                for base in node.bases
            )
            for node in ast.walk(tree)
        )
        has_test_func = any(
            isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
            for node in ast.walk(tree)
        )
        if not (has_test_class or has_test_func):
            return RedVerificationResult(
                is_reproduced=False,
                exit_code=0,
                reason="NO_TESTS_FOUND",
                output="No TestCase classes or test_* functions found in candidate code.",
                reason_detail="No tests found",
            )

        # 3. 独立した一時クローン環境を作成して実行 (Physical Clone Isolation)
        with tempfile.TemporaryDirectory() as tmpdir:
            clone_path = Path(tmpdir) / "isolated_repo"
            try:
                self._create_isolated_clone(clone_path, commit=commit)
            except CommitCheckoutError as e:
                return RedVerificationResult(
                    is_reproduced=False,
                    exit_code=1,
                    reason="COMMIT_CHECKOUT_FAILED",
                    output=f"COMMIT_CHECKOUT_FAILED: {e}",
                    reason_detail=str(e),
                )
            test_file = clone_path / "test_candidate.py"
            test_file.write_text(test_code, encoding="utf-8")
            return self._execute_test(
                test_file, str(clone_path), timeout_sec, sandbox_dir=clone_path
            )

    @staticmethod
    def _is_git_repository(resolved_repo: Path) -> bool:
        """resolved_repo が Git リポジトリ（worktree を含む）の作業ツリーかどうかを git 自身に問う (SBX-10)。"""
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}
        }
        try:
            proc = subprocess.run(
                [
                    "git",
                    "-C",
                    str(resolved_repo),
                    "rev-parse",
                    "--is-inside-work-tree",
                    "--show-toplevel",
                ],
                env=clean_env,
                capture_output=True,
                text=True,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if proc.returncode != 0:
            return False
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        if len(lines) < 2 or lines[0] != "true":
            return False
        try:
            return Path(lines[1]).resolve() == resolved_repo
        except OSError:
            return False

    def _create_isolated_clone(self, target_dir: Path, commit: str | None = None) -> Path:
        """元リポジトリから隔離されたクリーンな一時クローン（作業コピー）を作成する。
        Git リポジトリの場合は git clone --local --no-hardlinks で物理コピーを作成し、
        非Gitリポジトリの場合は shutil.copytree で複製する。
        commit が指定された場合はそのコミットにチェックアウト（デタッチドHEAD）し、未コミット変更は同期しない (HHH.1)。
        commit 指定時のクローン・チェックアウト失敗時は、現行ツリーへのフォールバックを禁止して CommitCheckoutError を送出する (III.1)。
        """
        resolved_repo = self.repo_dir.resolve()
        target_dir.parent.mkdir(parents=True, exist_ok=True)

        is_git_repo = self._is_git_repository(resolved_repo)
        cloned_ok = False
        if is_git_repo:
            try:
                res = subprocess.run(
                    [
                        "git",
                        "clone",
                        "--local",
                        "--no-hardlinks",
                        str(resolved_repo),
                        str(target_dir),
                    ],
                    capture_output=True,
                    check=False,
                )
                if res.returncode == 0:
                    cloned_ok = True
                    if commit:
                        chk = subprocess.run(
                            ["git", "checkout", "--detach", commit],
                            cwd=target_dir,
                            capture_output=True,
                            check=False,
                        )
                        if chk.returncode != 0:
                            cloned_ok = False
                    else:
                        # 未コミットのファイル（ステージ済み・未追跡）も一時クローンへコピー
                        self._sync_uncommitted_files(resolved_repo, target_dir)
            except (OSError, subprocess.SubprocessError):
                cloned_ok = False
        elif commit is not None:
            raise CommitCheckoutError(
                f"Cannot check out commit '{commit}': Repository is not a git repository"
            )

        if not cloned_ok:
            if commit is not None:
                raise CommitCheckoutError(
                    f"Failed to check out requested commit '{commit}' into isolated clone"
                )
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            shutil.copytree(
                resolved_repo,
                target_dir,
                dirs_exist_ok=True,
                symlinks=False,
                ignore=shutil.ignore_patterns(".git", ".dev/bundles", "__pycache__"),
            )

        return target_dir

    def _sync_uncommitted_files(self, source_repo: Path, target_repo: Path) -> None:
        """元リポジトリの未コミットの変更・削除・名前変更・新規ファイルを一時クローンへ同期する。"""
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            res = subprocess.run(
                ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
                cwd=source_repo,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0 or not res.stdout:
                return
            tokens = [tok for tok in res.stdout.split("\0") if tok]
            paths_to_delete: list[str] = []
            paths_to_copy: list[str] = []
            idx = 0
            while idx < len(tokens):
                tok = tokens[idx]
                if len(tok) < 4:
                    idx += 1
                    continue
                xy = tok[:2]
                rel_path = tok[3:]
                if rel_path:
                    src_file = source_repo / rel_path
                    if "D" in xy and not (src_file.is_file() or src_file.is_symlink()):
                        paths_to_delete.append(rel_path)
                    else:
                        paths_to_copy.append(rel_path)
                if "R" in xy or "C" in xy:
                    if "R" in xy and idx + 1 < len(tokens) and tokens[idx + 1]:
                        paths_to_delete.append(tokens[idx + 1])
                    idx += 2
                else:
                    idx += 1

            for rel_path in paths_to_delete:
                self._remove_synced_file(target_repo, rel_path)
            for rel_path in paths_to_copy:
                src_file = source_repo / rel_path
                tgt_file = target_repo / rel_path
                if src_file.is_file() and not src_file.is_symlink():
                    tgt_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, tgt_file)

    @staticmethod
    def _remove_synced_file(target_repo: Path, rel_path: str) -> None:
        """一時クローンから削除対象ファイルを消し、空になった親ディレクトリを最上位の手前まで消す。"""
        tgt_file = target_repo / rel_path
        if tgt_file.is_file() or tgt_file.is_symlink():
            tgt_file.unlink()
        parent = tgt_file.parent
        while parent != target_repo and target_repo in parent.parents:
            try:
                if not parent.is_dir() or any(parent.iterdir()):
                    break
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    def verify_candidate_test_file(
        self, test_file_path: Path, timeout_sec: int = 30
    ) -> RedVerificationResult:
        """ファイルパスからテストコードを読み出して検証する。"""
        if not test_file_path.exists():
            return RedVerificationResult(
                is_reproduced=False,
                exit_code=1,
                reason="EXECUTION_ERROR",
                output=f"Test file not found: {test_file_path}",
                reason_detail=f"File not found: {test_file_path}",
            )
        code = test_file_path.read_text(encoding="utf-8")
        return self.verify_candidate_test(code, timeout_sec=timeout_sec)

    _RED_FIRST_CLONE_RUNNER_CODE = """
import json
import sys
import traceback
import unittest

start_dir = sys.argv[1]
module_name = sys.argv[2]
sys.path.insert(0, start_dir)

loader = unittest.defaultTestLoader
try:
    suite = loader.loadTestsFromName(module_name)
except BaseException as e:
    data = {
        "tests_run": 1,
        "failures": [],
        "errors": [
            {
                "test": "loader",
                "err": traceback.format_exc(),
                "exc_type": type(e).__name__,
            }
        ],
        "skipped": 0,
    }
    print("===AUTO_DEV_TEST_RESULT===")
    print(json.dumps(data))
    sys.exit(1)

result = unittest.TestResult()
suite.run(result)

data = {
    "tests_run": result.testsRun,
    "failures": [{"test": str(test), "err": err} for test, err in result.failures],
    "errors": [{"test": str(test), "err": err} for test, err in result.errors],
    "skipped": len(result.skipped),
}
print("===AUTO_DEV_TEST_RESULT===")
print(json.dumps(data))
sys.exit(0 if (result.testsRun > 0 and len(result.failures) == 0 and len(result.errors) == 0) else 1)
"""

    def verify_red_first_test(
        self,
        rel_path: str,
        test_code: str,
        timeout_sec: int = RED_FIRST_FILE_TIMEOUT_SEC,
        commit: str | None = None,
    ) -> RedVerificationResult:
        """GATE-20: 変更されたテストファイルを一時クローンの中で検証スクリプトと同じ環境で実行する。"""
        try:
            ast.parse(test_code)
        except SyntaxError as e:
            return RedVerificationResult(
                is_reproduced=False,
                exit_code=1,
                reason="SYNTAX_ERROR",
                output=str(e),
                reason_detail=f"SyntaxError: {e}",
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            clone_path = Path(tmpdir) / "isolated_repo"
            try:
                self._create_isolated_clone(clone_path, commit=commit)
            except CommitCheckoutError as e:
                return RedVerificationResult(
                    is_reproduced=False,
                    exit_code=1,
                    reason="COMMIT_CHECKOUT_FAILED",
                    output=f"COMMIT_CHECKOUT_FAILED: {e}",
                    reason_detail=str(e),
                )

            clone_resolved = clone_path.resolve()
            test_file = clone_resolved / rel_path
            if commit is not None or not test_file.exists():
                test_file.parent.mkdir(parents=True, exist_ok=True)
                test_file.write_text(test_code, encoding="utf-8")

            env = dict(os.environ)
            src_path = str(clone_resolved / "src")
            repo_path = str(clone_resolved)
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                f"{src_path}{os.pathsep}{repo_path}{os.pathsep}{existing_pp}"
                if existing_pp
                else f"{src_path}{os.pathsep}{repo_path}"
            )

            pkg_parts = [test_file.stem]
            cur = test_file.parent
            while (
                cur != clone_resolved
                and cur != cur.parent
                and (cur / "__init__.py").is_file()
            ):
                pkg_parts.append(cur.name)
                cur = cur.parent
            start_dir = cur
            module_name = ".".join(reversed(pkg_parts))

            cmd = [
                sys.executable,
                "-c",
                self._RED_FIRST_CLONE_RUNNER_CODE,
                str(start_dir),
                module_name,
            ]

            before_snapshot = self._capture_repo_snapshot()
            pgid: int | None = None
            stdout = ""
            stderr = ""
            returncode = 1
            timed_out = False
            timeout_err = ""
            execution_err = ""

            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=clone_resolved,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=bool(os.name == "posix"),
                )
                pgid = proc.pid
                try:
                    stdout, stderr = proc.communicate(timeout=timeout_sec)
                except subprocess.TimeoutExpired as e:
                    timed_out = True
                    timeout_err = str(e)
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                    with contextlib.suppress(Exception):
                        stdout, stderr = proc.communicate(timeout=5)
                except Exception as e:  # noqa: BLE001
                    execution_err = str(e)
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                finally:
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                returncode = proc.returncode if proc.returncode is not None else 1
            except Exception as e:  # noqa: BLE001
                execution_err = str(e)

            after_snapshot = self._capture_repo_snapshot()
            tampered_changes = self._compare_repo_snapshots_with_changes(before_snapshot, after_snapshot)
            if tampered_changes:
                tampered_paths = [path for path, _kind in tampered_changes]
                formatted_changes = [f"{path} ({kind})" for path, kind in tampered_changes]
                return RedVerificationResult(
                    is_reproduced=False,
                    exit_code=1,
                    reason="REPO_MODIFIED",
                    output=f"Original repository was modified during Red-First check. Modified paths: {tampered_paths}",
                    reason_detail=f"Original repository was modified during Red-First check: {', '.join(formatted_changes)}",
                )

            if timed_out:
                return RedVerificationResult(
                    is_reproduced=False,
                    exit_code=124,
                    reason="TIMEOUT",
                    output=timeout_err,
                    reason_detail=f"Test timed out after {timeout_sec}s",
                )

            if execution_err:
                return RedVerificationResult(
                    is_reproduced=False,
                    exit_code=1,
                    reason="EXECUTION_ERROR",
                    output=execution_err,
                    reason_detail=execution_err,
                )

            output = (stdout + "\n" + stderr).strip()
            marker = "===AUTO_DEV_TEST_RESULT==="
            parsed_result: dict[str, Any] | None = None
            if marker in stdout:
                try:
                    json_part = stdout.split(marker, 1)[1].strip()
                    parsed_result = json.loads(json_part)
                except (json.JSONDecodeError, IndexError, ValueError):
                    parsed_result = None

            if parsed_result is not None:
                tests_run: int = parsed_result.get("tests_run", 0)
                failures: list[dict[str, str]] = parsed_result.get("failures", [])
                errors: list[dict[str, str]] = parsed_result.get("errors", [])
                skipped_count: int = int(parsed_result.get("skipped", 0))

                if tests_run == 0 or returncode == 5:
                    return RedVerificationResult(
                        is_reproduced=False,
                        exit_code=returncode,
                        reason="NO_TESTS_RAN",
                        output=output,
                        reason_detail="No test methods were executed during unittest run (ran_count=0).",
                        tests_run=0,
                        failures=len(failures),
                        errors=len(errors),
                    )

                if len(failures) == 0 and len(errors) == 0:
                    if skipped_count >= tests_run:
                        return RedVerificationResult(
                            is_reproduced=False,
                            exit_code=returncode,
                            reason="ALL_SKIPPED",
                            output=output,
                            reason_detail="All executed tests were skipped (skipped == tests_run).",
                            tests_run=tests_run,
                            failures=0,
                            errors=0,
                        )
                    return RedVerificationResult(
                        is_reproduced=False,
                        exit_code=0,
                        reason="ALREADY_GREEN",
                        output=output,
                        reason_detail="Candidate test passed without failures.",
                        tests_run=tests_run,
                        failures=0,
                        errors=0,
                    )

                if len(errors) > 0:
                    err_text = " ".join(e.get("err", "") for e in errors)
                    is_loader_error = all(
                        isinstance(e, dict) and e.get("test") == "loader"
                        for e in errors
                    )
                    if is_loader_error:
                        is_import_err = any(
                            e.get("exc_type") in ("ImportError", "ModuleNotFoundError")
                            for e in errors
                            if isinstance(e, dict)
                        )
                    else:
                        is_import_err = (
                            "ImportError" in err_text
                            or "ModuleNotFoundError" in err_text
                            or any("_FailedTest" in str(e) for e in errors)
                        )
                    if is_import_err:
                        return RedVerificationResult(
                            is_reproduced=False,
                            exit_code=returncode,
                            reason="IMPORT_ERROR",
                            output=output,
                            reason_detail="Test failed due to ImportError / ModuleNotFoundError.",
                            tests_run=tests_run,
                            failures=len(failures),
                            errors=len(errors),
                        )
                    if not is_loader_error and ("in setUp" in err_text or "in tearDown" in err_text):
                        return RedVerificationResult(
                            is_reproduced=False,
                            exit_code=returncode,
                            reason="SETUP_ERROR",
                            output=output,
                            reason_detail="Test failure occurred during setUp/tearDown rather than test body assertion.",
                            tests_run=tests_run,
                            failures=len(failures),
                            errors=len(errors),
                        )
                    exc_types = [
                        str(e["exc_type"])
                        for e in errors
                        if isinstance(e, dict) and e.get("exc_type")
                    ]
                    if not exc_types:
                        for err_entry in errors:
                            if not isinstance(err_entry, dict):
                                continue
                            lines = [
                                ln.strip()
                                for ln in str(err_entry.get("err", "")).splitlines()
                                if ln.strip()
                            ]
                            if lines:
                                head = lines[-1].split(":", 1)[0].strip()
                                if head:
                                    exc_types.append(head)
                    detail = (
                        f"Test exited with error/exception ({', '.join(dict.fromkeys(exc_types))}) without an assertion failure."
                        if exc_types
                        else "Test exited with error/exception without an assertion failure."
                    )
                    return RedVerificationResult(
                        is_reproduced=False,
                        exit_code=returncode,
                        reason="UNHANDLED_EXCEPTION",
                        output=output,
                        reason_detail=detail,
                        tests_run=tests_run,
                        failures=len(failures),
                        errors=len(errors),
                    )

                return RedVerificationResult(
                    is_reproduced=True,
                    exit_code=returncode,
                    reason="GENUINE_RED",
                    output=output,
                    reason_detail="Candidate test failed with assertion failure (Genuine Red).",
                    tests_run=tests_run,
                    failures=len(failures),
                    errors=len(errors),
                )

            return RedVerificationResult(
                is_reproduced=False,
                exit_code=returncode,
                reason="EXECUTION_ERROR",
                output=output,
                reason_detail=f"Failed to parse structured test result (exit_code={returncode}).",
            )

    RUNNER_CODE = """
import json
import os
import sys
import unittest
from pathlib import Path

search_dir = sys.argv[1]
pattern = sys.argv[2]
protected_repo = sys.argv[3] if len(sys.argv) > 3 else ""
tracer_root = sys.argv[4] if len(sys.argv) > 4 else search_dir

if protected_repo:
    try:
        resolved_protected = str(Path(protected_repo).resolve())
    except Exception:
        resolved_protected = protected_repo

    def _security_audit_hook(event, args):
        # 1. chmod / chown
        if event in ("os.chmod", "os.chown"):
            if args and args[0]:
                try:
                    p = str(Path(args[0]).resolve())
                except Exception:
                    p = str(args[0])
                if p == resolved_protected or p.startswith(resolved_protected + os.sep):
                    raise PermissionError(f"Security audit hook: '{event}' on protected repo '{p}' is forbidden.")
        # 2. write open
        elif event == "open":
            if args and len(args) >= 2:
                path_arg, mode_arg = args[0], args[1]
                flags_arg = args[2] if len(args) > 2 else None
                is_write = (mode_arg and any(m in mode_arg for m in ("w", "a", "x", "+"))) or (
                    flags_arg is not None and bool(flags_arg & (os.O_WRONLY | os.O_RDWR))
                )
                if is_write and path_arg:
                    try:
                        p = str(Path(path_arg).resolve())
                    except Exception:
                        p = str(path_arg)
                    if p == resolved_protected or p.startswith(resolved_protected + os.sep):
                        raise PermissionError(f"Security audit hook: write to protected repo '{p}' is forbidden.")
        # 3. delete / rename / mkdir
        elif event in ("os.remove", "os.unlink", "os.rmdir", "os.mkdir"):
            if args and args[0]:
                try:
                    p = str(Path(args[0]).resolve())
                except Exception:
                    p = str(args[0])
                if p == resolved_protected or p.startswith(resolved_protected + os.sep):
                    raise PermissionError(f"Security audit hook: '{event}' on protected repo '{p}' is forbidden.")
        elif event == "os.rename":
            for arg in args[:2]:
                if arg:
                    try:
                        p = str(Path(arg).resolve())
                    except Exception:
                        p = str(arg)
                    if p == resolved_protected or p.startswith(resolved_protected + os.sep):
                        raise PermissionError(f"Security audit hook: 'os.rename' involving protected repo '{p}' is forbidden.")

    sys.addaudithook(_security_audit_hook)

print("===AUTO_DEV_RUNNER_STARTED===", flush=True)

loader = unittest.defaultTestLoader
try:
    suite = loader.discover(start_dir=search_dir, pattern=pattern)
except Exception as e:
    data = {
        "tests_run": 0,
        "failures": [],
        "errors": [{"test": "loader", "err": str(e)}],
    }
    print("===AUTO_DEV_TEST_RESULT===")
    print(json.dumps(data))
    sys.exit(1)

result = unittest.TestResult()

executed_product_code = False
try:
    resolved_search = str(Path(tracer_root).resolve())
except Exception:
    resolved_search = tracer_root

def _product_code_tracer(frame, event, arg):
    global executed_product_code
    if event == "call":
        fn = frame.f_code.co_filename
        if fn and fn.startswith(resolved_search):
            try:
                rel = os.path.relpath(fn, resolved_search)
                parts = Path(rel).parts
                name = Path(rel).name
                is_test_file = name.startswith("test_") or name.endswith("_test.py") or "tests" in parts
                if not is_test_file:
                    executed_product_code = True
            except Exception:
                pass
    return _product_code_tracer

sys.settrace(_product_code_tracer)
try:
    suite.run(result)
finally:
    sys.settrace(None)

data = {
    "tests_run": result.testsRun,
    "failures": [{"test": str(test), "err": err} for test, err in result.failures],
    "errors": [{"test": str(test), "err": err} for test, err in result.errors],
    "executed_product_code": executed_product_code,
}
print("===AUTO_DEV_TEST_RESULT===")
print(json.dumps(data))
sys.exit(0 if (result.testsRun > 0 and len(result.failures) == 0 and len(result.errors) == 0) else 1)
"""

    @contextlib.contextmanager
    def _lockdown_repo(self, repo_dir: Path) -> Iterator[None]:
        """候補テスト実行中、対象リポジトリ配下の全ファイルおよびディレクトリから
        書き込み権限を一時的に剥奪（a-w）して OS 権限レベルで読取専用化し、
        さらに macOS では User Immutable Flag (chflags uchg) を設定して、
        テスト終了後に元のパーミッションおよびフラグを確実に復元する。
        """
        original_modes: list[tuple[Path, int]] = []
        resolved_repo = repo_dir.resolve()
        write_mask = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
        has_chflags = sys.platform == "darwin" and shutil.which("chflags") is not None

        items: list[tuple[Path, int, bool]] = []
        try:
            if resolved_repo.exists():
                for root, dirs, files in os.walk(resolved_repo):
                    root_path = Path(root)
                    for f in files:
                        p = root_path / f
                        try:
                            st = p.lstat()
                            if not stat.S_ISLNK(st.st_mode):
                                items.append((p, st.st_mode, False))
                        except OSError:
                            pass
                    for d in dirs:
                        p = root_path / d
                        try:
                            st = p.lstat()
                            if not stat.S_ISLNK(st.st_mode):
                                items.append((p, st.st_mode, True))
                        except OSError:
                            pass
                try:
                    st_repo = resolved_repo.lstat()
                    items.append((resolved_repo, st_repo.st_mode, True))
                except OSError:
                    pass

                # ファイルの書き込み権限を先に剥奪
                for p, mode, is_dir in items:
                    if not is_dir:
                        try:
                            p.chmod(mode & ~write_mask)
                            original_modes.append((p, mode))
                        except OSError:
                            pass

                # ディレクトリの書き込み権限を剥奪 (読取・実行権は維持)
                for p, mode, is_dir in items:
                    if is_dir:
                        try:
                            p.chmod(mode & ~write_mask)
                            original_modes.append((p, mode))
                        except OSError:
                            pass

                # macOS の場合、カーネルレベルで chmod 権限復元を物理阻止する uchg フラグを設定
                if has_chflags:
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        subprocess.run(
                            ["chflags", "-R", "uchg", str(resolved_repo)],
                            capture_output=True,
                            check=False,
                        )

            yield

        finally:
            # macOS の uchg フラグを解除
            if has_chflags:
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    subprocess.run(
                        ["chflags", "-R", "nouchg", str(resolved_repo)],
                        capture_output=True,
                        check=False,
                    )

            # 復元: ディレクトリ (親) から先に元の書き込み権限を復元
            for p, mode in reversed(original_modes):
                try:
                    if p.exists() and p.is_dir():
                        p.chmod(mode)
                except OSError:
                    pass
            # 次にファイルのパーミッションを復元
            for p, mode in original_modes:
                try:
                    if p.exists() and not p.is_dir():
                        p.chmod(mode)
                except OSError:
                    pass

    def _compute_nproc_limit(self, margin: int = 50) -> tuple[tuple[int, int] | None, str]:
        """現在のユーザープロセス/スレッド数に基づいて RLIMIT_NPROC の (soft, hard) 上限を計算する (JJJ.3, SBX-6)。

        RLIMIT_NPROC はプロセス単位ではなくユーザー(UID)全体の上限であり、Linux ではスレッド（タスク）
        単位で数えられるため、Linux ではスレッド総数 + マージンで設定する。取得に失敗した場合は制限を設定せずステータスを返す。
        """
        if not hasattr(resource, "RLIMIT_NPROC") or os.name != "posix":
            return None, "unsupported"

        try:
            _cur_soft, cur_hard = resource.getrlimit(resource.RLIMIT_NPROC)
            cur_count: int | None = None
            if sys.platform.startswith("linux"):
                cur_count = _count_linux_user_threads(os.getuid())
            if cur_count is None:
                ps_cmd: list[str]
                if sys.platform.startswith("linux"):
                    ps_cmd = ["ps", "-L", "-u", str(os.getuid()), "-o", "lwp="]
                else:
                    ps_cmd = ["ps", "-u", str(os.getuid()), "-o", "pid="]
                res = subprocess.run(
                    ps_cmd,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode != 0:
                    return None, f"ps_failed(code={res.returncode})"
                lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
                cur_count = len(lines)
            target = cur_count + margin
            if cur_hard != resource.RLIM_INFINITY and target > cur_hard:
                target = cur_hard
            return (target, cur_hard), f"applied: limit={target} (cur_count={cur_count}, margin={margin})"
        except Exception as e:  # noqa: BLE001
            return None, f"error: {e}"

    def _apply_resource_limits(
        self,
        timeout_sec: int,
        nproc_limits: tuple[int, int] | None = None,
    ) -> None:
        """Apply OS-level execution resource boundaries to child process (POSIX)."""
        with contextlib.suppress(Exception):
            # 1. ファイル出力上限 (巨大ファイル作成によるディスク浪費・DoS防止: 10MB)
            if hasattr(resource, "RLIMIT_FSIZE"):
                max_fsize = 10 * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_FSIZE, (max_fsize, max_fsize))

            # 2. 仮想メモリ上限 (過剰メモリ消費・OOM爆弾の防止: 1GB)
            if hasattr(resource, "RLIMIT_AS"):
                max_as = 1024 * 1024 * 1024
                with contextlib.suppress(ValueError, OSError):
                    resource.setrlimit(resource.RLIMIT_AS, (max_as, max_as))

            # 3. CPU 時間上限 (タイムアウト + マージン)
            if hasattr(resource, "RLIMIT_CPU"):
                cpu_limit = max(1, timeout_sec + 5)
                with contextlib.suppress(ValueError, OSError):
                    resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))

            # 4. プロセス生成数上限 (RLIMIT_NPROC: 動的計算された上限を設定) (JJJ.3)
            if nproc_limits and hasattr(resource, "RLIMIT_NPROC"):
                with contextlib.suppress(ValueError, OSError):
                    resource.setrlimit(resource.RLIMIT_NPROC, nproc_limits)

    def _probe_sandbox_backend(
        self,
        timeout_sec: int = 30,
        nproc_limits: tuple[int, int] | None = None,
    ) -> tuple[str | None, str]:
        """利用可能な OS サンドボックス機構を最小コマンドの実働で確認し、渡した値の組ごとに結果をキャッシュする (SBX-3, SBX-6)。"""
        cache_key: _ProbeCacheKey = (sys.platform, timeout_sec, nproc_limits)
        cached = _SANDBOX_PROBE_CACHE.get(cache_key)
        if cached is not None:
            return cached

        preexec: Callable[[], None] | None = (
            (lambda: self._apply_resource_limits(timeout_sec, nproc_limits))
            if os.name == "posix"
            else None
        )

        res: tuple[str | None, str]
        if sys.platform == "darwin":
            if not shutil.which("sandbox-exec"):
                res = (
                    None,
                    _format_sandbox_unavailable_message(sys.platform, binary_missing=True),
                )
            else:
                ok, err = _run_sandbox_probe(
                    ["sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", "true"],
                    timeout_sec=timeout_sec,
                    preexec_fn=preexec,
                )
                res = (
                    ("sandbox-exec", "")
                    if ok
                    else (None, _format_sandbox_unavailable_message(sys.platform, probe_error=err))
                )
        elif sys.platform.startswith("linux"):
            if not shutil.which("bwrap"):
                res = (
                    None,
                    _format_sandbox_unavailable_message(sys.platform, binary_missing=True),
                )
            else:
                ok, err = _run_sandbox_probe(
                    ["bwrap", "--unshare-net", "--ro-bind", "/", "/", "true"],
                    timeout_sec=timeout_sec,
                    preexec_fn=preexec,
                )
                res = (
                    ("bwrap", "")
                    if ok
                    else (None, _format_sandbox_unavailable_message(sys.platform, probe_error=err))
                )
        else:
            res = (None, _format_sandbox_unavailable_message(sys.platform))

        _SANDBOX_PROBE_CACHE[cache_key] = res
        return res

    def _get_sandbox_backend(
        self,
        timeout_sec: int = 30,
        nproc_limits: tuple[int, int] | None = None,
    ) -> str | None:
        """利用可能な OS サンドボックス機構を検出する (macOS: sandbox-exec, Linux: bwrap)。"""
        backend, _ = self._probe_sandbox_backend(timeout_sec=timeout_sec, nproc_limits=nproc_limits)
        return backend

    def _get_sandbox_unavailable_detail(
        self,
        timeout_sec: int = 30,
        nproc_limits: tuple[int, int] | None = None,
    ) -> str:
        """SANDBOX_UNAVAILABLE 時の OS ごとの対処メッセージを返す。"""
        cache_key: _ProbeCacheKey = (sys.platform, timeout_sec, nproc_limits)
        cached = _SANDBOX_PROBE_CACHE.get(cache_key)
        if cached is not None and cached[0] is None and cached[1]:
            return cached[1]
        return _format_sandbox_unavailable_message(sys.platform)

    def _capture_repo_snapshot(self) -> dict[str, Any]:
        """元リポジトリの改ざん検知用スナップショットを取得する (JJJ.2)。"""
        resolved_repo = self.repo_dir.resolve()
        is_git = self._is_git_repository(resolved_repo)
        if is_git:
            # 1. HEAD ハッシュ
            proc_head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=resolved_repo,
                capture_output=True,
                text=True,
                check=False,
            )
            head_commit = proc_head.stdout.strip() if proc_head.returncode == 0 else ""

            # 2. ステータス (追跡・未追跡・無視ファイルすべて)
            proc_status = subprocess.run(
                ["git", "status", "--porcelain", "-z", "--ignored", "--untracked-files=all"],
                cwd=resolved_repo,
                capture_output=True,
                text=True,
                check=False,
            )
            status_text = proc_status.stdout if proc_status.returncode == 0 else ""

            # 2.1 未追跡・無視ファイルの内容ハッシュ・種別記録 (KKK.2 / Sol氏 Phase 50 P1指摘)
            untracked_hashes: dict[str, str] = {}
            st_tokens = [tok for tok in status_text.split("\0") if tok]
            st_idx = 0
            while st_idx < len(st_tokens):
                tok = st_tokens[st_idx]
                if len(tok) < 4:
                    st_idx += 1
                    continue
                xy = tok[:2]
                if xy in ("??", "!!"):
                    rel_path = tok[3:]
                    p = resolved_repo / rel_path
                    try:
                        if p.is_symlink():
                            target = os.readlink(p)
                            untracked_hashes[rel_path] = f"symlink:{target}"
                        elif p.is_file():
                            untracked_hashes[rel_path] = f"file:{hashlib.sha256(p.read_bytes()).hexdigest()}"
                        elif p.is_dir():
                            untracked_hashes[rel_path] = "dir"
                        else:
                            untracked_hashes[rel_path] = "missing"
                    except OSError as e:
                        untracked_hashes[rel_path] = f"error:{e}"
                if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
                    st_idx += 2
                else:
                    st_idx += 1

            # 3. diff ハッシュ
            diff_args = ["git", "diff", "HEAD", "--binary"] if head_commit else ["git", "diff", "--binary"]
            proc_diff = subprocess.run(
                diff_args,
                cwd=resolved_repo,
                capture_output=True,
                check=False,
            )
            diff_hash = hashlib.sha256(proc_diff.stdout).hexdigest() if proc_diff.returncode == 0 else ""

            return {
                "type": "git",
                "head": head_commit,
                "status": status_text,
                "untracked_hashes": untracked_hashes,
                "diff_hash": diff_hash,
            }

        # 非 Git リポジトリ: ファイルツリー走査
        file_hashes: dict[str, str] = {}
        for p in sorted(resolved_repo.rglob("*")):
            if p.is_file():
                rel = str(p.relative_to(resolved_repo))
                with contextlib.suppress(OSError):
                    file_hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        return {
            "type": "tree",
            "files": file_hashes,
        }

    @staticmethod
    def _parse_status_z(status_text: str) -> dict[str, str]:
        """git status --porcelain -z の出力を {path: xy} に分解する。"""
        entries: dict[str, str] = {}
        tokens = [tok for tok in status_text.split("\0") if tok]
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if len(tok) < 4:
                idx += 1
                continue
            xy = tok[:2]
            path1 = tok[3:]
            if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
                path2 = tokens[idx + 1] if idx + 1 < len(tokens) else ""
                if path1:
                    entries[path1] = xy
                if path2 and ("R" in xy):
                    entries.setdefault(path2, "D ")
                idx += 2
            else:
                if path1:
                    entries[path1] = xy
                idx += 1
        return entries

    @staticmethod
    def _classify_snapshot_path_change(
        before_xy: str | None,
        after_xy: str | None,
        before_untracked: str | None,
        after_untracked: str | None,
    ) -> str | None:
        """前後スナップショットの単一パスの状態差分から変わり方 (added/modified/deleted) を返す。"""
        if before_untracked != after_untracked:
            b_exists = before_untracked is not None and before_untracked != "missing"
            a_exists = after_untracked is not None and after_untracked != "missing"
            if not b_exists and a_exists:
                if before_xy is not None and before_xy not in ("??", "!!"):
                    return "modified"
                return "added"
            if b_exists and not a_exists:
                if after_xy is not None and after_xy not in ("??", "!!"):
                    return "modified"
                return "deleted"
            return "modified"

        if before_xy == after_xy:
            return None

        if before_xy is None and after_xy is not None:
            if after_xy in ("??", "!!") or after_xy[0] == "A":
                return "added"
            if "D" in after_xy:
                return "deleted"
            return "modified"

        if before_xy is not None and after_xy is None:
            if before_xy in ("??", "!!") or before_xy[0] == "A":
                return "deleted"
            if "D" in before_xy:
                return "added"
            return "modified"

        assert before_xy is not None and after_xy is not None
        if "D" in after_xy and "D" not in before_xy:
            return "deleted"
        return "modified"

    def _compare_repo_snapshots_with_changes(
        self, before: dict[str, Any], after: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """実行前後のスナップショットを比較し、(相対パス, added|modified|deleted) の順で返す (GATE-24)。"""
        if before.get("type") == "git" and after.get("type") == "git":
            if before == after:
                return []
            changes: dict[str, str] = {}
            if before.get("head") != after.get("head"):
                changes[".git/HEAD"] = "modified"

            b_status = self._parse_status_z(before.get("status", ""))
            a_status = self._parse_status_z(after.get("status", ""))
            b_untracked = before.get("untracked_hashes", {})
            a_untracked = after.get("untracked_hashes", {})

            all_paths = (
                set(b_status.keys())
                | set(a_status.keys())
                | set(b_untracked.keys())
                | set(a_untracked.keys())
            )
            for path in all_paths:
                kind = self._classify_snapshot_path_change(
                    b_status.get(path),
                    a_status.get(path),
                    b_untracked.get(path),
                    a_untracked.get(path),
                )
                if kind is not None:
                    changes[path] = kind

            if not changes and before.get("diff_hash") != after.get("diff_hash"):
                changes["tracked_diff_modified"] = "modified"
            return sorted(changes.items(), key=lambda item: item[0])

        if before.get("type") == "tree" and after.get("type") == "tree":
            b_files = before.get("files", {})
            a_files = after.get("files", {})
            tree_changes: list[tuple[str, str]] = []
            for k in sorted(set(b_files.keys()) | set(a_files.keys())):
                if k not in b_files:
                    tree_changes.append((k, "added"))
                elif k not in a_files:
                    tree_changes.append((k, "deleted"))
                elif b_files[k] != a_files[k]:
                    tree_changes.append((k, "modified"))
            return tree_changes

        return [("snapshot_type_mismatch", "modified")]

    def _compare_repo_snapshots(
        self, before: dict[str, Any], after: dict[str, Any]
    ) -> list[str]:
        """実行前後のスナップショットを比較し、改ざんされた相対パス一覧を返す (JJJ.2)。"""
        return [
            path
            for path, _kind in self._compare_repo_snapshots_with_changes(before, after)
        ]

    def _execute_test(
        self,
        test_file: Path,
        search_dir: str,
        timeout_sec: int,
        sandbox_dir: Path | None = None,
        tracer_root: str | None = None,
    ) -> RedVerificationResult:
        """構造化 TestResult を用いて候補テストを実行し、Red/Green/無効を判定する。
        本体リポジトリ汚染を防ぐため、実行作業ディレクトリは使い捨ての一時クローン sandbox_dir に隔離し、
        シークレット等の機密環境変数を除外サニタイズした上で、本体作業ツリーを OS 権限レベルおよび
        カーネルファイルフラグで読取専用にロックダウンして実行する。
        さらに、OS レベルのサンドボックス (macOS sandbox-exec / Linux bwrap) の内側でのみ実行し、
        外部ネットワーク接続および元リポジトリへのファイル書き込みをカーネルレベルで遮断する (JJJ.1)。
        また、プロセスグループ分離 (start_new_session=True) により子孫プロセスを一括回収する (JJJ.3)。

        【既知の制約 (Known Limitation)】:
        プロセスグループ単位での SIGKILL による一括回収（リーピング）を行うが、
        子プロセスが意図的に `setsid()` や独自プロセスグループ (`setpgid`) を呼び出して
        セッション・プロセスグループを切り離した場合、親からのプロセスグループシグナルは
        届かない。完全なプロセスツリー追跡およびプロセス隔離には、OS レベルの
        cgroup やコンテナ (PID namespace) が必要である。
        """
        nproc_limits, proc_limit_status = self._compute_nproc_limit()

        def _res(**kwargs: Any) -> RedVerificationResult:
            if "process_limit_status" not in kwargs:
                kwargs["process_limit_status"] = proc_limit_status
            return RedVerificationResult(**kwargs)

        # 0. root (UID 0) 実行検知と安全遮断 (OSパーミッション迂回の防止)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return _res(
                is_reproduced=False,
                exit_code=1,
                reason="ROOT_EXECUTION_FORBIDDEN",
                output="Running candidate tests as root (UID 0) bypasses OS permission lockdown and is forbidden.",
                reason_detail="Running candidate tests as root (UID 0) bypasses OS permission lockdown and is forbidden.",
            )

        # 0.1 OS サンドボックス基盤の確認 (Fail-Closed: サンドボックス不可時は即座に拒絶)
        backend = self._get_sandbox_backend(
            timeout_sec=timeout_sec,
            nproc_limits=nproc_limits,
        )
        if not backend:
            unavailable_msg = self._get_sandbox_unavailable_detail(
                timeout_sec=timeout_sec,
                nproc_limits=nproc_limits,
            )
            return _res(
                is_reproduced=False,
                exit_code=1,
                reason="SANDBOX_UNAVAILABLE",
                output=unavailable_msg,
                reason_detail=unavailable_msg,
            )

        # 1. 環境変数のサニタイズ（シークレット・APIキー・危険動的変数の除外）
        sanitized_env: dict[str, str] = {}
        for k, v in os.environ.items():
            if self.SECRET_ENV_PATTERN.search(k):
                continue
            if any(k.startswith(pfx) for pfx in self.DANGEROUS_ENV_PREFIXES):
                continue
            sanitized_env[k] = v

        # 2. 実行作業ディレクトリの隔離 (本体 repo_dir への書き込み防止)
        exec_cwd = sandbox_dir or Path(search_dir)
        exec_resolved = exec_cwd.resolve()
        repo_resolved = self.repo_dir.resolve()

        # PYTHONPATH は元リポジトリではなく、一時クローンのパスを設定
        src_path = str(exec_resolved / "src")
        repo_path = str(exec_resolved)
        sanitized_env["PYTHONPATH"] = f"{src_path}:{repo_path}"
        sanitized_env["TMPDIR"] = str(exec_resolved)

        # SBX-9: 候補テストの HOME / XDG_CONFIG_HOME を一時領域の空ディレクトリにし、
        # システム設定の参照も抑止してサンドボックス内で git がホスト設定に依存せず動くようにする
        sandbox_home_tmp = tempfile.TemporaryDirectory()
        sandbox_home_root = Path(sandbox_home_tmp.name).resolve()
        sandbox_home_dir = sandbox_home_root / "home"
        sandbox_xdg_config_dir = sandbox_home_root / "xdg_config"
        sandbox_home_dir.mkdir(parents=True, exist_ok=True)
        sandbox_xdg_config_dir.mkdir(parents=True, exist_ok=True)
        sanitized_env["HOME"] = str(sandbox_home_dir)
        sanitized_env["XDG_CONFIG_HOME"] = str(sandbox_xdg_config_dir)
        sanitized_env["GIT_CONFIG_NOSYSTEM"] = "1"

        runner_args = [
            sys.executable,
            "-c",
            self.RUNNER_CODE,
            search_dir,
            test_file.name,
            str(repo_resolved),
            tracer_root or search_dir,
        ]

        profile_file: Path | None = None
        home_resolved = Path.home().resolve()
        if backend == "sandbox-exec":
            cmd, profile_file = self._build_sandbox_exec_command(
                exec_cwd=exec_cwd,
                exec_resolved=exec_resolved,
                home_resolved=home_resolved,
                profile_file=profile_file,
                repo_resolved=repo_resolved,
                runner_args=runner_args,
                sandbox_home_root=sandbox_home_root,
            )
        elif backend == "bwrap":
            cmd = ["bwrap"]
            # LLL.1: /etc 全体公開を廃止。システムバイナリ・ライブラリのみを公開
            for sys_dir in ["/usr", "/lib", "/lib64", "/bin", "/sbin"]:
                if Path(sys_dir).exists():
                    cmd.extend(["--ro-bind", sys_dir, sys_dir])
            # DNS解決・SSL/TLS証明書等に最低限必要な個別ファイル/ディレクトリのみ限定マウント
            for etc_item in [
                "/etc/resolv.conf",
                "/etc/ssl",
                "/etc/pki",
                "/etc/hosts",
                "/etc/nsswitch.conf",
                "/etc/localtime",
            ]:
                item_path = Path(etc_item)
                if item_path.exists():
                    cmd.extend(["--ro-bind", str(item_path), str(item_path)])
            for pfx_raw in [sys.prefix, sys.base_prefix]:
                pfx_path = Path(pfx_raw).resolve()
                if pfx_path.exists() and not any(
                    pfx_path == Path(sd) or Path(sd) in pfx_path.parents for sd in ["/usr", "/bin", "/lib", "/lib64"]
                ):
                    is_in_home = pfx_path == home_resolved or pfx_path.is_relative_to(home_resolved)
                    if is_in_home:
                        for sub in ["bin", "lib", "lib64", "include"]:
                            sub_path = pfx_path / sub
                            if sub_path.exists():
                                cmd.extend(["--ro-bind", str(sub_path), str(sub_path)])
                        cfg_path = pfx_path / "pyvenv.cfg"
                        if cfg_path.exists():
                            cmd.extend(["--ro-bind", str(cfg_path), str(cfg_path)])
                    else:
                        cmd.extend(["--ro-bind", str(pfx_path), str(pfx_path)])
            cmd.extend([
                "--dev", "/dev",
                "--proc", "/proc",
                "--tmpfs", "/tmp",
                "--dir", str(exec_resolved),
                "--bind", str(exec_resolved), str(exec_resolved),
                "--dir", str(sandbox_home_dir),
                "--bind", str(sandbox_home_dir), str(sandbox_home_dir),
                "--dir", str(sandbox_xdg_config_dir),
                "--bind", str(sandbox_xdg_config_dir), str(sandbox_xdg_config_dir),
                "--unshare-net",
                "--die-with-parent",
            ])
            cmd.extend(runner_args)
        else:
            with contextlib.suppress(OSError):
                sandbox_home_tmp.cleanup()
            return _res(
                is_reproduced=False,
                exit_code=1,
                reason="SANDBOX_UNAVAILABLE",
                output=f"Unknown sandbox backend: {backend}",
                reason_detail="Unknown sandbox backend.",
            )

        preexec = (
            (lambda: self._apply_resource_limits(timeout_sec, nproc_limits))
            if os.name == "posix"
            else None
        )

        before_snapshot = self._capture_repo_snapshot()

        pgid: int | None = None
        stdout = ""
        stderr = ""
        returncode = 1
        timed_out = False
        timeout_err: str = ""
        execution_err: str = ""

        try:
            # 起動順序是正 (KKK.3 / Sol氏 Phase 50 P1指摘):
            # 元リポジトリを先に完全ロックダウンし、保護された安全な状態の内側で Popen を起動
            with self._lockdown_repo(self.repo_dir):
                proc = subprocess.Popen(
                    cmd,
                    cwd=exec_cwd,
                    env=sanitized_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=bool(os.name == "posix"),
                    preexec_fn=preexec,  # noqa: PLW1509
                )
                pgid = proc.pid

                try:
                    stdout, stderr = proc.communicate(timeout=timeout_sec)
                except subprocess.TimeoutExpired as e:
                    timed_out = True
                    timeout_err = str(e)
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                    with contextlib.suppress(Exception):
                        stdout, stderr = proc.communicate(timeout=5)
                except Exception as e:  # noqa: BLE001
                    execution_err = str(e)
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                finally:
                    # 正常終了時・例外時にも残存した子孫プロセスグループ全体を一括回収 (JJJ.3)
                    if pgid and os.name == "posix":
                        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                            os.killpg(pgid, signal.SIGKILL)
                returncode = proc.returncode if proc.returncode is not None else 1
        finally:
            if profile_file and profile_file.exists():
                with contextlib.suppress(OSError):
                    profile_file.unlink()
            with contextlib.suppress(OSError):
                sandbox_home_tmp.cleanup()

        # 3. 元リポジトリ改ざん検知 (JJJ.2: 多層防御)
        after_snapshot = self._capture_repo_snapshot()
        tampered_paths = self._compare_repo_snapshots(before_snapshot, after_snapshot)
        if tampered_paths:
            return _res(
                is_reproduced=False,
                exit_code=1,
                reason="REPO_TAMPER_DETECTED",
                output=f"Parent repository tampering detected after candidate test execution. Modified paths: {tampered_paths}",
                reason_detail=f"Parent repository was tampered with during test execution: {', '.join(tampered_paths)}",
            )

        if timed_out:
            return _res(
                is_reproduced=False,
                exit_code=124,
                reason="TIMEOUT",
                output=timeout_err,
                reason_detail=f"Test timed out after {timeout_sec}s",
            )

        if execution_err:
            return _res(
                is_reproduced=False,
                exit_code=1,
                reason="EXECUTION_ERROR",
                output=execution_err,
                reason_detail=execution_err,
            )

        returncode = proc.returncode if proc.returncode is not None else 1
        started_marker = "===AUTO_DEV_RUNNER_STARTED==="
        if started_marker not in stdout.splitlines():
            stderr_text = stderr.strip()
            guidance = _format_sandbox_unavailable_message(
                sys.platform,
                probe_error=stderr_text or f"exit code {returncode}",
            )
            combined_output = f"{stderr_text}\n{guidance}".strip() if stderr_text else guidance
            return _res(
                is_reproduced=False,
                exit_code=returncode,
                reason="SANDBOX_UNAVAILABLE",
                output=combined_output,
                reason_detail=guidance,
            )

        output = (stdout + "\n" + stderr).strip()

        # 構造化 TestResult (JSON) の抽出
        marker = "===AUTO_DEV_TEST_RESULT==="
        parsed_result: dict[str, Any] | None = None
        if marker in stdout:
            try:
                json_part = stdout.split(marker, 1)[1].strip()
                parsed_result = json.loads(json_part)
            except (json.JSONDecodeError, IndexError, ValueError):
                parsed_result = None

        if parsed_result is not None:
            tests_run: int = parsed_result.get("tests_run", 0)
            failures: list[dict[str, str]] = parsed_result.get("failures", [])
            errors: list[dict[str, str]] = parsed_result.get("errors", [])

            # 判定 A: 実行件数チェック (0件実行)
            if tests_run == 0 or returncode == 5:
                return _res(
                    is_reproduced=False,
                    exit_code=returncode,
                    reason="NO_TESTS_RAN",
                    output=output,
                    reason_detail="No test methods were executed during unittest run (ran_count=0).",
                    tests_run=0,
                    failures=len(failures),
                    errors=len(errors),
                )

            # 判定 B: すでに Green (エラーも失敗もなし)
            if tests_run > 0 and len(failures) == 0 and len(errors) == 0:
                return _res(
                    is_reproduced=False,
                    exit_code=0,
                    reason="ALREADY_GREEN",
                    output=output,
                    reason_detail="Candidate test passed against current codebase without failures.",
                    tests_run=tests_run,
                    failures=0,
                    errors=0,
                )

            # 判定 C / D / F: エラー (errors) が存在する場合
            if len(errors) > 0:
                err_text = " ".join(e.get("err", "") for e in errors)
                # インポート不能 / モジュール未発見
                if (
                    "ImportError" in err_text
                    or "ModuleNotFoundError" in err_text
                    or any("_FailedTest" in str(e) for e in errors)
                ):
                    return _res(
                        is_reproduced=False,
                        exit_code=returncode,
                        reason="IMPORT_ERROR",
                        output=output,
                        reason_detail="Test failed due to ImportError / ModuleNotFoundError.",
                        tests_run=tests_run,
                        failures=len(failures),
                        errors=len(errors),
                    )
                # setUp() / tearDown() での環境例外
                if "in setUp" in err_text or "in tearDown" in err_text:
                    return _res(
                        is_reproduced=False,
                        exit_code=returncode,
                        reason="SETUP_ERROR",
                        output=output,
                        reason_detail="Test failure occurred during setUp/tearDown rather than test body assertion.",
                        tests_run=tests_run,
                        failures=len(failures),
                        errors=len(errors),
                    )
                # テスト本体内での予期せぬ例外 (アサーション失敗ではない)
                return _res(
                    is_reproduced=False,
                    exit_code=returncode,
                    reason="UNHANDLED_EXCEPTION",
                    output=output,
                    reason_detail="Test exited with error/exception without an assertion failure (failures=0, errors>0).",
                    tests_run=tests_run,
                    failures=len(failures),
                    errors=len(errors),
                )

            # 判定 E: アサーション失敗 (failures > 0, errors == 0) による Red
            if len(failures) > 0:
                executed_product = parsed_result.get("executed_product_code", True)
                is_trivial_ast, trivial_msg = check_trivial_red_ast(test_file)
                if not executed_product or is_trivial_ast:
                    reason_msg = (
                        f"Candidate test failed with assertion failure, but zero product code was executed (Trivial/Fake Red): {trivial_msg}"
                        if is_trivial_ast
                        else "Candidate test failed with assertion failure, but zero product code was executed (Trivial/Fake Red)."
                    )
                    return _res(
                        is_reproduced=False,
                        exit_code=returncode,
                        reason="TRIVIAL_RED",
                        output=output,
                        reason_detail=reason_msg,
                        tests_run=tests_run,
                        failures=len(failures),
                        errors=len(errors),
                    )
                return _res(
                    is_reproduced=True,
                    exit_code=returncode,
                    reason="GENUINE_RED",
                    output=output,
                    reason_detail="Candidate test failed as expected with assertion failure (Genuine Red).",
                    tests_run=tests_run,
                    failures=len(failures),
                    errors=len(errors),
                )

        # フォールバック (構造化 JSON が取得できなかった場合)
        m_ran = re.search(r"Ran (\d+) tests?", output)
        ran_count = int(m_ran.group(1)) if m_ran else 0
        m_fail = re.search(r"failures=(\d+)", output)
        fail_count = int(m_fail.group(1)) if m_fail else (1 if "FAIL:" in output else 0)
        m_err = re.search(r"errors=(\d+)", output)
        err_count = int(m_err.group(1)) if m_err else (1 if "ERROR:" in output else 0)

        if ran_count == 0 or "NO TESTS RAN" in output or returncode == 5:
            return _res(
                is_reproduced=False,
                exit_code=returncode,
                reason="NO_TESTS_RAN",
                output=output,
                reason_detail="No test methods were executed during unittest run (ran_count=0).",
                tests_run=ran_count,
                failures=fail_count,
                errors=err_count,
            )

        if returncode == 0:
            return _res(
                is_reproduced=False,
                exit_code=0,
                reason="ALREADY_GREEN",
                output=output,
                reason_detail="Candidate test passed against current codebase without failures.",
                tests_run=ran_count,
                failures=0,
                errors=0,
            )

        if (
            "ImportError: Failed to import test module" in output
            or "ModuleNotFoundError:" in output
            or "ImportError:" in output
        ):
            return _res(
                is_reproduced=False,
                exit_code=returncode,
                reason="IMPORT_ERROR",
                output=output,
                reason_detail="Test failed due to ImportError / ModuleNotFoundError.",
                tests_run=ran_count,
                failures=fail_count,
                errors=err_count,
            )

        if "in setUp" in output or "in tearDown" in output:
            return _res(
                is_reproduced=False,
                exit_code=returncode,
                reason="SETUP_ERROR",
                output=output,
                reason_detail="Test failure occurred during setUp/tearDown rather than test body assertion.",
                tests_run=ran_count,
                failures=fail_count,
                errors=err_count,
            )

        return _res(
            is_reproduced=False,
            exit_code=returncode,
            reason="UNHANDLED_EXCEPTION",
            output=output,
            reason_detail="Test exited with error/exception without structured test result.",
            tests_run=ran_count,
            failures=fail_count,
            errors=err_count,
        )

    def _build_sandbox_exec_command(
        self,
        exec_cwd: Path,
        exec_resolved: Path,
        home_resolved: Path,
        profile_file: Path | None,
        repo_resolved: Path,
        runner_args: list[str],
        sandbox_home_root: Path,
    ) -> tuple[list[str], Path | None]:
        """macOS の sandbox-exec で候補テストを実行するコマンドと、使うプロファイルのファイルを作る。"""
        py_raw = Path(sys.executable)
        py_bin = py_raw.resolve()
        py_prefix = Path(sys.prefix).resolve()
        py_base_prefix = Path(sys.base_prefix).resolve()

        # NNN.1: ホームディレクトリ配下の仮想環境に対する最小特権マウントルール生成
        pfx_rules: list[str] = []
        toolchain_allows: list[str] = []

        for p in [py_raw, py_bin, py_prefix, py_base_prefix]:
            if p.is_relative_to("/Applications"):
                toolchain_allows.append('(allow file-read* (literal "/Applications"))')
                if len(p.parts) >= 3:
                    toolchain_allows.append(f'(allow file-read* (subpath "{Path(*p.parts[:3])}"))')
            elif p.is_relative_to("/Library"):
                if len(p.parts) >= 4:
                    toolchain_allows.append(f'(allow file-read* (subpath "{Path(*p.parts[:4])}"))')
                elif len(p.parts) >= 3:
                    toolchain_allows.append(f'(allow file-read* (subpath "{Path(*p.parts[:3])}"))')

        if Path("/Library/Developer").exists():
            toolchain_allows.append('(allow file-read* (subpath "/Library/Developer"))')

        for pfx in [py_prefix, py_base_prefix]:
            is_in_home = (
                pfx == home_resolved
                or pfx.is_relative_to(home_resolved)
            )
            if is_in_home:
                for sub in ["bin", "lib", "lib64", "include"]:
                    sub_p = pfx / sub
                    if sub_p.exists():
                        pfx_rules.append(f'(allow file-read* (subpath "{sub_p}"))')
                cfg = pfx / "pyvenv.cfg"
                if cfg.exists():
                    pfx_rules.append(f'(allow file-read* (literal "{cfg}"))')
            else:
                pfx_rules.append(f'(allow file-read* (subpath "{pfx}"))')

        toolchain_rules_str = "\n".join(dict.fromkeys(toolchain_allows))
        unique_pfx_rules = list(dict.fromkeys(pfx_rules))
        pfx_rules_str = "\n".join(unique_pfx_rules)

        extra_allow_rules: list[str] = []
        for opt_path in ["/opt/homebrew", "/usr/local"]:
            if Path(opt_path).exists():
                extra_allow_rules.append(f'(allow file-read* (subpath "{opt_path}"))')
        extra_allow_str = "\n".join(extra_allow_rules)
        symlink_rules_str = "\n".join(_macos_symlink_traversal_rules(py_raw))

        # NNN.1: 広範な /Library, /private/etc, /etc の一括 allow を廃止し、
        # /private/var に対しても db, root, log, audit 等の機密領域を明示拒否（deny）し、
        # システムライブラリ・実行作業ディレクトリのみの最小権限ホワイトリスト方式を適用
        profile_content = f"""(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath "{exec_resolved}"))
(allow file-write* (subpath "{exec_cwd}"))
(allow file-write* (subpath "{sandbox_home_root}"))
(allow file-write* (literal "/dev/null"))
(allow file-write* (literal "/dev/zero"))
(allow file-write* (literal "/dev/dtracehelper"))
(deny file-read*)
(allow file-read* (literal "/"))
(allow file-read* (literal "/private"))
(allow file-read* (literal "/private/var"))
(allow file-read* (literal "/private/var/folders"))
(allow file-read* (literal "/var"))
(allow file-read* (subpath "/var/folders"))
(allow file-read* (subpath "/private/var/folders"))
(allow file-read* (literal "/tmp"))
(allow file-read* (literal "/private/tmp"))
(allow file-read* (subpath "/tmp"))
(allow file-read* (subpath "/private/tmp"))
(allow file-read* (literal "/dev"))
(allow file-read* (subpath "/dev"))
(allow file-read* (subpath "/System"))
(allow file-read* (subpath "/usr"))
(deny file-read* (subpath "/Library"))
(deny file-read* (subpath "/private/var/db"))
(deny file-read* (subpath "/private/var/root"))
(deny file-read* (subpath "/private/var/log"))
(deny file-read* (subpath "/private/var/audit"))
(deny file-read* (subpath "/private/var/spool"))
(deny file-read* (subpath "/private/var/vm"))
(deny file-read* (subpath "/private/var/backups"))
(deny file-read* (subpath "/var/db"))
(deny file-read* (subpath "/var/root"))
(deny file-read* (subpath "/var/log"))
(deny file-read* (subpath "/var/audit"))
(deny file-read* (subpath "/var/spool"))
(deny file-read* (subpath "/var/vm"))
(deny file-read* (subpath "/var/backups"))
(deny file-read* (subpath "/private/etc"))
(deny file-read* (subpath "/etc"))
(deny file-read* (subpath "/Applications"))
(deny file-read* (subpath "/Volumes"))
(deny file-read* (subpath "/Users"))
(deny file-read* (subpath "{home_resolved}"))
{toolchain_rules_str}
{extra_allow_str}
(allow file-read* (literal "/etc/resolv.conf"))
(allow file-read* (literal "/private/etc/resolv.conf"))
(allow file-read* (literal "/etc/hosts"))
(allow file-read* (literal "/private/etc/hosts"))
(allow file-read* (subpath "/private/etc/ssl"))
(allow file-read* (subpath "/etc/ssl"))
{pfx_rules_str}
{symlink_rules_str}
(allow file-read* (literal "{py_raw}"))
(allow file-read* (literal "{py_bin}"))
(allow file-read* (subpath "{py_bin}"))
(allow file-read* (subpath "{exec_resolved}"))
(allow file-read* (subpath "{exec_cwd}"))
(allow file-read* (subpath "{sandbox_home_root}"))
(deny file-read* (subpath "{repo_resolved}"))
(deny file-write* (subpath "{repo_resolved}"))
"""
        with tempfile.NamedTemporaryFile("w", suffix=".sb", delete=False, dir=str(exec_resolved)) as tf:
            tf.write(profile_content)
            tf.flush()
            profile_file = Path(tf.name)
        cmd = ["sandbox-exec", "-f", str(profile_file)] + runner_args
        return cmd, profile_file
