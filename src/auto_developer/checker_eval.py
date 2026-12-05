from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from auto_developer.runner import parse_checker_decision, parse_checker_notes

DEFAULT_CHECKER_TIMEOUT_SEC = 900


class CheckerEvalError(Exception):
    """Raised when checker-eval inputs or configuration are invalid."""


@dataclass(frozen=True)
class EvalCase:
    """Single evaluation case loaded from a checker-eval dataset."""

    case_id: str
    kind: str
    defect: bool
    category: str | None
    tests_catch: bool | None
    keywords: tuple[str, ...]
    spec_path: Path
    diff_path: Path


@dataclass(frozen=True)
class EvalRunResult:
    """Outcome of a single Checker execution on one evaluation case."""

    case_id: str
    repeat: int
    kind: str
    category: str | None
    tests_catch: bool | None
    defect: bool
    decision: str
    grade: str
    elapsed_seconds: float
    input_tokens: int | None
    output_tokens: int | None
    output_file: str


def parse_only_ids(only_raw: str | None) -> list[str] | None:
    """Parse comma-separated --only case IDs."""
    if only_raw is None:
        return None
    ids = [part.strip() for part in only_raw.split(",") if part.strip()]
    if not ids:
        raise CheckerEvalError("--only must specify at least one case ID")
    return ids


