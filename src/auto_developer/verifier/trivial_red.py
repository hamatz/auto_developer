"""自明な Red（TRIVIAL_RED）の判定のための、テストの構文木の解析。"""

from __future__ import annotations

import ast
import builtins
import contextlib
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def _eval_constant_expr(node: ast.AST, var_env: dict[str, Any] | None = None) -> tuple[bool, Any]:
    """リテラル定数、符号付き定数、定数変数、定数同士の四則演算等を安全に評価する。"""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.Name):
        if var_env is not None and node.id in var_env:
            return True, var_env[node.id]
        if node.id in ("True", "False", "None"):
            val_map = {"True": True, "False": False, "None": None}
            return True, val_map[node.id]
        return False, None
    if isinstance(node, (ast.List, ast.Tuple)):
        elems = []
        for elt in node.elts:
            ok, v = _eval_constant_expr(elt, var_env)
            if not ok:
                return False, None
            elems.append(v)
        return True, list(elems) if isinstance(node, ast.List) else tuple(elems)
    if isinstance(node, ast.Set):
        s_elems = set()
        for elt in node.elts:
            ok, v = _eval_constant_expr(elt, var_env)
            if not ok:
                return False, None
            try:
                s_elems.add(v)
            except TypeError:
                return False, None
        return True, s_elems
    if isinstance(node, ast.Dict):
        d = {}
        for k, v in zip(node.keys, node.values):
            if k is None:
                return False, None
            ok_k, vk = _eval_constant_expr(k, var_env)
            ok_v, vv = _eval_constant_expr(v, var_env)
            if not (ok_k and ok_v):
                return False, None
            try:
                d[vk] = vv
            except TypeError:
                return False, None
        return True, d
    if isinstance(node, ast.UnaryOp):
        ok, val = _eval_constant_expr(node.operand, var_env)
        if ok and isinstance(val, (int, float)):
            if isinstance(node.op, ast.USub):
                return True, -val
            if isinstance(node.op, ast.UAdd):
                return True, +val
        if ok and isinstance(node.op, ast.Not):
            return True, not val
    if isinstance(node, ast.BinOp):
        ok_l, val_l = _eval_constant_expr(node.left, var_env)
        ok_r, val_r = _eval_constant_expr(node.right, var_env)
        if (
            ok_l
            and ok_r
            and isinstance(val_l, (int, float, str))
            and isinstance(val_r, (int, float, str))
        ):
            with contextlib.suppress(TypeError, ValueError, ArithmeticError):
                if isinstance(node.op, ast.Add):
                    return True, val_l + val_r  # type: ignore[operator]
                if isinstance(node.op, ast.Sub) and isinstance(val_l, (int, float)) and isinstance(val_r, (int, float)):
                    return True, val_l - val_r
                if isinstance(node.op, ast.Mult) and isinstance(val_l, (int, float)) and isinstance(val_r, (int, float)):
                    return True, val_l * val_r
    return False, None


def _is_assert_call(call: ast.Call) -> bool:
    if (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
    ):
        attr = call.func.attr
        return attr.startswith("assert") or attr == "fail"
    return False


_BUILTIN_NAMES: set[str] = set(dir(builtins))


_STDLIB_MODULE_NAMES: set[str] = set(getattr(sys, "stdlib_module_names", ())) | {
    "ast",
    "contextlib",
    "hashlib",
    "json",
    "math",
    "os",
    "pathlib",
    "re",
    "shutil",
    "signal",
    "stat",
    "subprocess",
    "sys",
    "tempfile",
    "time",
    "unittest",
}


_NON_PRODUCT_ORIGINS: set[str] = _STDLIB_MODULE_NAMES | {
    "builtins",
    "self",
    "unittest",
    "test_local_helper",
}


def _get_root_name(node: ast.AST) -> str | None:
    curr = node
    while isinstance(curr, ast.Attribute):
        curr = curr.value
    if isinstance(curr, ast.Name):
        return curr.id
    return None


def _get_effective_origin(name: str, var_origins: dict[str, Any]) -> str | None:
    """var_origins (dict[str, str] または dict[str, set[str]]) から有効な起源を解決する (AUD-501)。
    同一変数に複数起源が存在する場合、プロダクト起源を最優先し、発振を防ぐ。
    """
    val = var_origins.get(name)
    if val is None:
        return None
    if isinstance(val, str):
        return val
    if isinstance(val, (set, list, tuple)):
        for o in val:
            if isinstance(o, str) and o not in _NON_PRODUCT_ORIGINS:
                return str(o)
        if val:
            first = next(iter(val))
            if isinstance(first, str):
                return str(first)
    return None


