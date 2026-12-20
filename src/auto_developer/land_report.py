"""Read-only aggregation and formatting for `auto-dev land report` (RPT-20)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

PRICE_PER_MILLION_USD: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}

_PHASE_NUM_RE = re.compile(r"^(?:phase\s*)?(\d+)$", re.IGNORECASE)
_GOAL_PHASE_RE = re.compile(r"\bPhase\s+(\d+)\b")


def _as_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _lookup_model_pricing(model: str | None) -> tuple[float, float] | None:
    if not isinstance(model, str):
        return None
    normalized = model.strip().lower()
    if not normalized:
        return None
    return PRICE_PER_MILLION_USD.get(normalized)


def estimate_cost_usd(
    model: str | None,
    input_tokens: int,
    output_tokens: int,
) -> float | None:
    """Estimate USD cost for a single review from PRICE_PER_MILLION_USD (or None if unknown)."""
    rates = _lookup_model_pricing(model)
    if rates is None:
        return None
    in_rate, out_rate = rates
    return (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0


def _read_current_phase(plan_path: Path) -> str:
    """Read the current phase from PLAN.md without writing any files."""
    if not plan_path.is_file():
        return "unknown"
    try:
        content = plan_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "unknown"
    in_goal = False
    for line in content.splitlines():
        line_s = line.strip()
        if line_s.startswith("## 現在の目標"):
            in_goal = True
            continue
        if in_goal and line_s.startswith("## "):
            break
        if in_goal:
            match = _GOAL_PHASE_RE.search(line_s)
            if match:
                return f"Phase {match.group(1)}"
    return "unknown"


def _resolve_phase_filter(
    phase: str | None,
    *,
    work_dir: Path,
    plan_path: Path | None,
) -> tuple[str, str | None]:
    """Return (display_phase, filter_phase_or_none_for_all)."""
    if phase is None:
        effective_plan = plan_path or (work_dir / "PLAN.md")
        current = _read_current_phase(effective_plan)
        return current, current
    stripped = phase.strip()
    if stripped.lower() == "all":
        return "all", None
    num_match = _PHASE_NUM_RE.fullmatch(stripped)
    if num_match:
        norm = f"Phase {num_match.group(1)}"
        return norm, norm
    norm = stripped or "unknown"
    return norm, norm


def _resolve_events_path_readonly(work_dir: Path) -> Path:
    """Mirror MetricsLog events_path lookup strictly read-only."""
    git_dir = work_dir / ".git"
    if git_dir.is_dir():
        return git_dir / "nightly_evidence" / "events.jsonl"
    return work_dir / ".dev" / "metrics" / "events.jsonl"


def _extract_event_time_sec(event: dict[str, Any]) -> float | None:
    ts_ms = _as_float(event.get("ts_ms"))
    if ts_ms is not None:
        return ts_ms / 1000.0
    ts_num = _as_float(event.get("ts"))
    if ts_num is not None:
        return ts_num
    for key in ("ts", "timestamp"):
        raw = event.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return None


def _read_land_events(events_path: Path, filter_phase: str | None) -> list[dict[str, Any]]:
    if not events_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        content = events_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in content.splitlines():
        line_s = line.strip()
        if not line_s:
            continue
        try:
            record = json.loads(line_s)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("event") not in ("land_begin", "land_finish"):
            continue
        if filter_phase is not None and record.get("phase") != filter_phase:
            continue
        rows.append(record)
    return rows


def _append_unique(items: list[str], value: Any) -> None:
    if isinstance(value, str) and value and value not in items:
        items.append(value)


def _aggregate_task(
    task_id: str,
    events: list[dict[str, Any]],
    *,
    task_phase: str | None = None,
) -> tuple[dict[str, Any], float | None, float | None, str | None]:
    title: str | None = None
    statuses: list[str] = []
    decisions: list[str] = []
    provenances: list[str] = []
    checker_modes: list[str] = []
    last_committed_checker_mode: str | None = None
    gate_hashes: list[str] = []
    first_begin_ts: float | None = None
    min_ts: float | None = None
    max_ts: float | None = None
    finish_count = 0
    finish_elapsed_sec = 0.0
    notes_count = 0
    note_confirmations_count = 0
    input_tokens = 0
    output_tokens = 0
    cost_total = 0.0
    cost_unknown = False
    recorded_failures: list[int] = []

    for ev in events:
        ts = _extract_event_time_sec(ev)
        if ts is not None:
            min_ts = ts if min_ts is None else min(min_ts, ts)
            max_ts = ts if max_ts is None else max(max_ts, ts)

        _append_unique(gate_hashes, ev.get("gate_sha256_at_begin"))
        _append_unique(gate_hashes, ev.get("gate_sha256"))

        ev_name = ev.get("event")
        if ev_name == "land_begin":
            raw_title = ev.get("title")
            if isinstance(raw_title, str) and raw_title and title is None:
                title = raw_title
            if ts is not None and first_begin_ts is None:
                first_begin_ts = ts
            continue

        finish_count += 1
        status = ev.get("status")
        if isinstance(status, str) and status:
            statuses.append(status)
        raw_cm = ev.get("checker_mode")
        _append_unique(checker_modes, raw_cm)
        if status == "COMMITTED":
            last_committed_checker_mode = raw_cm if isinstance(raw_cm, str) else None
        failures_val = _as_int(ev.get("failures"))
        if failures_val is not None:
            recorded_failures.append(failures_val)
        elapsed_val = _as_float(ev.get("elapsed_sec"))
        if elapsed_val is not None:
            finish_elapsed_sec += elapsed_val

        decision = ev.get("decision")
        if isinstance(decision, str) and decision:
            decisions.append(decision)
        provenance = ev.get("provenance")
        if isinstance(provenance, str) and provenance:
            provenances.append(provenance)

        notes_val = _as_int(ev.get("notes_count"))
        if notes_val is not None:
            notes_count += notes_val
        conf_val = _as_int(ev.get("note_confirmations_count"))
        if conf_val is not None:
            note_confirmations_count += conf_val

        inp_val = _as_int(ev.get("input_tokens"))
        out_val = _as_int(ev.get("output_tokens"))
        if inp_val is not None:
            input_tokens += inp_val
        if out_val is not None:
            output_tokens += out_val
        if inp_val is not None or out_val is not None:
            checker_model = ev.get("checker_model")
            est = estimate_cost_usd(
                checker_model if isinstance(checker_model, str) else None,
                inp_val or 0,
                out_val or 0,
            )
            if est is None:
                cost_unknown = True
            else:
                cost_total += est

    wall_sec: float | None = None
    if first_begin_ts is not None and max_ts is not None:
        wall_sec = round(max(0.0, max_ts - first_begin_ts), 2)

    last_status = statuses[-1] if statuses else None
    failures = max(recorded_failures) if recorded_failures else sum(1 for st in statuses if st != "COMMITTED")
    task_row: dict[str, Any] = {
        "task_id": task_id,
        **({"phase": task_phase} if task_phase is not None else {}),
        "title": title,
        "finish_count": finish_count,
        "statuses": statuses,
        "last_status": last_status,
        "wall_sec": wall_sec,
        "finish_elapsed_sec": round(finish_elapsed_sec, 2),
        "failures": failures,
        "decisions": decisions,
        "provenances": provenances,
        "checker_modes": checker_modes,
        "notes_count": notes_count,
        "note_confirmations_count": note_confirmations_count,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": None if cost_unknown else round(cost_total, 6),
        "gate_hashes": gate_hashes,
        "gate_consistent": len(gate_hashes) <= 1,
    }
    return task_row, min_ts, max_ts, last_committed_checker_mode


def _build_intake_summary(events_path: Path) -> dict[str, Any]:
    """Aggregate `intake_review` and `intake_adopt` events across all phases (RPT-22/23)."""
    reviews = 0
    approve = 0
    reject = 0
    undecided = 0
    adopted = 0
    adopted_lite = 0
    names: list[str] = []
    input_tokens = 0
    output_tokens = 0
    cost_total = 0.0
    cost_unknown = False

    if events_path.is_file():
        try:
            content = events_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = ""
        for line in content.splitlines():
            line_s = line.strip()
            if not line_s:
                continue
            try:
                ev = json.loads(line_s)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            ev_name = ev.get("event")
            if ev_name not in ("intake_review", "intake_adopt"):
                continue
            _append_unique(names, ev.get("name"))
            if ev_name == "intake_adopt":
                adopted += 1
                if ev.get("mode") == "lite":
                    adopted_lite += 1
                continue
            reviews += 1
            decision = ev.get("decision")
            if decision == "APPROVE":
                approve += 1
            elif decision == "REJECT":
                reject += 1
            else:
                undecided += 1
            inp_val = _as_int(ev.get("input_tokens"))
            out_val = _as_int(ev.get("output_tokens"))
            if inp_val is not None:
                input_tokens += inp_val
            if out_val is not None:
                output_tokens += out_val
            if inp_val is not None or out_val is not None:
                checker_model = ev.get("checker_model")
                est = estimate_cost_usd(
                    checker_model if isinstance(checker_model, str) else None,
                    inp_val or 0,
                    out_val or 0,
                )
                if est is None:
                    cost_unknown = True
                else:
                    cost_total += est

    return {
        "reviews": reviews,
        "approve": approve,
        "reject": reject,
        "undecided": undecided,
        "adopted": adopted,
        "adopted_lite": adopted_lite,
        "names": names,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": None if cost_unknown else round(cost_total, 6),
    }


def build_land_report(
    work_dir: Path,
    *,
    phase: str | None = None,
    plan_path: Path | None = None,
) -> dict[str, Any]:
    """Build a read-only phase summary report from `land_begin`/`land_finish` events."""
    display_phase, filter_phase = _resolve_phase_filter(
        phase, work_dir=work_dir, plan_path=plan_path
    )
    events_path = _resolve_events_path_readonly(work_dir)
    events = _read_land_events(events_path, filter_phase)
    intake = _build_intake_summary(events_path)

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for ev in events:
        raw_tid = ev.get("task_id")
        if raw_tid is None:
            continue
        tid = str(raw_tid).strip()
        if not tid:
            continue
        ev_phase = str(ev.get("phase") or "unknown")
        grouped.setdefault((ev_phase, tid), []).append(ev)

    tasks: list[dict[str, Any]] = []
    global_min_ts: float | None = None
    global_max_ts: float | None = None
    summary_hashes: list[str] = []
    cost_sum = 0.0
    any_unknown_cost = False
    lite_commits = 0

    for (ev_phase, tid), task_events in grouped.items():
        row, min_ts, max_ts, last_committed_mode = _aggregate_task(
            tid, task_events, task_phase=ev_phase
        )
        tasks.append(row)
        if row["last_status"] == "COMMITTED" and last_committed_mode == "lite":
            lite_commits += 1
        if min_ts is not None:
            global_min_ts = min_ts if global_min_ts is None else min(global_min_ts, min_ts)
        if max_ts is not None:
            global_max_ts = max_ts if global_max_ts is None else max(global_max_ts, max_ts)
        for h in row["gate_hashes"]:
            _append_unique(summary_hashes, h)
        if row["cost_usd"] is None:
            any_unknown_cost = True
        else:
            cost_sum += float(row["cost_usd"])

    wall_sec = (
        round(max(0.0, global_max_ts - global_min_ts), 2)
        if global_min_ts is not None and global_max_ts is not None
        else 0.0
    )
    summary: dict[str, Any] = {
        "tasks_total": len(tasks),
        "committed": sum(1 for t in tasks if t["last_status"] == "COMMITTED"),
        "lite_commits": lite_commits,
        "halted": sum(1 for t in tasks if t["last_status"] == "HALTED"),
        "first_pass": sum(
            1 for t in tasks if t["finish_count"] == 1 and t["last_status"] == "COMMITTED"
        ),
        "finish_count": sum(int(t["finish_count"]) for t in tasks),
        "wall_sec": wall_sec,
        "notes_count": sum(int(t["notes_count"]) for t in tasks),
        "note_confirmations_count": sum(int(t["note_confirmations_count"]) for t in tasks),
        "input_tokens": sum(int(t["input_tokens"]) for t in tasks),
        "output_tokens": sum(int(t["output_tokens"]) for t in tasks),
        "cost_usd": None if any_unknown_cost else round(cost_sum, 6),
        "gate_hashes": summary_hashes,
        "gate_consistent": len(summary_hashes) <= 1,
    }
    return {
        "phase": display_phase,
        "tasks": tasks,
        "summary": summary,
        "intake": intake,
    }


def _fmt_cost(cost_usd: float | None) -> str:
    return f"${cost_usd:.4f}" if cost_usd is not None else "n/a"


def format_land_report(report: dict[str, Any]) -> str:
    """Format `build_land_report` output as human-readable text."""
    s = report["summary"]
    gate_label = "ok" if s["gate_consistent"] else "MISMATCH"
    summary_lite = f" lite={s['lite_commits']}" if s.get("lite_commits", 0) > 0 else ""
    lines = [
        f"Land Report ({report['phase']})",
        (
            f"Summary: tasks={s['tasks_total']} committed={s['committed']} halted={s['halted']} "
            f"first_pass={s['first_pass']} finishes={s['finish_count']} wall={s['wall_sec']}s{summary_lite}"
        ),
        (
            f"Notes/Tokens: notes={s['notes_count']} confirmations={s['note_confirmations_count']} "
            f"tokens={s['input_tokens']}/{s['output_tokens']} "
            f"cost={_fmt_cost(s['cost_usd'])} gate={gate_label}"
        ),
    ]
    intake = report.get("intake")
    if isinstance(intake, dict) and (intake.get("reviews", 0) > 0 or intake.get("adopted", 0) > 0):
        intake_lite = f" lite={intake['adopted_lite']}" if intake.get("adopted_lite", 0) > 0 else ""
        lines.append(
            f"Intake: reviews={intake['reviews']} approve={intake['approve']} "
            f"reject={intake['reject']} undecided={intake['undecided']} "
            f"adopted={intake['adopted']} "
            f"tokens={intake['input_tokens']}/{intake['output_tokens']} "
            f"cost={_fmt_cost(intake['cost_usd'])}{intake_lite}"
        )
    tasks: list[dict[str, Any]] = report["tasks"]
    if not tasks:
        lines.append("(no land events recorded)")
        return "\n".join(lines)

    lines.append("Tasks:")
    for t in tasks:
        title_str = f" {t['title']}" if t["title"] else ""
        status_str = t["last_status"] or "IN_PROGRESS"
        wall_str = f"{t['wall_sec']}s" if t["wall_sec"] is not None else "n/a"
        t_gate = "ok" if t["gate_consistent"] else "MISMATCH"
        lines.append(
            f"- [{t['task_id']}]{title_str} status={status_str} finishes={t['finish_count']} "
            f"failures={t['failures']} wall={wall_str} "
            f"notes={t['notes_count']} confirmations={t['note_confirmations_count']} "
            f"tokens={t['input_tokens']}/{t['output_tokens']} "
            f"cost={_fmt_cost(t['cost_usd'])} gate={t_gate}"
        )
    return "\n".join(lines)