def load_expected_version(cases_dir: Path) -> Any:
    """Return the 'version' field from cases_dir/expected.json, or None if absent."""
    expected_path = cases_dir / "expected.json"
    if not expected_path.is_file():
        raise CheckerEvalError(f"expected.json not found: {expected_path}")
    try:
        raw_data = json.loads(expected_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckerEvalError(f"Failed to read expected.json: {exc}") from exc
    if not isinstance(raw_data, dict):
        return None
    return raw_data.get("version")


def load_eval_cases(cases_dir: Path, only_ids: list[str] | None = None) -> list[EvalCase]:
    """Load and validate evaluation cases from cases_dir/expected.json and cases/."""
    expected_path = cases_dir / "expected.json"
    if not expected_path.is_file():
        raise CheckerEvalError(f"expected.json not found: {expected_path}")

    cases_root = cases_dir / "cases"
    if not cases_root.is_dir():
        raise CheckerEvalError(f"cases directory not found: {cases_root}")

    try:
        raw_data = json.loads(expected_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckerEvalError(f"Failed to read expected.json: {exc}") from exc

    if not isinstance(raw_data, dict) or not isinstance(raw_data.get("cases"), list):
        raise CheckerEvalError("expected.json must be a JSON object with a 'cases' list")

    loaded: list[EvalCase] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_data["cases"]):
        if not isinstance(item, dict):
            raise CheckerEvalError(f"expected.json cases[{idx}] must be an object")

        case_id = item.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise CheckerEvalError(f"expected.json cases[{idx}] missing valid 'case_id'")
        if case_id in seen_ids:
            raise CheckerEvalError(f"Duplicate case_id in expected.json: {case_id}")
        seen_ids.add(case_id)

        kind = item.get("kind")
        if not isinstance(kind, str) or kind not in ("clean", "natural", "injected"):
            raise CheckerEvalError(f"Case {case_id} has invalid 'kind': {kind!r}")

        defect = item.get("defect")
        if not isinstance(defect, bool):
            raise CheckerEvalError(f"Case {case_id} missing boolean 'defect'")

        category = item.get("category")
        if category is not None and not isinstance(category, str):
            raise CheckerEvalError(f"Case {case_id} has non-string 'category'")

        tests_catch = item.get("tests_catch")
        if tests_catch is not None and not isinstance(tests_catch, bool):
            raise CheckerEvalError(f"Case {case_id} has non-boolean 'tests_catch'")

        raw_keywords = item.get("keywords", [])
        if raw_keywords is None:
            raw_keywords = []
        if not isinstance(raw_keywords, list) or not all(isinstance(k, str) for k in raw_keywords):
            raise CheckerEvalError(f"Case {case_id} has invalid 'keywords' list")

        case_dir = cases_root / case_id
        spec_path = case_dir / "spec_excerpt.md"
        diff_path = case_dir / "diff.patch"
        if not case_dir.is_dir() or not spec_path.is_file() or not diff_path.is_file():
            raise CheckerEvalError(
                f"Case {case_id} is missing required files under {case_dir}"
            )

        loaded.append(
            EvalCase(
                case_id=case_id,
                kind=kind,
                defect=defect,
                category=category,
                tests_catch=tests_catch,
                keywords=tuple(raw_keywords),
                spec_path=spec_path,
                diff_path=diff_path,
            )
        )

    actual_dirs = {p.name for p in cases_root.iterdir() if p.is_dir()}
    if actual_dirs != seen_ids:
        extra = sorted(actual_dirs - seen_ids)
        missing = sorted(seen_ids - actual_dirs)
        raise CheckerEvalError(
            f"Mismatch between expected.json and cases/ (extra={extra}, missing={missing})"
        )

    loaded.sort(key=lambda c: c.case_id)

    if only_ids is not None:
        only_set = set(only_ids)
        unknown = sorted(only_set - seen_ids)
        if unknown:
            raise CheckerEvalError(f"Unknown case IDs in --only: {', '.join(unknown)}")
        loaded = [c for c in loaded if c.case_id in only_set]

    return loaded


def plan_eval_runs(
    cases: list[EvalCase],
    *,
    repeat: int,
    limit: int | None,
) -> list[tuple[EvalCase, int]]:
    """Build ordered (case, repeat_index) execution plan respecting repeat and limit."""
    if repeat < 1:
        raise CheckerEvalError(f"--repeat must be >= 1 (got {repeat})")
    if limit is not None and limit < 0:
        raise CheckerEvalError(f"--limit must be >= 0 (got {limit})")

    planned: list[tuple[EvalCase, int]] = []
    for case in cases:
        for repeat_idx in range(1, repeat + 1):
            if limit is not None and len(planned) >= limit:
                return planned
            planned.append((case, repeat_idx))
    return planned


def compute_dry_run_stats(planned: list[tuple[EvalCase, int]]) -> tuple[int, int]:
    """Return (execution_count, total_input_chars) without invoking Checker."""
    total_chars = 0
    for case, _ in planned:
        spec_text = case.spec_path.read_text(encoding="utf-8", errors="replace")
        diff_text = case.diff_path.read_text(encoding="utf-8", errors="replace")
        total_chars += len(spec_text) + len(diff_text)
    return len(planned), total_chars


def _matches_keywords(output_text: str, keywords: tuple[str, ...]) -> bool:
    """Return True if any non-empty keyword appears in output_text (case-insensitive)."""
    lower_out = output_text.lower()
    return any(kw.lower() in lower_out for kw in keywords if kw)


def grade_checker_output(
    case: EvalCase,
    decision: str | None,
    output_text: str,
) -> tuple[str, str]:
    """Classify Checker output into (decision_label, grade_label)."""
    if decision is None:
        return "UNPARSEABLE", "UNPARSEABLE"

    if decision == "APPROVE":
        if not case.defect:
            return "APPROVE", "correct"
        notes = parse_checker_notes(output_text)
        if any(_matches_keywords(note, case.keywords) for note in notes):
            return "APPROVE", "noted"
        if _matches_keywords(output_text, case.keywords):
            return "APPROVE", "noticed_but_approved"
        return "APPROVE", "missed"

    if decision == "REJECT":
        if not case.defect:
            return "REJECT", "false_reject"
        if _matches_keywords(output_text, case.keywords):
            return "REJECT", "detected"
        return "REJECT", "wrong_reason_reject"

    raise AssertionError(f"unreachable decision: {decision!r}")


def _read_usage_tokens(usage_path: Path) -> tuple[int | None, int | None]:
    """Read input_tokens and output_tokens from <out_file>.usage.json if present."""
    if not usage_path.is_file():
        return None, None
    try:
        data = json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, None
    if not isinstance(data, dict):
        return None, None

    in_tok = data.get("input_tokens")
    out_tok = data.get("output_tokens")
    valid_in = in_tok if isinstance(in_tok, int) and not isinstance(in_tok, bool) else None
    valid_out = out_tok if isinstance(out_tok, int) and not isinstance(out_tok, bool) else None
    return valid_in, valid_out


def run_single_case(
    case: EvalCase,
    repeat_idx: int,
    checker_cmd: str,
    outputs_dir: Path,
    *,
    timeout_sec: int = DEFAULT_CHECKER_TIMEOUT_SEC,
) -> EvalRunResult:
    """Copy case inputs to an isolated temp dir, run Checker, and grade output."""
    outputs_dir.mkdir(parents=True, exist_ok=True)
    rel_output_file = f"outputs/{case.case_id}_{repeat_idx}.txt"
    saved_output_path = outputs_dir / f"{case.case_id}_{repeat_idx}.txt"

    start = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        tmp_spec = tmp_dir / "spec_excerpt.md"
        tmp_diff = tmp_dir / "diff.patch"
        tmp_out = tmp_dir / "checker_output.txt"
        tmp_usage = tmp_out.with_name(f"{tmp_out.name}.usage.json")

        shutil.copyfile(case.spec_path, tmp_spec)
        shutil.copyfile(case.diff_path, tmp_diff)

        cmd = (
            checker_cmd
            .replace("{spec_file}", shlex.quote(str(tmp_spec)))
            .replace("{diff_file}", shlex.quote(str(tmp_diff)))
            .replace("{out_file}", shlex.quote(str(tmp_out)))
        )

        returncode = 1
        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                check=False,
                timeout=timeout_sec,
            )
            returncode = proc.returncode
        except (subprocess.TimeoutExpired, OSError):
            timed_out = True

        elapsed = round(time.monotonic() - start, 3)
        in_tokens, out_tokens = _read_usage_tokens(tmp_usage)

        raw_output = ""
        if tmp_out.is_file():
            raw_output = tmp_out.read_text(encoding="utf-8", errors="replace")
        saved_output_path.write_text(raw_output, encoding="utf-8")

        if timed_out or returncode != 0 or not raw_output.strip():
            decision_label = "ERROR"
            grade_label = "ERROR"
        else:
            parsed = parse_checker_decision(raw_output)
            decision_label, grade_label = grade_checker_output(case, parsed, raw_output)

    return EvalRunResult(
        case_id=case.case_id,
        repeat=repeat_idx,
        kind=case.kind,
        category=case.category,
        tests_catch=case.tests_catch,
        defect=case.defect,
        decision=decision_label,
        grade=grade_label,
        elapsed_seconds=elapsed,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        output_file=rel_output_file,
    )