def _resolve_expr_origin(
    expr: ast.AST,
    imported_symbols: dict[str, str],
    imported_modules: dict[str, str],
    var_origins: dict[str, Any],
) -> str | None:
    """式 (Name / Attribute / Call / Literal) の解決元パッケージ・モジュール名または 'builtins' / 'self' / 'test_local_helper' を特定する (AUD-202 / AUD-301 / AUD-501)。"""
    if isinstance(expr, (ast.Constant, ast.List, ast.Dict, ast.Set, ast.Tuple)):
        return "builtins"
    if isinstance(expr, ast.Name):
        if expr.id == "self":
            return "self"
        eff = _get_effective_origin(expr.id, var_origins)
        if eff is not None:
            return eff
        if expr.id in imported_symbols:
            return imported_symbols[expr.id]
        if expr.id in imported_modules:
            return imported_modules[expr.id]
        if expr.id in _BUILTIN_NAMES:
            return "builtins"
        if expr.id in _STDLIB_MODULE_NAMES:
            return expr.id
        return None
    if isinstance(expr, ast.Attribute):
        # self.<attr> の属性アクセス (例: self.runner: AUD-601)
        if isinstance(expr.value, ast.Name) and expr.value.id == "self":
            eff = _get_effective_origin(f"self.{expr.attr}", var_origins)
            if eff is not None:
                return eff
        val_origin = _resolve_expr_origin(expr.value, imported_symbols, imported_modules, var_origins)
        if val_origin and val_origin != "self":
            return val_origin
        root_name = _get_root_name(expr)
        if root_name:
            if root_name == "self":
                return "self"
            eff = _get_effective_origin(root_name, var_origins)
            if eff is not None:
                return eff
            if root_name in imported_modules:
                return imported_modules[root_name]
            if root_name in imported_symbols:
                return imported_symbols[root_name]
            if root_name in _STDLIB_MODULE_NAMES:
                return root_name
        return None
    if isinstance(expr, ast.Call):
        is_getattr = (
            (isinstance(expr.func, ast.Name) and expr.func.id == "getattr")
            or (
                isinstance(expr.func, ast.Attribute)
                and isinstance(expr.func.value, ast.Name)
                and expr.func.value.id in ("builtins", "__builtins__")
                and expr.func.attr == "getattr"
            )
        )
        if is_getattr and len(expr.args) >= 1:
            return _resolve_expr_origin(expr.args[0], imported_symbols, imported_modules, var_origins)
        # 一般の関数・コンストラクタ呼出 (int("1"), str(x), pathlib.Path("."), etc.: AUD-401)
        func_origin = _resolve_expr_origin(expr.func, imported_symbols, imported_modules, var_origins)
        if func_origin:
            return func_origin
        return None
    return None


def _inspect_helper_fn_origins(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
    imported_symbols: dict[str, str],
    imported_modules: dict[str, str],
    base_origins: dict[str, Any],
) -> set[str]:
    """ヘルパー関数の return 式および内部代入から解決されるプロダクト起源を特定する (AUD-701)。"""
    res_origins: set[str] = set()
    local_origins: dict[str, set[str]] = {
        k: set(v) if isinstance(v, (set, list, tuple)) else {str(v)} for k, v in base_origins.items()
    }
    for s in ast.walk(fn_node):
        if isinstance(s, ast.Assign):
            orig = _resolve_expr_origin(s.value, imported_symbols, imported_modules, local_origins)
            if orig:
                for t in s.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            local_origins.setdefault(n.id, set()).add(orig)
        elif isinstance(s, ast.Return) and s.value is not None:
            ret_orig = _resolve_expr_origin(s.value, imported_symbols, imported_modules, local_origins)
            if ret_orig and ret_orig not in _NON_PRODUCT_ORIGINS:
                res_origins.add(ret_orig)
    return res_origins


def _has_causal_dependency(
    node: ast.AST,
    dependent_vars: set[str],
    imported_symbols: dict[str, str] | None = None,
    imported_modules: dict[str, str] | None = None,
    var_origins: dict[str, Any] | None = None,
) -> bool:
    """ノードがプロダクト関数呼出または因果依存変数を含んでいるかを判定する (AUD-401)。"""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in dependent_vars:
            return True
        if isinstance(sub, ast.Call) and not _is_assert_call(sub):
            origin = _resolve_expr_origin(
                sub.func,
                imported_symbols or {},
                imported_modules or {},
                var_origins or {},
            )
            # 呼出先が非プロダクト (builtins, stdlib, self, test_local_helper) でない場合はプロダクト呼出
            if origin not in _NON_PRODUCT_ORIGINS:
                return True
            # 非プロダクト呼出であっても、引数に因果依存変数またはプロダクト呼出が含まれていれば依存あり
            if any(
                _has_causal_dependency(arg, dependent_vars, imported_symbols, imported_modules, var_origins)
                for arg in sub.args
            ):
                return True
    return False


