"""Spec Compiler (CMP-1..CMP-3): IR validation and design outline extraction."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypeGuard

from auto_developer.boundary import _match_path
from auto_developer.manifest import (
    ManifestValidationError,
    _parse_team_model,
    _parse_team_skills,
    _validate_repo_rel_file_path,
    _validate_team_model_pair,
)

IR_SCHEMA_VERSION = "auto-dev-ir/1"
CHECK_OUTPUT_SCHEMA_VERSION = "auto-dev-compile-check/1"
OUTLINE_OUTPUT_SCHEMA_VERSION = "auto-dev-outline/1"

REQ_ID_RE = re.compile(r"^[A-Z]+-[0-9]+$")
AC_ID_RE = re.compile(r"^AC-[0-9]+$")
DECISION_ID_RE = re.compile(r"^D-[0-9]+$")

_HEADING_IR_MAP: tuple[tuple[str, str], ...] = (
    ("detailed implementation plan", "steps"),
    ("architectural decisions", "decisions"),
    ("alternatives considered", "alternatives"),
    ("critical user journeys", "acceptance"),
    ("verification plan", "verification"),
    ("technical plan", "steps"),
    ("the problem", "purpose"),
    ("non-goals", "out_of_scope"),
    ("overview", "purpose"),
    ("glossary", "terms"),
    ("用語定義", "terms"),
    ("goals", "requirements"),
    ("cuj", "acceptance"),
)

_TRAILING_PAREN_RE = re.compile(r"(?:\s*(?:\([^)]*\)|（[^）]*）))+\s*$")
_LEADING_NUM_RE = re.compile(r"^\s*\d+(?:\.\d+)*[.)]?\s+")
_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
_ATX_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_UNRESOLVED_MARKER_RE = re.compile(r"(?<![A-Za-z])(?:TBD|TODO)(?![A-Za-z])|要検討|未定", re.IGNORECASE)
_SPEC_SECTION4_HEADING_RE = re.compile(r"^\s*##\s+4(?:\.|\s|$)")
_SPEC_H2_HEADING_RE = re.compile(r"^\s*##(?!#)\s+")
_SPEC_REQ_LINE_RE = re.compile(r"^\s*-\s+\[[xX]\]\s+\*\*([A-Z]+-[0-9]+)(?:\s|\*\*)")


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


def _validate_str_list(
    val: Any,
    location: str,
    errors: list[CompileIssue],
    *,
    non_empty_items: bool = False,
) -> list[str] | None:
    if not isinstance(val, list):
        _add_error(errors, location, "must be a list of strings")
        return None
    result: list[str] = []
    for idx, item in enumerate(val):
        if not isinstance(item, str) or (non_empty_items and not item.strip()):
            msg = "must be a non-empty string" if non_empty_items else "must be a string"
            _add_error(errors, f"{location}[{idx}]", msg)
        else:
            result.append(item)
    return result


def _validate_element_source(src: Any, location: str, errors: list[CompileIssue]) -> None:
    if not isinstance(src, dict):
        _add_error(errors, location, "must be an object {path, lines, sha256}")
        return

    path = src.get("path")
    if not isinstance(path, str) or not path.strip():
        _add_error(errors, f"{location}.path", "must be a non-empty relative path string")
    elif Path(path).is_absolute():
        _add_error(errors, f"{location}.path", "must be a relative path from repository root")

    lines = src.get("lines")
    if (
        not isinstance(lines, list)
        or len(lines) != 2
        or not _is_int(lines[0])
        or not _is_int(lines[1])
        or lines[0] < 1
        or lines[1] < lines[0]
    ):
        _add_error(
            errors,
            f"{location}.lines",
            "must be [start, end] with 1-based integers and start <= end",
        )

    sha256 = src.get("sha256")
    if not _is_non_empty_str(sha256):
        _add_error(errors, f"{location}.sha256", "must be a non-empty string")


def _validate_top_level_source(sources: Any, errors: list[CompileIssue]) -> None:
    if not isinstance(sources, list) or len(sources) == 0:
        _add_error(errors, "source", "must be a non-empty list of {path, sha256}")
        return
    for idx, item in enumerate(sources):
        loc = f"source[{idx}]"
        if not isinstance(item, dict):
            _add_error(errors, loc, "must be an object {path, sha256}")
            continue
        path = item.get("path")
        if not isinstance(path, str) or not path.strip():
            _add_error(errors, f"{loc}.path", "must be a non-empty relative path string")
        elif Path(path).is_absolute():
            _add_error(errors, f"{loc}.path", "must be a relative path from repository root")
        sha256 = item.get("sha256")
        if not _is_non_empty_str(sha256):
            _add_error(errors, f"{loc}.sha256", "must be a non-empty string")


def _validate_optional_source_holder(item: Any, location: str, errors: list[CompileIssue]) -> None:
    if isinstance(item, str):
        if not item.strip():
            _add_error(errors, location, "must not be an empty string")
        return
    if isinstance(item, dict):
        if "source" in item and item["source"] is not None:
            _validate_element_source(item["source"], f"{location}.source", errors)
        return
    _add_error(errors, location, "must be a string or an object")


def _validate_requirements(
    reqs: Any, errors: list[CompileIssue]
) -> tuple[set[str], list[tuple[int, list[str]]]]:
    req_ids: set[str] = set()
    req_acceptances: list[tuple[int, list[str]]] = []
    if not isinstance(reqs, list) or len(reqs) == 0:
        _add_error(errors, "requirements", "must be a non-empty list")
        return req_ids, req_acceptances

    for idx, req in enumerate(reqs):
        loc = f"requirements[{idx}]"
        if not isinstance(req, dict):
            _add_error(errors, loc, "must be an object")
            continue

        req_id = req.get("id")
        if not isinstance(req_id, str) or not REQ_ID_RE.fullmatch(req_id):
            _add_error(errors, f"{loc}.id", "must match ^[A-Z]+-[0-9]+$")
        elif req_id in req_ids:
            _add_error(errors, f"{loc}.id", f"duplicate requirement id {req_id!r}")
        else:
            req_ids.add(req_id)

        if not _is_non_empty_str(req.get("statement")):
            _add_error(errors, f"{loc}.statement", "must be a non-empty string")

        kind = req.get("kind")
        if kind not in ("new", "modify"):
            _add_error(errors, f"{loc}.kind", "must be 'new' or 'modify'")

        if "acceptance" not in req:
            _add_error(errors, f"{loc}.acceptance", "is required and must be a list of strings")
        else:
            acc = _validate_str_list(req.get("acceptance"), f"{loc}.acceptance", errors)
            if acc is not None:
                req_acceptances.append((idx, acc))

        if "source" not in req:
            _add_error(errors, f"{loc}.source", "is required")
        else:
            _validate_element_source(req.get("source"), f"{loc}.source", errors)

        if "fingerprints" in req and req["fingerprints"] is not None:
            _validate_str_list(req["fingerprints"], f"{loc}.fingerprints", errors)

    return req_ids, req_acceptances


def _validate_acceptance(acc_list: Any, errors: list[CompileIssue]) -> set[str]:
    ac_ids: set[str] = set()
    if not isinstance(acc_list, list):
        _add_error(errors, "acceptance", "must be a list")
        return ac_ids

    for idx, item in enumerate(acc_list):
        loc = f"acceptance[{idx}]"
        if not isinstance(item, dict):
            _add_error(errors, loc, "must be an object")
            continue

        ac_id = item.get("id")
        if not isinstance(ac_id, str) or not AC_ID_RE.fullmatch(ac_id):
            _add_error(errors, f"{loc}.id", "must match ^AC-[0-9]+$")
        elif ac_id in ac_ids:
            _add_error(errors, f"{loc}.id", f"duplicate acceptance id {ac_id!r}")
        else:
            ac_ids.add(ac_id)

        for field in ("given", "when", "then"):
            if not isinstance(item.get(field), str):
                _add_error(errors, f"{loc}.{field}", "must be a string")

        if "observable" not in item:
            _add_error(errors, f"{loc}.observable", "is required and must be a list of strings")
        else:
            _validate_str_list(item.get("observable"), f"{loc}.observable", errors)

        if "source" not in item:
            _add_error(errors, f"{loc}.source", "is required")
        else:
            _validate_element_source(item.get("source"), f"{loc}.source", errors)

    return ac_ids


def _validate_decisions(dec_list: Any, errors: list[CompileIssue]) -> None:
    if not isinstance(dec_list, list):
        _add_error(errors, "decisions", "must be a list")
        return

    dec_ids: set[str] = set()
    for idx, item in enumerate(dec_list):
        loc = f"decisions[{idx}]"
        if not isinstance(item, dict):
            _add_error(errors, loc, "must be an object")
            continue

        dec_id = item.get("id")
        if not isinstance(dec_id, str) or not DECISION_ID_RE.fullmatch(dec_id):
            _add_error(errors, f"{loc}.id", "must match ^D-[0-9]+$")
        elif dec_id in dec_ids:
            _add_error(errors, f"{loc}.id", f"duplicate decision id {dec_id!r}")
        else:
            dec_ids.add(dec_id)

        if not _is_non_empty_str(item.get("statement")):
            _add_error(errors, f"{loc}.statement", "must be a non-empty string")

        if "forbids" in item and item["forbids"] is not None:
            _validate_str_list(item["forbids"], f"{loc}.forbids", errors)

        if "source" not in item:
            _add_error(errors, f"{loc}.source", "is required")
        else:
            _validate_element_source(item.get("source"), f"{loc}.source", errors)


def _validate_steps(steps_list: Any, req_ids: set[str], errors: list[CompileIssue]) -> None:
    if not isinstance(steps_list, list):
        _add_error(errors, "steps", "must be a list")
        return

    for idx, item in enumerate(steps_list):
        loc = f"steps[{idx}]"
        if not isinstance(item, dict):
            _add_error(errors, loc, "must be an object")
            continue

        n = item.get("n")
        expected_n = idx + 1
        if not _is_int(n) or n != expected_n:
            _add_error(errors, f"{loc}.n", f"must be sequential integer starting at 1 (expected {expected_n})")

        if not _is_non_empty_str(item.get("title")):
            _add_error(errors, f"{loc}.title", "must be a non-empty string")

        if "requirements" not in item:
            _add_error(errors, f"{loc}.requirements", "is required and must be a list of strings")
        else:
            step_reqs = _validate_str_list(item.get("requirements"), f"{loc}.requirements", errors)
            if step_reqs is not None:
                for r_idx, ref_id in enumerate(step_reqs):
                    if ref_id not in req_ids:
                        _add_error(
                            errors,
                            f"{loc}.requirements[{r_idx}]",
                            f"references unknown requirement id {ref_id!r}",
                        )

        if "files" not in item:
            _add_error(errors, f"{loc}.files", "is required and must be a list of strings")
        else:
            _validate_str_list(item.get("files"), f"{loc}.files", errors, non_empty_items=True)


def _validate_team_profile(
    item: dict[str, Any],
    loc: str,
    tid: str,
    errors: list[CompileIssue],
) -> None:
    """Validate optional team profile fields (`skills`, `maker`, `checker`, `review_docs`, `verify_script`, `rationale`)."""
    if "rationale" in item and not _is_non_empty_str(item.get("rationale")):
        _add_error(errors, f"{loc}.rationale", "must be a non-empty string")

    if "skills" in item and item["skills"] is not None:
        try:
            _parse_team_skills(item["skills"], tid)
        except ManifestValidationError as err:
            _add_error(errors, f"{loc}.skills", str(err))

    parsed_maker: dict[str, Any] | None = None
    maker_ok = True
    if "maker" in item and item["maker"] is not None:
        try:
            parsed_maker = _parse_team_model(item["maker"], tid, "maker")
        except ManifestValidationError as err:
            _add_error(errors, f"{loc}.maker", str(err))
            maker_ok = False

    parsed_checker: dict[str, Any] | None = None
    checker_ok = True
    if "checker" in item and item["checker"] is not None:
        try:
            parsed_checker = _parse_team_model(item["checker"], tid, "checker")
        except ManifestValidationError as err:
            _add_error(errors, f"{loc}.checker", str(err))
            checker_ok = False

    if maker_ok and checker_ok:
        try:
            _validate_team_model_pair(parsed_maker, parsed_checker, tid)
        except ManifestValidationError as err:
            _add_error(errors, loc, str(err))

    if "review_docs" in item and item["review_docs"] is not None:
        review_docs_raw = item["review_docs"]
        if not isinstance(review_docs_raw, list):
            _add_error(
                errors,
                f"{loc}.review_docs",
                f"Team '{tid}' field 'review_docs' must be a list",
            )
        else:
            for r_idx, doc_item in enumerate(review_docs_raw):
                try:
                    _validate_repo_rel_file_path(doc_item, tid, f"review_docs[{r_idx}]")
                except ManifestValidationError as err:
                    _add_error(errors, f"{loc}.review_docs[{r_idx}]", str(err))

    if "verify_script" in item and item["verify_script"] is not None:
        try:
            _validate_repo_rel_file_path(item["verify_script"], tid, "verify_script")
        except ManifestValidationError as err:
            _add_error(errors, f"{loc}.verify_script", str(err))


def _validate_teams(teams_list: Any, errors: list[CompileIssue]) -> None:
    if not isinstance(teams_list, list):
        _add_error(errors, "teams", "must be a list")
        return

    team_ids: set[str] = set()
    for idx, item in enumerate(teams_list):
        loc = f"teams[{idx}]"
        if not isinstance(item, dict):
            _add_error(errors, loc, "must be an object")
            continue

        team_id = item.get("id")
        if not isinstance(team_id, str) or not team_id.strip():
            _add_error(errors, f"{loc}.id", "must be a non-empty string")
        elif team_id in team_ids:
            _add_error(errors, f"{loc}.id", f"duplicate team id {team_id!r}")
        else:
            team_ids.add(team_id)

        if "owns" not in item:
            _add_error(errors, f"{loc}.owns", "is required and must be a list of strings")
        else:
            _validate_str_list(item.get("owns"), f"{loc}.owns", errors, non_empty_items=True)

        tid = team_id.strip() if isinstance(team_id, str) and team_id.strip() else loc
        _validate_team_profile(item, loc, tid, errors)


def _validate_verification(ver: Any, errors: list[CompileIssue]) -> None:
    if not isinstance(ver, dict):
        _add_error(errors, "verification", "must be an object")
        return
    if "commands" not in ver:
        _add_error(errors, "verification.commands", "is required and must be a list of strings")
    else:
        _validate_str_list(ver.get("commands"), "verification.commands", errors)
    if "source" not in ver:
        _add_error(errors, "verification.source", "is required")
    else:
        _validate_element_source(ver.get("source"), "verification.source", errors)


def validate_ir_schema(data: dict[str, Any]) -> tuple[list[CompileIssue], list[CompileIssue]]:
    """Validate an already-parsed IR dict (with schema == auto-dev-ir/1)."""
    errors: list[CompileIssue] = []
    warnings: list[CompileIssue] = []

    if "source" not in data:
        _add_error(errors, "source", "is required")
    else:
        _validate_top_level_source(data.get("source"), errors)

    if "purpose" in data and data["purpose"] is not None:
        _validate_optional_source_holder(data["purpose"], "purpose", errors)

    for list_field in ("terms", "out_of_scope", "alternatives", "open_questions"):
        if list_field in data and data[list_field] is not None:
            val = data[list_field]
            if not isinstance(val, list):
                _add_error(errors, list_field, "must be a list")
            else:
                for idx, item in enumerate(val):
                    _validate_optional_source_holder(item, f"{list_field}[{idx}]", errors)

    if "requirements" not in data:
        _add_error(errors, "requirements", "is required")
        req_ids: set[str] = set()
        req_acceptances: list[tuple[int, list[str]]] = []
    else:
        req_ids, req_acceptances = _validate_requirements(data.get("requirements"), errors)

    ac_ids: set[str] = set()
    if "acceptance" in data and data["acceptance"] is not None:
        ac_ids = _validate_acceptance(data["acceptance"], errors)

    for req_idx, acc_refs in req_acceptances:
        for ref_idx, ac_id in enumerate(acc_refs):
            if ac_id not in ac_ids:
                _add_error(
                    errors,
                    f"requirements[{req_idx}].acceptance[{ref_idx}]",
                    f"references unknown acceptance id {ac_id!r}",
                )

    if "decisions" in data and data["decisions"] is not None:
        _validate_decisions(data["decisions"], errors)

    if "steps" in data and data["steps"] is not None:
        _validate_steps(data["steps"], req_ids, errors)

    if "teams" in data and data["teams"] is not None:
        _validate_teams(data["teams"], errors)

    if "verification" in data and data["verification"] is not None:
        _validate_verification(data["verification"], errors)

    return errors, warnings


def _is_valid_relative_path(path: Any) -> TypeGuard[str]:
    return isinstance(path, str) and bool(path.strip()) and not Path(path).is_absolute()


def _is_valid_line_range(lines: Any) -> TypeGuard[list[int]]:
    return (
        isinstance(lines, list)
        and len(lines) == 2
        and _is_int(lines[0])
        and _is_int(lines[1])
        and lines[0] >= 1
        and lines[1] >= lines[0]
    )


def _load_source_file(
    rel_path: str,
    resolved_root: Path,
    cache: dict[str, tuple[bytes, list[bytes]] | str],
) -> tuple[bytes, list[bytes]] | str:
    if rel_path in cache:
        return cache[rel_path]

    try:
        resolved_file = (resolved_root / rel_path).resolve()
    except (OSError, RuntimeError) as exc:
        err = f"failed to resolve source path {rel_path!r}: {exc}"
        cache[rel_path] = err
        return err

    if not resolved_file.is_relative_to(resolved_root):
        err = f"source path escapes workspace root: {rel_path!r}"
        cache[rel_path] = err
        return err

    if not resolved_file.exists():
        err = f"source file not found: {rel_path!r}"
        cache[rel_path] = err
        return err

    if not resolved_file.is_file():
        err = f"source path is not a regular file: {rel_path!r}"
        cache[rel_path] = err
        return err

    try:
        raw_bytes = resolved_file.read_bytes()
    except OSError as exc:
        err = f"failed to read source file {rel_path!r}: {exc}"
        cache[rel_path] = err
        return err

    loaded = (raw_bytes, raw_bytes.splitlines(keepends=True))
    cache[rel_path] = loaded
    return loaded


def _check_top_level_sources(
    sources: Any,
    resolved_root: Path,
    cache: dict[str, tuple[bytes, list[bytes]] | str],
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
) -> None:
    if not isinstance(sources, list):
        return
    for idx, item in enumerate(sources):
        if not isinstance(item, dict):
            continue
        rel_path = item.get("path")
        if not _is_valid_relative_path(rel_path):
            continue
        loaded = _load_source_file(rel_path, resolved_root, cache)
        if isinstance(loaded, str):
            _add_error(errors, f"source[{idx}].path", loaded)
            continue
        raw_bytes, _ = loaded
        expected_sha = item.get("sha256")
        if _is_non_empty_str(expected_sha):
            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            if actual_sha != expected_sha:
                _add_warning(
                    warnings,
                    f"source[{idx}].sha256",
                    f"file sha256 mismatch (expected {expected_sha}, actual {actual_sha})",
                )


def _check_element_source(
    src: Any,
    location: str,
    resolved_root: Path,
    cache: dict[str, tuple[bytes, list[bytes]] | str],
    errors: list[CompileIssue],
) -> None:
    if not isinstance(src, dict):
        return
    rel_path = src.get("path")
    if not _is_valid_relative_path(rel_path):
        return
    loaded = _load_source_file(rel_path, resolved_root, cache)
    if isinstance(loaded, str):
        _add_error(errors, f"{location}.path", loaded)
        return
    _, file_lines = loaded
    lines = src.get("lines")
    if not _is_valid_line_range(lines):
        return
    start, end = int(lines[0]), int(lines[1])
    total_lines = len(file_lines)
    if end > total_lines:
        _add_error(
            errors,
            f"{location}.lines",
            f"line range [{start}, {end}] exceeds file length ({total_lines} lines)",
        )
        return
    expected_sha = src.get("sha256")
    if _is_non_empty_str(expected_sha):
        slice_bytes = b"".join(file_lines[start - 1 : end])
        actual_sha = hashlib.sha256(slice_bytes).hexdigest()
        if actual_sha != expected_sha:
            _add_error(
                errors,
                f"{location}.sha256",
                f"line range sha256 mismatch (expected {expected_sha}, actual {actual_sha})",
            )


def validate_ir_sources(
    data: dict[str, Any],
    work_dir: Path,
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
) -> None:
    """Validate source file existence, line ranges, and SHA-256 digests against work_dir."""
    resolved_root = work_dir.resolve()
    cache: dict[str, tuple[bytes, list[bytes]] | str] = {}

    _check_top_level_sources(data.get("source"), resolved_root, cache, errors, warnings)

    purpose = data.get("purpose")
    if isinstance(purpose, dict) and purpose.get("source") is not None:
        _check_element_source(purpose["source"], "purpose.source", resolved_root, cache, errors)

    for list_field in ("terms", "out_of_scope", "alternatives"):
        items = data.get(list_field)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict) and item.get("source") is not None:
                    _check_element_source(
                        item["source"],
                        f"{list_field}[{idx}].source",
                        resolved_root,
                        cache,
                        errors,
                    )

    for req_field in ("requirements", "acceptance", "decisions"):
        items = data.get(req_field)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict) and "source" in item:
                    _check_element_source(
                        item.get("source"),
                        f"{req_field}[{idx}].source",
                        resolved_root,
                        cache,
                        errors,
                    )

    verification = data.get("verification")
    if isinstance(verification, dict) and "source" in verification:
        _check_element_source(
            verification.get("source"),
            "verification.source",
            resolved_root,
            cache,
            errors,
        )

    team_split = data.get("team_split")
    if isinstance(team_split, dict) and team_split.get("source") is not None:
        _check_element_source(
            team_split["source"],
            "team_split.source",
            resolved_root,
            cache,
            errors,
        )


def _lint_l1_acceptance(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-1: Every requirement must have >=1 acceptance, and each referenced AC must have >=1 observable."""
    ac_by_id: dict[str, tuple[int, dict[str, Any]]] = {}
    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for ac_idx, item in enumerate(acc_list):
            if isinstance(item, dict):
                ac_id = item.get("id")
                if isinstance(ac_id, str) and ac_id not in ac_by_id:
                    ac_by_id[ac_id] = (ac_idx, item)

    reqs = data.get("requirements")
    if not isinstance(reqs, list):
        return

    reported_ac_indices: set[int] = set()
    for req_idx, req in enumerate(reqs):
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        acc_refs = req.get("acceptance")
        if not isinstance(acc_refs, list):
            continue
        if len(acc_refs) == 0:
            _add_error(
                errors,
                f"requirements[{req_idx}].acceptance",
                f"requirement {req_id!r} must reference at least one acceptance criterion",
                rule="L-1",
            )
            continue
        for ac_id in acc_refs:
            if not isinstance(ac_id, str) or ac_id not in ac_by_id:
                continue
            ac_idx, ac_item = ac_by_id[ac_id]
            if ac_idx in reported_ac_indices:
                continue
            observable = ac_item.get("observable")
            if isinstance(observable, list) and not any(
                isinstance(x, str) and x.strip() for x in observable
            ):
                reported_ac_indices.add(ac_idx)
                _add_error(
                    errors,
                    f"acceptance[{ac_idx}].observable",
                    f"acceptance criterion {ac_id!r} must define at least one observable result",
                    rule="L-1",
                )