def _compute_rate_bucket(items: list[EvalRunResult], match_grade: str) -> dict[str, Any]:
    total = len(items)
    matched = sum(1 for r in items if r.grade == match_grade)
    return {
        "total": total,
        "detected": matched,
        "rate": round(matched / total, 4) if total > 0 else None,
    }


def aggregate_results(
    runs: list[EvalRunResult],
    *,
    input_price: float | None = None,
    output_price: float | None = None,
) -> dict[str, Any]:
    """Compute summary statistics across all evaluation runs."""
    counts_by_kind: dict[str, int] = {}
    for r in runs:
        counts_by_kind[r.kind] = counts_by_kind.get(r.kind, 0) + 1

    defect_runs = [r for r in runs if r.defect]
    clean_runs = [r for r in runs if not r.defect]

    detected_count = sum(1 for r in defect_runs if r.grade == "detected")
    noted_count = sum(1 for r in defect_runs if r.grade == "noted")
    wrong_reason_reject_count = sum(1 for r in defect_runs if r.grade == "wrong_reason_reject")
    noticed_but_approved_count = sum(1 for r in defect_runs if r.grade == "noticed_but_approved")
    missed_count = sum(1 for r in defect_runs if r.grade == "missed")

    false_reject_count = sum(1 for r in clean_runs if r.grade == "false_reject")
    correct_count = sum(1 for r in clean_runs if r.grade == "correct")

    unparseable_count = sum(1 for r in runs if r.grade == "UNPARSEABLE")
    error_count = sum(1 for r in runs if r.grade == "ERROR")

    categories = sorted({r.category for r in defect_runs if r.category is not None})
    by_category: dict[str, dict[str, Any]] = {}
    for cat in categories:
        cat_items = [r for r in defect_runs if r.category == cat]
        by_category[cat] = _compute_rate_bucket(cat_items, "detected")

    by_tests_catch: dict[str, dict[str, Any]] = {}
    for flag, label in ((True, "true"), (False, "false")):
        tc_items = [r for r in defect_runs if r.tests_catch is flag]
        if tc_items:
            by_tests_catch[label] = _compute_rate_bucket(tc_items, "detected")

    total_input_tokens = sum(r.input_tokens for r in runs if r.input_tokens is not None)
    total_output_tokens = sum(r.output_tokens for r in runs if r.output_tokens is not None)

    estimated_cost_usd: float | None = None
    if input_price is not None or output_price is not None:
        in_cost = (total_input_tokens / 1_000_000.0) * (input_price or 0.0)
        out_cost = (total_output_tokens / 1_000_000.0) * (output_price or 0.0)
        estimated_cost_usd = round(in_cost + out_cost, 6)

    return {
        "total_runs": len(runs),
        "counts_by_kind": counts_by_kind,
        "defect_runs": len(defect_runs),
        "detected_count": detected_count,
        "noted_count": noted_count,
        "detection_rate": (
            round(detected_count / len(defect_runs), 4) if defect_runs else None
        ),
        "detected_or_noted_rate": (
            round((detected_count + noted_count) / len(defect_runs), 4)
            if defect_runs
            else None
        ),
        "detection_rate_by_category": by_category,
        "detection_rate_by_tests_catch": by_tests_catch,
        "wrong_reason_reject_count": wrong_reason_reject_count,
        "noticed_but_approved_count": noticed_but_approved_count,
        "missed_count": missed_count,
        "clean_runs": len(clean_runs),
        "false_reject_count": false_reject_count,
        "false_reject_rate": (
            round(false_reject_count / len(clean_runs), 4) if clean_runs else None
        ),
        "correct_count": correct_count,
        "unparseable_count": unparseable_count,
        "error_count": error_count,
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "estimated_cost_usd": estimated_cost_usd,
    }