def _is_product_or_causal_call(
    call: ast.Call,
    dependent_vars: set[str] | None = None,
    func_node: ast.AST | None = None,
) -> bool:
    """呼出がプロダクトコードまたは因果依存変数に紐づく有効な呼出かを判定する (機能OOO.2 / AUD-003 Cycle 33 / AUD-002 Cycle 34 / AUD-020 Cycle 36 / AUD-101 Cycle 37 / AUD-202 Cycle 38 / AUD-301 Cycle 39)。
    アサーション呼出、因果依存のない孤立した Python 組み込み関数呼出 (int("1") など)、
    リテラル・定数に対するメソッド呼出 ("1".upper() など)、
    TestCase 自身のメソッド呼出 (self.id() など)、
    テスト内ローカルヘルパー呼出 (helper() など)、
    および標準ライブラリモジュール・関数呼出 (os.getcwd(), o.getcwd(), getcwd(), cwd(), getattr(os, 'getcwd') など) は除外する。
    """
    if _is_assert_call(call):
        return False

    imported_symbols: dict[str, str] = getattr(func_node, "_imported_symbols", {}) if func_node else {}
    imported_modules: dict[str, str] = getattr(func_node, "_imported_modules", {}) if func_node else {}
    var_origins: dict[str, Any] = getattr(func_node, "_var_origins", {}) if func_node else {}

    if isinstance(call.func, ast.Attribute):
        # builtins モジュール経由の呼出 (builtins.int(...) 等)
        if isinstance(call.func.value, ast.Name) and call.func.value.id in ("builtins", "__builtins__"):
            if call.func.attr not in _BUILTIN_NAMES:
                return True
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))
        # リテラル定数に対するメソッド呼出 ("1".upper(), [].append(1) 等) はプロダクト呼出ではない
        if isinstance(call.func.value, (ast.Constant, ast.List, ast.Dict, ast.Set, ast.Tuple)):
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))
        is_const, _ = _eval_constant_expr(call.func.value)
        if is_const:
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))
        # TestCase 自身のメソッド呼出 (self.id(), self.shortDescription() 等: AUD-301)
        if isinstance(call.func.value, ast.Name) and call.func.value.id == "self":
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))

        # 標準ライブラリ、builtins、self、テスト内ローカル定義等 (非プロダクト呼出: AUD-020 / AUD-101 / AUD-202 / AUD-301)
        root_name = _get_root_name(call.func)
        orig_mod = imported_modules.get(root_name) if root_name else None
        from_mod = imported_symbols.get(root_name) if root_name else None
        root_origin = _get_effective_origin(root_name, var_origins) if root_name else None
        val_origin = _resolve_expr_origin(call.func.value, imported_symbols, imported_modules, var_origins)

        # レシーバオブジェクト (val_origin) がプロダクト起源の場合、root_name が "self" (例: self.runner) であってもプロダクト呼出として承認 (AUD-601)
        if val_origin is not None and val_origin not in _NON_PRODUCT_ORIGINS:
            return True

        if any(
            o in _NON_PRODUCT_ORIGINS
            for o in (root_name, orig_mod, from_mod, root_origin, val_origin)
            if o is not None
        ):
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars, imported_symbols, imported_modules, var_origins) for arg in call.args))

        # プロダクト起源の確認: root_name が dependent_vars に含まれるか、モジュール・シンボル起源がプロダクトである場合のみ True (AUD-501)
        is_product = (
            (root_name is not None and root_name in (dependent_vars or set()))
            or (orig_mod is not None and orig_mod not in _NON_PRODUCT_ORIGINS)
            or (from_mod is not None and from_mod not in _NON_PRODUCT_ORIGINS)
            or (root_origin is not None and root_origin not in _NON_PRODUCT_ORIGINS)
            or (val_origin is not None and val_origin not in _NON_PRODUCT_ORIGINS)
        )
        if is_product:
            return True
        return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars, imported_symbols, imported_modules, var_origins) for arg in call.args))

    if isinstance(call.func, ast.Name):
        if call.func.id in _BUILTIN_NAMES:
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))
        from_mod = imported_symbols.get(call.func.id)
        func_origin = _get_effective_origin(call.func.id, var_origins)
        if (
            call.func.id in _NON_PRODUCT_ORIGINS
            or from_mod in _NON_PRODUCT_ORIGINS
            or func_origin in _NON_PRODUCT_ORIGINS
            or (from_mod is None and call.func.id not in (dependent_vars or set()) and func_origin is None)
        ):
            return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))
        return True

    return bool(dependent_vars and any(_has_causal_dependency(arg, dependent_vars) for arg in call.args))


def _walk_executable_calls(node: ast.AST) -> Iterator[ast.Call]:
    """遅延評価・ネスト定義（Lambda, FunctionDef等）に潜らず実行可能 Call を走査する (AUD-901)。"""
    if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    if isinstance(node, ast.Call):
        yield node
    for child in ast.iter_child_nodes(node):
        yield from _walk_executable_calls(child)


def _iter_executable_calls(stmts: list[ast.stmt]) -> Iterator[ast.Call]:
    """try ブロック等の文列から、実際に同期実行される Call ノードを列挙する (AUD-901)。
    静的死分岐 (if False:) や関数/ラムダ定義内の呼出を排除する。
    """
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, ast.If):
            is_const, val = _eval_constant_expr(stmt.test)
            if is_const:
                branch = stmt.body if bool(val) else stmt.orelse
                yield from _iter_executable_calls(branch)
            else:
                yield from _walk_executable_calls(stmt.test)
                yield from _iter_executable_calls(stmt.body)
                yield from _iter_executable_calls(stmt.orelse)
            continue
        if isinstance(stmt, (ast.Try, ast.With, ast.For, ast.While)):
            # 複合文の場合は直下の文を再帰探索
            body = getattr(stmt, "body", [])
            yield from _iter_executable_calls(body)
            continue
        yield from _walk_executable_calls(stmt)


