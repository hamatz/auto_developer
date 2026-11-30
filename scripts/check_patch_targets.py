#!/usr/bin/env python3
"""Verify that module-level mock.patch / patch.object targets are looked up in the target module.

When a test patches `<module>.<name>` (single name on a product module), unittest.mock replaces
`<name>` in `<module>`'s namespace. If the code using `<name>` is moved to another module, the
patch silently stops taking effect. This script checks that `<name>` is actually read (an
`ast.Name` with `ast.Load` context) in `<module>`'s source file.

Patches of `<module>.<name>.<attr>` (e.g. class methods or attributes on imported stdlib
modules) mutate the underlying object directly and are intentionally skipped.
"""

from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class PatchViolation:
    """A single invalid or stale patch target found in a test file."""

    rel_path: str
    lineno: int
    target: str
    reason: str


def _discover_packages(src_dir: Path) -> set[str]:
    """Return top-level Python package names under src_dir."""
    if not src_dir.is_dir():
        return set()
    return {
        entry.name
        for entry in src_dir.iterdir()
        if entry.is_dir() and (entry / "__init__.py").is_file()
    }


def _find_module_file(src_dir: Path, mod_name: str) -> Path | None:
    """Resolve a dotted module name to its .py or package __init__.py file under src_dir."""
    parts = mod_name.split(".")
    py_file = src_dir.joinpath(*parts).with_suffix(".py")
    if py_file.is_file():
        return py_file
    init_file = src_dir.joinpath(*parts, "__init__.py")
    if init_file.is_file():
        return init_file
    return None


