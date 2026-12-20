"""検証スクリプトの見出しの設定（制限時間・Red-First）と、Red-First の対象の決め方。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path, PurePosixPath

DEFAULT_VERIFY_TIMEOUT_SEC = 300


VERIFY_TIMEOUT_DIRECTIVE_RE = re.compile(r"^\s*#\s*auto-dev:\s*verify-timeout\s*=\s*(.*?)\s*$")


VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES = 20


def resolve_verify_timeout(cli_timeout: int | None, script_path: Path | None) -> tuple[int, str]:
    """検証スクリプトの制限時間（秒）とその出所を優先順位に従って解決する。

    優先順位:
    1. CLI の `--timeout` 指定（サブコマンド優先）
    2. 検証スクリプト先頭 20 行以内の `# auto-dev: verify-timeout=<SEC>`
    3. 既定値 300 秒
    """
    if cli_timeout is not None:
        if cli_timeout <= 0:
            raise ValueError(f"Invalid --timeout value '{cli_timeout}': must be a positive integer.")
        return cli_timeout, f"--timeout option ({cli_timeout}s)"

    if script_path is not None and script_path.exists() and script_path.is_file():
        lines = script_path.read_text(encoding="utf-8", errors="replace").splitlines()[
            :VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES
        ]
        for line in lines:
            match = VERIFY_TIMEOUT_DIRECTIVE_RE.match(line)
            if not match:
                continue
            raw_val = match.group(1).strip()
            if not re.fullmatch(r"[0-9]+", raw_val) or int(raw_val) <= 0:
                raise ValueError(
                    f"Invalid '# auto-dev: verify-timeout=' value '{raw_val}' in {script_path}: "
                    "must be a positive integer."
                )
            sec = int(raw_val)
            return sec, f"{script_path.name} directive (# auto-dev: verify-timeout={sec})"

    return DEFAULT_VERIFY_TIMEOUT_SEC, f"default ({DEFAULT_VERIFY_TIMEOUT_SEC}s)"


DEFAULT_RED_FIRST_MODE = "warn"


RED_FIRST_MODES = frozenset({"off", "warn", "enforce"})


RED_FIRST_DIRECTIVE_RE = re.compile(r"^\s*#\s*auto-dev:\s*red-first\s*=\s*(.*?)\s*$")


RED_FIRST_FILE_TIMEOUT_SEC = 120


def resolve_red_first_mode(script_path: Path | None) -> str:
    """検証スクリプト先頭 20 行以内の `# auto-dev: red-first=<off|warn|enforce>` を解決する。"""
    if script_path is not None and script_path.exists() and script_path.is_file():
        lines = script_path.read_text(encoding="utf-8", errors="replace").splitlines()[
            :VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES
        ]
        for line in lines:
            match = RED_FIRST_DIRECTIVE_RE.match(line)
            if not match:
                continue
            raw_val = match.group(1).strip()
            if raw_val not in RED_FIRST_MODES:
                raise ValueError(
                    f"Invalid '# auto-dev: red-first=' value '{raw_val}' in {script_path}: "
                    "must be one of off, warn, enforce."
                )
            return raw_val
    return DEFAULT_RED_FIRST_MODE


DEFAULT_CHECKER_MODE = "required"


CHECKER_MODES = frozenset({"required", "optional"})


CHECKER_DIRECTIVE_RE = re.compile(r"^\s*#\s*auto-dev:\s*checker\s*=\s*(.*?)\s*$")


def parse_checker_mode_from_text(text: str, source_label: str = "verify script") -> str:
    """検証スクリプト本文の先頭 20 行から `# auto-dev: checker=<required|optional>` を解決する。"""
    lines = text.splitlines()[:VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES]
    for line in lines:
        match = CHECKER_DIRECTIVE_RE.match(line)
        if not match:
            continue
        raw_val = match.group(1).strip()
        if raw_val not in CHECKER_MODES:
            raise ValueError(
                f"Invalid '# auto-dev: checker=' value '{raw_val}' in {source_label}: "
                "must be one of required, optional."
            )
        return raw_val
    return DEFAULT_CHECKER_MODE


def resolve_checker_mode(script_path: Path | None) -> str:
    """検証スクリプト先頭 20 行以内の `# auto-dev: checker=<required|optional>` を解決する。"""
    if script_path is not None and script_path.exists() and script_path.is_file():
        text = script_path.read_text(encoding="utf-8", errors="replace")
        return parse_checker_mode_from_text(text, source_label=str(script_path))
    return DEFAULT_CHECKER_MODE


def is_red_first_task(title: str) -> bool:
    """タスクの題名が Red-First の対象（`Red-First` または `Red:` を含む）か判定する。"""
    return "Red-First" in title or "Red:" in title


def is_target_python_test_file(rel_path: str) -> bool:
    """GATE-16 の対象テストファイル（`tests/immunity/` を除く `test_*.py` / `*_test.py`）か判定する。"""
    posix_path = PurePosixPath(rel_path)
    parts = posix_path.parts
    if len(parts) >= 2 and parts[0] == "tests" and parts[1] == "immunity":
        return False
    name = posix_path.name
    return (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py")


def find_changed_test_files(repo_dir: Path, checkpoint: str) -> list[str]:
    """チェックポイントから作業ツリーまでに追加・変更された対象 Python テストファイルを返す。"""
    diff_proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotePath=false",
            "diff",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-filter=ACM",
            checkpoint,
        ],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if diff_proc.returncode != 0:
        err = diff_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git diff failed while finding changed test files: {err}")

    untracked_proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if untracked_proc.returncode != 0:
        err = untracked_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-files failed while finding changed test files: {err}")

    candidates: set[str] = set()
    for raw_output in (diff_proc.stdout, untracked_proc.stdout):
        for raw_entry in raw_output.split(b"\x00"):
            if not raw_entry:
                continue
            rel_path = raw_entry.decode("utf-8", errors="replace")
            if is_target_python_test_file(rel_path) and (repo_dir / rel_path).is_file():
                candidates.add(rel_path)
    return sorted(candidates)