def _lint_l8_traceability(data: dict[str, Any], warnings: list[CompileIssue]) -> None:
    """L-8: Warn on requirements not linked to any step and steps not linked to any requirement."""
    req_entries: list[tuple[int, str]] = []
    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for req_idx, req in enumerate(reqs):
            if isinstance(req, dict):
                req_id = req.get("id")
                if isinstance(req_id, str) and REQ_ID_RE.fullmatch(req_id):
                    req_entries.append((req_idx, req_id))

    valid_req_ids = {rid for _, rid in req_entries}
    covered_req_ids: set[str] = set()

    steps = data.get("steps")
    if isinstance(steps, list):
        for step_idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            step_reqs = step.get("requirements")
            if not isinstance(step_reqs, list):
                continue
            linked = [r for r in step_reqs if isinstance(r, str) and r in valid_req_ids]
            covered_req_ids.update(linked)
            if valid_req_ids and not linked:
                step_n = step.get("n", step_idx + 1)
                _add_warning(
                    warnings,
                    f"steps[{step_idx}].requirements",
                    f"step {step_n} is not linked to any requirement",
                    rule="L-8",
                )

    for req_idx, req_id in req_entries:
        if req_id not in covered_req_ids:
            _add_warning(
                warnings,
                f"requirements[{req_idx}]",
                f"requirement {req_id!r} is not linked to any step",
                rule="L-8",
            )