def _loaded_names(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    """Return all identifier names read (ast.Load) in the given Python source file."""
    cached = cache.get(path)
    if cached is not None:
        return cached
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    cache[path] = names
    return names


def _extract_dotted_name(node: ast.AST) -> list[str] | None:
    """Extract dotted identifier segments from Name/Attribute chains."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return parts
    return None


def _collect_imported_modules(
    tree: ast.AST,
    src_dir: Path,
    packages: set[str],
) -> tuple[dict[str, str], set[str]]:
    """Collect local names bound to product modules and root packages imported without alias."""
    alias_map: dict[str, str] = {}
    dotted_roots: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split(".")[0]
                if root_pkg not in packages:
                    continue
                if alias.asname:
                    alias_map[alias.asname] = alias.name
                elif "." not in alias.name:
                    alias_map[alias.name] = alias.name
                else:
                    dotted_roots.add(root_pkg)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_pkg = node.module.split(".")[0]
            if root_pkg not in packages:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                full_mod = f"{node.module}.{alias.name}"
                if _find_module_file(src_dir, full_mod) is not None:
                    alias_map[alias.asname or alias.name] = full_mod

    return alias_map, dotted_roots


def _get_call_arg(call: ast.Call, index: int, kw_name: str) -> ast.AST | None:
    """Return positional argument at index, or keyword argument named kw_name."""
    if len(call.args) > index:
        return call.args[index]
    for kw in call.keywords:
        if kw.arg == kw_name:
            return kw.value
    return None


def _is_patch_call(fn: ast.AST) -> bool:
    return (isinstance(fn, ast.Name) and fn.id == "patch") or (
        isinstance(fn, ast.Attribute) and fn.attr == "patch"
    )


def _is_patch_object_call(fn: ast.AST) -> bool:
    return (
        isinstance(fn, ast.Attribute)
        and fn.attr == "object"
        and (
            (isinstance(fn.value, ast.Name) and fn.value.id == "patch")
            or (isinstance(fn.value, ast.Attribute) and fn.value.attr == "patch")
        )
    )


def _check_string_target(
    rel_path: str,
    lineno: int,
    target: str,
    src_dir: Path,
    packages: set[str],
    cache: dict[Path, set[str]],
) -> tuple[bool, PatchViolation | None]:
    """Validate a string patch target. Returns (was_checked, violation_or_none)."""
    parts = target.split(".")
    if len(parts) < 2 or parts[0] not in packages:
        return False, None

    mod_name = ".".join(parts[:-1])
    attr = parts[-1]
    mod_file = _find_module_file(src_dir, mod_name)
    if mod_file is not None:
        if attr not in _loaded_names(mod_file, cache):
            return True, PatchViolation(rel_path, lineno, target, "NOT_LOOKED_UP")
        return True, None

    # Check if a shorter prefix is a valid module (meaning <module>.<name>.<attr>).
    for k in range(len(parts) - 2, 0, -1):
        prefix = ".".join(parts[:k])
        prefix_file = _find_module_file(src_dir, prefix)
        if prefix_file is not None:
            if prefix_file.name != "__init__.py" or parts[k] in _loaded_names(prefix_file, cache):
                return False, None
            break

    return True, PatchViolation(rel_path, lineno, target, "MODULE_NOT_FOUND")


def check_repo(root: Path) -> tuple[int, list[PatchViolation]]:
    """Check all test files under root/tests against product modules under root/src."""
    src_dir = root / "src"
    tests_dir = root / "tests"
    packages = _discover_packages(src_dir)
    if not packages or not tests_dir.is_dir():
        return 0, []

    cache: dict[Path, set[str]] = {}
    checked = 0
    violations: list[PatchViolation] = []

    for test_file in sorted(tests_dir.rglob("*.py")):
        rel_path = test_file.relative_to(root).as_posix()
        tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
        alias_map, dotted_roots = _collect_imported_modules(tree, src_dir, packages)

        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        calls.sort(key=lambda c: (c.lineno, c.col_offset))

        for call in calls:
            if _is_patch_call(call.func):
                arg0 = _get_call_arg(call, 0, "target")
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    was_checked, violation = _check_string_target(
                        rel_path,
                        call.lineno,
                        arg0.value,
                        src_dir,
                        packages,
                        cache,
                    )
                    if was_checked:
                        checked += 1
                    if violation is not None:
                        violations.append(violation)
            elif _is_patch_object_call(call.func):
                obj_arg = _get_call_arg(call, 0, "target")
                attr_arg = _get_call_arg(call, 1, "attribute")
                if not (isinstance(attr_arg, ast.Constant) and isinstance(attr_arg.value, str)):
                    continue

                mod_name: str | None = None
                if isinstance(obj_arg, ast.Name) and obj_arg.id in alias_map:
                    mod_name = alias_map[obj_arg.id]
                elif obj_arg is not None:
                    dotted = _extract_dotted_name(obj_arg)
                    if dotted and len(dotted) >= 2 and dotted[0] in dotted_roots:
                        candidate = ".".join(dotted)
                        if _find_module_file(src_dir, candidate) is not None:
                            mod_name = candidate

                if mod_name is None:
                    continue

                target = f"{mod_name}.{attr_arg.value}"
                checked += 1
                mod_file = _find_module_file(src_dir, mod_name)
                if mod_file is None:
                    violations.append(
                        PatchViolation(rel_path, call.lineno, target, "MODULE_NOT_FOUND")
                    )
                elif attr_arg.value not in _loaded_names(mod_file, cache):
                    violations.append(
                        PatchViolation(rel_path, call.lineno, target, "NOT_LOOKED_UP")
                    )

    return checked, violations


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for check_patch_targets."""
    parser = argparse.ArgumentParser(
        description="Verify module-level mock.patch targets are looked up in the target module."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root directory containing src/ and tests/ (default: repo root)",
    )
    args = parser.parse_args(argv)

    checked, violations = check_repo(args.root.resolve())
    if violations:
        for v in violations:
            print(f"PATCH_TARGET: {v.rel_path}:{v.lineno}: {v.target}: {v.reason}")
        return 1

    print(f"OK: {checked} patch target(s) checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
