"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from auto_developer.audit import resolve_model_family_safe
from auto_developer.commands.context import (
    CommandContext,
    _compute_canonical_diff,
    _parse_maker_delegate_models,
    _resolve_cli_team_context,
)
from auto_developer.evidence import EvidenceStore
from auto_developer.guard import GitGuard
from auto_developer.manifest import (
    ManifestValidationError,
    build_team_profile_payload,
    collect_checker_skill_targets,
    verify_copied_checker_skills_sha256,
)
from auto_developer.metrics import MetricsLog
from auto_developer.runner import (
    parse_checker_decision,
    parse_reproduce_commands,
    split_checker_notes,
)
from auto_developer.verifier import verify_reproduce_commands


def extract_spec_excerpt(spec_text: str) -> str:
    """SPEC.md から ### 5.1 〜 ## 6. の節を切り出す（なければ全体、終端がなければ最後まで）。"""
    lines = spec_text.splitlines(keepends=True)
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith("### 5.1"):
            start_idx = idx
            break
    if start_idx is None:
        return spec_text
    end_idx = len(lines)
    for idx in range(start_idx + 1, len(lines)):
        if lines[idx].startswith("## 6."):
            end_idx = idx + 1
            break
    return "".join(lines[start_idx:end_idx])


def extract_invariants_excerpt(spec_text: str) -> str | None:
    """SPEC.md から不変条件の ## 節を切り出す（見出しがなければ None、終端がなければ最後まで）。"""
    lines = spec_text.splitlines(keepends=True)
    start_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith("## ") and ("不変条件" in line or "invariant" in line.lower()):
            start_idx = idx
            break
    if start_idx is None:
        return None
    end_idx = len(lines)
    for idx in range(start_idx + 1, len(lines)):
        if lines[idx].startswith("## "):
            end_idx = idx
            break
    return "".join(lines[start_idx:end_idx])