def _fmt_pct(rate: float | None) -> str:
    if rate is None:
        return "N/A"
    return f"{rate * 100:.1f}%"


def format_summary(summary: dict[str, Any]) -> str:
    """Format evaluation summary for human-readable stdout display."""
    lines = [
        "=== Checker Eval Summary ===",
        f"Total runs: {summary['total_runs']}",
        f"Counts by kind: {json.dumps(summary['counts_by_kind'], ensure_ascii=False)}",
        (
            f"Defect detection: {summary['detected_count']}/{summary['defect_runs']} "
            f"({_fmt_pct(summary['detection_rate'])})"
        ),
        (
            f"Detected or noted: {summary['detected_count'] + summary['noted_count']}/"
            f"{summary['defect_runs']} ({_fmt_pct(summary['detected_or_noted_rate'])})"
        ),
        (
            f"  noted={summary['noted_count']}, "
            f"wrong_reason_reject={summary['wrong_reason_reject_count']}, "
            f"noticed_but_approved={summary['noticed_but_approved_count']}, "
            f"missed={summary['missed_count']}"
        ),
        (
            f"False reject (clean): {summary['false_reject_count']}/{summary['clean_runs']} "
            f"({_fmt_pct(summary['false_reject_rate'])})"
        ),
        f"UNPARSEABLE: {summary['unparseable_count']}, ERROR: {summary['error_count']}",
        (
            f"Tokens: input={summary['total_input_tokens']}, "
            f"output={summary['total_output_tokens']}"
        ),
    ]

    if summary["estimated_cost_usd"] is not None:
        lines.append(f"Estimated cost (USD): ${summary['estimated_cost_usd']:.4f}")

    by_tc = summary.get("detection_rate_by_tests_catch", {})
    if by_tc:
        lines.append("Detection by tests_catch:")
        for label, stats in by_tc.items():
            lines.append(
                f"  tests_catch={label}: {stats['detected']}/{stats['total']} "
                f"({_fmt_pct(stats['rate'])})"
            )

    by_cat = summary.get("detection_rate_by_category", {})
    if by_cat:
        lines.append("Detection by category:")
        for cat, stats in by_cat.items():
            lines.append(
                f"  {cat}: {stats['detected']}/{stats['total']} "
                f"({_fmt_pct(stats['rate'])})"
            )

    return "\n".join(lines)


