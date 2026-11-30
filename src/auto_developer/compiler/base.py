"""Spec Compiler の共通の型（指摘・出力の言語）と、ID の書式。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

IR_SCHEMA_VERSION = "auto-dev-ir/1"


CHECK_OUTPUT_SCHEMA_VERSION = "auto-dev-compile-check/1"


REQ_ID_RE = re.compile(r"^[A-Z]+-[0-9]+$")


AC_ID_RE = re.compile(r"^AC-[0-9]+$")


DECISION_ID_RE = re.compile(r"^D-[0-9]+$")


@dataclass(frozen=True)
class CompileIssue:
    """Single validation error or warning from `auto-dev compile --check`."""

    severity: Literal["ERROR", "WARN"]
    rule: str
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "rule": self.rule,
            "location": self.location,
            "message": self.message,
        }

    def format_line(self) -> str:
        return f"{self.severity} {self.rule} {self.location}: {self.message}"


def _is_non_empty_str(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _add_error(errors: list[CompileIssue], location: str, message: str, rule: str = "F-1") -> None:
    errors.append(CompileIssue(severity="ERROR", rule=rule, location=location, message=message))


def _add_warning(warnings: list[CompileIssue], location: str, message: str, rule: str = "F-1") -> None:
    warnings.append(CompileIssue(severity="WARN", rule=rule, location=location, message=message))


EmitLang = Literal["ja", "en"]
