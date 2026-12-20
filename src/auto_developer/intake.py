"""Intake core implementation (SPEC 5.1: INTAKE-1)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.checker_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    CheckerClientError,
    call_anthropic_messages,
)
from auto_developer.compiler.outline import outline_design_file
from auto_developer.land import resolve_land_api_key
from auto_developer.metrics import MetricsLog
from auto_developer.runner import parse_checker_decision, parse_checker_notes

INTAKE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
INTAKE_APPROVAL_MODES = frozenset({"full", "lite"})
MAX_STEP_BODY_LEN = 60
MAX_STEP_RED_LEN = 60
MAX_INTAKE_QUESTIONS = 5
UNRESOLVED_MARKERS: tuple[str, ...] = ("TBD", "TODO", "未定", "要確認", "??", "？？")

INTAKE_REVIEW_PROMPT = """\
あなたは独立した受付査読エージェントです。
入力は brief.md・SPEC.md・PLAN.md の下書きです。次の点を検査してください:
1. brief.md のシナリオが意味を変えずに SPEC.md に入っているか
2. 実装エージェント（Maker）が迷いそうなあいまいさがないか
3. PLAN.md がすべての要件を小さな Red のステップで覆っているか
4. brief.md の「作らないもの」を作ろうとしていないか

利用者に聞かないと決められないことは、`QUESTION: <内容>` の行で 5 つまで書いてください。
止めるほどではない指摘は、`NOTE: <内容>` の行で 10 行まで書いてください（判定行より前に書きます）。
出力の最後の行には、判定行として「DECISION: APPROVE」または「DECISION: REJECT」のどちらか一方だけを単独で書いてください。"""

INTAKE_DESIGN_REVIEW_ADDENDUM = """\
設計書が正です。次の点も確かめてください:
5. brief.md・SPEC.md・PLAN.md が設計書と食い違っていないか（設計書の判断を元に戻していないか）
6. 設計書の要件・受け入れ条件・非機能要件・範囲外が SPEC.md に落ちずに入っているか
7. 追記の節も設計書の一部として扱われているか"""

_SCENARIO_ROW_RE = re.compile(r"^\s*\|\s*(S-\d+)\s*\|")
_SPEC_REQ_LINE_RE = re.compile(r"^\s*-\s*\[\s*\]\s*\*\*([A-Z][A-Z0-9]*-\d+)\s+[^*]+\*\*")
_SPEC_SCENARIO_REF_RE = re.compile(r"（シナリオ:\s*(S-\d+(?:\s*[,、]\s*S-\d+)*)\s*）")
_SPEC_INVARIANTS_HEADING_RE = re.compile(r"^##\s+.*不変条件", re.MULTILINE)
_PLAN_STEP_LINE_RE = re.compile(r"^\s*-\s*\[\s*\]\s*(\d+)\.\s*(.+?)\s*$")
_PLAN_RED_RE = re.compile(r"（Red:\s*([^）]+)）")
_PLAN_TRAILING_REQS_RE = re.compile(
    r"（([A-Z][A-Z0-9]*-\d+(?:\s*[,、]\s*[A-Z][A-Z0-9]*-\d+)*)）\s*$"
)
_ID_SPLIT_RE = re.compile(r"[,、]")
_QUESTION_LINE_RE = re.compile(r"^\s*QUESTION:\s*(.+?)\s*$")


def _validate_name(name: str) -> str | None:
    if not INTAKE_NAME_RE.fullmatch(name):
        return (
            f"Invalid intake name '{name}': must match [a-z0-9][a-z0-9-]{{0,40}} "
            "(lowercase letters, digits, hyphens; starts with letter/digit; max 41 chars)."
        )
    return None


def _intake_dir(work_dir: Path, name: str) -> Path:
    return work_dir / ".dev" / "intake" / name


def _ensure_gitignore_dev(work_dir: Path) -> None:
    gitignore = work_dir / ".gitignore"
    if gitignore.is_file():
        text = gitignore.read_text(encoding="utf-8", errors="replace")
        existing_lines = {line.strip() for line in text.splitlines()}
        if ".dev/" in existing_lines or ".dev" in existing_lines:
            return
        prefix = "" if (not text or text.endswith("\n")) else "\n"
        gitignore.write_text(f"{text}{prefix}.dev/\n", encoding="utf-8")
    else:
        gitignore.write_text(".dev/\n", encoding="utf-8")


def _record_intake_event(
    work_dir: Path,
    event_name: str,
    *,
    plan_path: Path | None = None,
    **kwargs: Any,
) -> None:
    """Record an intake event without letting logging failures alter outcomes (INV-8)."""
    try:
        MetricsLog(repo_dir=work_dir, plan_path=plan_path).record_event(event_name, **kwargs)
    except Exception as exc:  # noqa: BLE001
        print(f"METRICS_WARNING: Failed to record '{event_name}': {exc}", file=sys.stderr)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_approval_record(approval_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read approval.json and validate schema; return (record, error_if_broken)."""
    if not approval_path.is_file():
        return None, None
    try:
        data = json.loads(approval_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None, "approval.json is broken: unreadable or invalid JSON"
    if not isinstance(data, dict):
        return None, "approval.json is broken: must be a JSON object"
    raw_seq = data.get("seq")
    if not isinstance(raw_seq, int) or isinstance(raw_seq, bool) or raw_seq < 1:
        return None, "approval.json is broken: seq must be an integer >= 1"
    raw_sha = data.get("brief_sha256")
    if not isinstance(raw_sha, str) or not raw_sha:
        return None, "approval.json is broken: brief_sha256 must be a string"
    if "mode" in data:
        raw_mode = data["mode"]
        if not isinstance(raw_mode, str) or raw_mode not in INTAKE_APPROVAL_MODES:
            return None, "approval.json is broken: mode must be 'full' or 'lite'"
    return data, None


def _is_inside_git_work_tree(work_dir: Path) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _read_strict_utf8(path: Path, label: str, errors: list[str]) -> str | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError as exc:
        errors.append(f"{label}: unreadable ({exc})")
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append(f"{label}: not valid UTF-8 (byte offset {exc.start})")
        return None


def _read_design_record(design_json_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read design.json and validate path/sha256 strings; return (record, error_if_broken)."""
    if not design_json_path.is_file():
        return None, None
    try:
        data = json.loads(design_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None, "design.json is broken: unreadable or invalid JSON"
    if not isinstance(data, dict):
        return None, "design.json is broken: must be a JSON object"
    raw_path = data.get("path")
    raw_sha = data.get("sha256")
    if not isinstance(raw_path, str) or not raw_path:
        return None, "design.json is broken: path must be a non-empty string"
    if not isinstance(raw_sha, str) or not raw_sha:
        return None, "design.json is broken: sha256 must be a non-empty string"
    return data, None


def _prepare_design_record(
    work_dir: Path,
    design: Path,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Validate and outline --design before creating the intake directory (INTAKE-5)."""
    resolved_root = work_dir.resolve()
    candidate = design if design.is_absolute() else (resolved_root / design)
    try:
        resolved_design = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        return None, {"status": "ERROR", "error": f"failed to resolve design path: {exc}"}
    if not resolved_design.is_relative_to(resolved_root):
        return None, {
            "status": "ERROR",
            "error": f"design path must be inside workspace: {design}",
        }

    outline_rc, outline_payload, outline_err = outline_design_file(
        resolved_design, work_dir=resolved_root
    )
    if outline_rc == 3:
        return None, {
            "status": "DESIGN_IS_DRAFT",
            "reasons": outline_payload.get("draft", {}).get("reasons", []),
            "error": outline_err or "draft design document",
        }
    if outline_rc == 2:
        return None, {
            "status": "ERROR",
            "error": outline_err or "failed to read design document",
        }
    if outline_rc == 1:
        missing = outline_payload.get("missing", [])
        return None, {
            "status": "ERROR",
            "error": f"design document missing required sections: {', '.join(missing)}",
            "missing": missing,
        }

    rel_path = resolved_design.relative_to(resolved_root).as_posix()
    record: dict[str, Any] = {
        "path": rel_path,
        "sha256": outline_payload["source"]["sha256"],
        "sections": outline_payload["sections"],
        "revisions": outline_payload["revisions"],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    return record, None


def _design_summary(record: dict[str, Any]) -> dict[str, Any]:
    revisions = record.get("revisions")
    rev_count = len(revisions) if isinstance(revisions, list) else 0
    return {
        "path": record["path"],
        "sha256": record["sha256"],
        "revisions_count": rev_count,
    }


def _check_design_binding(work_dir: Path, idir: Path, errors: list[str]) -> None:
    design_json_path = idir / "design.json"
    if not design_json_path.is_file():
        return
    record, err = _read_design_record(design_json_path)
    if err is not None or record is None:
        errors.append(err or "design.json is broken")
        return
    resolved_root = work_dir.resolve()
    rel_path = str(record["path"])
    expected_sha = str(record["sha256"])
    target = (resolved_root / rel_path).resolve()
    if not target.is_relative_to(resolved_root):
        errors.append(f"design.json path escapes workspace: {rel_path}")
        return
    if not target.is_file():
        errors.append(f"design document not found: {rel_path}")
        return
    try:
        actual_sha = _sha256_file(target)
    except OSError as exc:
        errors.append(f"design document unreadable ({rel_path}): {exc}")
        return
    if actual_sha != expected_sha:
        errors.append(f"design document changed after intake started: {rel_path}")


def intake_start(
    work_dir: Path,
    *,
    name: str,
    design: Path | None = None,
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Initialize git (if needed), intake directories, optional design.json, and .gitignore (INTAKE-1/4/5)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    idir = _intake_dir(work_dir, name)
    design_json_path = idir / "design.json"
    pending_design: dict[str, Any] | None = None
    existing_design: dict[str, Any] | None = None

    if design is not None:
        pending_design, design_err = _prepare_design_record(work_dir, design)
        if design_err is not None:
            return design_err, 2
        assert pending_design is not None
        if design_json_path.is_file():
            existing_design, existing_err = _read_design_record(design_json_path)
            if existing_err is not None or existing_design is None:
                return {
                    "status": "ERROR",
                    "error": existing_err or "existing design.json is broken",
                }, 2
            if (
                existing_design["path"] != pending_design["path"]
                or existing_design["sha256"] != pending_design["sha256"]
            ):
                return {
                    "status": "ERROR",
                    "error": (
                        "intake already bound to a different or changed design document; "
                        "start with a new --name"
                    ),
                }, 2
            pending_design = None
    elif design_json_path.is_file():
        existing_design, _ = _read_design_record(design_json_path)

    if not _is_inside_git_work_tree(work_dir):
        proc = subprocess.run(
            ["git", "init", "-b", "main"],
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            return {"status": "ERROR", "error": f"git init failed: {detail}"}, 1

    draft_dir = idir / "draft"
    draft_dir.mkdir(parents=True, exist_ok=True)
    _ensure_gitignore_dev(work_dir)

    active_design = existing_design
    if pending_design is not None:
        design_json_path.write_text(
            json.dumps(pending_design, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        active_design = pending_design

    design_path_str = str(active_design["path"]) if active_design is not None else ""
    design_sha_str = str(active_design["sha256"]) if active_design is not None else ""
    _record_intake_event(
        work_dir,
        "intake_start",
        plan_path=plan_path,
        name=name,
        design_path=design_path_str,
        design_sha256=design_sha_str,
    )

    payload: dict[str, Any] = {
        "status": "STARTED",
        "name": name,
        "dir": str(idir),
        "brief": str(idir / "brief.md"),
        "draft_spec": str(draft_dir / "SPEC.md"),
        "draft_plan": str(draft_dir / "PLAN.md"),
    }
    if active_design is not None:
        payload["design"] = _design_summary(active_design)
    return payload, 0


def intake_approve(
    work_dir: Path,
    *,
    name: str,
    mode: str = "full",
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Record approval of brief.md with incrementing sequence number (INTAKE-1/9)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2
    if mode not in INTAKE_APPROVAL_MODES:
        return {
            "status": "ERROR",
            "error": f"Invalid approval mode '{mode}': must be 'full' or 'lite'",
        }, 2

    idir = _intake_dir(work_dir, name)
    brief_path = idir / "brief.md"
    if not brief_path.is_file():
        return {
            "status": "ERROR",
            "error": f"brief.md not found: {brief_path}",
        }, 2

    approval_path = idir / "approval.json"
    prev_approval, approval_err = _read_approval_record(approval_path)
    if approval_err is not None:
        return {
            "status": "ERROR",
            "error": f"approval record is broken ({approval_err})",
        }, 2
    prev_seq = int(prev_approval["seq"]) if prev_approval is not None else 0
    brief_sha = _sha256_file(brief_path)
    seq = prev_seq + 1
    approved_at = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "brief_sha256": brief_sha,
        "seq": seq,
        "approved_at": approved_at,
        "mode": mode,
    }
    idir.mkdir(parents=True, exist_ok=True)
    approval_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _record_intake_event(
        work_dir,
        "intake_approve",
        plan_path=plan_path,
        name=name,
        seq=seq,
        brief_sha256=brief_sha,
        mode=mode,
    )
    return {
        "status": "APPROVED",
        **record,
    }, 0


def _split_ids(raw: str) -> list[str]:
    return [part.strip() for part in _ID_SPLIT_RE.split(raw) if part.strip()]


def _extract_scenarios(brief_text: str, errors: list[str]) -> set[str]:
    scenarios: set[str] = set()
    for line in brief_text.splitlines():
        match = _SCENARIO_ROW_RE.match(line)
        if not match:
            continue
        sid = match.group(1)
        if sid in scenarios:
            errors.append(f"brief.md: duplicate scenario ID '{sid}'")
        else:
            scenarios.add(sid)
    if not scenarios:
        errors.append("brief.md: at least one scenario row '| S-<num> |' is required")
    return scenarios


def _extract_spec_requirements(
    spec_text: str,
    scenarios: set[str],
    errors: list[str],
) -> set[str]:
    reqs: set[str] = set()
    referenced_scenarios: set[str] = set()
    for line in spec_text.splitlines():
        match = _SPEC_REQ_LINE_RE.match(line)
        if not match:
            continue
        rid = match.group(1)
        if rid in reqs:
            errors.append(f"draft/SPEC.md: duplicate requirement ID '{rid}'")
        else:
            reqs.add(rid)
        sref = _SPEC_SCENARIO_REF_RE.search(line)
        if not sref:
            errors.append(f"draft/SPEC.md: requirement '{rid}' missing '（シナリオ: S-...）'")
            continue
        for sid in _split_ids(sref.group(1)):
            referenced_scenarios.add(sid)
            if sid not in scenarios:
                errors.append(
                    f"draft/SPEC.md: requirement '{rid}' references unknown scenario '{sid}'"
                )
    if not reqs:
        errors.append("draft/SPEC.md: at least one requirement '- [ ] **ID Name**' is required")
    for sid in sorted(scenarios - referenced_scenarios):
        errors.append(f"brief.md: scenario '{sid}' is not covered by any requirement in SPEC.md")
    if not _SPEC_INVARIANTS_HEADING_RE.search(spec_text):
        errors.append("draft/SPEC.md: missing '## ' heading containing '不変条件'")
    return reqs


def _extract_plan_steps_section(plan_text: str) -> str | None:
    lines = plan_text.splitlines()
    in_steps = False
    collected: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## ステップ"):
            in_steps = True
            continue
        if in_steps and stripped.startswith("## "):
            break
        if in_steps:
            collected.append(line)
    return "\n".join(collected) if in_steps else None


def _check_plan(plan_text: str, reqs: set[str], errors: list[str]) -> None:
    if not re.search(r"^##\s+現在の目標", plan_text, re.MULTILINE):
        errors.append("draft/PLAN.md: missing '## 現在の目標' section")
    steps_section = _extract_plan_steps_section(plan_text)
    if steps_section is None:
        errors.append("draft/PLAN.md: missing '## ステップ' section")
        return

    step_count = 0
    referenced_reqs: set[str] = set()
    for line in steps_section.splitlines():
        match = _PLAN_STEP_LINE_RE.match(line)
        if not match:
            continue
        step_count += 1
        step_num, title = match.group(1), match.group(2)

        red_match = _PLAN_RED_RE.search(title)
        if not red_match:
            errors.append(f"draft/PLAN.md: step {step_num} missing '（Red: ...）'")
        else:
            red_text = red_match.group(1).strip()
            if len(red_text) > MAX_STEP_RED_LEN:
                errors.append(
                    f"draft/PLAN.md: step {step_num} Red description is too long "
                    f"({len(red_text)} > {MAX_STEP_RED_LEN})"
                )

        req_match = _PLAN_TRAILING_REQS_RE.search(title)
        if not req_match:
            errors.append(f"draft/PLAN.md: step {step_num} missing trailing '（<REQ_IDS>）'")
        else:
            for rid in _split_ids(req_match.group(1)):
                referenced_reqs.add(rid)
                if rid not in reqs:
                    errors.append(
                        f"draft/PLAN.md: step {step_num} references unknown requirement '{rid}'"
                    )

        body = _PLAN_TRAILING_REQS_RE.sub("", title)
        body = _PLAN_RED_RE.sub("", body).strip()
        if len(body) > MAX_STEP_BODY_LEN:
            errors.append(
                f"draft/PLAN.md: step {step_num} title body is too long "
                f"({len(body)} > {MAX_STEP_BODY_LEN})"
            )

    if step_count == 0:
        errors.append("draft/PLAN.md: at least one step '- [ ] <num>. <title>' is required")
    for rid in sorted(reqs - referenced_reqs):
        errors.append(f"draft/SPEC.md: requirement '{rid}' is not covered by any step in PLAN.md")


def _check_unresolved_markers(label: str, text: str, errors: list[str]) -> None:
    for marker in UNRESOLVED_MARKERS:
        if marker in text:
            errors.append(f"{label}: contains unresolved marker '{marker}'")


def intake_check(work_dir: Path, *, name: str) -> tuple[dict[str, Any], int]:
    """Validate brief.md, approval.json, draft/SPEC.md, and draft/PLAN.md (INTAKE-2)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    idir = _intake_dir(work_dir, name)
    brief_path = idir / "brief.md"
    spec_path = idir / "draft" / "SPEC.md"
    plan_path = idir / "draft" / "PLAN.md"
    approval_path = idir / "approval.json"
    errors: list[str] = []

    if not brief_path.is_file():
        errors.append(f"missing file: {brief_path}")
    if not spec_path.is_file():
        errors.append(f"missing file: {spec_path}")
    if not plan_path.is_file():
        errors.append(f"missing file: {plan_path}")

    if not approval_path.is_file():
        errors.append("missing approval.json (run 'auto-dev intake approve' first)")
    else:
        approval, approval_err = _read_approval_record(approval_path)
        if approval_err is not None:
            errors.append(approval_err)
        elif (
            brief_path.is_file()
            and approval is not None
            and approval.get("brief_sha256") != _sha256_file(brief_path)
        ):
            errors.append("brief.md changed after approval (re-run 'auto-dev intake approve')")

    brief_text = _read_strict_utf8(brief_path, "brief.md", errors)
    spec_text = _read_strict_utf8(spec_path, "draft/SPEC.md", errors)
    plan_text = _read_strict_utf8(plan_path, "draft/PLAN.md", errors)

    scenarios = _extract_scenarios(brief_text, errors) if brief_text is not None else set()
    reqs = (
        _extract_spec_requirements(spec_text, scenarios, errors)
        if spec_text is not None
        else set()
    )
    if plan_text is not None:
        _check_plan(plan_text, reqs, errors)

    if brief_text is not None:
        _check_unresolved_markers("brief.md", brief_text, errors)
    if spec_text is not None:
        _check_unresolved_markers("draft/SPEC.md", spec_text, errors)
    if plan_text is not None:
        _check_unresolved_markers("draft/PLAN.md", plan_text, errors)

    _check_design_binding(work_dir, idir, errors)

    if errors:
        return {"status": "NG", "errors": errors}, 3
    return {"status": "OK", "errors": []}, 0


def _parse_intake_questions(output: str, limit: int = MAX_INTAKE_QUESTIONS) -> list[str]:
    questions: list[str] = []
    for line in output.splitlines():
        match = _QUESTION_LINE_RE.match(line)
        if not match:
            continue
        question = match.group(1).strip()
        if question:
            questions.append(question)
            if len(questions) >= limit:
                break
    return questions


def _build_intake_review_prompt(
    brief_text: str,
    spec_text: str,
    plan_text: str,
    *,
    design_path: str | None = None,
    design_text: str | None = None,
) -> str:
    head = INTAKE_REVIEW_PROMPT
    if design_path is not None and design_text is not None:
        head = f"{head}\n\n{INTAKE_DESIGN_REVIEW_ADDENDUM}"
    prompt = (
        f"{head}\n\n"
        f"--- brief.md ---\n{brief_text}\n\n"
        f"--- SPEC.md ---\n{spec_text}\n\n"
        f"--- PLAN.md ---\n{plan_text}"
    )
    if design_path is not None and design_text is not None:
        prompt += f"\n\n--- design: {design_path} ---\n{design_text}"
    return prompt


def _read_latest_review(idir: Path) -> dict[str, Any] | None:
    review_path = idir / "review.json"
    if not review_path.is_file():
        return None
    try:
        data = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _next_review_seq(idir: Path) -> int:
    reviews_dir = idir / "reviews"
    if not reviews_dir.is_dir():
        return 1
    existing = [
        int(entry.name)
        for entry in reviews_dir.iterdir()
        if entry.is_dir() and entry.name.isdigit()
    ]
    return max(existing, default=0) + 1


def intake_review(
    work_dir: Path,
    *,
    name: str,
    model: str = DEFAULT_MODEL,
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Run one independent review of brief/SPEC/PLAN drafts with history & question gate (INTAKE-3)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    check_payload, check_rc = intake_check(work_dir, name=name)
    if check_rc != 0:
        return {"status": "NG", "errors": check_payload.get("errors", [])}, 3

    api_key = resolve_land_api_key(work_dir)
    if not api_key:
        return {
            "status": "NO_API_KEY",
            "error": "ANTHROPIC_API_KEY is not set in environment, ~/.config/auto-developer/.env, or .env",
        }, 2

    idir = _intake_dir(work_dir, name)
    approval_record, approval_err = _read_approval_record(idir / "approval.json")
    if approval_err is not None or approval_record is None:
        return {"status": "NG", "errors": [approval_err or "missing approval.json"]}, 3
    current_approval_seq = int(approval_record["seq"])
    latest = _read_latest_review(idir)
    if (
        latest is not None
        and latest.get("decision") == "REJECT"
        and isinstance(latest.get("questions"), list)
        and latest["questions"]
        and latest.get("approval_seq") == current_approval_seq
    ):
        return {
            "status": "QUESTIONS_PENDING",
            "questions": latest["questions"],
            "approval_seq": current_approval_seq,
            "review_seq": latest.get("seq"),
        }, 5

    brief_path = idir / "brief.md"
    spec_path = idir / "draft" / "SPEC.md"
    plan_draft_path = idir / "draft" / "PLAN.md"
    brief_bytes = brief_path.read_bytes()
    spec_bytes = spec_path.read_bytes()
    plan_bytes = plan_draft_path.read_bytes()
    design_record, _ = _read_design_record(idir / "design.json")
    design_path_val = ""
    design_sha_val = ""
    design_text_val: str | None = None
    if design_record is not None:
        design_path_val = str(design_record["path"])
        design_sha_val = str(design_record["sha256"])
        design_text_val = (work_dir.resolve() / design_path_val).read_text(encoding="utf-8")
    prompt_text = _build_intake_review_prompt(
        brief_bytes.decode("utf-8"),
        spec_bytes.decode("utf-8"),
        plan_bytes.decode("utf-8"),
        design_path=design_path_val or None,
        design_text=design_text_val,
    )

    try:
        response_text, usage = call_anthropic_messages(
            api_key=api_key,
            prompt_text=prompt_text,
            model=model,
            max_tokens=DEFAULT_MAX_TOKENS,
            timeout=DEFAULT_TIMEOUT,
        )
    except CheckerClientError as exc:
        return {"status": "ERROR", "error": str(exc)}, 1

    decision = parse_checker_decision(response_text) or "UNDECIDED"
    questions = _parse_intake_questions(response_text)
    notes = parse_checker_notes(response_text)

    review_seq = _next_review_seq(idir)
    hist_dir = idir / "reviews" / str(review_seq)
    hist_dir.mkdir(parents=True, exist_ok=True)
    response_bytes = response_text.encode("utf-8")
    (hist_dir / "review.txt").write_bytes(response_bytes)

    record: dict[str, Any] = {
        "seq": review_seq,
        "decision": decision,
        "questions": questions,
        "notes": notes,
        "approval_seq": current_approval_seq,
        "request_model": usage.get("request_model") or model,
        "response_model": usage.get("response_model"),
        "response_id": usage.get("response_id"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "brief_sha256": hashlib.sha256(brief_bytes).hexdigest(),
        "spec_sha256": hashlib.sha256(spec_bytes).hexdigest(),
        "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
        "output_sha256": hashlib.sha256(response_bytes).hexdigest(),
        "design_path": design_path_val,
        "design_sha256": design_sha_val,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }
    record_json = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    (hist_dir / "review.json").write_text(record_json, encoding="utf-8")
    (idir / "review.json").write_text(record_json, encoding="utf-8")

    _record_intake_event(
        work_dir,
        "intake_review",
        plan_path=plan_path,
        name=name,
        seq=review_seq,
        decision=decision,
        questions_count=len(questions),
        checker_model=usage.get("response_model") or model,
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
    )
    return record, (0 if decision == "APPROVE" else 4)
