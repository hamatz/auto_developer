"""独立監査（AUDIT）。監査役の実行、差分の分割、指摘の解決、教訓の差し込み。"""

from __future__ import annotations

from auto_developer.audit.base import VALID_STATUSES, AuditConfig, AuditFinding, AuditRunner
from auto_developer.audit.diff_chunks import (
    DEFAULT_AUDIT_PATHSPECS,
    pack_audit_diff_chunks,
    split_git_diff_by_file,
    verify_audit_chunks_match_full_diff,
)
from auto_developer.audit.family import (
    detect_model_family,
    resolve_model_family,
    resolve_model_family_safe,
    verify_model_independence,
)
from auto_developer.audit.lessons import LessonEntry, LessonInjector
from auto_developer.audit.resolution import AuditResolutionManager
from auto_developer.audit.runner import IndependentAuditRunner, extract_thinking_tokens

__all__ = [
    "DEFAULT_AUDIT_PATHSPECS",
    "VALID_STATUSES",
    "AuditConfig",
    "AuditFinding",
    "AuditResolutionManager",
    "AuditRunner",
    "IndependentAuditRunner",
    "LessonEntry",
    "LessonInjector",
    "detect_model_family",
    "extract_thinking_tokens",
    "pack_audit_diff_chunks",
    "resolve_model_family",
    "resolve_model_family_safe",
    "split_git_diff_by_file",
    "verify_audit_chunks_match_full_diff",
    "verify_model_independence",
]
