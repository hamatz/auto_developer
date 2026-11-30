"""GATE-27: 振る舞いを保つステップ (Refactor:) の変更制約検査。"""

from __future__ import annotations

import ast
import copy
import hashlib
import subprocess
from pathlib import Path
from typing import Any

from auto_developer.verifier import is_red_first_task, is_target_python_test_file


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


_PROD_MARKER = "__PROD_MOD__"


def _modules_from_py_paths(py_paths: list[str], has_src: bool) -> tuple[set[str], set[str]]:
    """`.py` の相対パス一覧から `(製品パッケージ集合, 製品モジュール集合)` を求める。"""
    prefix = "src/" if has_src else ""
    packages: set[str] = set()
    for path in py_paths:
        if prefix and not path.startswith(prefix):
            continue
        rel = path[len(prefix):] if prefix else path
        parts = rel.split("/")
        if len(parts) == 2 and parts[1] == "__init__.py":
            packages.add(parts[0])

    modules: set[str] = set()
    for path in py_paths:
        if prefix and not path.startswith(prefix):
            continue
        rel = path[len(prefix):] if prefix else path
        parts = rel.split("/")
        if not parts or parts[0] not in packages or not parts[-1].endswith(".py"):
            continue
        if parts[-1] == "__init__.py":
            modules.add(".".join(parts[:-1]))
        else:
            modules.add(".".join([*parts[:-1], parts[-1][:-3]]))
    return packages, modules


def _discover_checkpoint_modules(repo_dir: Path, checkpoint: str) -> tuple[set[str], set[str]]:
    """チェックポイントのコミットから製品パッケージと製品モジュールの一覧を求める。"""
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "-z", checkpoint],
        cwd=repo_dir,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-tree failed during refactor check: {err}")
    all_paths = [tok.decode("utf-8", errors="replace") for tok in proc.stdout.split(b"\x00") if tok]
    has_src = any(p.startswith("src/") for p in all_paths)
    py_paths = [p for p in all_paths if p.endswith(".py")]
    return _modules_from_py_paths(py_paths, has_src)


def _discover_working_modules(repo_dir: Path) -> tuple[set[str], set[str]]:
    """作業ツリーから製品パッケージと製品モジュールの一覧を求める。"""
    src_dir = repo_dir / "src"
    has_src = src_dir.is_dir()
    search_root = src_dir if has_src else repo_dir
    if not search_root.is_dir():
        return set(), set()
    packages = discover_product_packages(repo_dir)
    modules: set[str] = set()
    for pkg in packages:
        for py_file in (search_root / pkg).rglob("*.py"):
            rel_parts = py_file.relative_to(search_root).parts
            if "__pycache__" in rel_parts:
                continue
            if rel_parts[-1] == "__init__.py":
                modules.add(".".join(rel_parts[:-1]))
            else:
                modules.add(".".join([*rel_parts[:-1], rel_parts[-1][:-3]]))
    return packages, modules


class _TestAstNormalizer(ast.NodeTransformer):
    """製品モジュールの import・束縛名・先頭モジュール文字列を共通プレースホルダーへ正規化する。"""

    def __init__(self, packages: set[str], modules: set[str]) -> None:
        self.packages = sorted(packages, key=len, reverse=True)
        self.modules = modules
        self.modules_desc = sorted(modules, key=len, reverse=True)
        self.bound_module_names: set[str] = set()

    def visit_Import(self, node: ast.Import) -> ast.AST | None:
        kept: list[ast.alias] = []
        for alias in node.names:
            if alias.name in self.modules:
                bound = alias.asname if alias.asname is not None else alias.name.split(".")[0]
                self.bound_module_names.add(bound)
            else:
                kept.append(alias)
        if not kept:
            return None
        return ast.Import(names=kept)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.AST | None:
        if node.level == 0 and node.module is not None and node.module in self.modules:
            kept: list[ast.alias] = []
            for alias in node.names:
                candidate = f"{node.module}.{alias.name}"
                if alias.name != "*" and candidate in self.modules:
                    bound = alias.asname if alias.asname is not None else alias.name
                    self.bound_module_names.add(bound)
                else:
                    kept.append(alias)
            if not kept:
                return None
            return ast.ImportFrom(
                module=_PROD_MARKER,
                names=kept,
                level=node.level,
            )
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, str) and any(
            node.value.startswith(pkg + ".") for pkg in self.packages
        ):
            for mod in self.modules_desc:
                if node.value == mod or node.value.startswith(mod + "."):
                    remainder = node.value[len(mod):]
                    return ast.Constant(value=f"{_PROD_MARKER}{remainder}", kind=node.kind)
        return node


class _ReplaceBoundModuleNames(ast.NodeTransformer):
    """製品のモジュールに束ねられた名前（`Name`）を共通プレースホルダーへ置き換える。"""

    def __init__(self, bound_names: set[str]) -> None:
        self.bound_names = bound_names

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id in self.bound_names:
            return ast.Name(id=_PROD_MARKER, ctx=node.ctx)
        return node


