#!/usr/bin/env python3
"""Entry point wrapper for auto_developer.checker_client (LAND-1 / EVAL-1)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

try:
    from auto_developer import checker_client as _impl
except ImportError:
    _SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
    if _SRC_DIR not in sys.path:
        sys.path.insert(0, _SRC_DIR)
    from auto_developer import checker_client as _impl

ANTHROPIC_API_URL = _impl.ANTHROPIC_API_URL
ANTHROPIC_VERSION = _impl.ANTHROPIC_VERSION
DEFAULT_MODEL = _impl.DEFAULT_MODEL
DEFAULT_MAX_TOKENS = _impl.DEFAULT_MAX_TOKENS
DEFAULT_TIMEOUT = _impl.DEFAULT_TIMEOUT
CHECKER_PROMPT = _impl.CHECKER_PROMPT
CheckerClientError = _impl.CheckerClientError
resolve_api_key = _impl.resolve_api_key
build_prompt = _impl.build_prompt
call_anthropic_messages = _impl.call_anthropic_messages
build_parser = _impl.build_parser

SCRIPT_CLIENT_NAME = "scripts/checker_client.py"

__all__ = [
    "ANTHROPIC_API_URL",
    "ANTHROPIC_VERSION",
    "CHECKER_PROMPT",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "SCRIPT_CLIENT_NAME",
    "CheckerClientError",
    "build_parser",
    "build_prompt",
    "call_anthropic_messages",
    "main",
    "resolve_api_key",
    "run_checker",
]


def run_checker(
    *,
    spec_file: Path,
    diff_file: Path,
    out_file: Path,
    extra_files: Sequence[Path] | None = None,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: int = DEFAULT_TIMEOUT,
    repo_dir: Path | None = None,
    client_name: str = SCRIPT_CLIENT_NAME,
    api_key: str | None = None,
) -> int:
    """Execute Checker review via auto_developer.checker_client with script provenance."""
    return _impl.run_checker(
        spec_file=spec_file,
        diff_file=diff_file,
        out_file=out_file,
        extra_files=extra_files,
        model=model,
        max_tokens=max_tokens,
        timeout=timeout,
        repo_dir=repo_dir,
        client_name=client_name,
        api_key=api_key,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    return _impl.main(argv, client_name=SCRIPT_CLIENT_NAME)


if __name__ == "__main__":
    sys.exit(main())
