"""RPT-9: 失敗の台帳（auto-dev failures）の収集・整形モジュール。"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from auto_developer.audit.verdicts import load_latest_verdicts
from auto_developer.dispatcher import strip_html_comments_preserving_lines
from auto_developer.record_io import read_text_lenient

_CHECKER_DECISION_LINE_RE = re.compile(
    r"^\s*(?:DECISION:\s*)?(APPROVE|REJECT)\s*$",
    re.IGNORECASE,
)
_PARALLEL_FAIL_RE = re.compile(r"^FAIL\s+(test_[A-Za-z0-9_]+)\s+\(")
_UNITTEST_FAIL_RE = re.compile(
    r"^(?:FAIL|ERROR):\s+(\S+)\s+\(([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\)\s*$"
)
_VERIFY_SECTION_RE = re.compile(r"^\s*===\s+(\[\d+/\d+\]\s+.+?)\s+===\s*$")
_PHASE_NUM_RE = re.compile(r"^Phase\s+(\d+)$")
_CHECKER_EXCERPT_MAX_CHARS = 1500
_RECENT_REJECTS_LIMIT = 10
_RECENT_CHECKER_NOTES_LIMIT = 10
_AUDIT_DESC_MAX_CHARS = 500
_UNJUDGED_AUDIT_LIMIT = 10


def _rel_path(path: Path, work_dir: Path) -> str:
    try:
        return str(path.relative_to(work_dir))
    except ValueError:
        return str(path)


def _resolve_evidence_and_events_paths(work_dir: Path) -> tuple[Path, Path]:
    git_dir = work_dir / ".git"
    if git_dir.is_dir():
        evidence_dir = git_dir / "nightly_evidence"
        return evidence_dir, evidence_dir / "events.jsonl"
    evidence_dir = work_dir / ".dev" / "evidence"
    metrics_events = work_dir / ".dev" / "metrics" / "events.jsonl"
    events_path = metrics_events if metrics_events.is_file() else (evidence_dir / "events.jsonl")
    return evidence_dir, events_path


def _parse_phase_filter(phase: str | None) -> tuple[int | None, str | None]:
    if phase is None or not str(phase).strip():
        return None, None
    raw = str(phase).strip()
    m = re.search(r"\d+", raw)
    if m:
        num = int(m.group(0))
        return num, f"Phase {num}"
    return None, raw


def _normalize_phase_label(raw_phase: Any) -> str:
    if raw_phase is None:
        return "unknown"
    text = str(raw_phase).strip()
    if not text:
        return "unknown"
    m = re.search(r"\d+", text)
    if m:
        return f"Phase {int(m.group(0))}"
    return text


def _extract_phase_number(phase_label: Any) -> int | None:
    if not isinstance(phase_label, str):
        return None
    m = _PHASE_NUM_RE.fullmatch(phase_label.strip())
    return int(m.group(1)) if m else None


def _phase_sort_key(phase_name: str) -> tuple[int, int, str]:
    num = _extract_phase_number(phase_name)
    if num is not None:
        return (0, num, phase_name)
    return (1, 0, phase_name)


def _extract_current_phase_from_plan(plan_path: Path) -> tuple[int | None, str]:
    raw = read_text_lenient(plan_path)
    if raw is None:
        return None, "unknown"
    text = strip_html_comments_preserving_lines(raw)

    in_goal = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## 現在の目標"):
            in_goal = True
            continue
        if in_goal and s.startswith("## "):
            break
        if in_goal:
            m = re.search(r"\bPhase\s+(\d+)\b", s)
            if m:
                num = int(m.group(1))
                return num, f"Phase {num}"
    return None, "unknown"


def count_procedure_lines(plan_path: Path) -> dict[str, int]:
    """計画ファイルの `## 作業手順` 節にある【機械】と【手順】の行数を数える。"""
    mechanical = 0
    procedure = 0
    raw = read_text_lenient(plan_path)
    if raw is None:
        return {"mechanical": 0, "procedure": 0, "total": 0}
    text = strip_html_comments_preserving_lines(raw)

    in_section = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## 作業手順"):
            in_section = True
            continue
        if in_section and s.startswith("## "):
            break
        if in_section:
            item = s.lstrip("-*").strip()
            if item.startswith("【機械"):
                mechanical += 1
            elif item.startswith("【手順"):
                procedure += 1
    return {"mechanical": mechanical, "procedure": procedure, "total": mechanical + procedure}


def _collect_event_failures(
    events_path: Path,
    phase_label: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    checker_rejects: list[dict[str, Any]] = []
    verify_failures: list[dict[str, Any]] = []
    rollbacks: list[dict[str, Any]] = []

    text = read_text_lenient(events_path)
    if text is None:
        return checker_rejects, verify_failures, rollbacks
    raw_lines = text.splitlines()

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            ev = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue

        ev_phase = _normalize_phase_label(ev.get("phase"))
        if phase_label is not None and ev_phase != phase_label:
            continue

        ev_type = ev.get("event")
        task_id = str(ev.get("task_id", ""))
        ts = ev.get("ts")

        if ev_type == "checker_review" and ev.get("decision") == "REJECT":
            entry: dict[str, Any] = {
                "phase": ev_phase,
                "task_id": task_id,
                "ts": ts,
                "reason": str(ev.get("reason", "")),
            }
            if ev.get("reproduction_results") is not None:
                entry["reproduction_results"] = ev["reproduction_results"]
            checker_rejects.append(entry)
        elif ev_type == "verify_step":
            result = ev.get("result")
            if result is not None and str(result) != "PASSED":
                verify_failures.append(
                    {
                        "phase": ev_phase,
                        "task_id": task_id,
                        "ts": ts,
                        "result": str(result),
                        "attempt": ev.get("attempt"),
                        "exit_code": ev.get("exit_code"),
                    }
                )
        elif ev_type == "rollback_step":
            rollbacks.append(
                {
                    "phase": ev_phase,
                    "task_id": task_id,
                    "ts": ts,
                    "reason": str(ev.get("reason", "")),
                }
            )

    return checker_rejects, verify_failures, rollbacks


def _collect_audit_stages(
    events_path: Path,
    phase_label: str | None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """events.jsonl から audit_stage イベントと head->phase 対応表を収集する。"""
    audit_stages: list[dict[str, Any]] = []
    head_to_phase: dict[str, str] = {}

    text = read_text_lenient(events_path)
    if text is None:
        return audit_stages, head_to_phase
    raw_lines = text.splitlines()

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            ev = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict) or ev.get("event") != "audit_stage":
            continue

        ev_phase = _normalize_phase_label(ev.get("phase"))
        raw_head = ev.get("head")
        head = raw_head if isinstance(raw_head, str) else None
        if head:
            head_to_phase[head] = ev_phase

        if phase_label is not None and ev_phase != phase_label:
            continue

        raw_fbs = ev.get("findings_by_severity")
        findings_by_severity = dict(raw_fbs) if isinstance(raw_fbs, dict) else {}
        audit_stages.append(
            {
                "phase": ev_phase,
                "head": head,
                "status": str(ev.get("status", "")),
                "findings_by_severity": findings_by_severity,
            }
        )

    return audit_stages, head_to_phase


def _collect_audit_findings(
    work_dir: Path,
    head_to_phase: dict[str, str],
    phase_label: str | None,
) -> list[dict[str, Any]]:
    """`.dev/audit/findings/*.json` と最新の判定（verdicts.jsonl）を結合して収集する。"""
    findings_dir = work_dir / ".dev" / "audit" / "findings"
    if not findings_dir.is_dir():
        return []

    latest_verdicts = load_latest_verdicts(work_dir)
    findings: list[dict[str, Any]] = []

    for finding_file in sorted(findings_dir.glob("*.json")):
        raw = read_text_lenient(finding_file)
        if raw is None:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue

        finding_id = str(data.get("finding_id") or finding_file.stem)
        target_commit = data.get("target_commit")
        ev_phase = (
            head_to_phase.get(target_commit, "unknown")
            if isinstance(target_commit, str) and target_commit
            else "unknown"
        )
        if phase_label is not None and ev_phase != phase_label:
            continue

        verdict_entry = latest_verdicts.get(finding_id)
        findings.append(
            {
                "finding_id": finding_id,
                "severity": str(data.get("severity", "")),
                "status": str(data.get("status", "")),
                "location": str(data.get("location", "")),
                "spec_reference": str(data.get("spec_reference", "")),
                "description": str(data.get("description", ""))[:_AUDIT_DESC_MAX_CHARS],
                "phase": ev_phase,
                "verdict": verdict_entry.get("verdict") if verdict_entry else None,
                "fixed_in": verdict_entry.get("fixed_in") if verdict_entry else None,
                "note": verdict_entry.get("note") if verdict_entry else None,
            }
        )

    return findings


def _iter_evidence_dirs(
    evidence_dir: Path,
    phase_num: int | None,
    phase_label: str | None,
    current_phase_num: int | None,
) -> list[tuple[str, str, Path]]:
    dirs: list[tuple[str, str, Path]] = []
    archive_dir = evidence_dir / "archive"

    if phase_num is not None:
        arch_phase = archive_dir / f"phase{phase_num}"
        if arch_phase.is_dir():
            dirs.append((f"archive/phase{phase_num}", f"Phase {phase_num}", arch_phase))
        if current_phase_num is not None and phase_num == current_phase_num and evidence_dir.is_dir():
            dirs.append(("direct", f"Phase {current_phase_num}", evidence_dir))
        return dirs

    if phase_label is not None:
        return dirs

    if archive_dir.is_dir():
        try:
            subdirs = sorted(p for p in archive_dir.iterdir() if p.is_dir())
        except OSError:
            subdirs = []
        for sub in subdirs:
            m = re.fullmatch(r"phase(\d+)", sub.name)
            p_label = f"Phase {int(m.group(1))}" if m else sub.name
            dirs.append((f"archive/{sub.name}", p_label, sub))

    if evidence_dir.is_dir():
        cur_label = f"Phase {current_phase_num}" if current_phase_num is not None else "current"
        dirs.append(("direct", cur_label, evidence_dir))

    return dirs


def _extract_checker_excerpt(output_path: Path) -> str:
    text = read_text_lenient(output_path)
    if text is None:
        return ""

    lines = text.splitlines()
    last_decision_idx: int | None = None
    for idx, line in enumerate(lines):
        if _CHECKER_DECISION_LINE_RE.match(line):
            last_decision_idx = idx

    body = "\n".join(lines[:last_decision_idx]).rstrip() if last_decision_idx is not None else text.rstrip()
    if len(body) > _CHECKER_EXCERPT_MAX_CHARS:
        return body[-_CHECKER_EXCERPT_MAX_CHARS:]
    return body


def _collect_review_history_rejects(
    evidence_dirs: list[tuple[str, str, Path]],
    work_dir: Path,
) -> list[dict[str, Any]]:
    rejects: list[dict[str, Any]] = []
    for _, inferred_phase, base_dir in evidence_dirs:
        reviews_dir = base_dir / "reviews"
        if not reviews_dir.is_dir():
            continue
        for review_file in sorted(reviews_dir.glob("task_*/history/*/review.json")):
            raw = read_text_lenient(review_file)
            if raw is None:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict) or data.get("decision") != "REJECT":
                continue

            excerpt = _extract_checker_excerpt(review_file.parent / "checker_output.txt")
            rejects.append(
                {
                    "path": _rel_path(review_file, work_dir),
                    "phase": inferred_phase,
                    "task_id": str(data.get("task_id", "")),
                    "reason": str(data.get("reason", "")),
                    "checker_output_excerpt": excerpt,
                }
            )
    return rejects


def _numeric_name_sort_key(name: str) -> tuple[int, int, str]:
    m = re.search(r"(\d+)$", name)
    if m:
        return (0, int(m.group(1)), name)
    return (1, 0, name)


def _parse_review_checker_notes(
    review_file: Path,
    inferred_phase: str,
    work_dir: Path,
    fallback_task_id: str,
) -> dict[str, Any] | None:
    raw = read_text_lenient(review_file)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    raw_notes = data.get("checker_notes")
    if not isinstance(raw_notes, list):
        return None
    notes = [item.strip() for item in raw_notes if isinstance(item, str) and item.strip()]
    if not notes:
        return None

    raw_task_id = data.get("task_id")
    task_id = (
        str(raw_task_id).strip()
        if raw_task_id is not None and str(raw_task_id).strip()
        else fallback_task_id
    )
    raw_decision = data.get("decision")
    decision = "" if raw_decision is None else str(raw_decision)
    return {
        "path": _rel_path(review_file, work_dir),
        "phase": inferred_phase,
        "task_id": task_id,
        "decision": decision,
        "notes": notes,
    }


def _collect_checker_notes(
    evidence_dirs: list[tuple[str, str, Path]],
    work_dir: Path,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for _, inferred_phase, base_dir in evidence_dirs:
        reviews_dir = base_dir / "reviews"
        if not reviews_dir.is_dir():
            continue

        candidates: list[tuple[tuple[int, int, str], int, tuple[int, int, str], Path, str]] = []
        tasks_with_history: set[str] = set()
        for hist_file in reviews_dir.glob("task_*/history/*/review.json"):
            task_dir_name = hist_file.parents[2].name
            tasks_with_history.add(task_dir_name)
            seq_name = hist_file.parent.name
            fallback_tid = task_dir_name.removeprefix("task_")
            candidates.append(
                (
                    _numeric_name_sort_key(task_dir_name),
                    0,
                    _numeric_name_sort_key(seq_name),
                    hist_file,
                    fallback_tid,
                )
            )
        for direct_file in reviews_dir.glob("task_*.json"):
            stem = direct_file.stem
            if stem in tasks_with_history:
                continue
            fallback_tid = stem.removeprefix("task_")
            candidates.append(
                (
                    _numeric_name_sort_key(stem),
                    1,
                    (0, 0, ""),
                    direct_file,
                    fallback_tid,
                )
            )

        candidates.sort(key=lambda item: (item[0], item[1], item[2], str(item[3])))
        for _, _, _, review_file, fallback_tid in candidates:
            entry = _parse_review_checker_notes(review_file, inferred_phase, work_dir, fallback_tid)
            if entry is not None:
                collected.append(entry)
    return collected


def _extract_failing_modules_from_log(lines: list[str]) -> list[str]:
    modules: list[str] = []
    seen: set[str] = set()
    for line in lines:
        m_par = _PARALLEL_FAIL_RE.match(line)
        if m_par:
            mod = m_par.group(1)
            if mod not in seen:
                seen.add(mod)
                modules.append(mod)
            continue

        m_unit = _UNITTEST_FAIL_RE.match(line)
        if m_unit:
            test_name = m_unit.group(1)
            parts = m_unit.group(2).split(".")
            if parts == ["unittest", "loader", "_FailedTest"]:
                mod = test_name
            elif len(parts) >= 4 and parts[:3] == ["unittest", "loader", "_FailedTest"]:
                mod = parts[-1]
            elif parts[0] == "tests" and len(parts) >= 3:
                mod = parts[1]
            else:
                mod = parts[0]
            if mod not in seen:
                seen.add(mod)
                modules.append(mod)
    return modules


def _extract_failed_section_from_log(lines: list[str]) -> str | None:
    last_section: str | None = None
    for line in lines:
        m = _VERIFY_SECTION_RE.match(line)
        if m:
            last_section = m.group(1)
    return last_section


def _collect_verify_log_failures(
    evidence_dirs: list[tuple[str, str, Path]],
    work_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    log_failures: list[dict[str, Any]] = []
    module_tasks: dict[str, set[str]] = defaultdict(set)
    module_logs: dict[str, list[str]] = defaultdict(list)

    for dir_label, inferred_phase, base_dir in evidence_dirs:
        logs_dir = base_dir / "verify_logs"
        if not logs_dir.is_dir():
            continue
        for log_file in sorted(logs_dir.glob("task_*/attempt_*.txt")):
            text = read_text_lenient(log_file)
            if text is None:
                continue
            lines = text.splitlines()

            exit_code: str | None = None
            task_id = log_file.parent.name.removeprefix("task_")
            for header_line in lines[:15]:
                if not header_line.strip():
                    break
                if header_line.startswith("exit_code:"):
                    exit_code = header_line.split(":", 1)[1].strip()
                elif header_line.startswith("task_id:"):
                    parsed_tid = header_line.split(":", 1)[1].strip()
                    if parsed_tid:
                        task_id = parsed_tid

            if exit_code is None or exit_code == "0":
                continue

            failing_modules = _extract_failing_modules_from_log(lines)
            failed_section = _extract_failed_section_from_log(lines)
            kind = "tests" if failing_modules else "other"
            rel_log = _rel_path(log_file, work_dir)
            log_failures.append(
                {
                    "path": rel_log,
                    "phase": inferred_phase,
                    "task_id": task_id,
                    "exit_code": exit_code,
                    "failing_modules": failing_modules,
                    "failed_section": failed_section,
                    "kind": kind,
                }
            )
            task_key = f"{dir_label}/task_{task_id}"
            for mod in failing_modules:
                module_tasks[mod].add(task_key)
                if rel_log not in module_logs[mod]:
                    module_logs[mod].append(rel_log)

    repeated: list[dict[str, Any]] = []
    for mod in sorted(module_tasks):
        if len(module_tasks[mod]) >= 2:
            repeated.append(
                {
                    "module": mod,
                    "task_count": len(module_tasks[mod]),
                    "tasks": sorted(module_tasks[mod]),
                    "logs": module_logs[mod],
                }
            )
    return log_failures, repeated


def _build_by_phase_counts(
    checker_rejects: list[dict[str, Any]],
    verify_failures: list[dict[str, Any]],
    rollbacks: list[dict[str, Any]],
) -> dict[str, dict[str, int]]:
    by_phase: dict[str, dict[str, int]] = {}

    def _ensure(phase_name: str) -> dict[str, int]:
        if phase_name not in by_phase:
            by_phase[phase_name] = {
                "checker_reject": 0,
                "verify_failure": 0,
                "rollback": 0,
                "total": 0,
            }
        return by_phase[phase_name]

    for item in checker_rejects:
        bucket = _ensure(str(item.get("phase", "unknown")))
        bucket["checker_reject"] += 1
        bucket["total"] += 1
    for item in verify_failures:
        bucket = _ensure(str(item.get("phase", "unknown")))
        bucket["verify_failure"] += 1
        bucket["total"] += 1
    for item in rollbacks:
        bucket = _ensure(str(item.get("phase", "unknown")))
        bucket["rollback"] += 1
        bucket["total"] += 1

    return {k: by_phase[k] for k in sorted(by_phase, key=_phase_sort_key)}


def _build_recency(
    items_by_kind: dict[str, list[dict[str, Any]]],
    current_phase_num: int | None,
) -> dict[str, dict[str, Any]]:
    recency: dict[str, dict[str, Any]] = {}
    for kind_name, items in items_by_kind.items():
        phase_nums = [
            num
            for item in items
            if (num := _extract_phase_number(item.get("phase"))) is not None
        ]
        if not phase_nums:
            recency[kind_name] = {
                "last_phase": None,
                "phases_since_last": None,
            }
        else:
            max_phase = max(phase_nums)
            diff = (current_phase_num - max_phase) if current_phase_num is not None else None
            recency[kind_name] = {
                "last_phase": f"Phase {max_phase}",
                "phases_since_last": diff,
            }
    return recency


def collect_failures(
    work_dir: Path,
    *,
    plan_path: Path | None = None,
    phase: str | None = None,
) -> dict[str, Any]:
    """記録ファイルを読むだけで失敗の台帳を収集する（git を呼ばず、書き込みも行わない）。"""
    resolved_plan = plan_path or (work_dir / "PLAN.md")
    evidence_dir, events_path = _resolve_evidence_and_events_paths(work_dir)
    phase_num, phase_label = _parse_phase_filter(phase)
    current_phase_num, current_phase_label = _extract_current_phase_from_plan(resolved_plan)

    checker_rejects, verify_failures, rollbacks = _collect_event_failures(events_path, phase_label)
    audit_stages, head_to_phase = _collect_audit_stages(events_path, phase_label)
    audit_findings = _collect_audit_findings(work_dir, head_to_phase, phase_label)
    audit_real = sum(1 for item in audit_findings if item.get("verdict") == "real")
    audit_false_positive = sum(1 for item in audit_findings if item.get("verdict") == "false_positive")
    audit_unjudged = sum(1 for item in audit_findings if item.get("verdict") is None)
    evidence_dirs = _iter_evidence_dirs(evidence_dir, phase_num, phase_label, current_phase_num)
    review_history_rejects = _collect_review_history_rejects(evidence_dirs, work_dir)
    checker_notes = _collect_checker_notes(evidence_dirs, work_dir)
    total_checker_notes = sum(len(entry["notes"]) for entry in checker_notes)
    verify_log_failures, repeated_modules = _collect_verify_log_failures(evidence_dirs, work_dir)
    procedure_lines = count_procedure_lines(resolved_plan)
    by_phase = _build_by_phase_counts(checker_rejects, verify_failures, rollbacks)
    recency = _build_recency(
        {
            "checker_reject": checker_rejects,
            "verify_failure": verify_failures,
            "rollback": rollbacks,
            "review_history_reject": review_history_rejects,
            "failing_verify_log": verify_log_failures,
            "audit_finding": audit_findings,
        },
        current_phase_num,
    )

    return {
        "phase_filter": phase_label,
        "current_phase": current_phase_label,
        "counts": {
            "total": len(checker_rejects) + len(verify_failures) + len(rollbacks),
            "checker_reject": len(checker_rejects),
            "verify_failure": len(verify_failures),
            "rollback": len(rollbacks),
            "review_history_rejects": len(review_history_rejects),
            "checker_notes": total_checker_notes,
            "failing_verify_logs": len(verify_log_failures),
            "audit_findings": len(audit_findings),
            "audit_real": audit_real,
            "audit_false_positive": audit_false_positive,
            "audit_unjudged": audit_unjudged,
        },
        "recency": recency,
        "by_phase": by_phase,
        "events": {
            "checker_rejects": checker_rejects,
            "verify_failures": verify_failures,
            "rollbacks": rollbacks,
        },
        "review_history_rejects": review_history_rejects,
        "checker_notes": checker_notes,
        "verify_log_failures": verify_log_failures,
        "repeated_failing_test_modules": repeated_modules,
        "procedure_lines": procedure_lines,
        "audit_stages": audit_stages,
        "audit_findings": audit_findings,
    }


def format_failures_summary(ledger: dict[str, Any]) -> str:
    """失敗の台帳を人が読む要約テキストに整形する。"""
    counts = ledger.get("counts", {})
    by_phase = ledger.get("by_phase", {})
    repeated = ledger.get("repeated_failing_test_modules", [])
    rejects = ledger.get("events", {}).get("checker_rejects", [])
    proc_lines = ledger.get("procedure_lines", {})

    lines: list[str] = ["=== Failures Ledger ==="]
    if ledger.get("phase_filter"):
        lines.append(f"Filter: {ledger['phase_filter']}")

    lines.append(
        "Counts: "
        f"total={counts.get('total', 0)}, "
        f"checker_reject={counts.get('checker_reject', 0)}, "
        f"verify_failure={counts.get('verify_failure', 0)}, "
        f"rollback={counts.get('rollback', 0)}, "
        f"review_history_rejects={counts.get('review_history_rejects', 0)}, "
        f"checker_notes={counts.get('checker_notes', 0)}, "
        f"failing_verify_logs={counts.get('failing_verify_logs', 0)}"
    )

    lines.append("")
    lines.append("By Phase:")
    if by_phase:
        for phase_name, bucket in sorted(by_phase.items(), key=lambda kv: _phase_sort_key(kv[0])):
            lines.append(
                f"  - {phase_name}: total={bucket['total']} "
                f"(reject={bucket['checker_reject']}, "
                f"verify={bucket['verify_failure']}, "
                f"rollback={bucket['rollback']})"
            )
    else:
        lines.append("  (none)")

    recency = ledger.get("recency", {})
    lines.append("")
    lines.append("Recency:")
    if recency:
        for kind_name, info in recency.items():
            last_phase = info.get("last_phase")
            diff = info.get("phases_since_last")
            if last_phase is None:
                lines.append(f"  - {kind_name}: none")
            elif diff is None:
                lines.append(f"  - {kind_name}: {last_phase} (phases_since_last=unknown)")
            else:
                lines.append(f"  - {kind_name}: {last_phase} (phases_since_last={diff})")
    else:
        lines.append("  (none)")

    lines.append("")
    lines.append("Repeated Failing Test Modules:")
    if repeated:
        for mod_info in repeated:
            lines.append(
                f"  - {mod_info['module']} ({mod_info['task_count']} tasks: {', '.join(mod_info['tasks'])})"
            )
    else:
        lines.append("  (none)")

    lines.append("")
    lines.append(f"Recent REJECT Reasons (up to {_RECENT_REJECTS_LIMIT}):")
    recent_rejects = list(reversed(rejects[-_RECENT_REJECTS_LIMIT:]))
    if recent_rejects:
        for rej in recent_rejects:
            lines.append(
                f"  - [{rej.get('phase', 'unknown')} task {rej.get('task_id', '')}] "
                f"{rej.get('reason', '')}"
            )
    else:
        lines.append("  (none)")

    lines.append("")
    lines.append(
        "Procedure Lines (## 作業手順): "
        f"mechanical={proc_lines.get('mechanical', 0)}, "
        f"procedure={proc_lines.get('procedure', 0)}, "
        f"total={proc_lines.get('total', 0)}"
    )

    audit_findings = ledger.get("audit_findings", [])
    unjudged_audit = [item for item in audit_findings if item.get("verdict") is None]
    lines.append("")
    lines.append(
        "Audit Findings: "
        f"total={counts.get('audit_findings', 0)}, "
        f"real={counts.get('audit_real', 0)}, "
        f"false_positive={counts.get('audit_false_positive', 0)}, "
        f"unjudged={counts.get('audit_unjudged', 0)}"
    )
    lines.append(f"Unjudged Audit Findings (up to {_UNJUDGED_AUDIT_LIMIT}):")
    if unjudged_audit:
        for item in unjudged_audit[:_UNJUDGED_AUDIT_LIMIT]:
            lines.append(
                f"  - {item.get('finding_id', '')} ({item.get('phase', 'unknown')})"
            )
    else:
        lines.append("  (none)")

    checker_notes = ledger.get("checker_notes", [])
    recent_note_lines: list[str] = []
    for entry in reversed(checker_notes):
        phase_str = entry.get("phase", "unknown")
        task_str = entry.get("task_id", "")
        for note in reversed(entry.get("notes", [])):
            recent_note_lines.append(f"  - [{phase_str} task {task_str}] {note}")
            if len(recent_note_lines) >= _RECENT_CHECKER_NOTES_LIMIT:
                break
        if len(recent_note_lines) >= _RECENT_CHECKER_NOTES_LIMIT:
            break

    lines.append("")
    lines.append(f"Recent Checker Notes (up to {_RECENT_CHECKER_NOTES_LIMIT}):")
    if recent_note_lines:
        lines.extend(recent_note_lines)
    else:
        lines.append("  (none)")

    return "\n".join(lines)