def _check_unresolved_marker(val: Any, location: str, errors: list[CompileIssue]) -> None:
    if isinstance(val, str):
        match = _UNRESOLVED_MARKER_RE.search(val)
        if match:
            _add_error(
                errors,
                location,
                f"contains unresolved marker {match.group(0)!r}",
                rule="L-9",
            )


def _lint_l9_unresolved(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-9: Non-empty open_questions or unresolved markers (TBD/TODO/要検討/未定)."""
    open_questions = data.get("open_questions")
    if isinstance(open_questions, list) and len(open_questions) > 0:
        _add_error(
            errors,
            "open_questions",
            f"open_questions must be empty ({len(open_questions)} remaining)",
            rule="L-9",
        )

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for idx, req in enumerate(reqs):
            if isinstance(req, dict):
                _check_unresolved_marker(req.get("statement"), f"requirements[{idx}].statement", errors)

    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for idx, item in enumerate(acc_list):
            if isinstance(item, dict):
                for field in ("given", "when", "then"):
                    _check_unresolved_marker(item.get(field), f"acceptance[{idx}].{field}", errors)
                obs = item.get("observable")
                if isinstance(obs, list):
                    for o_idx, o_val in enumerate(obs):
                        _check_unresolved_marker(o_val, f"acceptance[{idx}].observable[{o_idx}]", errors)

    steps = data.get("steps")
    if isinstance(steps, list):
        for idx, step in enumerate(steps):
            if isinstance(step, dict):
                _check_unresolved_marker(step.get("title"), f"steps[{idx}].title", errors)


def _lint_l5_forbids(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-5: Decision forbids phrases must not appear verbatim (case-sensitive) in req/acceptance."""
    forbid_entries: list[tuple[int, str, int, str]] = []
    decisions = data.get("decisions")
    if isinstance(decisions, list):
        for dec_idx, dec in enumerate(decisions):
            if not isinstance(dec, dict):
                continue
            dec_id = dec.get("id")
            dec_id_str = dec_id if isinstance(dec_id, str) else f"decisions[{dec_idx}]"
            forbids = dec.get("forbids")
            if not isinstance(forbids, list):
                continue
            for f_idx, phrase in enumerate(forbids):
                if isinstance(phrase, str) and phrase.strip():
                    forbid_entries.append((dec_idx, dec_id_str, f_idx, phrase))

    if not forbid_entries:
        return

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for req_idx, req in enumerate(reqs):
            if not isinstance(req, dict):
                continue
            statement = req.get("statement")
            if not isinstance(statement, str):
                continue
            for dec_idx, dec_id_str, f_idx, phrase in forbid_entries:
                if phrase in statement:
                    _add_error(
                        errors,
                        f"requirements[{req_idx}].statement",
                        f"conflicts with decisions[{dec_idx}] ({dec_id_str}) forbids[{f_idx}] {phrase!r}",
                        rule="L-5",
                    )

    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for ac_idx, item in enumerate(acc_list):
            if not isinstance(item, dict):
                continue
            for field in ("given", "when", "then"):
                val = item.get(field)
                if not isinstance(val, str):
                    continue
                for dec_idx, dec_id_str, f_idx, phrase in forbid_entries:
                    if phrase in val:
                        _add_error(
                            errors,
                            f"acceptance[{ac_idx}].{field}",
                            f"conflicts with decisions[{dec_idx}] ({dec_id_str}) forbids[{f_idx}] {phrase!r}",
                            rule="L-5",
                        )


def _parse_spec_section4_ids(spec_text: str) -> set[str]:
    """Extract requirement IDs (`- [x] **<ID> `) from section 4 of SPEC.md."""
    ids: set[str] = set()
    in_section4 = False
    fence_char: str | None = None
    fence_len = 0

    for raw_line in spec_text.splitlines():
        if fence_char is not None:
            close_match = _FENCE_CLOSE_RE.match(raw_line)
            if close_match:
                marker = close_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0
            continue

        open_match = _FENCE_OPEN_RE.match(raw_line)
        if open_match:
            marker = open_match.group(1)
            info = open_match.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        if not in_section4:
            if _SPEC_SECTION4_HEADING_RE.match(raw_line):
                in_section4 = True
            continue

        if _SPEC_H2_HEADING_RE.match(raw_line):
            break

        req_match = _SPEC_REQ_LINE_RE.match(raw_line)
        if req_match:
            ids.add(req_match.group(1))

    return ids


def _lint_l6_spec_overlap(
    data: dict[str, Any],
    spec_section4_ids: set[str] | None,
    warnings: list[CompileIssue],
) -> None:
    """L-6: Warn if requirement ID/kind conflicts with SPEC.md section 4."""
    if spec_section4_ids is None:
        return

    reqs = data.get("requirements")
    if not isinstance(reqs, list):
        return

    for idx, req in enumerate(reqs):
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        kind = req.get("kind")
        if not isinstance(req_id, str) or not REQ_ID_RE.fullmatch(req_id):
            continue
        if req_id in spec_section4_ids and kind != "modify":
            _add_warning(
                warnings,
                f"requirements[{idx}].kind",
                f"requirement {req_id!r} already exists in SPEC.md section 4; kind should be 'modify'",
                rule="L-6",
            )
        elif kind == "modify" and req_id not in spec_section4_ids:
            _add_warning(
                warnings,
                f"requirements[{idx}].kind",
                f"requirement {req_id!r} has kind 'modify' but is not in SPEC.md section 4",
                rule="L-6",
            )


def _lint_l7_teams(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-7: When teams[] is non-empty, each step file must match exactly one team's owns."""
    teams = data.get("teams")
    if not isinstance(teams, list) or len(teams) == 0:
        return

    team_entries: list[tuple[str, list[str]]] = []
    for t_idx, team in enumerate(teams):
        if not isinstance(team, dict):
            continue
        team_id = team.get("id")
        owns = team.get("owns")
        if not isinstance(owns, list):
            continue
        tid = team_id if isinstance(team_id, str) and team_id.strip() else f"teams[{t_idx}]"
        patterns = [p for p in owns if isinstance(p, str) and p.strip()]
        team_entries.append((tid, patterns))

    if not team_entries:
        return

    steps = data.get("steps")
    if not isinstance(steps, list):
        return

    for s_idx, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        files = step.get("files")
        if not isinstance(files, list):
            continue
        for f_idx, file_path in enumerate(files):
            if not isinstance(file_path, str) or not file_path.strip():
                continue
            owners = [
                tid
                for tid, patterns in team_entries
                if any(_match_path(file_path, pat) for pat in patterns)
            ]
            if len(owners) == 0:
                _add_error(
                    errors,
                    f"steps[{s_idx}].files[{f_idx}]",
                    f"file {file_path!r} is not owned by any team",
                    rule="L-7",
                )
            elif len(owners) > 1:
                _add_error(
                    errors,
                    f"steps[{s_idx}].files[{f_idx}]",
                    f"file {file_path!r} is owned by multiple teams: {', '.join(owners)}",
                    rule="L-7",
                )


def _lint_l10_team_split(
    data: dict[str, Any],
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
) -> None:
    """L-10: Validate team_split shape, team count consistency, and split rationale."""
    teams = data.get("teams")
    team_count = len(teams) if isinstance(teams, list) else 0
    team_split = data.get("team_split")

    if team_split is not None:
        if not isinstance(team_split, dict):
            _add_error(
                errors,
                "team_split",
                "must be an object {decision, reason, source?}",
                rule="L-10",
            )
        else:
            decision = team_split.get("decision")
            if decision not in ("single", "teams"):
                _add_error(
                    errors,
                    "team_split.decision",
                    "must be 'single' or 'teams'",
                    rule="L-10",
                )
            elif decision == "teams" and team_count < 2:
                _add_error(
                    errors,
                    "team_split.decision",
                    f"decision is 'teams' but teams[] has {team_count} entries (need >= 2)",
                    rule="L-10",
                )
            elif decision == "single" and team_count >= 2:
                _add_error(
                    errors,
                    "team_split.decision",
                    f"decision is 'single' but teams[] has {team_count} entries (expected < 2)",
                    rule="L-10",
                )

            if not _is_non_empty_str(team_split.get("reason")):
                _add_error(
                    errors,
                    "team_split.reason",
                    "must be a non-empty string",
                    rule="L-10",
                )

            if "source" in team_split and team_split["source"] is not None:
                _validate_element_source(team_split["source"], "team_split.source", errors)

    if team_count >= 2:
        if team_split is None:
            _add_warning(
                warnings,
                "team_split",
                "teams[] has 2+ teams without team_split",
                rule="L-10",
            )
        if isinstance(teams, list):
            for idx, team in enumerate(teams):
                if isinstance(team, dict) and "rationale" not in team:
                    _add_warning(
                        warnings,
                        f"teams[{idx}].rationale",
                        "team in multi-team split is missing rationale",
                        rule="L-10",
                    )


def _normalize_team_profile_for_l11(team: dict[str, Any], idx: int) -> tuple[Any, ...]:
    """Return a canonical comparable key for a team's 5 profile fields."""
    raw_id = team.get("id")
    tid = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else f"teams[{idx}]"

    skills = _parse_team_skills(team.get("skills"), tid)
    skills_key = tuple(sorted((s["name"], s["version"], s.get("path", "")) for s in skills))

    maker = _parse_team_model(team.get("maker"), tid, "maker")
    maker_key = json.dumps(maker, sort_keys=True) if maker is not None else ""

    checker = _parse_team_model(team.get("checker"), tid, "checker")
    checker_key = json.dumps(checker, sort_keys=True) if checker is not None else ""

    review_docs_raw = team.get("review_docs")
    if review_docs_raw is None:
        review_docs_key: tuple[str, ...] = ()
    elif isinstance(review_docs_raw, list):
        review_docs_key = tuple(
            sorted(
                _validate_repo_rel_file_path(doc_item, tid, f"review_docs[{r_idx}]")
                for r_idx, doc_item in enumerate(review_docs_raw)
            )
        )
    else:
        raise ManifestValidationError(f"Team '{tid}' field 'review_docs' must be a list")

    verify_raw = team.get("verify_script")
    verify_key = (
        _validate_repo_rel_file_path(verify_raw, tid, "verify_script")
        if verify_raw is not None
        else ""
    )

    return (skills_key, maker_key, checker_key, review_docs_key, verify_key)


def _lint_l11_same_team_profiles(data: dict[str, Any], warnings: list[CompileIssue]) -> None:
    """L-11: Warn when teams[] has 2+ teams and all share identical profiles."""
    teams = data.get("teams")
    if not isinstance(teams, list) or len(teams) < 2:
        return
    if not all(isinstance(t, dict) for t in teams):
        return

    try:
        profiles = [_normalize_team_profile_for_l11(t, idx) for idx, t in enumerate(teams)]
    except ManifestValidationError:
        return

    if len(set(profiles)) == 1:
        _add_warning(
            warnings,
            "teams",
            "all teams have identical profiles (skills, maker, checker, review_docs, verify_script); consider single team",
            rule="L-11",
        )


def lint_ir(
    data: dict[str, Any],
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
    *,
    spec_section4_ids: set[str] | None = None,
) -> None:
    """Run deterministic CMP-3 lints on an IR dict."""
    _lint_l1_acceptance(data, errors)
    _lint_l5_forbids(data, errors)
    _lint_l6_spec_overlap(data, spec_section4_ids, warnings)
    _lint_l7_teams(data, errors)
    _lint_l8_traceability(data, warnings)
    _lint_l9_unresolved(data, errors)
    _lint_l10_team_split(data, errors, warnings)
    _lint_l11_same_team_profiles(data, warnings)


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


def _map_heading_to_ir(title: str) -> str | None:
    """Map a markdown heading title to an IR element name using CMP-2 rules."""
    cleaned = _TRAILING_PAREN_RE.sub("", title).strip()
    cleaned = _LEADING_NUM_RE.sub("", cleaned).strip()
    lowered = cleaned.lower()
    for prefix, ir_element in _HEADING_IR_MAP:
        if lowered.startswith(prefix):
            return ir_element
    return None


def _extract_headings(text_lines: list[str]) -> list[tuple[int, int, str]]:
    """Extract (1-based line_no, level, title) outside fenced code blocks."""
    headings: list[tuple[int, int, str]] = []
    fence_char: str | None = None
    fence_len = 0

    for line_no, raw_line in enumerate(text_lines, start=1):
        stripped = raw_line.rstrip("\r\n")
        if fence_char is not None:
            close_match = _FENCE_CLOSE_RE.match(stripped)
            if close_match:
                marker = close_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0
            continue

        open_match = _FENCE_OPEN_RE.match(stripped)
        if open_match:
            marker = open_match.group(1)
            info = open_match.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        heading_match = _ATX_HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            title = re.sub(r"\s+#+\s*$", "", heading_match.group(2).strip()).strip()
            if title:
                headings.append((line_no, level, title))

    return headings


def outline_design_file(
    doc_path: Path,
    work_dir: Path | None = None,
) -> tuple[int, dict[str, Any], str | None]:
    """Parse headings from a design markdown file and map them to IR elements.

    Returns (exit_code, json_payload, error_message).
    Exit codes: 0 = all required sections found, 1 = missing required sections, 2 = unreadable.
    """
    resolved_root = (work_dir or Path.cwd()).resolve()
    try:
        resolved_doc = doc_path.resolve()
        display_path = (
            resolved_doc.relative_to(resolved_root).as_posix()
            if resolved_doc.is_relative_to(resolved_root)
            else str(doc_path)
        )
    except (OSError, RuntimeError):
        display_path = str(doc_path)

    try:
        if not doc_path.exists():
            raise FileNotFoundError(f"design file not found: {doc_path}")
        if not doc_path.is_file():
            raise IsADirectoryError(f"design path is not a regular file: {doc_path}")
        raw_bytes = doc_path.read_bytes()
        byte_lines = raw_bytes.splitlines(keepends=True)
        text_lines = [bl.decode("utf-8") for bl in byte_lines]
    except (OSError, UnicodeDecodeError) as exc:
        err = f"failed to read design file: {exc}"
        payload: dict[str, Any] = {
            "schema": OUTLINE_OUTPUT_SCHEMA_VERSION,
            "error": err,
            "source": {"path": display_path, "sha256": None},
            "sections": [],
            "missing": [],
        }
        return 2, payload, err

    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    total_lines = len(byte_lines)
    headings = _extract_headings(text_lines)

    sections: list[dict[str, Any]] = []
    mapped_elements: set[str] = set()
    for idx, (start_line, level, title) in enumerate(headings):
        end_line = total_lines
        for next_line, next_level, _ in headings[idx + 1 :]:
            if next_level <= level:
                end_line = next_line - 1
                break
        slice_bytes = b"".join(byte_lines[start_line - 1 : end_line])
        section_sha = hashlib.sha256(slice_bytes).hexdigest()
        ir_element = _map_heading_to_ir(title)
        if ir_element is not None:
            mapped_elements.add(ir_element)
        sections.append(
            {
                "level": level,
                "title": title,
                "ir_element": ir_element,
                "lines": [start_line, end_line],
                "sha256": section_sha,
            }
        )

    missing: list[str] = []
    if "requirements" not in mapped_elements:
        missing.append("Goals")
    if "acceptance" not in mapped_elements:
        missing.append("Critical User Journeys")
    if "verification" not in mapped_elements:
        missing.append("Verification Plan")
    if "steps" not in mapped_elements:
        missing.append("Technical Plan / Detailed Implementation Plan")

    payload = {
        "schema": OUTLINE_OUTPUT_SCHEMA_VERSION,
        "source": {"path": display_path, "sha256": file_sha},
        "sections": sections,
        "missing": missing,
    }
    exit_code = 1 if missing else 0
    return exit_code, payload, None


def format_outline_text(payload: dict[str, Any]) -> list[str]:
    """Format outline payload as human-readable lines."""
    src = payload.get("source", {})
    lines = [f"Source: {src.get('path')} (sha256: {src.get('sha256')})"]
    for sec in payload.get("sections", []):
        start, end = sec["lines"]
        target = sec["ir_element"] if sec["ir_element"] is not None else "(unmapped)"
        lines.append(
            f"L{start}-L{end} [H{sec['level']}] {sec['title']} -> {target} (sha256: {sec['sha256']})"
        )
    for item in payload.get("missing", []):
        lines.append(f"MISSING: {item}")
    return lines


_ANCHOR_RANGE_RE = re.compile(r"([0-9]+)-([0-9]+)")


def anchor_source_range(
    anchor_spec: str,
    work_dir: Path | None = None,
) -> tuple[int, dict[str, Any], str | None]:
    """Compute a CMP-1 source anchor {path, lines, sha256} for `<path>:<start>-<end>` (CMP-13).

    Returns (exit_code, json_payload, error_message).
    """
    path_part, sep, range_part = anchor_spec.rpartition(":")
    if not sep or not path_part.strip():
        err = f"invalid --anchor format {anchor_spec!r}; expected <path>:<start>-<end>"
        return 2, {"error": err}, err

    range_match = _ANCHOR_RANGE_RE.fullmatch(range_part)
    if range_match is None:
        err = f"invalid line range in --anchor {anchor_spec!r}; expected <start>-<end>"
        return 2, {"error": err}, err

    start = int(range_match.group(1))
    end = int(range_match.group(2))
    if start < 1 or start > end:
        err = f"invalid line range [{start}, {end}]; expected 1 <= start <= end"
        return 2, {"error": err}, err

    resolved_root = (work_dir or Path.cwd()).resolve()
    try:
        resolved_file = (resolved_root / path_part).resolve()
    except (OSError, RuntimeError) as exc:
        err = f"failed to resolve source path {path_part!r}: {exc}"
        return 2, {"error": err}, err

    if not resolved_file.is_relative_to(resolved_root):
        err = f"source path escapes workspace root: {path_part!r}"
        return 2, {"error": err}, err

    if not resolved_file.exists():
        err = f"source file not found: {path_part!r}"
        return 2, {"error": err}, err

    if not resolved_file.is_file():
        err = f"source path is not a regular file: {path_part!r}"
        return 2, {"error": err}, err

    try:
        raw_bytes = resolved_file.read_bytes()
    except OSError as exc:
        err = f"failed to read source file {path_part!r}: {exc}"
        return 2, {"error": err}, err

    file_lines = raw_bytes.splitlines(keepends=True)
    total_lines = len(file_lines)
    if end > total_lines:
        err = f"line range [{start}, {end}] exceeds file length ({total_lines} lines)"
        return 2, {"error": err}, err

    slice_bytes = b"".join(file_lines[start - 1 : end])
    sha256 = hashlib.sha256(slice_bytes).hexdigest()
    rel_path = resolved_file.relative_to(resolved_root).as_posix()
    payload: dict[str, Any] = {
        "path": rel_path,
        "lines": [start, end],
        "sha256": sha256,
    }
    return 0, payload, None


def format_anchor_text(payload: dict[str, Any]) -> str:
    """Format a CMP-1 source anchor payload as a single human-readable line."""
    lines = payload.get("lines", [0, 0])
    return f"{payload.get('path')}:L{lines[0]}-L{lines[1]} sha256:{payload.get('sha256')}"


EmitLang = Literal["ja", "en"]


def render_draft_header(ir_filename: str, ir_sha256: str, lang: EmitLang = "ja") -> str:
    """Render the common human-readable draft header for emitted Markdown files (CMP-5)."""
    if lang == "en":
        return (
            "> **Note**: This file is a Spec Compiler draft. "
            "A human must review, approve, and copy it into `SPEC.md` and `PLAN.md` before committing (INV-12).\n"
            ">\n"
            f"> Source IR: `{ir_filename}` (`sha256:{ir_sha256}`)\n"
        )
    return (
        "> **注意**: このファイルは Spec Compiler の下書きです。"
        "人間が読んで承認し、人間が `SPEC.md`・`PLAN.md` に写してコミットしてください（INV-12）。\n"
        ">\n"
        f"> 元の IR: `{ir_filename}` (`sha256:{ir_sha256}`)\n"
    )


def _format_source_comment(src: Any) -> str | None:
    """Format a trace HTML comment from an IR source object (CMP-7/CMP-9)."""
    if not isinstance(src, dict):
        return None
    path = src.get("path")
    lines = src.get("lines")
    sha256 = src.get("sha256")
    if (
        not _is_valid_relative_path(path)
        or not _is_valid_line_range(lines)
        or not _is_non_empty_str(sha256)
    ):
        return None
    return f"<!-- source: {path}:L{lines[0]}-L{lines[1]} sha256:{sha256} -->"


def _extract_holder_text(item: Any) -> str:
    """Extract display text from an IR string or source-holder dict."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("statement", "text", "title", "description"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return ""


def render_spec_section(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `spec_section.md` draft from a validated IR dict (CMP-9)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "### 5.1 （フェーズの名前）" if lang == "ja" else "### 5.1 (Phase Name)",
        "",
    ]

    ac_by_id: dict[str, dict[str, Any]] = {}
    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for item in acc_list:
            if isinstance(item, dict):
                ac_id = item.get("id")
                if isinstance(ac_id, str) and ac_id not in ac_by_id:
                    ac_by_id[ac_id] = item

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        obs_label = "観測できる結果" if lang == "ja" else "Observable"
        for req in reqs:
            if not isinstance(req, dict):
                continue
            req_id = req.get("id", "")
            statement = req.get("statement", "")
            kind = req.get("kind", "new")
            if kind == "modify":
                marker = "（修正）" if lang == "ja" else " (modify)"
            else:
                marker = ""
            lines.append(f"- [ ] **{req_id}**{marker}: {statement}")

            src_comment = _format_source_comment(req.get("source"))
            if src_comment is not None:
                lines.append(f"  {src_comment}")

            acc_refs = req.get("acceptance")
            if isinstance(acc_refs, list):
                for ac_id in acc_refs:
                    if not isinstance(ac_id, str):
                        continue
                    ac_item = ac_by_id.get(ac_id)
                    if ac_item is None:
                        continue
                    lines.append(f"  - **{ac_id}**")
                    lines.append(f"    - Given: {ac_item.get('given', '')}")
                    lines.append(f"    - When: {ac_item.get('when', '')}")
                    lines.append(f"    - Then: {ac_item.get('then', '')}")
                    obs_raw = ac_item.get("observable")
                    obs_items = (
                        [x for x in obs_raw if isinstance(x, str) and x.strip()]
                        if isinstance(obs_raw, list)
                        else []
                    )
                    if len(obs_items) == 1:
                        lines.append(f"    - {obs_label}: {obs_items[0]}")
                    elif obs_items:
                        lines.append(f"    - {obs_label}:")
                        for obs in obs_items:
                            lines.append(f"      - {obs}")

    out_of_scope = data.get("out_of_scope")
    if isinstance(out_of_scope, list) and len(out_of_scope) > 0:
        lines.append("")
        lines.append(
            "## スコープ外（SPEC の 6 章に写す）"
            if lang == "ja"
            else "## Out of Scope (copy to SPEC section 6)"
        )
        lines.append("")
        for item in out_of_scope:
            text = _extract_holder_text(item)
            if text:
                lines.append(f"- {text}")
            if isinstance(item, dict):
                oos_comment = _format_source_comment(item.get("source"))
                if oos_comment is not None:
                    lines.append(f"  {oos_comment}")

    return "\n".join(lines) + "\n"


def _format_plan_step_lines(step: dict[str, Any], lang: EmitLang) -> list[str]:
    """Format a single IR step as a PLAN.md checklist item with indented target files."""
    n = step.get("n", "")
    title = step.get("title", "")
    reqs_raw = step.get("requirements")
    req_items = (
        [r for r in reqs_raw if isinstance(r, str) and r.strip()]
        if isinstance(reqs_raw, list)
        else []
    )
    if req_items:
        joined = ", ".join(req_items)
        req_suffix = f"（{joined}）" if lang == "ja" else f" ({joined})"
    else:
        req_suffix = ""
    lines = [f"- [ ] {n}. {title}{req_suffix}"]

    files_raw = step.get("files")
    if isinstance(files_raw, list):
        for file_path in files_raw:
            if isinstance(file_path, str) and file_path.strip():
                lines.append(f"  - `{file_path}`")
    return lines


def _collect_step_impact_tests(
    step: dict[str, Any],
    impact_by_req: dict[str, dict[str, Any]],
) -> list[str]:
    """Collect sorted unique test file paths (I-1 and I-2) for a step's requirements."""
    reqs_raw = step.get("requirements")
    req_ids = (
        [r for r in reqs_raw if isinstance(r, str) and r.strip()]
        if isinstance(reqs_raw, list)
        else []
    )
    paths: set[str] = set()
    for req_id in req_ids:
        req_entry = impact_by_req.get(req_id)
        if not isinstance(req_entry, dict):
            continue
        for match in req_entry.get("test_matches", []):
            if isinstance(match, dict) and isinstance(match.get("path"), str):
                paths.add(match["path"])
        for mock_test in req_entry.get("mock_tests", []):
            if isinstance(mock_test, dict) and isinstance(mock_test.get("path"), str):
                paths.add(mock_test["path"])
    return sorted(paths)


def render_plan_md(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
    impact_payload: dict[str, Any] | None = None,
) -> str:
    """Render `plan.md` draft from a validated IR dict (CMP-10, CMP-14)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "## ステップ" if lang == "ja" else "## Steps",
        "",
    ]

    steps_raw = data.get("steps")
    steps = [s for s in steps_raw if isinstance(s, dict)] if isinstance(steps_raw, list) else []
    for step in steps:
        lines.extend(_format_plan_step_lines(step, lang))

    impact_by_req: dict[str, dict[str, Any]] = {}
    if isinstance(impact_payload, dict):
        for req_entry in impact_payload.get("requirements", []):
            if isinstance(req_entry, dict) and isinstance(req_entry.get("id"), str):
                impact_by_req[req_entry["id"]] = req_entry

    lines.extend(
        [
            "",
            "## 既存テスト変更の理由" if lang == "ja" else "## Reasons for Existing Test Changes",
            "",
        ]
    )
    for step in steps:
        n = step.get("n", "")
        title = step.get("title", "")
        if lang == "ja":
            lines.append(
                f"- ステップ {n}（{title}）: （影響分析の後に、人間が書く。既定は「既存テストは変更しない」）"
            )
        else:
            lines.append(
                f"- Step {n} ({title}): (Written by a human after impact analysis. "
                'Default: "Do not modify existing tests.")'
            )
        candidate_paths = _collect_step_impact_tests(step, impact_by_req)
        if candidate_paths:
            joined = ", ".join(f"`{p}`" for p in candidate_paths)
            if lang == "ja":
                lines.append(f"  - 影響の候補: {joined}")
            else:
                lines.append(f"  - Impact candidates: {joined}")
        else:
            lines.append("  - 影響の候補なし" if lang == "ja" else "  - No impact candidates")

    if lang == "ja":
        lines.extend(
            [
                "- このフェーズで前のステップが作ったテストの資料は、後のステップの検査に合わせて直してよい（アサーションは変えない）。",
                "- 免疫テスト（`tests/immunity/**`）は変更しない。",
                "- CLI を変えたステップでは `docs/cli.md` を作り直す。",
            ]
        )
    else:
        lines.extend(
            [
                "- Test fixtures created by earlier steps in this phase may be adjusted to match later steps' checks (without changing assertions).",
                "- Do not modify immunity tests (`tests/immunity/**`).",
                "- Regenerate `docs/cli.md` in any step that changes the CLI.",
            ]
        )

    return "\n".join(lines) + "\n"


def partition_steps_by_team(
    data: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Assign each IR step to a single team if all its files match that team's owns (L-7).

    Returns (steps_by_team_id, cross_team_steps).
    """
    teams_raw = data.get("teams")
    if not isinstance(teams_raw, list) or len(teams_raw) == 0:
        return {}, []

    team_entries: list[tuple[str, list[str]]] = []
    steps_by_team: dict[str, list[dict[str, Any]]] = {}
    for team in teams_raw:
        if not isinstance(team, dict):
            continue
        tid = team.get("id")
        owns = team.get("owns")
        if not isinstance(tid, str) or not tid.strip() or not isinstance(owns, list):
            continue
        patterns = [p for p in owns if isinstance(p, str) and p.strip()]
        team_entries.append((tid, patterns))
        steps_by_team[tid] = []

    steps_raw = data.get("steps")
    steps = [s for s in steps_raw if isinstance(s, dict)] if isinstance(steps_raw, list) else []
    cross_team_steps: list[dict[str, Any]] = []

    for step in steps:
        files_raw = step.get("files")
        files = (
            [f for f in files_raw if isinstance(f, str) and f.strip()]
            if isinstance(files_raw, list)
            else []
        )
        if not files:
            cross_team_steps.append(step)
            continue
        owners = [
            tid
            for tid, patterns in team_entries
            if all(any(_match_path(file_path, pat) for pat in patterns) for file_path in files)
        ]
        if len(owners) == 1:
            steps_by_team[owners[0]].append(step)
        else:
            cross_team_steps.append(step)

    return steps_by_team, cross_team_steps


def render_teams_json(data: dict[str, Any], project_name: str) -> str:
    """Render `teams.json` draft compatible with `load_teams_manifest` (CMP-10)."""
    teams_raw = data.get("teams")
    teams_payload: list[dict[str, Any]] = []
    if isinstance(teams_raw, list):
        for team in teams_raw:
            if not isinstance(team, dict):
                continue
            tid = team.get("id")
            if not isinstance(tid, str) or not tid.strip():
                continue
            owns_raw = team.get("owns")
            owns = (
                [p.strip() for p in owns_raw if isinstance(p, str) and p.strip()]
                if isinstance(owns_raw, list)
                else []
            )
            entry: dict[str, Any] = {
                "id": tid,
                "owns": owns,
                "plan": f"plans/{tid}.md",
                "depends_on": [],
            }
            for field in ("skills", "maker", "checker", "review_docs", "verify_script"):
                if field in team and team[field] is not None:
                    entry[field] = copy.deepcopy(team[field])
            teams_payload.append(entry)
    payload = {
        "version": 1,
        "project": project_name,
        "teams": teams_payload,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def render_team_plan_md(
    team_id: str,
    steps: list[dict[str, Any]],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `plans/<id>.md` containing only steps owned by `team_id` (CMP-10)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        f"# {team_id}",
        "",
        "## ステップ" if lang == "ja" else "## Steps",
        "",
    ]
    for step in steps:
        lines.extend(_format_plan_step_lines(step, lang))
    return "\n".join(lines) + "\n"


def _format_source_ref(src: Any) -> str | None:
    """Format a human-readable source reference from an IR source object."""
    if not isinstance(src, dict):
        return None
    path = src.get("path")
    lines = src.get("lines")
    sha256 = src.get("sha256")
    if (
        not _is_valid_relative_path(path)
        or not _is_valid_line_range(lines)
        or not _is_non_empty_str(sha256)
    ):
        return None
    return f"`{path}:L{lines[0]}-L{lines[1]}` (`sha256:{sha256}`)"


def _escape_md_table_cell(val: str) -> str:
    """Escape pipes and newlines for a single-line Markdown table cell."""
    return val.replace("\r\n", " ").replace("\n", " ").replace("|", "\\|").strip()


def _format_observable_lines(obs_raw: Any, label: str, indent: str = "") -> list[str]:
    """Format an acceptance criterion's observable list consistently across drafts."""
    obs_items = (
        [x for x in obs_raw if isinstance(x, str) and x.strip()]
        if isinstance(obs_raw, list)
        else []
    )
    if len(obs_items) == 1:
        return [f"{indent}- {label}: {obs_items[0]}"]
    if obs_items:
        out = [f"{indent}- {label}:"]
        for obs in obs_items:
            out.append(f"{indent}  - {obs}")
        return out
    return []


def _render_impact_section_lines(
    impact_payload: dict[str, Any] | None,
    lang: EmitLang,
) -> list[str]:
    """Render the `## 影響分析` / `## Impact Analysis` section for `contract.md` (CMP-14)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    lines: list[str] = [
        "",
        "## 影響分析" if lang == "ja" else "## Impact Analysis",
        "",
    ]
    if not isinstance(impact_payload, dict):
        lines.append(none_text)
        return lines

    reqs_raw = impact_payload.get("requirements")
    reqs = [r for r in reqs_raw if isinstance(r, dict)] if isinstance(reqs_raw, list) else []
    if not reqs:
        lines.append(none_text)
    else:
        for req in reqs:
            req_id = str(req.get("id", ""))
            lines.append(f"### {req_id}")
            lines.append("")
            if not req.get("searched"):
                note = req.get("note") or "指紋がないので調べていない"
                msg = note if lang == "ja" else "Not searched (no fingerprints specified)"
                lines.append(f"- {msg}")
                lines.append("")
                continue

            fps = [fp for fp in req.get("fingerprints", []) if isinstance(fp, str)]
            fps_str = ", ".join(f"`{fp}`" for fp in fps) if fps else none_text
            lines.append(f"- {'指紋' if lang == 'ja' else 'Fingerprints'}: {fps_str}")

            code_matches = req.get("code_matches", [])
            lines.append(f"- {'コード候補 (I-1)' if lang == 'ja' else 'Code candidates (I-1)'}:")
            if code_matches:
                for m in code_matches:
                    lines.append(f"  - `{m['path']}:{m['line']}` [{m['kind']}] (`{m['fingerprint']}`)")
            else:
                lines.append(f"  - {none_text}")

            test_matches = req.get("test_matches", [])
            lines.append(f"- {'テスト候補 (I-1)' if lang == 'ja' else 'Test candidates (I-1)'}:")
            if test_matches:
                for m in test_matches:
                    lines.append(f"  - `{m['path']}:{m['line']}` [{m['kind']}] (`{m['fingerprint']}`)")
            else:
                lines.append(f"  - {none_text}")

            mock_tests = req.get("mock_tests", [])
            lines.append(
                f"- {'モック・呼び出し回数テスト (I-2)' if lang == 'ja' else 'Mock/call-count tests (I-2)'}:"
            )
            if mock_tests:
                for mt in mock_tests:
                    sigs = ", ".join(mt.get("signals", []))
                    mt_fps = ", ".join(mt.get("fingerprints", []))
                    lines.append(
                        f"  - `{mt['path']}:{mt['line']}` `{mt['function']}` [{sigs}] ({mt_fps})"
                    )
            else:
                lines.append(f"  - {none_text}")

            entry_points = req.get("entry_points", [])
            lines.append(f"- {'入口候補 (I-4)' if lang == 'ja' else 'Entry points (I-4)'}:")
            if entry_points:
                for ep in entry_points:
                    ep_lines = ", ".join(str(n) for n in ep.get("lines", []))
                    ep_fps = ", ".join(ep.get("fingerprints", []))
                    lines.append(
                        f"  - `{ep['path']}` [{ep['category']}] lines {ep_lines} ({ep_fps})"
                    )
            else:
                lines.append(f"  - {none_text}")
            lines.append("")

    record_tests = impact_payload.get("record_tests", [])
    lines.append(
        "### 記録を合成しているテスト (I-3)"
        if lang == "ja"
        else "### Record-Synthesizing Tests (I-3)"
    )
    lines.append("")
    if isinstance(record_tests, list) and record_tests:
        for rt in record_tests:
            if not isinstance(rt, dict):
                continue
            writers = ", ".join(rt.get("writers", []))
            markers = ", ".join(rt.get("markers", []))
            lines.append(f"- `{rt['path']}` [{writers}] ({markers})")
    else:
        lines.append(none_text)

    return lines


def _collect_missing_team_profile_paths(
    data: dict[str, Any],
    work_dir: Path | None,
) -> list[str]:
    """Return deduplicated repo-relative paths from team profiles missing in `work_dir`."""
    if work_dir is None:
        return []
    teams_raw = data.get("teams")
    if not isinstance(teams_raw, list):
        return []

    missing: list[str] = []
    seen_missing: set[str] = set()

    def _check_path(raw: Any, *, allow_dir: bool) -> None:
        if not isinstance(raw, str) or not raw.strip():
            return
        rel = raw.strip()
        if rel in seen_missing:
            return
        target = work_dir / rel
        exists = target.is_file() or (allow_dir and target.is_dir())
        if not exists:
            seen_missing.add(rel)
            missing.append(rel)

    def _check_skills(raw_skills: Any) -> None:
        if not isinstance(raw_skills, list):
            return
        for item in raw_skills:
            if isinstance(item, dict):
                _check_path(item.get("path"), allow_dir=True)

    for team in teams_raw:
        if not isinstance(team, dict):
            continue
        review_docs = team.get("review_docs")
        if isinstance(review_docs, list):
            for doc in review_docs:
                _check_path(doc, allow_dir=False)
        _check_path(team.get("verify_script"), allow_dir=False)
        _check_skills(team.get("skills"))
        for role_key in ("maker", "checker"):
            role_val = team.get(role_key)
            if isinstance(role_val, dict):
                _check_skills(role_val.get("skills"))

    return missing


def _format_team_model_summary(model_cfg: dict[str, Any]) -> str:
    """Format a team maker/checker dict for `contract.md`."""
    model_name = str(model_cfg.get("model", "")).strip()
    extras: list[str] = []
    family = model_cfg.get("family")
    if isinstance(family, str) and family.strip():
        extras.append(f"family={family.strip()}")
    delegation = model_cfg.get("delegation")
    if isinstance(delegation, str) and delegation.strip():
        extras.append(f"delegation={delegation.strip()}")
    if extras:
        return f"`{model_name}` ({', '.join(extras)})"
    return f"`{model_name}`"


def _render_team_split_proposal_lines(
    data: dict[str, Any],
    lang: EmitLang,
) -> list[str]:
    """Render `## チームの分け方の提案` / `## Team Split Proposal` section for `contract.md` (CMP-18)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    src_label = "元の場所" if lang == "ja" else "Source"
    lines: list[str] = [
        "",
        "## チームの分け方の提案" if lang == "ja" else "## Team Split Proposal",
        "",
    ]

    team_split = data.get("team_split")
    teams_raw = data.get("teams")
    teams = [t for t in teams_raw if isinstance(t, dict)] if isinstance(teams_raw, list) else []

    if not isinstance(team_split, dict) and not teams:
        lines.append(
            "単一チーム（IR にチームの分け方の判断がない）"
            if lang == "ja"
            else "Single team (no team_split decision in IR)."
        )
        return lines

    if isinstance(team_split, dict):
        decision = team_split.get("decision", "")
        reason = team_split.get("reason", "")
        lines.append(f"- {'判断' if lang == 'ja' else 'Decision'}: `{decision}`")
        lines.append(f"- {'理由' if lang == 'ja' else 'Reason'}: {reason}")
        ts_src = _format_source_ref(team_split.get("source"))
        if ts_src is not None:
            lines.append(f"- {src_label}: {ts_src}")

    if teams:
        if isinstance(team_split, dict):
            lines.append("")
        for team in teams:
            tid = str(team.get("id", ""))
            owns_raw = team.get("owns")
            owns_items = (
                [f"`{p}`" for p in owns_raw if isinstance(p, str) and p.strip()]
                if isinstance(owns_raw, list)
                else []
            )
            owns_str = ", ".join(owns_items) if owns_items else none_text
            lines.append(f"- **{tid}**")
            lines.append(f"  - {'担当範囲' if lang == 'ja' else 'Owns'}: {owns_str}")

            rationale = team.get("rationale")
            if isinstance(rationale, str) and rationale.strip():
                lines.append(f"  - {'理由' if lang == 'ja' else 'Rationale'}: {rationale.strip()}")

            has_profile = False
            skills_raw = team.get("skills")
            if isinstance(skills_raw, list) and skills_raw:
                skill_strs: list[str] = []
                for s in skills_raw:
                    if not isinstance(s, dict):
                        continue
                    s_name = str(s.get("name", "")).strip()
                    s_ver = str(s.get("version", "")).strip()
                    s_path = s.get("path")
                    if isinstance(s_path, str) and s_path.strip():
                        skill_strs.append(f"`{s_name}@{s_ver}` (`{s_path.strip()}`)")
                    else:
                        skill_strs.append(f"`{s_name}@{s_ver}`")
                if skill_strs:
                    has_profile = True
                    lines.append(
                        f"  - {'スキル' if lang == 'ja' else 'Skills'}: {', '.join(skill_strs)}"
                    )

            maker_raw = team.get("maker")
            if isinstance(maker_raw, dict):
                has_profile = True
                lines.append(f"  - maker: {_format_team_model_summary(maker_raw)}")

            checker_raw = team.get("checker")
            if isinstance(checker_raw, dict):
                has_profile = True
                lines.append(f"  - checker: {_format_team_model_summary(checker_raw)}")

            review_docs_raw = team.get("review_docs")
            if isinstance(review_docs_raw, list) and review_docs_raw:
                docs_items = [f"`{d}`" for d in review_docs_raw if isinstance(d, str) and d.strip()]
                if docs_items:
                    has_profile = True
                    lines.append(
                        f"  - {'査読文書' if lang == 'ja' else 'Review docs'}: {', '.join(docs_items)}"
                    )

            verify_raw = team.get("verify_script")
            if isinstance(verify_raw, str) and verify_raw.strip():
                has_profile = True
                lines.append(
                    f"  - {'検証スクリプト' if lang == 'ja' else 'Verify script'}: `{verify_raw.strip()}`"
                )

            if not has_profile:
                lines.append(f"  - {'持ち物' if lang == 'ja' else 'Profile'}: {none_text}")

    return lines


def render_contract_md(
    data: dict[str, Any],
    check_payload: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
    impact_payload: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> str:
    """Render `contract.md` draft from a validated IR dict and check output (CMP-11, CMP-14)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    src_label = "元の場所" if lang == "ja" else "Source"

    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "## 目的" if lang == "ja" else "## Purpose",
        "",
    ]

    purpose = data.get("purpose")
    purpose_text = _extract_holder_text(purpose) if purpose is not None else ""
    if purpose_text:
        lines.append(purpose_text)
    else:
        lines.append(none_text)
    if isinstance(purpose, dict):
        purpose_src = _format_source_ref(purpose.get("source"))
        if purpose_src is not None:
            lines.append("")
            lines.append(f"- {src_label}: {purpose_src}")

    lines.extend(
        [
            "",
            "## 人間が判断すること" if lang == "ja" else "## Human Decisions Required",
            "",
        ]
    )

    warnings_raw = check_payload.get("warnings")
    if isinstance(warnings_raw, list):
        for warn in warnings_raw:
            if not isinstance(warn, dict):
                continue
            rule = warn.get("rule", "WARN")
            location = warn.get("location", "")
            message = warn.get("message", "")
            lines.append(f"- [WARN {rule}] `{location}`: {message}")

    _, cross_team_steps = partition_steps_by_team(data)
    for step in cross_team_steps:
        n = step.get("n", "")
        title = step.get("title", "")
        files_raw = step.get("files")
        files_list = (
            [f"`{f}`" for f in files_raw if isinstance(f, str) and f.strip()]
            if isinstance(files_raw, list)
            else []
        )
        files_str = ", ".join(files_list) if files_list else none_text
        if lang == "ja":
            lines.append(f"- ステップ {n}: {title}（複数チームにまたがる: {files_str}）")
        else:
            lines.append(f"- Step {n}: {title} (spans multiple teams: {files_str})")

    if lang == "ja":
        lines.append("- 影響分析の候補を確かめ、既存テストを変えるかどうかを決める。")
    else:
        lines.append(
            "- Review the impact analysis candidates and decide whether to modify existing tests."
        )

    teams_raw = data.get("teams")
    if isinstance(teams_raw, list) and len(teams_raw) >= 2:
        if lang == "ja":
            lines.append(
                "- チームの分け方と持ち物を確かめ、`teams.json` を人間が書いてコミットする（保護ファイル）"
            )
        else:
            lines.append(
                "- Review the team split and profiles, then write and commit `teams.json` as a human (protected file)."
            )

    missing_profile_paths = _collect_missing_team_profile_paths(data, work_dir)
    if missing_profile_paths:
        missing_str = ", ".join(f"`{p}`" for p in missing_profile_paths)
        if lang == "ja":
            lines.append(
                f"- チームの持ち物が指すファイルが作業ディレクトリにないため、用意してから使う: {missing_str}"
            )
        else:
            lines.append(
                f"- Prepare missing files referenced by team profiles before use: {missing_str}"
            )

    lines.extend(_render_team_split_proposal_lines(data, lang))

    lines.extend(
        [
            "",
            "## 要件の一覧" if lang == "ja" else "## Requirements",
            "",
        ]
    )
    if lang == "ja":
        lines.append("| ID | 種別 | 要件 | 受入条件 | 元の場所 |")
    else:
        lines.append("| ID | Kind | Statement | Acceptance | Source |")
    lines.append("| --- | --- | --- | --- | --- |")

    reqs_raw = data.get("requirements")
    if isinstance(reqs_raw, list):
        for req in reqs_raw:
            if not isinstance(req, dict):
                continue
            req_id = _escape_md_table_cell(str(req.get("id", "")))
            kind_raw = str(req.get("kind", "new"))
            if lang == "ja":
                kind_label = "修正" if kind_raw == "modify" else ("新規" if kind_raw == "new" else kind_raw)
            else:
                kind_label = kind_raw
            stmt = _escape_md_table_cell(str(req.get("statement", "")))
            acc_raw = req.get("acceptance")
            acc_str = (
                ", ".join(str(a) for a in acc_raw if isinstance(a, str) and a.strip())
                if isinstance(acc_raw, list)
                else ""
            )
            acc_cell = _escape_md_table_cell(acc_str) if acc_str else "-"
            src_ref = _format_source_ref(req.get("source"))
            src_cell = _escape_md_table_cell(src_ref) if src_ref is not None else "-"
            lines.append(f"| {req_id} | {kind_label} | {stmt} | {acc_cell} | {src_cell} |")

    lines.extend(
        [
            "",
            "## 判断" if lang == "ja" else "## Decisions",
            "",
            (
                "以下は不変条件（INV）の候補です。"
                if lang == "ja"
                else "The following decisions are candidates for invariants (INV)."
            ),
            "",
        ]
    )
    decisions_raw = data.get("decisions")
    decisions = [d for d in decisions_raw if isinstance(d, dict)] if isinstance(decisions_raw, list) else []
    if not decisions:
        lines.append(none_text)
    else:
        for dec in decisions:
            dec_id = dec.get("id", "")
            stmt = dec.get("statement", "")
            lines.append(f"- **{dec_id}**: {stmt}")
            forbids_raw = dec.get("forbids")
            forbids_items = (
                [f"`{p}`" for p in forbids_raw if isinstance(p, str) and p.strip()]
                if isinstance(forbids_raw, list)
                else []
            )
            if forbids_items:
                forbids_label = "禁じる語句" if lang == "ja" else "Forbids"
                lines.append(f"  - {forbids_label}: {', '.join(forbids_items)}")
            dec_src = _format_source_ref(dec.get("source"))
            if dec_src is not None:
                lines.append(f"  - {src_label}: {dec_src}")

    lines.extend(
        [
            "",
            "## 検討した代案" if lang == "ja" else "## Alternatives Considered",
            "",
        ]
    )
    alts_raw = data.get("alternatives")
    alts = list(alts_raw) if isinstance(alts_raw, list) else []
    if not alts:
        lines.append(none_text)
    else:
        for alt in alts:
            alt_text = _extract_holder_text(alt)
            if alt_text:
                lines.append(f"- {alt_text}")
            if isinstance(alt, dict):
                alt_src = _format_source_ref(alt.get("source"))
                if alt_src is not None:
                    lines.append(f"  - {src_label}: {alt_src}")

    lines.extend(_render_impact_section_lines(impact_payload, lang))

    lines.extend(
        [
            "",
            "## 元の文書" if lang == "ja" else "## Source Documents",
            "",
        ]
    )
    sources_raw = data.get("source")
    sources = [s for s in sources_raw if isinstance(s, dict)] if isinstance(sources_raw, list) else []
    if not sources:
        lines.append(none_text)
    else:
        for src in sources:
            path = src.get("path", "")
            sha = src.get("sha256", "")
            lines.append(f"- `{path}` (`sha256:{sha}`)")

    return "\n".join(lines) + "\n"


def render_acceptance_tests_md(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `acceptance_tests.md` draft from a validated IR dict (CMP-12)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    obs_label = "観測できる結果" if lang == "ja" else "Observable"
    ref_label = "参照する要件" if lang == "ja" else "Referenced by"
    src_label = "元の場所" if lang == "ja" else "Source"

    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "# 受入テストの案" if lang == "ja" else "# Acceptance Test Proposals",
    ]

    reqs_by_ac: dict[str, list[str]] = {}
    reqs_raw = data.get("requirements")
    if isinstance(reqs_raw, list):
        for req in reqs_raw:
            if not isinstance(req, dict):
                continue
            req_id = req.get("id")
            acc_refs = req.get("acceptance")
            if not isinstance(req_id, str) or not isinstance(acc_refs, list):
                continue
            for ac_id in acc_refs:
                if isinstance(ac_id, str):
                    reqs_by_ac.setdefault(ac_id, [])
                    if req_id not in reqs_by_ac[ac_id]:
                        reqs_by_ac[ac_id].append(req_id)

    acc_raw = data.get("acceptance")
    acc_list = [a for a in acc_raw if isinstance(a, dict)] if isinstance(acc_raw, list) else []
    if not acc_list:
        lines.extend(["", none_text])
        return "\n".join(lines) + "\n"

    for item in acc_list:
        ac_id = str(item.get("id", ""))
        lines.extend(["", f"## {ac_id}", ""])
        lines.append(f"- Given: {item.get('given', '')}")
        lines.append(f"- When: {item.get('when', '')}")
        lines.append(f"- Then: {item.get('then', '')}")
        lines.extend(_format_observable_lines(item.get("observable"), obs_label))
        ref_reqs = reqs_by_ac.get(ac_id, [])
        ref_str = ", ".join(ref_reqs) if ref_reqs else none_text
        lines.append(f"- {ref_label}: {ref_str}")
        ac_src = _format_source_ref(item.get("source"))
        if ac_src is not None:
            lines.append(f"- {src_label}: {ac_src}")

    return "\n".join(lines) + "\n"


def _derive_ir_project_name(ir_path: Path) -> str:
    """Derive draft directory / project name by stripping `.json` and optional trailing `.ir` (CMP-13)."""
    name = ir_path.name
    base = name.removesuffix(".json") if name.endswith(".json") else ir_path.stem
    return base.removesuffix(".ir") or "draft"


def resolve_emit_out_dir(
    ir_path: Path,
    work_dir: Path,
    out_dir: Path | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve and validate --out-dir under <work_dir>/.dev/compile/ after resolving symlinks (INV-12)."""
    resolved_root = work_dir.resolve()
    compile_root = resolved_root / ".dev" / "compile"
    try:
        resolved_compile_root = compile_root.resolve()
    except (OSError, RuntimeError) as exc:
        return None, f"failed to resolve compile output root: {exc}"

    if not resolved_compile_root.is_relative_to(resolved_root):
        return None, f"compile output root escapes workspace root: {resolved_compile_root}"

    if out_dir is None:
        stem = _derive_ir_project_name(ir_path)
        candidate = compile_root / stem
    else:
        candidate = out_dir if out_dir.is_absolute() else (resolved_root / out_dir)

    try:
        resolved_out = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        return None, f"failed to resolve output directory {candidate}: {exc}"

    if resolved_out == resolved_compile_root or not resolved_out.is_relative_to(resolved_compile_root):
        return (
            None,
            f"output directory must be a subdirectory under {resolved_compile_root} (resolved: {resolved_out})",
        )

    if resolved_out.exists() and not resolved_out.is_dir():
        return None, f"output path exists and is not a directory: {resolved_out}"

    return resolved_out, None


def emit_ir_drafts(
    ir_path: Path,
    work_dir: Path | None = None,
    *,
    out_dir: Path | None = None,
    spec_path: Path | None = None,
    lang: EmitLang = "ja",
    force: bool = False,
) -> tuple[int, dict[str, Any], list[CompileIssue], str | None]:
    """Validate an IR file and emit deterministic draft artifacts under .dev/compile/ (CMP-5).

    Returns (exit_code, json_payload, issues, error_message).
    """
    resolved_root = (work_dir or Path.cwd()).resolve()
    resolved_out, out_err = resolve_emit_out_dir(ir_path, resolved_root, out_dir=out_dir)
    if out_err is not None or resolved_out is None:
        err_msg = out_err or "invalid output directory"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    check_exit, check_payload, issues = check_ir_file(
        ir_path, work_dir=resolved_root, spec_path=spec_path
    )
    if check_exit != 0:
        return check_exit, check_payload, issues, None

    try:
        has_existing = resolved_out.exists() and any(resolved_out.iterdir())
    except OSError as exc:
        err_msg = f"failed to inspect output directory {resolved_out}: {exc}"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    if has_existing and not force:
        err_msg = (
            f"output directory already contains files: {resolved_out} "
            "(use --force to overwrite generated files)"
        )
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    try:
        ir_bytes = ir_path.read_bytes()
        ir_data = json.loads(ir_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        err_msg = f"failed to read IR file {ir_path}: {exc}"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    from auto_developer.impact import analyze_ir_impact

    impact_exit, impact_payload, impact_issues, impact_err = analyze_ir_impact(
        ir_path, work_dir=resolved_root, allow_non_git=True
    )
    if impact_exit != 0:
        return impact_exit, impact_payload, impact_issues, impact_err

    ir_sha256 = hashlib.sha256(ir_bytes).hexdigest()
    check_bytes = (json.dumps(check_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    impact_bytes = (json.dumps(impact_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    spec_section_bytes = render_spec_section(
        ir_data, ir_path.name, ir_sha256, lang=lang
    ).encode("utf-8")
    plan_bytes = render_plan_md(
        ir_data, ir_path.name, ir_sha256, lang=lang, impact_payload=impact_payload
    ).encode("utf-8")
    contract_bytes = render_contract_md(
        ir_data,
        check_payload,
        ir_path.name,
        ir_sha256,
        lang=lang,
        impact_payload=impact_payload,
        work_dir=resolved_root,
    ).encode("utf-8")
    acceptance_bytes = render_acceptance_tests_md(
        ir_data, ir_path.name, ir_sha256, lang=lang
    ).encode("utf-8")

    files_to_write: list[tuple[str, bytes]] = [
        ("ir.json", ir_bytes),
        ("check.json", check_bytes),
        ("impact.json", impact_bytes),
        ("spec_section.md", spec_section_bytes),
        ("plan.md", plan_bytes),
        ("contract.md", contract_bytes),
        ("acceptance_tests.md", acceptance_bytes),
    ]

    teams_raw = ir_data.get("teams")
    has_teams = isinstance(teams_raw, list) and len(teams_raw) > 0
    if has_teams:
        project_name = _derive_ir_project_name(ir_path)
        teams_json_bytes = render_teams_json(ir_data, project_name).encode("utf-8")
        files_to_write.append(("teams.json", teams_json_bytes))
        steps_by_team, _ = partition_steps_by_team(ir_data)
        for team in teams_raw:
            if not isinstance(team, dict):
                continue
            tid = team.get("id")
            if (
                not isinstance(tid, str)
                or not tid.strip()
                or "/" in tid
                or "\\" in tid
                or ".." in tid
            ):
                err_msg = f"invalid team id for plan output: {tid!r}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            team_plan_bytes = render_team_plan_md(
                tid,
                steps_by_team.get(tid, []),
                ir_path.name,
                ir_sha256,
                lang=lang,
            ).encode("utf-8")
            files_to_write.append((f"plans/{tid}.md", team_plan_bytes))

    written_paths: list[str] = []
    try:
        if has_teams:
            plans_dir = resolved_out / "plans"
            if plans_dir.is_symlink():
                err_msg = f"refusing to write to symlink directory: {plans_dir}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            if plans_dir.exists() and not plans_dir.is_dir():
                err_msg = f"target path exists and is not a directory: {plans_dir}"
                return 2, {"error": err_msg, "files": []}, [], err_msg

        for rel_name, _ in files_to_write:
            target = resolved_out / rel_name
            if target.is_symlink():
                err_msg = f"refusing to write to symlink target: {target}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            if target.exists() and (target.is_dir() or not target.is_file()):
                err_msg = f"target path exists and is not a regular file: {target}"
                return 2, {"error": err_msg, "files": []}, [], err_msg

        resolved_out.mkdir(parents=True, exist_ok=True)
        for rel_name, content_bytes in files_to_write:
            target = resolved_out / rel_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content_bytes)
            written_paths.append(str(target))
    except OSError as exc:
        err_msg = f"failed to write draft output in {resolved_out}: {exc}"
        return 2, {"error": err_msg, "files": []}, [], err_msg

    payload: dict[str, Any] = {
        "out_dir": str(resolved_out),
        "lang": lang,
        "files": written_paths,
    }
    return 0, payload, issues, None
