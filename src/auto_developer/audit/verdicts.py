"""監査の指摘に対する人間の判定（AUDIT-13）の記録と読み込み。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.record_io import read_text_lenient

VALID_VERDICTS: frozenset[str] = frozenset({"real", "false_positive"})


def _validate_finding_id(finding_id: str) -> None:
    if (
        not finding_id
        or finding_id in (".", "..")
        or "/" in finding_id
        or "\\" in finding_id
        or Path(finding_id).name != finding_id
    ):
        raise ValueError(f"Invalid finding_id: {finding_id!r}")


def record_audit_verdict(
    repo_dir: Path | str,
    finding_id: str,
    verdict: str,
    *,
    fixed_in: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """指摘への人間の判定を `.dev/audit/verdicts.jsonl` の末尾に追記する。"""
    _validate_finding_id(finding_id)
    if verdict not in VALID_VERDICTS:
        allowed = ", ".join(sorted(VALID_VERDICTS))
        raise ValueError(f"Invalid verdict {verdict!r}; must be one of: {allowed}")

    audit_dir = Path(repo_dir) / ".dev" / "audit"
    finding_path = audit_dir / "findings" / f"{finding_id}.json"
    if not finding_path.is_file():
        raise FileNotFoundError(
            f"Finding '{finding_id}' not found at {finding_path}"
        )

    record: dict[str, Any] = {
        "finding_id": finding_id,
        "verdict": verdict,
        "fixed_in": fixed_in,
        "note": note,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }

    verdicts_path = audit_dir / "verdicts.jsonl"
    verdicts_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False)
    with verdicts_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

    return record


def load_latest_verdicts(repo_dir: Path | str) -> dict[str, dict[str, Any]]:
    """`.dev/audit/verdicts.jsonl` から ID ごとの最後の判定を読み込む。"""
    verdicts_path = Path(repo_dir) / ".dev" / "audit" / "verdicts.jsonl"
    text = read_text_lenient(verdicts_path)
    if text is None:
        return {}

    latest: dict[str, dict[str, Any]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        finding_id = obj.get("finding_id")
        if isinstance(finding_id, str) and finding_id:
            latest[finding_id] = obj
    return latest
