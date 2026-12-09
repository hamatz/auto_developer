#!/usr/bin/env python3
"""Build or install the self-contained Auto Developer Antigravity plugin (PLUG-1)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from auto_developer import __version__
from auto_developer.land import compute_gate_sha256

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_COPY_IGNORE = shutil.ignore_patterns("__pycache__", ".DS_Store", "*.pyc", "*.pyo")


def _output_overlap_reason(
    dest: Path,
    *,
    repo_root: Path,
    plugin_src: Path,
    pkg_src: Path,
) -> str | None:
    """Return a rejection reason if dest overlaps plugin/, src/auto_developer, or encloses root."""
    dest_real = Path(os.path.realpath(dest))
    root_real = Path(os.path.realpath(repo_root))
    plugin_real = Path(os.path.realpath(plugin_src))
    pkg_real = Path(os.path.realpath(pkg_src))

    if dest_real.is_relative_to(plugin_real) or plugin_real.is_relative_to(dest_real):
        return f"output path {dest} overlaps plugin source {plugin_src}"
    if dest_real.is_relative_to(pkg_real) or pkg_real.is_relative_to(dest_real):
        return f"output path {dest} overlaps package source {pkg_src}"
    if root_real.is_relative_to(dest_real):
        return f"output path {dest} contains repository root {repo_root}"
    return None


def _remove_existing(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _mark_plugin_scripts_executable(dest: Path) -> None:
    script_roots: list[Path] = [dest / "scripts"]
    skills_dir = dest / "skills"
    if skills_dir.is_dir():
        for skill_dir in skills_dir.iterdir():
            if skill_dir.is_dir():
                script_roots.append(skill_dir / "scripts")
    for root in script_roots:
        if not root.is_dir():
            continue
        for py_file in root.glob("*.py"):
            if py_file.is_file():
                py_file.chmod(0o755)


def build_plugin(
    *,
    name: str = "auto-developer",
    out_dir: Path | None = None,
    force: bool = False,
    install: bool = False,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Assemble the plugin directory with bundled lib/auto_developer."""
    if not _NAME_PATTERN.fullmatch(name):
        print(
            f"ERROR: Invalid plugin name '{name}' (must match [A-Za-z0-9_-]+).",
            file=sys.stderr,
        )
        return {}, 2
    if install and out_dir is not None:
        print(
            "ERROR: --install and --out cannot be used together.",
            file=sys.stderr,
        )
        return {}, 2

    root = (repo_root or REPO_ROOT).resolve()
    plugin_src = root / "plugin"
    pkg_src = root / "src" / "auto_developer"
    if not plugin_src.is_dir() or not pkg_src.is_dir():
        print(
            f"ERROR: Expected plugin/ and src/auto_developer/ under {root}.",
            file=sys.stderr,
        )
        return {}, 1

    moved_old_to: str | None = None
    if install:
        gemini_dir = (Path.home() / ".gemini").resolve()
        dest = gemini_dir / "config" / "plugins" / name
    else:
        dest = out_dir.resolve() if out_dir is not None else (root / ".dev" / "plugin" / name)

    overlap_reason = _output_overlap_reason(
        dest,
        repo_root=root,
        plugin_src=plugin_src,
        pkg_src=pkg_src,
    )
    if overlap_reason is not None:
        print(f"ERROR: Refusing unsafe output path: {overlap_reason}.", file=sys.stderr)
        return {}, 2

    if install:
        if dest.exists() or dest.is_symlink():
            stamp = time.strftime("%Y%m%d%H%M%S")
            backup = gemini_dir / f"{name}.old.{stamp}"
            if backup.exists() or backup.is_symlink():
                backup = gemini_dir / f"{name}.old.{stamp}_{time.time_ns()}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dest), str(backup))
            moved_old_to = str(backup)
    else:
        if dest.exists() or dest.is_symlink():
            if not force:
                print(
                    f"ERROR: Destination already exists: {dest} (pass --force to replace).",
                    file=sys.stderr,
                )
                return {}, 1
            _remove_existing(dest)

    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(plugin_src, dest, ignore=_COPY_IGNORE)
    lib_pkg_dest = dest / "lib" / "auto_developer"
    lib_pkg_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(pkg_src, lib_pkg_dest, ignore=_COPY_IGNORE)

    manifest_path = dest / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["name"] = name
    manifest["version"] = __version__
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    _mark_plugin_scripts_executable(dest)
    gate_sha256 = compute_gate_sha256(lib_pkg_dest)
    file_count = sum(1 for p in dest.rglob("*") if p.is_file())

    payload: dict[str, Any] = {
        "out": str(dest),
        "name": name,
        "version": __version__,
        "gate_sha256": gate_sha256,
        "files": file_count,
    }
    if moved_old_to is not None:
        payload["moved_old_to"] = moved_old_to
    return payload, 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for build_plugin.py."""
    parser = argparse.ArgumentParser(
        description="Assemble or install the Auto Developer Antigravity plugin."
    )
    parser.add_argument(
        "--name",
        default="auto-developer",
        help="Plugin name ([A-Za-z0-9_-]+, default: auto-developer)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: .dev/plugin/<name>)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace existing output directory",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Install into ~/.gemini/config/plugins/<name>",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    payload, rc = build_plugin(
        name=args.name,
        out_dir=args.out,
        force=bool(args.force),
        install=bool(args.install),
    )
    if rc == 0:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
