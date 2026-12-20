"""Intake adopt and goal generation (SPEC 5.1: INTAKE-6 / INTAKE-7)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from auto_developer.audit.family import resolve_model_family_safe
from auto_developer.commands.context import _ensure_gitignore_entries
from auto_developer.intake import (
    INTAKE_APPROVAL_MODES,
    _intake_dir,
    _read_approval_record,
    _read_design_record,
    _read_latest_review,
    _record_intake_event,
    _validate_name,
    intake_check,
)

_PLAN_STEP_ALL_RE = re.compile(r"^\s*-\s*\[([ xX])\]\s*\d+\.")


def _resolve_approval_mode(approval: dict[str, Any]) -> str:
    raw = approval.get("mode")
    if raw is None:
        return "full"
    return str(raw)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _count_plan_steps(plan_text: str) -> tuple[int, int]:
    """Return (steps_total, steps_open) across '- [ ] N.' and '- [x] N.' lines."""
    total = 0
    open_count = 0
    for line in plan_text.splitlines():
        match = _PLAN_STEP_ALL_RE.match(line)
        if not match:
            continue
        total += 1
        if match.group(1) == " ":
            open_count += 1
    return total, open_count


def _verify_adopt_conditions(
    work_dir: Path,
    idir: Path,
    name: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    check_payload, check_rc = intake_check(work_dir, name=name)
    if check_rc != 0:
        errors.extend(str(e) for e in check_payload.get("errors", []))
        return None, None, None, errors

    approval, approval_err = _read_approval_record(idir / "approval.json")
    if approval_err is not None or approval is None:
        errors.append(approval_err or "missing approval.json")
        return None, None, None, errors

    mode = _resolve_approval_mode(approval)
    design_json_path = idir / "design.json"
    design_record: dict[str, Any] | None = None
    if mode == "lite":
        if design_json_path.is_file():
            design_record, design_err = _read_design_record(design_json_path)
            if design_err is not None or design_record is None:
                errors.append(design_err or "design.json is broken")
        return approval, None, design_record, errors

    review = _read_latest_review(idir)
    if review is None:
        errors.append("missing review.json (run 'auto-dev intake review' first)")
        return approval, None, None, errors

    if review.get("decision") != "APPROVE":
        errors.append(f"latest review decision is '{review.get('decision')}', expected 'APPROVE'")

    if review.get("approval_seq") != approval.get("seq"):
        errors.append(
            "review approval_seq does not match current approval.json seq "
            "(re-run 'auto-dev intake review' after re-approval)"
        )

    brief_sha = _sha256_bytes((idir / "brief.md").read_bytes())
    spec_sha = _sha256_bytes((idir / "draft" / "SPEC.md").read_bytes())
    plan_sha = _sha256_bytes((idir / "draft" / "PLAN.md").read_bytes())
    if review.get("brief_sha256") != brief_sha:
        errors.append("brief.md changed after review")
    if review.get("spec_sha256") != spec_sha:
        errors.append("draft/SPEC.md changed after review")
    if review.get("plan_sha256") != plan_sha:
        errors.append("draft/PLAN.md changed after review")

    review_design_sha = review.get("design_sha256") or ""
    if design_json_path.is_file():
        design_record, design_err = _read_design_record(design_json_path)
        if design_err is not None or design_record is None:
            errors.append(design_err or "design.json is broken")
        elif review_design_sha != design_record.get("sha256"):
            errors.append("design.json sha256 does not match latest review")
    elif review_design_sha:
        errors.append("latest review references a design sha256 but design.json is missing")

    review_seq = review.get("seq")
    if not isinstance(review_seq, int) or isinstance(review_seq, bool) or review_seq < 1:
        errors.append("review.json seq is missing or invalid")
    else:
        review_txt_path = idir / "reviews" / str(review_seq) / "review.txt"
        if not review_txt_path.is_file():
            errors.append(f"missing review output file: {review_txt_path}")
        else:
            actual_out_sha = _sha256_bytes(review_txt_path.read_bytes())
            if review.get("output_sha256") != actual_out_sha:
                errors.append("review.txt sha256 does not match review.json output_sha256")

    req_model = review.get("request_model")
    resp_model = review.get("response_model")
    if not isinstance(req_model, str) or not req_model:
        errors.append("review.json request_model is missing")
    elif not isinstance(resp_model, str) or not resp_model:
        errors.append("review.json response_model is missing")
    else:
        req_fam, _, req_err = resolve_model_family_safe(req_model)
        resp_fam, _, resp_err = resolve_model_family_safe(resp_model)
        if resp_err is not None or resp_fam == "unknown":
            errors.append(f"response_model '{resp_model}' family could not be determined")
        elif req_err is not None or req_fam == "unknown":
            errors.append(f"request_model '{req_model}' family could not be determined")
        elif resp_fam != req_fam:
            errors.append(
                f"response_model family '{resp_fam}' does not match request_model family '{req_fam}'"
            )

    return approval, review, design_record, errors


def _head_contains_path(work_dir: Path, rel: str) -> bool:
    """Return True if rel is already tracked in the HEAD commit (uses -z for GATE-19)."""
    proc = subprocess.run(
        ["git", "ls-tree", "--name-only", "-z", "HEAD", "--", rel],
        cwd=work_dir,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return False
    target = rel.encode("utf-8")
    return any(entry == target for entry in proc.stdout.split(b"\0") if entry)


def _write_adopted_files(
    work_dir: Path,
    idir: Path,
    name: str,
    *,
    mode: str,
    approval_seq: int,
    review_seq: int | None,
    has_design: bool,
) -> list[str]:
    from auto_developer.cli import DEFAULT_TEST_PY, DEFAULT_VERIFY_SH

    written: list[str] = []

    def _write_bytes(rel: str, data: bytes, *, executable: bool = False) -> None:
        dest = work_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if executable:
            dest.chmod(dest.stat().st_mode | 0o111)
        written.append(rel)

    brief_bytes = (idir / "brief.md").read_bytes()
    spec_bytes = (idir / "draft" / "SPEC.md").read_bytes()
    plan_bytes = (idir / "draft" / "PLAN.md").read_bytes()

    _write_bytes("SPEC.md", spec_bytes)
    _write_bytes("PLAN.md", plan_bytes)

    verify_rel = "scripts/verify_local.sh"
    if not (work_dir / verify_rel).exists():
        verify_content = DEFAULT_VERIFY_SH.replace(
            "# auto-dev: red-first=warn",
            "# auto-dev: red-first=enforce",
            1,
        )
        if mode == "lite":
            verify_content = verify_content.replace(
                "# auto-dev: red-first=enforce\n",
                "# auto-dev: red-first=enforce\n# auto-dev: checker=optional\n",
                1,
            )
        _write_bytes(verify_rel, verify_content.encode("utf-8"), executable=True)
    elif not _head_contains_path(work_dir, verify_rel):
        written.append(verify_rel)

    smoke_rel = "tests/test_smoke.py"
    if not (work_dir / "tests").exists():
        _write_bytes(smoke_rel, DEFAULT_TEST_PY.encode("utf-8"))
    elif (work_dir / smoke_rel).is_file() and not _head_contains_path(work_dir, smoke_rel):
        written.append(smoke_rel)

    with contextlib.redirect_stdout(io.StringIO()):
        _ensure_gitignore_entries(work_dir)
    if (work_dir / ".gitignore").is_file():
        written.append(".gitignore")

    docs_base = f"docs/intake/{name}"
    _write_bytes(f"{docs_base}/brief.md", brief_bytes)
    _write_bytes(f"{docs_base}/approval.json", (idir / "approval.json").read_bytes())
    adopted_record = {
        "name": name,
        "mode": mode,
        "approval_seq": approval_seq,
        "spec_sha256": _sha256_bytes(spec_bytes),
        "plan_sha256": _sha256_bytes(plan_bytes),
        "brief_sha256": _sha256_bytes(brief_bytes),
    }
    _write_bytes(
        f"{docs_base}/adopted.json",
        (json.dumps(adopted_record, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    if mode == "full" and review_seq is not None:
        _write_bytes(f"{docs_base}/review.json", (idir / "review.json").read_bytes())
        _write_bytes(
            f"{docs_base}/review.txt",
            (idir / "reviews" / str(review_seq) / "review.txt").read_bytes(),
        )
    if has_design:
        _write_bytes(f"{docs_base}/design.json", (idir / "design.json").read_bytes())

    return written


def intake_adopt(
    work_dir: Path,
    *,
    name: str,
    plan_path: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Adopt an approved intake draft into SPEC.md/PLAN.md and commit (INTAKE-6/8/9)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    idir = _intake_dir(work_dir, name)
    if not idir.is_dir():
        return {"status": "ERROR", "error": f"intake not started: {idir}"}, 2

    approval, review, design_record, errors = _verify_adopt_conditions(work_dir, idir, name)
    mode = _resolve_approval_mode(approval) if approval is not None else "full"
    if errors or approval is None or (mode == "full" and review is None):
        return {"status": "NOT_ADOPTED", "errors": errors}, 3

    draft_spec_bytes = (idir / "draft" / "SPEC.md").read_bytes()
    draft_plan_bytes = (idir / "draft" / "PLAN.md").read_bytes()
    ws_spec = work_dir / "SPEC.md"
    ws_plan = work_dir / "PLAN.md"
    if ws_spec.is_file() and ws_spec.read_bytes() != draft_spec_bytes:
        return {
            "status": "ALREADY_EXISTS",
            "error": "workspace SPEC.md already exists with different content",
        }, 2
    if ws_plan.is_file() and ws_plan.read_bytes() != draft_plan_bytes:
        return {
            "status": "ALREADY_EXISTS",
            "error": "workspace PLAN.md already exists with different content",
        }, 2

    approval_seq = int(approval["seq"])
    review_seq: int | None = int(review["seq"]) if review is not None else None
    written_files = _write_adopted_files(
        work_dir,
        idir,
        name,
        mode=mode,
        approval_seq=approval_seq,
        review_seq=review_seq,
        has_design=design_record is not None,
    )

    add_proc = subprocess.run(
        ["git", "add", "--", *written_files],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if add_proc.returncode != 0:
        detail = (add_proc.stderr or add_proc.stdout).strip()
        return {"status": "ERROR", "error": f"git add failed: {detail}"}, 1

    diff_proc = subprocess.run(
        ["git", "diff", "--cached", "--quiet", "--", *written_files],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if diff_proc.returncode == 1:
        brief_prefix = str(approval["brief_sha256"])[:12]
        if mode == "lite":
            commit_msg = (
                f"受付: {name}（承認 {approval['seq']}・brief {brief_prefix}、Lite モード・査読なし）"
            )
        else:
            assert review is not None
            response_id = str(review.get("response_id") or "")
            commit_msg = (
                f"受付: {name}（承認 {approval['seq']}・brief {brief_prefix}、査読 {response_id}）"
            )
        commit_proc = subprocess.run(
            ["git", "commit", "-m", commit_msg, "--", *written_files],
            cwd=work_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if commit_proc.returncode != 0:
            detail = (commit_proc.stderr or commit_proc.stdout).strip()
            return {"status": "ERROR", "error": f"git commit failed: {detail}"}, 1
    elif diff_proc.returncode != 0:
        detail = (diff_proc.stderr or diff_proc.stdout).strip()
        return {"status": "ERROR", "error": f"git diff --cached failed: {detail}"}, 1

    head_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if head_proc.returncode != 0:
        detail = (head_proc.stderr or head_proc.stdout).strip()
        return {"status": "ERROR", "error": f"git rev-parse HEAD failed: {detail}"}, 1
    commit_sha = head_proc.stdout.strip()

    steps_total, _ = _count_plan_steps(draft_plan_bytes.decode("utf-8"))
    design_path = str(design_record["path"]) if design_record is not None else ""
    _record_intake_event(
        work_dir,
        "intake_adopt",
        plan_path=plan_path,
        name=name,
        commit=commit_sha,
        approval_seq=approval_seq,
        review_seq=(review_seq if review_seq is not None else 0),
        steps=steps_total,
        design_path=design_path,
        mode=mode,
    )
    return {
        "status": "ADOPTED",
        "mode": mode,
        "commit": commit_sha,
        "files": written_files,
        "steps": steps_total,
    }, 0


def intake_goal(work_dir: Path, *, name: str) -> tuple[dict[str, Any], int]:
    """Generate the /goal instruction text for an adopted intake (INTAKE-7/9)."""
    err = _validate_name(name)
    if err is not None:
        return {"status": "ERROR", "error": err}, 2

    adopted_path = work_dir / "docs" / "intake" / name / "adopted.json"
    review_path = work_dir / "docs" / "intake" / name / "review.json"
    spec_path = work_dir / "SPEC.md"
    plan_path = work_dir / "PLAN.md"
    if not spec_path.is_file() or not plan_path.is_file():
        return {
            "status": "NOT_ADOPTED",
            "error": f"adopted files missing for intake '{name}'",
        }, 3

    mode = "full"
    expected_spec_sha: Any = None
    if adopted_path.is_file():
        try:
            adopted = json.loads(adopted_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return {
                "status": "NOT_ADOPTED",
                "error": f"unreadable adopted adopted.json for intake '{name}'",
            }, 3
        if not isinstance(adopted, dict):
            return {
                "status": "NOT_ADOPTED",
                "error": f"invalid adopted adopted.json for intake '{name}'",
            }, 3
        raw_mode = adopted.get("mode", "full")
        if not isinstance(raw_mode, str) or raw_mode not in INTAKE_APPROVAL_MODES:
            return {
                "status": "NOT_ADOPTED",
                "error": f"invalid mode in adopted.json for intake '{name}'",
            }, 3
        mode = raw_mode
        expected_spec_sha = adopted.get("spec_sha256")
    elif review_path.is_file():
        try:
            review = json.loads(review_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return {
                "status": "NOT_ADOPTED",
                "error": f"unreadable adopted review.json for intake '{name}'",
            }, 3
        if not isinstance(review, dict):
            return {
                "status": "NOT_ADOPTED",
                "error": f"invalid adopted review.json for intake '{name}'",
            }, 3
        mode = "full"
        expected_spec_sha = review.get("spec_sha256")
    else:
        return {
            "status": "NOT_ADOPTED",
            "error": f"adopted files missing for intake '{name}'",
        }, 3

    actual_spec_sha = _sha256_bytes(spec_path.read_bytes())
    if expected_spec_sha != actual_spec_sha:
        return {
            "status": "NOT_ADOPTED",
            "error": "SPEC.md sha256 does not match adopted record spec_sha256",
        }, 3

    steps_total, steps_open = _count_plan_steps(plan_path.read_text(encoding="utf-8"))
    goal_text = (
        f"PLAN.md の未完了ステップ（残り {steps_open} / 全 {steps_total}）を、"
        "ad-land スキルの手順に従って 1 つずつ順番に実装してください。"
        "各ステップは `land begin` で始め、実装後に `land finish` で検証・査読・コミットします。"
        "`land begin` が `ALL_DONE` を返したら完了です。"
        "`HALTED`・`NO_API_KEY`・人間の判断を求める結果が出たら、そこで止めて利用者の言葉で報告してください。"
        "`SPEC.md`・`scripts/verify_local.sh`・`tests/immunity/` は変更しないでください。"
    )
    if mode == "lite":
        goal_text += "API キーがない場合は Lite モードで着地します。"
    return {
        "status": "OK",
        "mode": mode,
        "goal": goal_text,
        "steps_total": steps_total,
        "steps_open": steps_open,
    }, 0
