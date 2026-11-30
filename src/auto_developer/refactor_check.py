"""GATE-27: 振る舞いを保つステップ (Refactor:) の変更制約検査。"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from typing import Any

from auto_developer.verifier import is_red_first_task, is_target_python_test_file

_EMPTY_COUNTS: dict[str, int] = {
    "unchanged": 0,
    "modified": 0,
    "moved": 0,
    "added": 0,
    "removed": 0,
    "module_level_changed": 0,
}


def is_refactor_task(title: str) -> bool:
    """タスクの題名が振る舞いを保つステップ（`Refactor:` を含む）か判定する。"""
    return "Refactor:" in title


def discover_product_packages(repo_dir: Path) -> set[str]:
    """製品のパッケージ名（`src/` 直下、なければリポジトリ最上位の `__init__.py` を持つディレクトリ名）を返す。"""
    src_dir = repo_dir / "src"
    search_root = src_dir if src_dir.is_dir() else repo_dir
    if not search_root.is_dir():
        return set()
    return {
        entry.name
        for entry in search_root.iterdir()
        if entry.is_dir() and (entry / "__init__.py").is_file()
    }


def _collect_changes(repo_dir: Path, checkpoint: str) -> dict[str, str]:
    """チェックポイントから作業ツリーまでの変更（未追跡ファイル含む）を `{path: status}` で返す。"""
    diff_proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotePath=false",
            "diff",
            "--name-status",
            "-z",
            "--no-renames",
            checkpoint,
        ],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if diff_proc.returncode != 0:
        err = diff_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git diff failed during refactor check: {err}")

    untracked_proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if untracked_proc.returncode != 0:
        err = untracked_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-files failed during refactor check: {err}")

    changes: dict[str, str] = {}
    diff_tokens = [tok for tok in diff_proc.stdout.split(b"\x00") if tok]
    for i in range(0, len(diff_tokens) - 1, 2):
        status = diff_tokens[i].decode("utf-8", errors="replace")[:1]
        rel_path = diff_tokens[i + 1].decode("utf-8", errors="replace")
        changes[rel_path] = status

    for raw_entry in untracked_proc.stdout.split(b"\x00"):
        if not raw_entry:
            continue
        rel_path = raw_entry.decode("utf-8", errors="replace")
        if changes.get(rel_path) == "D":
            changes[rel_path] = "M"
        elif rel_path not in changes:
            changes[rel_path] = "A"

    return changes


class _TestAstNormalizer(ast.NodeTransformer):
    """製品パッケージの import パスと `pkg.` 文字列定数を共通プレースホルダーへ正規化する。"""

    def __init__(self, packages: set[str]) -> None:
        self.packages = sorted(packages, key=len, reverse=True)

    def _match_pkg(self, name: str) -> str | None:
        for pkg in self.packages:
            if name == pkg or name.startswith(pkg + "."):
                return pkg
        return None

    def visit_Import(self, node: ast.Import) -> ast.AST:
        new_names: list[ast.alias] = []
        for alias in node.names:
            pkg = self._match_pkg(alias.name)
            if pkg is not None:
                new_names.append(ast.alias(name=f"__PKG__{pkg}__", asname=alias.asname))
            else:
                new_names.append(alias)
        return ast.Import(names=new_names)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.AST:
        if node.level == 0 and node.module is not None:
            pkg = self._match_pkg(node.module)
            if pkg is not None:
                return ast.ImportFrom(
                    module=f"__PKG__{pkg}__",
                    names=node.names,
                    level=node.level,
                )
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, str):
            for pkg in self.packages:
                if node.value.startswith(pkg + "."):
                    return ast.Constant(value=f"__PKG_STR__{pkg}__", kind=node.kind)
        return node


def _normalized_ast_dump(source: str, packages: set[str]) -> str | None:
    """Python ソースを正規化 AST ダンプに変換する。構文エラー時は None を返す。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    normalized = _TestAstNormalizer(packages).visit(tree)
    return ast.dump(normalized, include_attributes=False)


def _read_checkpoint_text(repo_dir: Path, checkpoint: str, rel_path: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{checkpoint}:{rel_path}"],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        return proc.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _read_working_text(repo_dir: Path, rel_path: str) -> str | None:
    target = repo_dir / rel_path
    if not target.is_file():
        return None
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def run_refactor_check(
    repo_dir: Path,
    checkpoint: str,
    title: str,
    plan_rel_path: str = "PLAN.md",
) -> dict[str, Any]:
    """GATE-27: 振る舞いを保つステップの変更制約を検査して結果辞書を返す。"""
    violations: list[dict[str, str]] = []
    changed_test_files: list[str] = []

    if is_red_first_task(title):
        violations.append({"file": plan_rel_path, "kind": "MIXED_DECLARATION"})

    changes = _collect_changes(repo_dir, checkpoint)
    packages = discover_product_packages(repo_dir)

    for rel_path, status in sorted(changes.items()):
        if is_target_python_test_file(rel_path):
            if status == "A":
                violations.append({"file": rel_path, "kind": "NEW_TEST_FILE"})
            elif status == "D":
                violations.append({"file": rel_path, "kind": "DELETED_TEST_FILE"})
            else:
                changed_test_files.append(rel_path)
                before_src = _read_checkpoint_text(repo_dir, checkpoint, rel_path)
                after_src = _read_working_text(repo_dir, rel_path)
                before_dump = _normalized_ast_dump(before_src, packages) if before_src is not None else None
                after_dump = _normalized_ast_dump(after_src, packages) if after_src is not None else None
                if before_dump is None or after_dump is None or before_dump != after_dump:
                    violations.append({"file": rel_path, "kind": "TEST_SEMANTICS_CHANGED"})
        else:
            if rel_path != plan_rel_path and rel_path != "LESSONS.md" and not rel_path.endswith(".py"):
                violations.append({"file": rel_path, "kind": "OTHER_FILE_CHANGED"})

    result = "PRESERVED" if not violations else "VIOLATION"
    return {
        "result": result,
        "violations": violations,
        "changed_test_files": changed_test_files,
        "counts": dict(_EMPTY_COUNTS),
        "modified": [],
        "moved": [],
        "added": [],
        "removed": [],
        "module_level_changed": [],
    }
