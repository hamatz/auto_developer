#!/usr/bin/env python3
"""Phase 109 smoke check: environment, API key sources (never prints the key), network, hook log."""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

USER_ENV = Path.home() / ".config" / "auto-developer" / ".env"
HOOK_LOG = Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_p109_hooks.log"


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _env_file_has_key(path: Path) -> bool:
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("ANTHROPIC_API_KEY=") and line.split("=", 1)[1].strip().strip("'\""):
                return True
    except OSError:
        pass
    return False


def main() -> int:
    cwd = Path.cwd()
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    workspace = Path(top.stdout.strip()) if top.returncode == 0 else None
    ws_env = workspace / ".env" if workspace else None
    ws_env_ignored = None
    if ws_env is not None and ws_env.exists():
        ws_env_ignored = _git(["check-ignore", "-q", ".env"], workspace).returncode == 0

    key_sources = {
        "environment": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "user_config (~/.config/auto-developer/.env)": _env_file_has_key(USER_ENV),
        "workspace .env": bool(ws_env and _env_file_has_key(ws_env)),
    }

    network = "unknown"
    try:
        urllib.request.urlopen("https://api.anthropic.com/v1/models", timeout=10)
        network = "reachable"
    except urllib.error.HTTPError as exc:
        network = f"reachable (HTTP {exc.code} without key, expected)"
    except (urllib.error.URLError, OSError) as exc:
        network = f"unreachable: {exc}"

    hook_lines: list[str] = []
    if HOOK_LOG.exists():
        hook_lines = HOOK_LOG.read_text(encoding="utf-8").splitlines()[-5:]

    result = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": str(cwd),
        "git_workspace": str(workspace) if workspace else None,
        "api_key_found_in": [k for k, v in key_sources.items() if v],
        "workspace_env_gitignored": ws_env_ignored,
        "anthropic_api": network,
        "hook_log": str(HOOK_LOG),
        "hook_log_last_lines": hook_lines,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if ws_env_ignored is False:
        print("WARNING: workspace .env exists but is NOT git-ignored (INV-5 risk).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