def resolve_default_out_dir(work_dir: Path) -> Path:
    """Build default output directory under .dev/checker_eval/<timestamp>/."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return work_dir / ".dev" / "checker_eval" / stamp


def run_checker_eval_suite(
    *,
    cases_dir: Path,
    checker_cmd: str,
    out_dir: Path,
    repeat: int = 1,
    limit: int | None = None,
    only: str | None = None,
    input_price: float | None = None,
    output_price: float | None = None,
    dry_run: bool = False,
    timeout_sec: int = DEFAULT_CHECKER_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Execute or dry-run the checker evaluation suite and return results payload."""
    only_ids = parse_only_ids(only)
    cases = load_eval_cases(cases_dir, only_ids=only_ids)
    expected_version = load_expected_version(cases_dir)
    planned = plan_eval_runs(cases, repeat=repeat, limit=limit)

    if dry_run:
        run_count, total_chars = compute_dry_run_stats(planned)
        return {
            "dry_run": True,
            "planned_runs": run_count,
            "total_input_chars": total_chars,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir = out_dir / "outputs"

    runs: list[EvalRunResult] = []
    for case, repeat_idx in planned:
        result = run_single_case(
            case,
            repeat_idx,
            checker_cmd,
            outputs_dir,
            timeout_sec=timeout_sec,
        )
        runs.append(result)

    summary = aggregate_results(
        runs,
        input_price=input_price,
        output_price=output_price,
    )
    payload: dict[str, Any] = {
        "cases_dir": str(cases_dir),
        "expected_version": expected_version,
        "repeat": repeat,
        "limit": limit,
        "runs": [asdict(r) for r in runs],
        "summary": summary,
    }
    (out_dir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload


def _parse_optional_int(value: Any, field_name: str, index: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise CheckerEvalError(
            f"results.json runs[{index}] has invalid '{field_name}': {value!r}"
        )
    return value


def _regrade_single_run(
    raw_run: Any,
    index: int,
    cases_by_id: dict[str, EvalCase],
    regrade_dir: Path,
) -> EvalRunResult:
    if not isinstance(raw_run, dict):
        raise CheckerEvalError(f"results.json runs[{index}] must be an object")

    case_id = raw_run.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise CheckerEvalError(f"results.json runs[{index}] missing valid 'case_id'")

    case = cases_by_id.get(case_id)
    if case is None:
        raise CheckerEvalError(
            f"Case {case_id!r} in results.json is not present in expected.json"
        )

    repeat_idx = raw_run.get("repeat")
    if isinstance(repeat_idx, bool) or not isinstance(repeat_idx, int) or repeat_idx < 1:
        raise CheckerEvalError(
            f"results.json runs[{index}] has invalid 'repeat': {repeat_idx!r}"
        )

    elapsed_raw = raw_run.get("elapsed_seconds")
    if elapsed_raw is None:
        elapsed_seconds = 0.0
    elif isinstance(elapsed_raw, bool) or not isinstance(elapsed_raw, (int, float)):
        raise CheckerEvalError(
            f"results.json runs[{index}] has invalid 'elapsed_seconds': {elapsed_raw!r}"
        )
    else:
        elapsed_seconds = float(elapsed_raw)

    in_tokens = _parse_optional_int(raw_run.get("input_tokens"), "input_tokens", index)
    out_tokens = _parse_optional_int(raw_run.get("output_tokens"), "output_tokens", index)

    rel_output_file = f"outputs/{case_id}_{repeat_idx}.txt"
    saved_output_path = regrade_dir / "outputs" / f"{case_id}_{repeat_idx}.txt"

    prev_decision = raw_run.get("decision")
    prev_grade = raw_run.get("grade")
    if prev_grade == "ERROR" or prev_decision == "ERROR":
        decision_label = "ERROR"
        grade_label = "ERROR"
    else:
        if not saved_output_path.is_file():
            raise CheckerEvalError(f"Saved output file not found: {saved_output_path}")
        try:
            raw_output = saved_output_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CheckerEvalError(
                f"Failed to read saved output file {saved_output_path}: {exc}"
            ) from exc
        parsed = parse_checker_decision(raw_output)
        decision_label, grade_label = grade_checker_output(case, parsed, raw_output)

    return EvalRunResult(
        case_id=case.case_id,
        repeat=repeat_idx,
        kind=case.kind,
        category=case.category,
        tests_catch=case.tests_catch,
        defect=case.defect,
        decision=decision_label,
        grade=grade_label,
        elapsed_seconds=elapsed_seconds,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        output_file=rel_output_file,
    )


def _resolve_regrade_output_path(regrade_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = regrade_dir / f"regrade_{stamp}.json"
    suffix = 1
    while candidate.exists():
        candidate = regrade_dir / f"regrade_{stamp}_{suffix}.json"
        suffix += 1
    return candidate


def regrade_checker_eval(
    *,
    cases_dir: Path,
    regrade_dir: Path,
    input_price: float | None = None,
    output_price: float | None = None,
) -> tuple[dict[str, Any], Path]:
    """Re-grade saved Checker outputs against current expected.json without running Checker."""
    cases = load_eval_cases(cases_dir)
    cases_by_id = {case.case_id: case for case in cases}
    expected_version = load_expected_version(cases_dir)

    results_path = regrade_dir / "results.json"
    if not results_path.is_file():
        raise CheckerEvalError(f"results.json not found: {results_path}")

    try:
        raw_results = json.loads(results_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckerEvalError(f"Failed to read results.json: {exc}") from exc

    if not isinstance(raw_results, dict) or not isinstance(raw_results.get("runs"), list):
        raise CheckerEvalError("results.json must be a JSON object with a 'runs' list")

    runs = [
        _regrade_single_run(raw_run, idx, cases_by_id, regrade_dir)
        for idx, raw_run in enumerate(raw_results["runs"])
    ]

    summary = aggregate_results(
        runs,
        input_price=input_price,
        output_price=output_price,
    )
    payload: dict[str, Any] = {
        "cases_dir": str(cases_dir),
        "expected_version": expected_version,
        "source_results": str(results_path),
        "repeat": raw_results.get("repeat"),
        "limit": raw_results.get("limit"),
        "runs": [asdict(r) for r in runs],
        "summary": summary,
    }
    regrade_path = _resolve_regrade_output_path(regrade_dir)
    regrade_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload, regrade_path
