"""監査に渡す差分の範囲の指定と、組への分割（AUDIT-6・7・8・10）。"""

from __future__ import annotations

from typing import Any

DEFAULT_AUDIT_PATHSPECS: tuple[str, ...] = (
    ".",
    ":(exclude)tests/",
    ":(exclude)docs/",
    ":(exclude)examples/",
    ":(exclude)*.md",
)


DEFAULT_AUDIT_MAX_DIFF_BYTES: int = 200_000


def resolve_audit_pathspecs(audit_paths: list[str] | tuple[str, ...] | None) -> list[str]:
    """Resolve explicit audit pathspecs or fall back to default exclusions (AUDIT-6)."""
    if audit_paths is None:
        return list(DEFAULT_AUDIT_PATHSPECS)
    cleaned = [str(p).strip() for p in audit_paths if str(p).strip()]
    if not cleaned:
        return list(DEFAULT_AUDIT_PATHSPECS)
    return cleaned


def pack_audit_diff_chunks(
    file_diffs: list[tuple[str, str]],
    max_diff_bytes: int,
) -> list[dict[str, Any]]:
    """Pack per-file diffs in path order into chunks within max_diff_bytes (AUDIT-7).

    Files are never split mid-file. If a single file exceeds max_diff_bytes on its
    own, it forms a single-file chunk with exceeds_max_diff_bytes=True.
    """
    import hashlib

    if max_diff_bytes <= 0:
        raise ValueError("audit_max_diff_bytes must be a positive integer")

    sorted_items = sorted(file_diffs, key=lambda item: item[0])
    chunks: list[dict[str, Any]] = []
    cur_files: list[str] = []
    cur_diffs: list[str] = []
    cur_bytes = 0

    def _flush() -> None:
        nonlocal cur_files, cur_diffs, cur_bytes
        if not cur_files:
            return
        combined = "".join(cur_diffs)
        chunks.append(
            {
                "files": list(cur_files),
                "diff": combined,
                "diff_bytes": cur_bytes,
                "exceeds_max_diff_bytes": len(cur_files) == 1 and cur_bytes > max_diff_bytes,
                "diff_sha256": hashlib.sha256(combined.encode("utf-8")).hexdigest(),
            }
        )
        cur_files = []
        cur_diffs = []
        cur_bytes = 0

    for file_path, file_diff in sorted_items:
        file_bytes = len(file_diff.encode("utf-8"))
        if cur_files and cur_bytes + file_bytes > max_diff_bytes:
            _flush()
        cur_files.append(file_path)
        cur_diffs.append(file_diff)
        cur_bytes += file_bytes
        if cur_bytes > max_diff_bytes:
            _flush()

    _flush()
    return chunks


def _unquote_git_path(quoted: str) -> str:
    """Decode a C-quoted git path (without surrounding double quotes) into a UTF-8 string."""
    out = bytearray()
    i = 0
    n = len(quoted)
    escapes = {
        "a": 7,
        "b": 8,
        "t": 9,
        "n": 10,
        "v": 11,
        "f": 12,
        "r": 13,
        '"': ord('"'),
        "\\": ord("\\"),
    }
    while i < n:
        ch = quoted[i]
        if ch == "\\" and i + 1 < n:
            nxt = quoted[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if i + 3 < n and all(c in "01234567" for c in quoted[i + 1 : i + 4]):
                out.append(int(quoted[i + 1 : i + 4], 8))
                i += 4
                continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _extract_path_from_diff_section(section: str) -> str:
    """Extract the file path from a single file's git diff section."""
    lines = section.splitlines()
    if not lines:
        return ""
    header = lines[0]
    if header.startswith("diff --git "):
        rest = header[len("diff --git ") :]
        if rest.startswith('"'):
            i = 1
            while i < len(rest):
                if rest[i] == "\\" and i + 1 < len(rest):
                    i += 2
                    continue
                if rest[i] == '"':
                    unquoted = _unquote_git_path(rest[1:i])
                    if unquoted.startswith("a/"):
                        return unquoted[2:]
                    return unquoted
                i += 1
        if rest.startswith("a/") and len(rest) >= 5 and (len(rest) - 1) % 2 == 0:
            mid = (len(rest) - 1) // 2
            left = rest[:mid]
            right = rest[mid + 1 :]
            if rest[mid] == " " and right.startswith("b/") and left[2:] == right[2:]:
                return left[2:]
    for line in lines[1:12]:
        if line.startswith("rename to "):
            return line[len("rename to ") :]
        if line.startswith("+++ b/"):
            return line[len("+++ b/") :]
        if line.startswith("--- a/"):
            return line[len("--- a/") :]
    return header


def split_git_diff_by_file(diff_text: str) -> list[tuple[str, str]]:
    """Split a unified git diff output into (file_path, section_text) pairs."""
    if not diff_text:
        return []
    sections: list[str] = []
    cur_lines: list[str] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git ") and cur_lines:
            sections.append("".join(cur_lines))
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append("".join(cur_lines))
    return [(_extract_path_from_diff_section(sec), sec) for sec in sections]


def verify_audit_chunks_match_full_diff(
    full_diff: str,
    packed_chunks: list[dict[str, Any]],
) -> list[str]:
    """Verify each file in full_diff appears in exactly one chunk with identical diff content (AUDIT-8).

    Returns a sorted list of missing, duplicated, extra, or mismatched file paths.
    """
    full_map: dict[str, list[str]] = {}
    for file_path, sec_text in split_git_diff_by_file(full_diff):
        full_map.setdefault(file_path, []).append(sec_text)

    chunk_map: dict[str, list[str]] = {}
    for chunk in packed_chunks:
        chunk_diff = str(chunk.get("diff", ""))
        for file_path, sec_text in split_git_diff_by_file(chunk_diff):
            chunk_map.setdefault(file_path, []).append(sec_text)

    mismatched: list[str] = []
    for file_path in sorted(set(full_map.keys()) | set(chunk_map.keys())):
        f_secs = full_map.get(file_path, [])
        c_secs = chunk_map.get(file_path, [])
        if len(f_secs) != 1 or len(c_secs) != 1 or f_secs[0] != c_secs[0]:
            mismatched.append(file_path)
    return mismatched
