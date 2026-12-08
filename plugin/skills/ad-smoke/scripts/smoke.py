#!/usr/bin/env python3
"""Smoke diagnostic script for the Auto Developer plugin (PLUG-1)."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parents[3]


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _env_file_has_key(path: Path) -> bool:
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            if key.strip() == "ANTHROPIC_API_KEY" and val.strip().strip("'\""):
                return True
    except OSError:
        return False
    return False


def _probe_bundled_auto_dev(plugin_root: Path) -> dict[str, Any]:
    lib_dir = plugin_root / "lib"
    if (lib_dir / "auto_developer").is_dir():
        lib_str = str(lib_dir)
        if lib_str not in sys.path:
            sys.path.insert(0, lib_str)
    try:
        import auto_developer
        from auto_developer.land import compute_gate_sha256

        pkg_file = Path(auto_developer.__file__).resolve() if auto_developer.__file__ else None
        pkg_dir = pkg_file.parent if pkg_file is not None else None
        return {
            "importable": True,
            "version": getattr(auto_developer, "__version__", None),
            "gate_sha256": compute_gate_sha256(pkg_dir),
            "path": str(pkg_file) if pkg_file is not None else None,
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "importable": False,
            "version": None,
            "gate_sha256": None,
            "path": None,
            "error": str(exc),
        }


def _check_anthropic_api() -> str:
    try:
        urllib.request.urlopen("https://api.anthropic.com/v1/models", timeout=10)
        return "reachable"
    except urllib.error.HTTPError as exc:
        return f"reachable (HTTP {exc.code})"
    except (urllib.error.URLError, OSError) as exc:
        return f"unreachable: {exc}"


def main() -> int:
    """Run read-only environment and plugin diagnostics and print JSON."""
    cwd = Path.cwd()
    home = Path.home()
    user_env = home / ".config" / "auto-developer" / ".env"
    global_plugins = home / ".gemini" / "config" / "plugins"
    hook_log_path = Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_hooks.log"

    top = _git(["rev-parse", "--show-toplevel"], cwd)
    workspace = Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else None
    ws_root = workspace or cwd
    ws_env = ws_root / ".env"
    ws_env_ignored: bool | None = None
    if workspace is not None and ws_env.exists():
        ws_env_ignored = _git(["check-ignore", "-q", ".env"], workspace).returncode == 0

    key_sources = {
        "environment": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "user_config (~/.config/auto-developer/.env)": _env_file_has_key(user_env),
        "workspace .env": _env_file_has_key(ws_env),
    }

    git_proc = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False)
    git_ver = git_proc.stdout.strip() if git_proc.returncode == 0 and git_proc.stdout.strip() else None

    try:
        installed = (
            "global"
            if PLUGIN_ROOT.resolve().is_relative_to(global_plugins.resolve())
            else "other"
        )
    except OSError:
        installed = "unknown"

    hook_lines: list[str] = []
    if hook_log_path.is_file():
        try:
            hook_lines = hook_log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]
        except OSError:
            hook_lines = []

    workspace_ready = {
        "spec_md": (ws_root / "SPEC.md").is_file(),
        "plan_md": (ws_root / "PLAN.md").is_file(),
        "verify_local_sh": (ws_root / "scripts" / "verify_local.sh").is_file(),
    }
    workspace_ready["all_ready"] = all(workspace_ready.values())

    result = {
        "python": sys.version.split()[0],
        "python_ok": sys.version_info >= (3, 10),
        "git": git_ver,
        "platform": platform.platform(),
        "bundled_auto_dev": _probe_bundled_auto_dev(PLUGIN_ROOT),
        "plugin_root": str(PLUGIN_ROOT),
        "plugin_installed": installed,
        "plugin_writable": os.access(PLUGIN_ROOT, os.W_OK),
        "cwd": str(cwd),
        "git_workspace": str(workspace) if workspace else None,
        "workspace_ready": workspace_ready,
        "api_key_found_in": [k for k, v in key_sources.items() if v],
        "workspace_env_gitignored": ws_env_ignored,
        "anthropic_api": _check_anthropic_api(),
        "hook_log": str(hook_log_path),
        "hook_log_last_lines": hook_lines,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
