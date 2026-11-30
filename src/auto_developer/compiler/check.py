"""compile --check（形・出典・規則の検査をまとめて行う）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from auto_developer.compiler.base import (
    CHECK_OUTPUT_SCHEMA_VERSION,
    IR_SCHEMA_VERSION,
    CompileIssue,
    _add_error,
)
from auto_developer.compiler.lint import _parse_spec_section4_ids, lint_ir
from auto_developer.compiler.schema import validate_ir_schema
from auto_developer.compiler.sources import validate_ir_sources


def check_ir_file(
    ir_path: Path,
    work_dir: Path | None = None,
    spec_path: Path | None = None,
) -> tuple[int, dict[str, Any], list[CompileIssue]]:
    """Load and validate an IR JSON file.

    Returns (exit_code, json_payload, issues).
    Exit codes: 0 = OK, 1 = validation error, 2 = unreadable/invalid JSON/wrong schema.
    """
    issues: list[CompileIssue] = []
    root_dir = work_dir or Path.cwd()

    spec_section4_ids: set[str] | None = None
    target_spec: Path | None = spec_path
    explicit_spec = spec_path is not None
    if target_spec is None:
        candidate = root_dir / "SPEC.md"
        if candidate.exists():
            target_spec = candidate

    if target_spec is not None:
        try:
            if not target_spec.exists():
                raise FileNotFoundError(f"SPEC file not found: {target_spec}")
            if not target_spec.is_file():
                raise IsADirectoryError(f"SPEC path is not a regular file: {target_spec}")
            spec_text = target_spec.read_text(encoding="utf-8")
            spec_section4_ids = _parse_spec_section4_ids(spec_text)
        except (OSError, UnicodeDecodeError) as exc:
            if explicit_spec or target_spec.exists():
                _add_error(issues, str(target_spec), f"failed to read SPEC file: {exc}")
                payload_err: dict[str, Any] = {
                    "schema": CHECK_OUTPUT_SCHEMA_VERSION,
                    "errors": [i.to_dict() for i in issues],
                    "warnings": [],
                }
                return 2, payload_err, issues
    try:
        raw = ir_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _add_error(issues, str(ir_path), f"failed to read IR file: {exc}")
        payload: dict[str, Any] = {
            "schema": CHECK_OUTPUT_SCHEMA_VERSION,
            "errors": [i.to_dict() for i in issues],
            "warnings": [],
        }
        return 2, payload, issues

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        _add_error(issues, str(ir_path), f"invalid JSON: {exc}")
        payload = {
            "schema": CHECK_OUTPUT_SCHEMA_VERSION,
            "errors": [i.to_dict() for i in issues],
            "warnings": [],
        }
        return 2, payload, issues

    if not isinstance(data, dict):
        _add_error(issues, "<root>", "IR JSON root must be an object")
        payload = {
            "schema": CHECK_OUTPUT_SCHEMA_VERSION,
            "errors": [i.to_dict() for i in issues],
            "warnings": [],
        }
        return 2, payload, issues

    if data.get("schema") != IR_SCHEMA_VERSION:
        _add_error(
            issues,
            "schema",
            f"expected {IR_SCHEMA_VERSION!r}, got {data.get('schema')!r}",
        )
        payload = {
            "schema": CHECK_OUTPUT_SCHEMA_VERSION,
            "errors": [i.to_dict() for i in issues],
            "warnings": [],
        }
        return 2, payload, issues

    errors, warnings = validate_ir_schema(data)
    validate_ir_sources(data, root_dir, errors, warnings)
    lint_ir(data, errors, warnings, spec_section4_ids=spec_section4_ids)
    all_issues = [*errors, *warnings]
    payload = {
        "schema": CHECK_OUTPUT_SCHEMA_VERSION,
        "errors": [e.to_dict() for e in errors],
        "warnings": [w.to_dict() for w in warnings],
    }
    exit_code = 1 if errors else 0
    return exit_code, payload, all_issues