def run_review_input(ctx: CommandContext) -> int:
    """review-input サブコマンド の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    spec_path = ctx.spec_path
    evidence_store = ctx.evidence_store

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    evidence_store = EvidenceStore(repo_dir=work_dir)
    review_evidence = evidence_store.get_evidence(args.task_id)
    if review_evidence is None:
        print(f"EVIDENCE_ERROR: No valid verification evidence for task {args.task_id}", file=sys.stderr)
        return 3
    checkpoint = str(review_evidence.get("checkpoint", "")).strip()
    if not checkpoint:
        print(f"EVIDENCE_ERROR: Evidence for task {args.task_id} has no checkpoint", file=sys.stderr)
        return 3
    if not _verify_evidence_matches_working_tree(work_dir, review_evidence):
        return 3
    try:
        diff_bytes = _compute_canonical_diff(work_dir, checkpoint)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: Failed to compute canonical diff from {checkpoint}: {e}", file=sys.stderr)
        return 3

    team_profile_payload: dict[str, Any] | None = None
    team_doc_copies: list[tuple[str, bytes]] = []
    team_skill_copies: list[tuple[str, bytes]] = []
    team_skill_dirs: list[str] = []
    if team_ctx is not None:
        try:
            team_profile_payload, team_doc_copies = build_team_profile_payload(work_dir, team_ctx)
            team_skill_copies, team_skill_dirs = collect_checker_skill_targets(work_dir, team_ctx)
        except ManifestValidationError as profile_err:
            print(f"TEAM_PROFILE_ERROR: {profile_err}", file=sys.stderr)
            return 3

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    diff_out = out_dir / "diff.patch"
    diff_out.write_bytes(diff_bytes)

    full_spec = spec_path.read_text(encoding="utf-8") if spec_path.exists() else ""
    spec_excerpt_out = out_dir / "spec_excerpt.md"
    spec_excerpt_out.write_text(extract_spec_excerpt(full_spec), encoding="utf-8")

    invariants_out = out_dir / "invariants.md"
    invariants_excerpt = extract_invariants_excerpt(full_spec)
    if invariants_excerpt is not None:
        invariants_out.write_text(invariants_excerpt, encoding="utf-8")
    elif invariants_out.is_symlink() or invariants_out.is_file():
        invariants_out.unlink()

    red_first_data = review_evidence.get("red_first")
    if not isinstance(red_first_data, dict):
        red_first_data = {
            "mode": "off",
            "result": "OFF",
            "test_files": [],
            "file_results": [],
        }
    red_first_out = out_dir / "red_first.json"
    red_first_out.write_text(json.dumps(red_first_data, ensure_ascii=False, indent=2), encoding="utf-8")

    refactor_data = review_evidence.get("refactor")
    if not isinstance(refactor_data, dict):
        refactor_data = {"result": "SKIPPED"}
    refactor_out = out_dir / "refactor.json"
    refactor_out.write_text(json.dumps(refactor_data, ensure_ascii=False, indent=2), encoding="utf-8")

    if team_profile_payload is not None:
        team_profile_out = out_dir / "team_profile.json"
        team_profile_out.write_text(
            json.dumps(team_profile_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        team_docs_dir = out_dir / "team_review_docs"
        if team_docs_dir.is_symlink() or team_docs_dir.is_file():
            team_docs_dir.unlink()
        elif team_docs_dir.exists():
            shutil.rmtree(team_docs_dir)
        team_docs_dir.mkdir(parents=True, exist_ok=True)
        for doc_rel, doc_bytes in team_doc_copies:
            dst = team_docs_dir / doc_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(doc_bytes)

        team_skills_dir = out_dir / "team_skills"
        if team_skills_dir.is_symlink() or team_skills_dir.is_file():
            team_skills_dir.unlink()
        elif team_skills_dir.exists():
            shutil.rmtree(team_skills_dir)
        if team_skill_copies or team_skill_dirs:
            team_skills_dir.mkdir(parents=True, exist_ok=True)
            for skill_dir_rel in team_skill_dirs:
                (team_skills_dir / skill_dir_rel).mkdir(parents=True, exist_ok=True)
            for skill_rel, skill_bytes in team_skill_copies:
                dst = team_skills_dir / skill_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(skill_bytes)
            try:
                verify_copied_checker_skills_sha256(team_skills_dir, team_profile_payload)
            except ManifestValidationError as profile_err:
                print(f"TEAM_PROFILE_ERROR: {profile_err}", file=sys.stderr)
                return 3

    diff_sha256 = hashlib.sha256(diff_bytes).hexdigest()
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    metrics = MetricsLog(
        repo_dir=work_dir,
        plan_path=effective_plan_path,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    metrics.record_event(
        "review_input",
        task_id=args.task_id,
        checkpoint=checkpoint,
        diff_sha256=diff_sha256,
        evidence_issued_at=review_evidence.get("issued_at"),
    )

    print(f"REVIEW_INPUT_WRITTEN: {diff_out}")
    return 0


def run_record_review(ctx: CommandContext) -> int:
    """record-review サブコマンド の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    spec_path = ctx.spec_path
    evidence_store = ctx.evidence_store

    if args.checker_output is None or args.diff_file is None or args.spec_file is None:
        print(
            "ERROR: Legacy record-review without --checker-output/--diff-file/--spec-file is no longer supported.\n"
            "Usage: auto-dev record-review --task-id N --checker-output FILE --diff-file FILE "
            "--spec-file FILE --maker-model M --checker-model M [--maker-family F] "
            "[--checker-family F] [--decision D] [--reason R]",
            file=sys.stderr,
        )
        return 2

    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref="HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    maker_fam, maker_fam_source, maker_fam_err = resolve_model_family_safe(
        args.maker_model, args.maker_family
    )
    if maker_fam_err is not None:
        print(f"PRE-FLIGHT MODEL POLICY ERROR (--maker-family): {maker_fam_err}", file=sys.stderr)
        return 2
    checker_fam, checker_fam_source, checker_fam_err = resolve_model_family_safe(
        args.checker_model, args.checker_family
    )
    if checker_fam_err is not None:
        print(f"PRE-FLIGHT MODEL POLICY ERROR (--checker-family): {checker_fam_err}", file=sys.stderr)
        return 2
    maker_delegates, _, delegate_err = _parse_maker_delegate_models(args.maker_delegate_model)
    if delegate_err is not None:
        print(f"PRE-FLIGHT MODEL POLICY ERROR (--maker-delegate-model): {delegate_err}", file=sys.stderr)
        return 2

    evidence_store = EvidenceStore(repo_dir=work_dir)
    target_evidence = evidence_store.get_evidence(args.task_id)
    if target_evidence is None:
        print(f"EVIDENCE_ERROR: No valid verification evidence for task {args.task_id}", file=sys.stderr)
        return 3
    if not _verify_evidence_matches_working_tree(work_dir, target_evidence):
        return 3
    if evidence_store.has_decided_review_for_evidence(args.task_id, target_evidence):
        print(
            f"CHECKER_POLICY_VIOLATION: Review already recorded for task {args.task_id} "
            "on the current verification evidence; re-run verify-step before recording another review",
            file=sys.stderr,
        )
        return 4

    checker_output_path: Path = args.checker_output
    if not checker_output_path.is_file():
        print(
            f"CHECKER_POLICY_VIOLATION: Checker output file not found: {checker_output_path}",
            file=sys.stderr,
        )
        return 4
    try:
        output_text = checker_output_path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"CHECKER_POLICY_VIOLATION: Failed to read checker output: {e}", file=sys.stderr)
        return 4

    dec = parse_checker_decision(output_text)
    if dec is not None and args.decision is not None:
        declared = args.decision.strip().upper()
        if declared != dec:
            print(
                f"CHECKER_POLICY_VIOLATION: Declared --decision '{declared}' does not match checker output '{dec}'",
                file=sys.stderr,
            )
            return 4

    diff_file: Path = args.diff_file
    if not diff_file.is_file():
        print(f"EVIDENCE_ERROR: Diff file not found: {diff_file}", file=sys.stderr)
        return 3
    checkpoint = str(target_evidence.get("checkpoint", "")).strip()
    try:
        expected_diff = _compute_canonical_diff(work_dir, checkpoint)
    except subprocess.CalledProcessError as e:
        print(f"EVIDENCE_ERROR: Failed to compute canonical diff: {e}", file=sys.stderr)
        return 3
    if diff_file.read_bytes() != expected_diff:
        print("EVIDENCE_ERROR: --diff-file does not match current canonical diff", file=sys.stderr)
        return 3

    spec_excerpt_file: Path = args.spec_file
    if not spec_excerpt_file.is_file():
        print(f"CHECKER_POLICY_VIOLATION: Spec file not found: {spec_excerpt_file}", file=sys.stderr)
        return 4
    spec_excerpt = spec_excerpt_file.read_text(encoding="utf-8")
    full_spec = spec_path.read_text(encoding="utf-8") if spec_path.exists() else ""
    expected_excerpt = extract_spec_excerpt(full_spec)
    stripped_excerpt = spec_excerpt.strip()
    if not stripped_excerpt or stripped_excerpt not in (
        expected_excerpt.strip(),
        full_spec.strip(),
    ):
        print(
            "CHECKER_POLICY_VIOLATION: --spec-file must match SPEC.md or the "
            "spec_excerpt.md section written by review-input",
            file=sys.stderr,
        )
        return 4

    review_team_profile: dict[str, Any] | None = None
    if team_ctx is not None:
        try:
            review_team_profile, _ = build_team_profile_payload(work_dir, team_ctx)
        except ManifestValidationError as profile_err:
            print(f"TEAM_PROFILE_ERROR: {profile_err}", file=sys.stderr)
            return 3

    checker_notes, checker_note_confirmations = split_checker_notes(output_text)

    checker_provenance, provenance_err = _verify_checker_provenance(
        explicit_usage_path=args.checker_usage,
        checker_output_path=checker_output_path,
        diff_file=diff_file,
        spec_file=spec_excerpt_file,
        checker_model=args.checker_model,
        resolved_checker_family=checker_fam,
    )
    if provenance_err is not None or checker_provenance is None:
        print(f"CHECKER_POLICY_VIOLATION: {provenance_err}", file=sys.stderr)
        return 4

    if dec is None:
        evidence_store.record_review(
            task_id=args.task_id,
            evidence=target_evidence,
            decision="",
            checker_output_path=checker_output_path,
            diff_path=diff_file,
            spec_path=spec_excerpt_file,
            maker_model=args.maker_model,
            maker_family=maker_fam,
            maker_family_source=maker_fam_source,
            checker_model=args.checker_model,
            checker_family=checker_fam,
            checker_family_source=checker_fam_source,
            reason=args.reason or "",
            team_profile=review_team_profile,
            maker_delegates=maker_delegates or None,
            checker_notes=checker_notes or None,
            checker_note_confirmations=checker_note_confirmations or None,
            checker_provenance=checker_provenance,
        )
        print(f"CHECKER_UNDECIDED: {args.task_id}", file=sys.stderr)
        print(
            "CHECKER_POLICY_VIOLATION: Checker output must contain exactly one DECISION line (APPROVE or REJECT)",
            file=sys.stderr,
        )
        return 4

    reproduction: list[dict[str, Any]] = []
    if dec == "REJECT":
        reproduce_cmds = parse_reproduce_commands(output_text)
        if reproduce_cmds:
            reproduction = verify_reproduce_commands(work_dir, reproduce_cmds)

    evidence_store.record_review(
        task_id=args.task_id,
        evidence=target_evidence,
        decision=dec,
        checker_output_path=checker_output_path,
        diff_path=diff_file,
        spec_path=spec_excerpt_file,
        maker_model=args.maker_model,
        maker_family=maker_fam,
        maker_family_source=maker_fam_source,
        checker_model=args.checker_model,
        checker_family=checker_fam,
        checker_family_source=checker_fam_source,
        reason=args.reason or "",
        team_profile=review_team_profile,
        maker_delegates=maker_delegates or None,
        reproduction=reproduction or None,
        checker_notes=checker_notes or None,
        checker_note_confirmations=checker_note_confirmations or None,
        checker_provenance=checker_provenance,
    )

    for entry in reproduction:
        print(f"REPRODUCTION: {entry['result']} {entry['command']}")

    metrics = MetricsLog(
        repo_dir=work_dir,
        plan_path=effective_plan_path,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    event_kwargs: dict[str, Any] = {
        "task_id": args.task_id,
        "decision": dec,
        "checker_model": args.checker_model,
        "checker_family": checker_fam,
        "checker_family_source": checker_fam_source,
        "maker_model": args.maker_model,
        "maker_family": maker_fam,
        "maker_family_source": maker_fam_source,
        "reason": args.reason or "",
    }
    if reproduction:
        event_kwargs["reproduction_results"] = [entry["result"] for entry in reproduction]
    if checker_notes:
        event_kwargs["notes_count"] = len(checker_notes)
    if checker_note_confirmations:
        event_kwargs["note_confirmations_count"] = len(checker_note_confirmations)
    event_kwargs["checker_provenance"] = checker_provenance["status"]
    metrics.record_event("checker_review", **event_kwargs)
    return 0


def _verify_checker_provenance(
    *,
    explicit_usage_path: Path | None,
    checker_output_path: Path,
    diff_file: Path,
    spec_file: Path,
    checker_model: str,
    resolved_checker_family: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """GATE-35: Checker の来歴ファイル（usage.json）を出力・SPEC・差分・モデルと照合する。"""
    if explicit_usage_path is not None:
        if not explicit_usage_path.is_file():
            return None, f"Checker usage file not found: {explicit_usage_path}"
        usage_path = explicit_usage_path
    else:
        sidecar = Path(f"{checker_output_path}.usage.json")
        if not sidecar.exists():
            return {"status": "ABSENT"}, None
        if not sidecar.is_file():
            return None, f"Checker usage path is not a file: {sidecar}"
        usage_path = sidecar

    try:
        raw_text = usage_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return None, f"Failed to read checker usage file {usage_path}: {e}"

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON in checker usage file {usage_path}: {e}"

    if not isinstance(data, dict):
        return None, f"Checker usage file must contain a JSON object: {usage_path}"

    for required_key in ("output_sha256", "spec_sha256", "diff_sha256", "request_model"):
        val = data.get(required_key)
        if not isinstance(val, str) or not val:
            return None, f"Checker usage file missing required field '{required_key}': {usage_path}"

    actual_output_sha = hashlib.sha256(checker_output_path.read_bytes()).hexdigest()
    if data["output_sha256"] != actual_output_sha:
        return (
            None,
            f"Checker usage output_sha256 mismatch (expected {actual_output_sha}, got {data['output_sha256']})",
        )

    actual_spec_sha = hashlib.sha256(spec_file.read_bytes()).hexdigest()
    if data["spec_sha256"] != actual_spec_sha:
        return (
            None,
            f"Checker usage spec_sha256 mismatch (expected {actual_spec_sha}, got {data['spec_sha256']})",
        )

    actual_diff_sha = hashlib.sha256(diff_file.read_bytes()).hexdigest()
    if data["diff_sha256"] != actual_diff_sha:
        return (
            None,
            f"Checker usage diff_sha256 mismatch (expected {actual_diff_sha}, got {data['diff_sha256']})",
        )

    if data["request_model"] != checker_model:
        return (
            None,
            f"Checker usage request_model '{data['request_model']}' does not match --checker-model '{checker_model}'",
        )

    response_model = data.get("response_model")
    if response_model is not None:
        if not isinstance(response_model, str) or not response_model.strip():
            return None, "Checker usage response_model must be a non-empty string or null"
        resp_fam, _, resp_fam_err = resolve_model_family_safe(response_model, None)
        if resp_fam_err is not None or resp_fam == "unknown":
            return (
                None,
                f"Checker usage response_model '{response_model}' has unknown model family",
            )
        if resp_fam != resolved_checker_family:
            return (
                None,
                (
                    f"Checker usage response_model '{response_model}' family '{resp_fam}' "
                    f"does not match --checker-model family '{resolved_checker_family}'"
                ),
            )

    return {
        "status": "VERIFIED",
        "request_model": data["request_model"],
        "response_model": response_model,
        "response_id": data.get("response_id"),
        "stop_reason": data.get("stop_reason"),
        "extra_files": data.get("extra_files", []),
    }, None


def _verify_evidence_matches_working_tree(work_dir: Path, evidence: dict[str, Any]) -> bool:
    """GATE-13: Evidence の Tree SHA が現在の作業ツリーと一致するか検証する。"""
    expected_tree_sha = str(evidence.get("tree_sha", "")).strip()
    if not expected_tree_sha:
        print(
            "EVIDENCE_ERROR: Verification evidence has no tree_sha. Run `auto-dev verify-step` first.",
            file=sys.stderr,
        )
        return False
    try:
        current_tree_sha = GitGuard(repo_dir=work_dir).get_working_tree_sha()
    except (subprocess.CalledProcessError, OSError) as e:
        print(
            f"EVIDENCE_ERROR: Failed to compute working tree SHA: {e}. Run `auto-dev verify-step` first.",
            file=sys.stderr,
        )
        return False
    if current_tree_sha != expected_tree_sha:
        print(
            "EVIDENCE_ERROR: Working tree has changed since verification. Run `auto-dev verify-step` first.",
            file=sys.stderr,
        )
        return False
    return True
