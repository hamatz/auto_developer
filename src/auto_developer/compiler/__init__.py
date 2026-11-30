"""Spec Compiler（auto-dev compile）。設計書から IR を検査し、SPEC・PLAN・契約書の下書きを作る。"""

from __future__ import annotations

from auto_developer.compiler.base import IR_SCHEMA_VERSION, CompileIssue, _add_error
from auto_developer.compiler.check import check_ir_file
from auto_developer.compiler.emit import emit_ir_drafts
from auto_developer.compiler.emit_spec_plan import render_draft_header
from auto_developer.compiler.outline import (
    anchor_source_range,
    format_anchor_text,
    format_outline_text,
    outline_design_file,
)
from auto_developer.compiler.schema import validate_ir_schema
from auto_developer.compiler.sources import validate_ir_sources

__all__ = [
    "IR_SCHEMA_VERSION",
    "CompileIssue",
    "_add_error",
    "anchor_source_range",
    "check_ir_file",
    "emit_ir_drafts",
    "format_anchor_text",
    "format_outline_text",
    "outline_design_file",
    "render_draft_header",
    "validate_ir_schema",
    "validate_ir_sources",
]