def _is_in_try_block_with_call(
    call_node: ast.AST, func_node: ast.AST, dependent_vars: set[str] | None = None
) -> bool:
    """call_node が非アサーション呼出を含む try ブロックの body 内にあるか（例外検証テストの fail を救済）。"""
    for n in ast.walk(func_node):
        if isinstance(n, ast.Try):
            in_body = any(sub is call_node for item in n.body for sub in ast.walk(item))
            if in_body:
                has_call = any(
                    _is_product_or_causal_call(sub, dependent_vars, func_node)
                    for sub in _iter_executable_calls(n.body)
                )
                if has_call:
                    return True
    return False


def _handler_body_exits(stmts: list[ast.stmt]) -> bool:
    """except ハンドラの直接の文列が正常脱出 (return) するかを判定する (機能OOO.2 / AUD-003 Cycle 32 / AUD-801)。
    nested def/lambda 内の return や dead branch (if False: return) による偽装脱出を排除する。
    なお、raise による再送出はテストを ERROR にするため、後続の self.fail() を救済する正常脱出としては認めない (AUD-801)。
    """
    for stmt in stmts:
        if isinstance(stmt, ast.Return):
            return True
        if isinstance(stmt, ast.If):
            is_const, val = _eval_constant_expr(stmt.test)
            if is_const:
                branch = stmt.body if bool(val) else stmt.orelse
                if _handler_body_exits(branch):
                    return True
            elif _handler_body_exits(stmt.body) and _handler_body_exits(stmt.orelse):
                return True
    return False


def _is_preceded_by_try_with_call(
    call_node: ast.AST, func_node: ast.AST, dependent_vars: set[str] | None = None
) -> bool:
    """call_node がプロダクト呼出を含む try-except ブロックの直後（例外発生期待の fail）にあるかを判定する (機能OOO.2 / AUD-003 Cycle 33 / AUD-901)。"""
    for node in ast.walk(func_node):
        for attr in ("body", "orelse", "finalbody"):
            stmts = getattr(node, attr, None)
            if isinstance(stmts, list):
                for idx, stmt in enumerate(stmts):
                    if any(sub is call_node for sub in ast.walk(stmt)):
                        for prev in stmts[:idx]:
                            if isinstance(prev, ast.Try):
                                has_call = any(
                                    _is_product_or_causal_call(sub, dependent_vars, func_node)
                                    for sub in _iter_executable_calls(prev.body)
                                )
                                all_handlers_exit = (
                                    len(prev.handlers) > 0
                                    and all(_handler_body_exits(h.body) for h in prev.handlers)
                                )
                                if has_call and all_handlers_exit:
                                    return True
    return False


def _is_in_guarded_branch_with_call(
    call_node: ast.AST,
    func_node: ast.AST,
    dependent_vars: set[str],
) -> bool:
    """call_node がプロダクト呼出または因果依存変数を含む条件分岐 (If/While) の配下にあるかを判定する (機能OOO.2)。"""
    for n in ast.walk(func_node):
        if isinstance(n, (ast.If, ast.While)):
            in_body = any(sub is call_node for item in n.body for sub in ast.walk(item))
            in_orelse = any(sub is call_node for item in n.orelse for sub in ast.walk(item))
            if (in_body or in_orelse) and _has_causal_dependency(n.test, dependent_vars):
                return True
    return False


