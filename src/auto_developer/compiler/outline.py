"""設計書の見出しの一覧（--outline）と出典の範囲の切り出し（--anchor）。"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

OUTLINE_OUTPUT_SCHEMA_VERSION = "auto-dev-outline/1"


_HEADING_IR_MAP: tuple[tuple[str, str], ...] = (
    ("rollout & acceptance criteria", "acceptance"),
    ("non-functional requirements", "requirements"),
    ("detailed implementation plan", "steps"),
    ("architectural decisions", "decisions"),
    ("alternatives considered", "alternatives"),
    ("critical user journeys", "acceptance"),
    ("acceptance criteria", "acceptance"),
    ("verification plan", "verification"),
    ("open questions", "open_questions"),
    ("technical plan", "steps"),
    ("the problem", "purpose"),
    ("non-goals", "out_of_scope"),
    ("overview", "purpose"),
    ("glossary", "terms"),
    ("用語定義", "terms"),
    ("goals", "requirements"),
    ("cuj", "acceptance"),
)

_REVISION_NOTES_RE = re.compile(r"\bnotes\s*\((\d{4}-\d{2}-\d{2})\)", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\]\(\s*([^)\s#]+\.md)(?:#[^)]*)?\s*\)", re.IGNORECASE)
_HEADER_STATUS_TABLE_RE = re.compile(
    r"^\s*\|\s*\*?\*?status\*?\*?\s*\|\s*\*?\*?draft\*?\*?\s*\|",
    re.IGNORECASE,
)
_HEADER_STATUS_BULLET_RE = re.compile(
    r"^\s*[-*]\s+\*{0,2}status:?\*{0,2}:?\s+draft\b",
    re.IGNORECASE,
)
_HEADER_STATUS_PLAIN_RE = re.compile(r"^\s*status\s*:\s*draft\b", re.IGNORECASE)


_TRAILING_PAREN_RE = re.compile(r"(?:\s*(?:\([^)]*\)|（[^）]*）))+\s*$")


_LEADING_NUM_RE = re.compile(r"^\s*\d+(?:\.\d+)*[.)]?\s+")


_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


_FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")


_ATX_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")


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


def _extract_md_links(text: str) -> list[str]:
    links: list[str] = []
    for match in _MD_LINK_RE.finditer(text):
        target = match.group(1).strip()
        lowered = target.lower()
        if lowered.startswith(("http://", "https://")):
            continue
        if target and target not in links:
            links.append(target)
    return links


def _detect_draft(
    doc_path: Path,
    text_lines: list[str],
    headings: list[tuple[int, int, str]],
) -> dict[str, Any]:
    reasons: list[str] = []
    if doc_path.name.lower().startswith("design_draft"):
        reasons.append("filename starts with 'design_draft'")

    first_h2_line = next((line_no for line_no, level, _ in headings if level == 2), None)
    header_end = (first_h2_line - 1) if first_h2_line is not None else len(text_lines)
    for raw_line in text_lines[:header_end]:
        line = raw_line.rstrip("\r\n")
        if (
            _HEADER_STATUS_TABLE_RE.match(line)
            or _HEADER_STATUS_BULLET_RE.match(line)
            or _HEADER_STATUS_PLAIN_RE.match(line)
        ):
            reasons.append("header Status is Draft")
            break
    return {"is_draft": bool(reasons), "reasons": reasons}


def outline_design_file(
    doc_path: Path,
    work_dir: Path | None = None,
) -> tuple[int, dict[str, Any], str | None]:
    """Parse headings from a design markdown file and map them to IR elements.

    Returns (exit_code, json_payload, error_message).
    Exit codes: 0 = ok, 1 = missing required sections, 2 = unreadable, 3 = draft design.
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
            "revisions": [],
            "draft": {"is_draft": False, "reasons": []},
            "missing": [],
        }
        return 2, payload, err

    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    total_lines = len(byte_lines)
    headings = _extract_headings(text_lines)
    draft = _detect_draft(doc_path, text_lines, headings)

    sections: list[dict[str, Any]] = []
    revisions: list[dict[str, Any]] = []
    mapped_elements: set[str] = set()
    for idx, (start_line, level, title) in enumerate(headings):
        end_line = total_lines
        for next_line, next_level, _ in headings[idx + 1 :]:
            if next_level <= level:
                end_line = next_line - 1
                break
        slice_bytes = b"".join(byte_lines[start_line - 1 : end_line])
        section_sha = hashlib.sha256(slice_bytes).hexdigest()
        rev_match = _REVISION_NOTES_RE.search(title) if level == 2 else None
        if rev_match is not None:
            sec_entry: dict[str, Any] = {
                "level": level,
                "title": title,
                "ir_element": None,
                "lines": [start_line, end_line],
                "sha256": section_sha,
                "revision": True,
            }
            sections.append(sec_entry)
            section_text = "".join(text_lines[start_line - 1 : end_line])
            revisions.append(
                {
                    "title": title,
                    "date": rev_match.group(1),
                    "lines": [start_line, end_line],
                    "sha256": section_sha,
                    "links": _extract_md_links(section_text),
                }
            )
            continue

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
        "revisions": revisions,
        "draft": draft,
        "missing": missing,
    }
    if draft["is_draft"]:
        reasons_str = "; ".join(draft["reasons"])
        return (
            3,
            payload,
            f"draft design document ({reasons_str}); use the final product-named design document",
        )
    exit_code = 1 if missing else 0
    return exit_code, payload, None


def format_outline_text(payload: dict[str, Any]) -> list[str]:
    """Format outline payload as human-readable lines."""
    src = payload.get("source", {})
    lines = [f"Source: {src.get('path')} (sha256: {src.get('sha256')})"]
    for sec in payload.get("sections", []):
        start, end = sec["lines"]
        if sec.get("revision"):
            target = "(revision)"
        elif sec["ir_element"] is not None:
            target = sec["ir_element"]
        else:
            target = "(unmapped)"
        lines.append(
            f"L{start}-L{end} [H{sec['level']}] {sec['title']} -> {target} (sha256: {sec['sha256']})"
        )
    for rev in payload.get("revisions", []):
        r_start, r_end = rev["lines"]
        links_str = ", ".join(rev.get("links", [])) or "-"
        lines.append(
            f"REVISION: {rev['date']} L{r_start}-L{r_end} {rev['title']} (links: {links_str})"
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