def _normalized_ast_dump(source: str, packages: set[str], modules: set[str]) -> str | None:
    """Python ソースを正規化 AST ダンプに変換する。構文エラー時は None を返す。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    normalizer = _TestAstNormalizer(packages, modules)
    normalized = normalizer.visit(tree)
    if normalizer.bound_module_names:
        normalized = _ReplaceBoundModuleNames(normalizer.bound_module_names).visit(normalized)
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


def _hash_ast_node(node: ast.AST) -> str:
    """位置情報を除いた AST ノードの SHA-256 ハッシュを返す。"""
    dumped = ast.dump(node, include_attributes=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()


def _extract_module_info(
    source: str | None,
    rel_path: str,
) -> tuple[dict[str, tuple[str, str]], list[str] | None]:
    """モジュールから定義（最上位関数・クラス・クラス直下メソッド）と非定義最上位文を抽出する。"""
    if source is None:
        return {}, []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return {}, None

    defs: dict[str, tuple[str, str]] = {}
    module_level: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qname = f"{rel_path}::{stmt.name}"
            defs[qname] = (stmt.name, _hash_ast_node(stmt))
        elif isinstance(stmt, ast.ClassDef):
            cls_qname = f"{rel_path}::{stmt.name}"
            cls_copy = copy.copy(stmt)
            cls_copy.body = [
                member
                for member in stmt.body
                if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            defs[cls_qname] = (stmt.name, _hash_ast_node(cls_copy))
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    m_qname = f"{rel_path}::{stmt.name}.{member.name}"
                    defs[m_qname] = (member.name, _hash_ast_node(member))
        else:
            module_level.append(ast.dump(stmt, include_attributes=False))
    return defs, module_level


def _build_correspondence_table(
    repo_dir: Path,
    checkpoint: str,
    changes: dict[str, str],
) -> dict[str, Any]:
    """GATE-28: `tests/` 外の変更された `.py` ファイルの定義ごとの対応表を構築する。"""
    all_before: dict[str, tuple[str, str]] = {}
    all_after: dict[str, tuple[str, str]] = {}
    module_level_changed: list[str] = []

    for rel_path, status in sorted(changes.items()):
        if not rel_path.endswith(".py") or rel_path.startswith("tests/"):
            continue
        before_src = None if status == "A" else _read_checkpoint_text(repo_dir, checkpoint, rel_path)
        after_src = None if status == "D" else _read_working_text(repo_dir, rel_path)
        before_defs, before_mod = _extract_module_info(before_src, rel_path)
        after_defs, after_mod = _extract_module_info(after_src, rel_path)
        if before_mod is None or after_mod is None or before_mod != after_mod:
            module_level_changed.append(rel_path)
        all_before.update(before_defs)
        all_after.update(after_defs)

    unchanged_count = 0
    modified: list[str] = []
    disappeared: dict[tuple[str, str], list[str]] = {}
    appeared: dict[tuple[str, str], list[str]] = {}

    for qname, (def_name, h) in sorted(all_before.items()):
        if qname in all_after:
            _, after_h = all_after[qname]
            if h == after_h:
                unchanged_count += 1
            else:
                modified.append(qname)
        else:
            disappeared.setdefault((def_name, h), []).append(qname)

    for qname, (def_name, h) in sorted(all_after.items()):
        if qname not in all_before:
            appeared.setdefault((def_name, h), []).append(qname)

    moved: list[dict[str, str]] = []
    removed: list[str] = []
    added: list[str] = []

    for key in sorted(set(disappeared) | set(appeared)):
        from_list = disappeared.get(key, [])
        to_list = appeared.get(key, [])
        pair_count = min(len(from_list), len(to_list))
        for i in range(pair_count):
            moved.append({"from": from_list[i], "to": to_list[i]})
        removed.extend(from_list[pair_count:])
        added.extend(to_list[pair_count:])

    moved.sort(key=lambda item: (item["from"], item["to"]))
    modified.sort()
    added.sort()
    removed.sort()
    module_level_changed.sort()

    counts = {
        "unchanged": unchanged_count,
        "modified": len(modified),
        "moved": len(moved),
        "added": len(added),
        "removed": len(removed),
        "module_level_changed": len(module_level_changed),
    }
    return {
        "counts": counts,
        "modified": modified,
        "moved": moved,
        "added": added,
        "removed": removed,
        "module_level_changed": module_level_changed,
    }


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
    chk_packages, chk_modules = _discover_checkpoint_modules(repo_dir, checkpoint)
    wrk_packages, wrk_modules = _discover_working_modules(repo_dir)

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
                before_dump = (
                    _normalized_ast_dump(before_src, chk_packages, chk_modules)
                    if before_src is not None
                    else None
                )
                after_dump = (
                    _normalized_ast_dump(after_src, wrk_packages, wrk_modules)
                    if after_src is not None
                    else None
                )
                if before_dump is None or after_dump is None or before_dump != after_dump:
                    violations.append({"file": rel_path, "kind": "TEST_SEMANTICS_CHANGED"})
        else:
            if rel_path != plan_rel_path and rel_path != "LESSONS.md" and not rel_path.endswith(".py"):
                violations.append({"file": rel_path, "kind": "OTHER_FILE_CHANGED"})

    correspondence = _build_correspondence_table(repo_dir, checkpoint, changes)
    result = "PRESERVED" if not violations else "VIOLATION"
    return {
        "result": result,
        "violations": violations,
        "changed_test_files": changed_test_files,
        "counts": correspondence["counts"],
        "modified": correspondence["modified"],
        "moved": correspondence["moved"],
        "added": correspondence["added"],
        "removed": correspondence["removed"],
        "module_level_changed": correspondence["module_level_changed"],
    }