def _check_assert_call(
    call: ast.Call,
    var_env: dict[str, Any],
    dependent_vars: set[str],
    func_node: ast.AST,
    trivial_reasons: list[str],
) -> None:
    """アサーション呼出を現在のプログラム状態 (var_env, dependent_vars) で評価する。"""
    if not _is_assert_call(call):
        return

    attr = call.func.attr if isinstance(call.func, ast.Attribute) else ""

    # self.fail() の検証 (例外ガードまたは条件分岐因果ガード下の fail を救済: 機能OOO.2)
    if attr == "fail":
        is_in_try = _is_in_try_block_with_call(call, func_node, dependent_vars)
        is_in_guard = _is_in_guarded_branch_with_call(call, func_node, dependent_vars)
        is_after_try = _is_preceded_by_try_with_call(call, func_node, dependent_vars)
        if not (is_in_try or is_in_guard or is_after_try):
            trivial_reasons.append("Unconditional self.fail() call without exception guard")
        return

    # 引数がプロダクトコード呼出や依存変数に繋がっているか検証
    arg_has_dependency = any(_has_causal_dependency(arg, dependent_vars) for arg in call.args)
    if arg_has_dependency:
        # プロダクトコードとの因果依存があるため Trivial Red ではない
        return

    # 因果依存がない引数の固定値比較失敗判定
    if attr in ("assertEqual", "assertEquals") and len(call.args) >= 2:
        is_c1, v1 = _eval_constant_expr(call.args[0], var_env)
        is_c2, v2 = _eval_constant_expr(call.args[1], var_env)
        if is_c1 and is_c2 and v1 != v2:
            trivial_reasons.append(f"Constant equality mismatch without causal dependency: {v1!r} == {v2!r}")
    elif attr in ("assertNotEqual", "assertNotEquals") and len(call.args) >= 2:
        is_c1, v1 = _eval_constant_expr(call.args[0], var_env)
        is_c2, v2 = _eval_constant_expr(call.args[1], var_env)
        if is_c1 and is_c2 and v1 == v2:
            trivial_reasons.append(f"Constant inequality mismatch without causal dependency: {v1!r} != {v2!r}")
    elif attr in ("assertTrue", "assert_") and len(call.args) >= 1:
        is_c, val = _eval_constant_expr(call.args[0], var_env)
        if is_c and not bool(val):
            trivial_reasons.append(f"Constant assertTrue({val!r}) failure without causal dependency")
    elif attr == "assertFalse" and len(call.args) >= 1:
        is_c, val = _eval_constant_expr(call.args[0], var_env)
        if is_c and bool(val):
            trivial_reasons.append(f"Constant assertFalse({val!r}) failure without causal dependency")
    elif attr == "assertIsNone" and len(call.args) >= 1:
        is_c, val = _eval_constant_expr(call.args[0], var_env)
        if is_c and val is not None:
            trivial_reasons.append(f"Constant assertIsNone({val!r}) failure without causal dependency")
    elif attr == "assertIsNotNone" and len(call.args) >= 1:
        is_c, val = _eval_constant_expr(call.args[0], var_env)
        if is_c and val is None:
            trivial_reasons.append("Constant assertIsNotNone(None) failure without causal dependency")


def _process_stmts_in_order(
    stmts: list[ast.stmt],
    var_env: dict[str, Any],
    dependent_vars: set[str],
    func_node: ast.AST,
    trivial_reasons: list[str],
) -> None:
    """文を実行順序 (Program Order) に沿って走査し、変数の最新状態を維持しながらアサーションを順次検証する (機能OOO.1 / PPP.1 / PPP.2)。"""
    imported_symbols: dict[str, str] = getattr(func_node, "_imported_symbols", {})
    imported_modules: dict[str, str] = getattr(func_node, "_imported_modules", {})
    var_origins: dict[str, Any] = getattr(func_node, "_var_origins", {})

    for stmt in stmts:
        # 1. 複合文の再帰走査
        if isinstance(stmt, ast.If):
            for call in [n for n in ast.walk(stmt.test) if isinstance(n, ast.Call) and _is_assert_call(n)]:
                _check_assert_call(call, var_env, dependent_vars, func_node, trivial_reasons)

            is_c, test_val = _eval_constant_expr(stmt.test, var_env)
            if is_c:
                if bool(test_val):
                    # 静的に True: body のみ実行
                    _process_stmts_in_order(stmt.body, var_env, dependent_vars, func_node, trivial_reasons)
                elif stmt.orelse:
                    # 静的に False: orelse のみ実行 (body は到達不能なので走査抑止: 機能PPP.2)
                    _process_stmts_in_order(stmt.orelse, var_env, dependent_vars, func_node, trivial_reasons)
            else:
                # 動的条件: 実行時まで確定しないため両分岐を走査
                body_env, body_deps = var_env.copy(), dependent_vars.copy()
                _process_stmts_in_order(stmt.body, body_env, body_deps, func_node, trivial_reasons)
                if stmt.orelse:
                    else_env, else_deps = var_env.copy(), dependent_vars.copy()
                    _process_stmts_in_order(stmt.orelse, else_env, else_deps, func_node, trivial_reasons)
                    dependent_vars.update(else_deps)
                dependent_vars.update(body_deps)

                # 分岐内で代入・変更された変数を不確定化（Merge & Uncertainty Protection: 機能PPP.1）
                # 分岐前の古い固定値が後続アサーション判定に誤って逆流・残存しないよう var_env から破棄し dependent_vars に昇格
                assigned_in_branch: set[str] = set()
                for item in stmt.body + stmt.orelse:
                    if isinstance(item, ast.Assign):
                        for t in item.targets:
                            assigned_in_branch.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
                    elif isinstance(item, (ast.AnnAssign, ast.AugAssign)):
                        assigned_in_branch.update(n.id for n in ast.walk(item.target) if isinstance(n, ast.Name))
                    else:
                        for n in ast.walk(item):
                            if isinstance(n, ast.Name) and isinstance(getattr(n, "ctx", None), ast.Store):
                                assigned_in_branch.add(n.id)

                for name in assigned_in_branch:
                    var_env.pop(name, None)
                    dependent_vars.add(name)
            continue

        if isinstance(stmt, ast.Try):
            try_env, try_deps = var_env.copy(), dependent_vars.copy()
            _process_stmts_in_order(stmt.body, try_env, try_deps, func_node, trivial_reasons)
            dependent_vars.update(try_deps)
            for handler in stmt.handlers:
                h_env, h_deps = var_env.copy(), dependent_vars.copy()
                _process_stmts_in_order(handler.body, h_env, h_deps, func_node, trivial_reasons)
                dependent_vars.update(h_deps)
            if stmt.orelse:
                o_env, o_deps = var_env.copy(), dependent_vars.copy()
                _process_stmts_in_order(stmt.orelse, o_env, o_deps, func_node, trivial_reasons)
                dependent_vars.update(o_deps)
            if stmt.finalbody:
                f_env, f_deps = var_env.copy(), dependent_vars.copy()
                _process_stmts_in_order(stmt.finalbody, f_env, f_deps, func_node, trivial_reasons)
                dependent_vars.update(f_deps)

            try_assigned: set[str] = set()
            for item in stmt.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        try_assigned.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
                elif isinstance(item, (ast.AnnAssign, ast.AugAssign)):
                    try_assigned.update(n.id for n in ast.walk(item.target) if isinstance(n, ast.Name))
            for name in try_assigned:
                var_env.pop(name, None)
                dependent_vars.add(name)
            continue

        if isinstance(stmt, ast.While):
            for call in [n for n in ast.walk(stmt.test) if isinstance(n, ast.Call) and _is_assert_call(n)]:
                _check_assert_call(call, var_env, dependent_vars, func_node, trivial_reasons)
            is_c, test_val = _eval_constant_expr(stmt.test, var_env)
            if is_c and not bool(test_val):
                # 静的に False: body は到達不能なので走査抑止 (機能PPP.2)
                if stmt.orelse:
                    _process_stmts_in_order(stmt.orelse, var_env, dependent_vars, func_node, trivial_reasons)
                continue

            _process_stmts_in_order(stmt.body, var_env, dependent_vars, func_node, trivial_reasons)
            if stmt.orelse:
                _process_stmts_in_order(stmt.orelse, var_env, dependent_vars, func_node, trivial_reasons)
            loop_assigned: set[str] = set()
            for item in stmt.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        loop_assigned.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
                elif isinstance(item, (ast.AnnAssign, ast.AugAssign)):
                    loop_assigned.update(n.id for n in ast.walk(item.target) if isinstance(n, ast.Name))
            for name in loop_assigned:
                var_env.pop(name, None)
                dependent_vars.add(name)
            continue

        if isinstance(stmt, ast.For):
            _process_stmts_in_order(stmt.body, var_env, dependent_vars, func_node, trivial_reasons)
            if stmt.orelse:
                _process_stmts_in_order(stmt.orelse, var_env, dependent_vars, func_node, trivial_reasons)
            for_assigned: set[str] = set()
            for_assigned.update(n.id for n in ast.walk(stmt.target) if isinstance(n, ast.Name))
            for item in stmt.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        for_assigned.update(n.id for n in ast.walk(t) if isinstance(n, ast.Name))
                elif isinstance(item, (ast.AnnAssign, ast.AugAssign)):
                    for_assigned.update(n.id for n in ast.walk(item.target) if isinstance(n, ast.Name))
            for name in for_assigned:
                var_env.pop(name, None)
                dependent_vars.add(name)
            continue

        if isinstance(stmt, ast.With):
            for w_item in stmt.items:
                for call in [n for n in ast.walk(w_item.context_expr) if isinstance(n, ast.Call) and _is_assert_call(n)]:
                    _check_assert_call(call, var_env, dependent_vars, func_node, trivial_reasons)
            _process_stmts_in_order(stmt.body, var_env, dependent_vars, func_node, trivial_reasons)
            continue

        # 2. 単文内のアサーション呼出の評価（代入文等の場合も、代入実行前の環境で評価）
        for call in [n for n in ast.walk(stmt) if isinstance(n, ast.Call) and _is_assert_call(n)]:
            _check_assert_call(call, var_env, dependent_vars, func_node, trivial_reasons)

        # 3. 代入文 (Assign, AnnAssign, AugAssign) による環境の更新
        if isinstance(stmt, ast.Assign):
            rhs = stmt.value
            target_names = [n.id for t in stmt.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
            origin = _resolve_expr_origin(rhs, imported_symbols, imported_modules, var_origins)
            if origin:
                for t in stmt.targets:
                    if (
                        isinstance(t, ast.Attribute)
                        and isinstance(t.value, ast.Name)
                        and t.value.id == "self"
                    ):
                        existing_attr = var_origins.setdefault(f"self.{t.attr}", set())
                        if isinstance(existing_attr, set):
                            existing_attr.add(origin)
                        else:
                            var_origins[f"self.{t.attr}"] = {existing_attr, origin}
                for name in target_names:
                    existing = var_origins.setdefault(name, set())
                    if isinstance(existing, set):
                        existing.add(origin)
                    else:
                        var_origins[name] = {existing, origin}
            val_has_dep = _has_causal_dependency(rhs, dependent_vars, imported_symbols, imported_modules, var_origins)
            if val_has_dep:
                for name in target_names:
                    dependent_vars.add(name)
                    var_env.pop(name, None)
            else:
                ok_const, const_val = _eval_constant_expr(rhs, var_env)
                if ok_const:
                    for name in target_names:
                        var_env[name] = const_val
                        dependent_vars.discard(name)
                else:
                    eff_origin = _get_effective_origin(target_names[0], var_origins) if target_names else origin
                    if eff_origin and eff_origin in _NON_PRODUCT_ORIGINS:
                        for name in target_names:
                            dependent_vars.discard(name)
                            var_env.pop(name, None)
                    else:
                        for name in target_names:
                            dependent_vars.add(name)
                            var_env.pop(name, None)

        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            rhs = stmt.value
            target_names = [n.id for n in ast.walk(stmt.target) if isinstance(n, ast.Name)]
            origin = _resolve_expr_origin(rhs, imported_symbols, imported_modules, var_origins)
            if origin:
                if (
                    isinstance(stmt.target, ast.Attribute)
                    and isinstance(stmt.target.value, ast.Name)
                    and stmt.target.value.id == "self"
                ):
                    existing_attr = var_origins.setdefault(f"self.{stmt.target.attr}", set())
                    if isinstance(existing_attr, set):
                        existing_attr.add(origin)
                    else:
                        var_origins[f"self.{stmt.target.attr}"] = {existing_attr, origin}
                for name in target_names:
                    existing = var_origins.setdefault(name, set())
                    if isinstance(existing, set):
                        existing.add(origin)
                    else:
                        var_origins[name] = {existing, origin}
            val_has_dep = _has_causal_dependency(rhs, dependent_vars, imported_symbols, imported_modules, var_origins)
            if val_has_dep:
                for name in target_names:
                    dependent_vars.add(name)
                    var_env.pop(name, None)
            else:
                ok_const, const_val = _eval_constant_expr(rhs, var_env)
                if ok_const:
                    for name in target_names:
                        var_env[name] = const_val
                        dependent_vars.discard(name)
                else:
                    eff_origin = _get_effective_origin(target_names[0], var_origins) if target_names else origin
                    if eff_origin and eff_origin in _NON_PRODUCT_ORIGINS:
                        for name in target_names:
                            dependent_vars.discard(name)
                            var_env.pop(name, None)
                    else:
                        for name in target_names:
                            dependent_vars.add(name)
                            var_env.pop(name, None)

        elif isinstance(stmt, ast.AugAssign):
            target_names = [n.id for n in ast.walk(stmt.target) if isinstance(n, ast.Name)]
            for name in target_names:
                dependent_vars.add(name)
                var_env.pop(name, None)


def check_trivial_red_ast(target: ast.AST | Path | str) -> tuple[bool, str]:
    """候補テストの AST を解析し、自己完結した固定値比較や因果関係のない固定値失敗等の
    偽陽性 Red (Trivial / Fake Red) を静的に検出する (機能MMM.3 / 機能NNN.2 / 機能OOO.1)。
    """
    if isinstance(target, ast.AST):
        tree = target
    elif isinstance(target, Path):
        try:
            tree = ast.parse(target.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            return False, ""
    elif isinstance(target, str):
        try:
            tree = ast.parse(target)
        except (SyntaxError, UnicodeDecodeError):
            return False, ""
    else:
        return False, ""

    imported_symbols: dict[str, str] = {}
    imported_modules: dict[str, str] = {}
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                root_pkg = alias.name.split(".")[0]
                alias_name = alias.asname or alias.name
                imported_modules[alias_name] = root_pkg
                imported_symbols[alias_name] = root_pkg
        elif isinstance(stmt, ast.ImportFrom):
            root_pkg = stmt.module.split(".")[0] if stmt.module else ""
            for alias in stmt.names:
                alias_name = alias.asname or alias.name
                imported_symbols[alias_name] = root_pkg
                imported_modules[alias_name] = root_pkg

    module_var_origins: dict[str, set[str]] = {}
    for stmt in ast.iter_child_nodes(tree):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and not stmt.name.startswith("test"):
            fn_origs = _inspect_helper_fn_origins(stmt, imported_symbols, imported_modules, module_var_origins)
            if fn_origs:
                module_var_origins.setdefault(stmt.name, set()).update(fn_origs)
            else:
                module_var_origins.setdefault(stmt.name, set()).add("test_local_helper")
        elif isinstance(stmt, ast.Assign):
            origin = _resolve_expr_origin(stmt.value, imported_symbols, imported_modules, module_var_origins)
            if origin:
                for t in stmt.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            module_var_origins.setdefault(n.id, set()).add(origin)
            elif isinstance(stmt.value, ast.Lambda):
                for t in stmt.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            module_var_origins.setdefault(n.id, set()).add("test_local_helper")
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            origin = _resolve_expr_origin(stmt.value, imported_symbols, imported_modules, module_var_origins)
            if origin:
                for n in ast.walk(stmt.target):
                    if isinstance(n, ast.Name):
                        module_var_origins.setdefault(n.id, set()).add(origin)
            elif isinstance(stmt.value, ast.Lambda):
                for n in ast.walk(stmt.target):
                    if isinstance(n, ast.Name):
                        module_var_origins.setdefault(n.id, set()).add("test_local_helper")

    class_self_origins: dict[str, set[str]] = {}
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not item.name.startswith("test"):
                        fn_origs = _inspect_helper_fn_origins(item, imported_symbols, imported_modules, module_var_origins)
                        if fn_origs:
                            class_self_origins.setdefault(f"self.{item.name}", set()).update(fn_origs)
                            module_var_origins.setdefault(item.name, set()).update(fn_origs)
                        else:
                            module_var_origins.setdefault(item.name, set()).add("test_local_helper")
                    for s in ast.walk(item):
                        if isinstance(s, ast.Assign):
                            orig = _resolve_expr_origin(s.value, imported_symbols, imported_modules, module_var_origins)
                            if orig:
                                for t in s.targets:
                                    if (
                                        isinstance(t, ast.Attribute)
                                        and isinstance(t.value, ast.Name)
                                        and t.value.id == "self"
                                    ):
                                        class_self_origins.setdefault(f"self.{t.attr}", set()).add(orig)
                        elif (
                            isinstance(s, ast.AnnAssign)
                            and s.value is not None
                            and isinstance(s.target, ast.Attribute)
                            and isinstance(s.target.value, ast.Name)
                            and s.target.value.id == "self"
                        ):
                            orig = _resolve_expr_origin(s.value, imported_symbols, imported_modules, module_var_origins)
                            if orig:
                                class_self_origins.setdefault(f"self.{s.target.attr}", set()).add(orig)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue

        var_origins: dict[str, set[str]] = {k: set(v) for k, v in module_var_origins.items()}
        var_origins.update({k: set(v) for k, v in class_self_origins.items()})
        for sub_node in ast.walk(node):
            if isinstance(sub_node, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub_node is not node:
                fn_origs = _inspect_helper_fn_origins(sub_node, imported_symbols, imported_modules, var_origins)
                if fn_origs:
                    var_origins.setdefault(sub_node.name, set()).update(fn_origs)
                else:
                    var_origins.setdefault(sub_node.name, set()).add("test_local_helper")

        changed = True
        iterations = 0
        while changed and iterations < 20:
            changed = False
            iterations += 1
            for sub_stmt in ast.walk(node):
                if isinstance(sub_stmt, ast.Assign):
                    origin = _resolve_expr_origin(sub_stmt.value, imported_symbols, imported_modules, var_origins)
                    if origin:
                        for t in sub_stmt.targets:
                            if (
                                isinstance(t, ast.Attribute)
                                and isinstance(t.value, ast.Name)
                                and t.value.id == "self"
                            ):
                                existing_attr = var_origins.setdefault(f"self.{t.attr}", set())
                                if origin not in existing_attr:
                                    existing_attr.add(origin)
                                    changed = True
                            for n in ast.walk(t):
                                if isinstance(n, ast.Name):
                                    existing = var_origins.setdefault(n.id, set())
                                    if origin not in existing:
                                        existing.add(origin)
                                        changed = True
                    elif isinstance(sub_stmt.value, ast.Lambda):
                        for t in sub_stmt.targets:
                            for n in ast.walk(t):
                                if isinstance(n, ast.Name):
                                    existing = var_origins.setdefault(n.id, set())
                                    if "test_local_helper" not in existing:
                                        existing.add("test_local_helper")
                                        changed = True
                elif isinstance(sub_stmt, ast.AnnAssign) and sub_stmt.value is not None:
                    origin = _resolve_expr_origin(sub_stmt.value, imported_symbols, imported_modules, var_origins)
                    if origin:
                        if (
                            isinstance(sub_stmt.target, ast.Attribute)
                            and isinstance(sub_stmt.target.value, ast.Name)
                            and sub_stmt.target.value.id == "self"
                        ):
                            existing_attr = var_origins.setdefault(f"self.{sub_stmt.target.attr}", set())
                            if origin not in existing_attr:
                                existing_attr.add(origin)
                                changed = True
                        for n in ast.walk(sub_stmt.target):
                            if isinstance(n, ast.Name):
                                existing = var_origins.setdefault(n.id, set())
                                if origin not in existing:
                                    existing.add(origin)
                                    changed = True
                    elif isinstance(sub_stmt.value, ast.Lambda):
                        for n in ast.walk(sub_stmt.target):
                            if isinstance(n, ast.Name):
                                existing = var_origins.setdefault(n.id, set())
                                if "test_local_helper" not in existing:
                                    existing.add("test_local_helper")
                                    changed = True

        node._imported_symbols = imported_symbols  # type: ignore[attr-defined,union-attr]
        node._imported_modules = imported_modules  # type: ignore[attr-defined,union-attr]
        node._var_origins = var_origins  # type: ignore[attr-defined,union-attr]

        var_env: dict[str, Any] = {}
        dependent_vars: set[str] = set()
        trivial_reasons: list[str] = []

        # 文を実行順序 (Program Order) に沿って走査し、変数の最新状態を維持しながらアサーションを順次検証
        _process_stmts_in_order(node.body, var_env, dependent_vars, node, trivial_reasons)

        if trivial_reasons:
            return (
                True,
                f"Test {node.name} contains trivial assertion without causal dependency: {'; '.join(trivial_reasons)}",
            )

    return False, ""
