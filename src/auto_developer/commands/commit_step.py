"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

from auto_developer.audit import resolve_model_family_safe, verify_model_independence
from auto_developer.boundary import BoundaryGuard
from auto_developer.commands.context import (
    CommandContext,
    _compute_canonical_diff,
    _format_inv4_fail_fast_message,
    _parse_maker_delegate_models,
    _resolve_cli_team_context,
)
from auto_developer.manifest import (
    ManifestValidationError,
    TeamContext,
    build_team_profile_payload,
    check_team_declared_models,
)
from auto_developer.metrics import MetricsLog
from auto_developer.verifier import parse_checker_mode_from_text, resolve_checker_mode


def _validate_lite_mode_allowed(
    work_dir: Path,
    verify_script_path: Path,
    chk_ref: str,
    team_ctx: TeamContext | None,
) -> str | None:
    """LAND-8: Return an error message if `--checker-mode lite` is disallowed, else None."""
    if team_ctx is not None:
        return "Lite mode is not allowed in team worktrees."

    resolved_root = work_dir.resolve()
    candidate = (
        verify_script_path if verify_script_path.is_absolute() else (resolved_root / verify_script_path)
    )
    try:
        resolved_script = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        return f"Lite mode denied: failed to resolve verify script '{verify_script_path}': {exc}"
    if not resolved_script.is_relative_to(resolved_root):
        return f"Lite mode denied: verify script '{verify_script_path}' is outside the repository."
    rel_posix = resolved_script.relative_to(resolved_root).as_posix()

    show_proc = subprocess.run(
        ["git", "show", f"{chk_ref}:{rel_posix}"],
        cwd=work_dir,
        check=False,
        capture_output=True,
        text=True,
    )
    if show_proc.returncode != 0:
        return f"Lite mode denied: '{rel_posix}' does not exist in checkpoint {chk_ref}."
    try:
        cp_mode = parse_checker_mode_from_text(show_proc.stdout, source_label=f"{chk_ref}:{rel_posix}")
    except ValueError as exc:
        return f"Lite mode denied: {exc}"
    if cp_mode != "optional":
        return (
            f"Lite mode denied: '{rel_posix}' at checkpoint {chk_ref} does not declare "
            "'# auto-dev: checker=optional'."
        )

    if not resolved_script.is_file():
        return f"Lite mode denied: '{rel_posix}' is missing in the working tree."
    try:
        wt_mode = resolve_checker_mode(resolved_script)
    except ValueError as exc:
        return f"Lite mode denied: {exc}"
    if wt_mode != "optional":
        return (
            f"Lite mode denied: '{rel_posix}' in working tree does not declare "
            "'# auto-dev: checker=optional'."
        )
    return None


def run_commit_step(ctx: CommandContext) -> int:
    """commit-step サブコマンド の処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    spec_path = ctx.spec_path
    git_guard = ctx.git_guard
    dispatcher = ctx.dispatcher
    evidence_store = ctx.evidence_store

    raw_chk = args.checkpoint or "HEAD"
    rev_proc = subprocess.run(
        ["git", "rev-parse", "--verify", f"{raw_chk}^{{commit}}"],
        cwd=work_dir,
        check=False,
        capture_output=True,
        text=True,
    )
    if rev_proc.returncode != 0 or not rev_proc.stdout.strip():
        print(
            f"ERROR: Cannot resolve checkpoint ref '{raw_chk}' to a commit SHA.",
            file=sys.stderr,
        )
        return 1
    chk_ref = rev_proc.stdout.strip()
    args.checkpoint = chk_ref
    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref=chk_ref,
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    metrics = MetricsLog(
        repo_dir=work_dir,
        plan_path=effective_plan_path,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    tasks = dispatcher.parse_plan(effective_plan_path)
    target = next((t for t in tasks if t.task_id == args.task_id), None)
    if not target:
        print(f"ERROR: Task {args.task_id} not found in {effective_plan_path}", file=sys.stderr)
        return 1

    phase = metrics.get_current_phase()
    fail_counts = metrics.count_task_failures_since_reset(
        args.task_id,
        phase=phase,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    if fail_counts["total"] >= 2:
        print(
            _format_inv4_fail_fast_message(args.task_id, chk_ref, fail_counts),
            file=sys.stderr,
        )
        return 4

    # Checker Policy 検査 (機能XXX.1 / AGENTS.md Rule 6 / DX-7 / GATE-6 / TEAM-34 / LAND-8)
    checker_mode = str(getattr(args, "checker_mode", "full") or "full")
    if checker_mode not in ("full", "lite"):
        print(f"ERROR: Invalid --checker-mode '{checker_mode}': must be 'full' or 'lite'.", file=sys.stderr)
        return 2

    if checker_mode == "full" and not args.checker_model:
        print("ERROR: --checker-model is required when --checker-mode is 'full'.", file=sys.stderr)
        return 2

    maker_delegates, delegate_explicit_families, delegate_err = _parse_maker_delegate_models(
        args.maker_delegate_model
    )
    if delegate_err is not None:
        print(f"PRE-FLIGHT MODEL POLICY ERROR (--maker-delegate-model): {delegate_err}", file=sys.stderr)
        return 2

    maker_fam, maker_fam_source, _ = resolve_model_family_safe(args.maker_model, args.maker_family)
    if checker_mode == "lite":
        lite_event_base: dict[str, Any] = {
            "task_id": args.task_id,
            "checker_mode": "lite",
            "checker_decision": "SKIPPED",
            "checker_model": "none",
            "checker_family": "none",
            "checker_family_source": "none",
            "maker_model": args.maker_model,
            "maker_family": maker_fam,
            "maker_family_source": maker_fam_source,
        }
        verify_script_path = args.verify_script or (work_dir / "scripts" / "verify_local.sh")
        lite_err = _validate_lite_mode_allowed(work_dir, verify_script_path, chk_ref, team_ctx)
        if lite_err is not None:
            print(f"CHECKER_POLICY_VIOLATION: {lite_err}", file=sys.stderr)
            metrics.record_event(
                "commit_step",
                result="CHECKER_POLICY_VIOLATION",
                commit=None,
                **lite_event_base,
            )
            return 4

        commit_evidence = evidence_store.get_evidence(args.task_id)
        if commit_evidence is None:
            print(
                f"EVIDENCE ERROR: No valid verification evidence found for task {args.task_id}.",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="EVIDENCE_ERROR",
                commit=None,
                **lite_event_base,
            )
            return 3

        if not git_guard.check_protected_files_untouched(chk_ref):
            evidence_store.clear_evidence(task_id=args.task_id)
            print(
                f"CIRCUIT BREAKER: Protected file modified since {chk_ref}",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="CIRCUIT_BREAKER",
                commit=None,
                **lite_event_base,
            )
            return 10

        current_tree_sha = git_guard.get_working_tree_sha()
        secret_files = git_guard.find_secret_files_in_tree(chk_ref, current_tree_sha)
        if secret_files:
            print(
                f"SECRET_FILE_IN_COMMIT: {', '.join(secret_files)} — remove or add to .gitignore before committing.",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="SECRET_FILE_IN_COMMIT",
                commit=None,
                **lite_event_base,
            )
            return 4

        current_spec_sha = git_guard.get_spec_sha(spec_path)
        if not evidence_store.verify_and_consume(
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            expected_tree_sha=current_tree_sha,
            expected_spec_sha=current_spec_sha,
        ):
            print(
                f"EVIDENCE ERROR: No valid verification evidence found for task {args.task_id} matching current tree/spec. "
                "Evidence missing or working tree/spec was tampered after verify-step.",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="EVIDENCE_ERROR",
                commit=None,
                **lite_event_base,
            )
            return 3

        commit_hash = git_guard.commit_task(target, tree_sha=current_tree_sha)
        committed_tree = git_guard.get_commit_tree_sha("HEAD")
        if committed_tree != current_tree_sha:
            print(
                f"FATAL INVARIANT BREACH: Committed tree {committed_tree} does not match verified tree {current_tree_sha}!",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="EVIDENCE_ERROR",
                commit=commit_hash,
                **lite_event_base,
            )
            return 3

        lite_checker_info: dict[str, Any] = {
            "mode": "lite",
            "decision": "SKIPPED",
            "provenance": "NONE",
            "reason": args.checker_reason or "lite mode (no checker)",
            "model": "none",
            "family": "none",
            "maker_model": args.maker_model,
            "maker_family": maker_fam,
            "maker_family_source": maker_fam_source,
        }
        if maker_delegates:
            lite_checker_info["maker_delegates"] = maker_delegates
        evidence_store.archive_record(
            task_id=args.task_id,
            status="COMPLETED",
            commit_info={
                "hash": commit_hash,
                "sha": commit_hash,
                "commit_sha": commit_hash,
                "tree_sha": committed_tree,
                "tree_verified": True,
            },
            checker_info=lite_checker_info,
            team_profile=None,
        )
        metrics.record_event(
            "commit_step",
            result="COMMITTED",
            commit=commit_hash,
            **lite_event_base,
        )
        print(f"COMMITTED: {commit_hash}")
        return 0

    declared_decision = (
        args.checker_decision.strip().upper() if args.checker_decision is not None else None
    )
    checker_fam, checker_fam_source, _ = resolve_model_family_safe(
        args.checker_model, args.checker_family
    )
    commit_event_base: dict[str, Any] = {
        "task_id": args.task_id,
        "checker_decision": declared_decision or "",
        "checker_model": args.checker_model,
        "checker_family": checker_fam,
        "checker_family_source": checker_fam_source,
        "maker_model": args.maker_model,
        "maker_family": maker_fam,
        "maker_family_source": maker_fam_source,
    }

    if declared_decision is not None and declared_decision != "APPROVE":
        print(
            f"CHECKER_POLICY_VIOLATION: Checker review decision must be APPROVE (got '{args.checker_decision}')",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    mismatch_msg = _check_team_declared_models(
        team_ctx,
        maker_model=args.maker_model,
        checker_model=args.checker_model,
        source_label="CLI",
    )
    if mismatch_msg is not None:
        print(mismatch_msg, file=sys.stderr)
        metrics.record_event(
            "commit_step",
            result="TEAM_PROFILE_MISMATCH",
            commit=None,
            **commit_event_base,
        )
        return 4

    delegation_mismatch_msg = _check_team_maker_delegation(
        team_ctx,
        maker_delegates=maker_delegates,
        source_label="CLI",
    )
    if delegation_mismatch_msg is not None:
        print(delegation_mismatch_msg, file=sys.stderr)
        metrics.record_event(
            "commit_step",
            result="TEAM_PROFILE_MISMATCH",
            commit=None,
            **commit_event_base,
        )
        return 4

    is_independent, violation_msg = verify_model_independence(
        args.maker_model,
        args.checker_model,
        strict=True,
        maker_family=args.maker_family,
        auditor_family=args.checker_family,
    )
    if not is_independent:
        print(f"CHECKER_POLICY_VIOLATION: {violation_msg}", file=sys.stderr)
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    for delegate_info, delegate_explicit_fam in zip(maker_delegates, delegate_explicit_families):
        del_ok, del_violation = verify_model_independence(
            delegate_info["model"],
            args.checker_model,
            strict=True,
            maker_family=delegate_explicit_fam,
            auditor_family=args.checker_family,
        )
        if not del_ok:
            print(
                f"CHECKER_POLICY_VIOLATION: Maker delegate '{delegate_info['model']}' "
                f"violates model independence: {del_violation}",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="CHECKER_POLICY_VIOLATION",
                commit=None,
                **commit_event_base,
            )
            return 4

    # GATE-6: Evidence 消費前に、最新の検証に対応する査読記録・出力ファイル・差分・モデルを照合
    commit_evidence = evidence_store.get_evidence(args.task_id)
    if commit_evidence is None:
        print(
            f"EVIDENCE ERROR: No valid verification evidence found for task {args.task_id}.",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="EVIDENCE_ERROR",
            commit=None,
            **commit_event_base,
        )
        return 3

    review_record = evidence_store.get_review_record(args.task_id)
    if review_record is None or str(review_record.get("evidence_token", "")) != str(
        commit_evidence.get("token", "")
    ):
        print(
            f"CHECKER_POLICY_VIOLATION: No recorded review matching the latest verification evidence for task {args.task_id}",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    recorded_decision = str(review_record.get("decision", "")).strip().upper()
    commit_event_base["checker_decision"] = recorded_decision
    if recorded_decision != "APPROVE":
        print(
            f"CHECKER_POLICY_VIOLATION: Recorded review decision is '{recorded_decision}', must be APPROVE",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    if declared_decision is not None and declared_decision != recorded_decision:
        print(
            f"CHECKER_POLICY_VIOLATION: Declared --checker-decision '{declared_decision}' does not match recorded '{recorded_decision}'",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    recorded_out_path = Path(str(review_record.get("checker_output_path", "")))
    if not recorded_out_path.is_file():
        print(
            f"CHECKER_POLICY_VIOLATION: Recorded checker output file missing: {recorded_out_path}",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4
    actual_out_sha256 = hashlib.sha256(recorded_out_path.read_bytes()).hexdigest()
    if actual_out_sha256 != str(review_record.get("checker_output_sha256", "")):
        print(
            "CHECKER_POLICY_VIOLATION: Checker output file was modified after record-review",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    review_mismatch_msg = _check_team_declared_models(
        team_ctx,
        maker_model=str(review_record.get("maker_model", "")),
        checker_model=str(review_record.get("checker_model", "")),
        source_label="review_record",
    )
    if review_mismatch_msg is not None:
        print(review_mismatch_msg, file=sys.stderr)
        metrics.record_event(
            "commit_step",
            result="TEAM_PROFILE_MISMATCH",
            commit=None,
            **commit_event_base,
        )
        return 4

    recorded_delegates_raw = review_record.get("maker_delegates") or []
    recorded_delegates_list = [d for d in recorded_delegates_raw if isinstance(d, dict)]
    review_delegation_mismatch = _check_team_maker_delegation(
        team_ctx,
        maker_delegates=recorded_delegates_list,
        source_label="review_record",
    )
    if review_delegation_mismatch is not None:
        print(review_delegation_mismatch, file=sys.stderr)
        metrics.record_event(
            "commit_step",
            result="TEAM_PROFILE_MISMATCH",
            commit=None,
            **commit_event_base,
        )
        return 4

    if (
        str(review_record.get("maker_model", "")) != args.maker_model
        or str(review_record.get("checker_model", "")) != args.checker_model
        or str(review_record.get("maker_family", "")) != maker_fam
        or str(review_record.get("checker_family", "")) != checker_fam
    ):
        print(
            "CHECKER_POLICY_VIOLATION: Maker/Checker model or family does not match recorded review",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    recorded_delegates_key = sorted(
        (str(d.get("model", "")), str(d.get("family", "")))
        for d in recorded_delegates_list
    )
    commit_delegates_key = sorted((d["model"], d["family"]) for d in maker_delegates)
    if recorded_delegates_key != commit_delegates_key:
        print(
            "CHECKER_POLICY_VIOLATION: Maker delegate models do not match recorded review",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CHECKER_POLICY_VIOLATION",
            commit=None,
            **commit_event_base,
        )
        return 4

    if not git_guard.check_protected_files_untouched(chk_ref):
        evidence_store.clear_evidence(task_id=args.task_id)
        print(
            f"CIRCUIT BREAKER: Protected file modified since {chk_ref}",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="CIRCUIT_BREAKER",
            commit=None,
            **commit_event_base,
        )
        return 10

    if team_ctx is not None:
        boundary_res = BoundaryGuard(
            repo_dir=work_dir,
            owns_patterns=team_ctx.owns_patterns,
            base_checkpoint=chk_ref,
        ).inspect_changes()
        if not boundary_res.allowed:
            evidence_store.clear_evidence(task_id=args.task_id)
            print(
                f"BOUNDARY ERROR: Unauthorized files detected at commit gate for team '{team_ctx.team_id}': "
                f"{boundary_res.violations}\n"
                f"Evidence has been invalidated. Run `auto-dev rollback-step --checkpoint {chk_ref} "
                f"--task-id {args.task_id}` to quarantine the changes and restore the worktree.",
                file=sys.stderr,
            )
            metrics.record_event(
                "commit_step",
                result="BOUNDARY_VIOLATION",
                commit=None,
                **commit_event_base,
            )
            return 3

    current_tree_sha = git_guard.get_working_tree_sha()
    secret_files = git_guard.find_secret_files_in_tree(chk_ref, current_tree_sha)
    if secret_files:
        print(
            f"SECRET_FILE_IN_COMMIT: {', '.join(secret_files)} — remove or add to .gitignore before committing.",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="SECRET_FILE_IN_COMMIT",
            commit=None,
            **commit_event_base,
        )
        return 4

    try:
        current_diff_bytes = _compute_canonical_diff(
            work_dir, str(commit_evidence.get("checkpoint", chk_ref))
        )
        current_diff_sha256 = hashlib.sha256(current_diff_bytes).hexdigest()
    except subprocess.CalledProcessError:
        current_diff_sha256 = ""
    if current_diff_sha256 != str(review_record.get("diff_sha256", "")):
        print(
            "EVIDENCE ERROR: Current canonical diff does not match recorded review diff.",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="EVIDENCE_ERROR",
            commit=None,
            **commit_event_base,
        )
        return 3

    decision = recorded_decision

    commit_team_profile: dict[str, Any] | None = None
    if team_ctx is not None:
        try:
            commit_team_profile, _ = build_team_profile_payload(work_dir, team_ctx)
        except ManifestValidationError as profile_err:
            print(f"TEAM_PROFILE_ERROR: {profile_err}", file=sys.stderr)
            metrics.record_event(
                "commit_step",
                result="TEAM_PROFILE_ERROR",
                commit=None,
                **commit_event_base,
            )
            return 3

    current_spec_sha = git_guard.get_spec_sha(spec_path)
    if not evidence_store.verify_and_consume(
        task_id=args.task_id,
        checkpoint=args.checkpoint,
        expected_tree_sha=current_tree_sha,
        expected_spec_sha=current_spec_sha,
    ):
        print(
            f"EVIDENCE ERROR: No valid verification evidence found for task {args.task_id} matching current tree/spec. "
            "Evidence missing or working tree/spec was tampered after verify-step.",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="EVIDENCE_ERROR",
            commit=None,
            **commit_event_base,
        )
        return 3
    commit_hash = git_guard.commit_task(target, tree_sha=current_tree_sha)
    committed_tree = git_guard.get_commit_tree_sha("HEAD")
    if committed_tree != current_tree_sha:
        print(
            f"FATAL INVARIANT BREACH: Committed tree {committed_tree} does not match verified tree {current_tree_sha}!",
            file=sys.stderr,
        )
        metrics.record_event(
            "commit_step",
            result="EVIDENCE_ERROR",
            commit=commit_hash,
            **commit_event_base,
        )
        return 3

    # Checker 査読メタデータの抽出 (機能Q / 機能XXX.1 / DX-7 / GATE-6)
    checker_info: dict[str, Any] = {
        "decision": decision,
        "reason": args.checker_reason or "",
        "model": args.checker_model,
        "family": checker_fam,
        "family_source": checker_fam_source,
        "maker_model": args.maker_model,
        "maker_family": maker_fam,
        "maker_family_source": maker_fam_source,
        "review": {
            "output_sha256": review_record["checker_output_sha256"],
            "diff_sha256": review_record["diff_sha256"],
            "spec_sha256": review_record["spec_sha256"],
            "recorded_at": review_record["recorded_at"],
            "decision_source": "checker_output",
        },
    }
    if maker_delegates:
        checker_info["maker_delegates"] = maker_delegates
    if args.checker_json:
        try:
            extra = cast(dict[str, Any], json.loads(args.checker_json))
            if isinstance(extra, dict):
                for k, v in extra.items():
                    if k not in checker_info:
                        checker_info[k] = v
        except (json.JSONDecodeError, ValueError):
            checker_info["raw"] = args.checker_json

    evidence_store.archive_record(
        task_id=args.task_id,
        status="COMPLETED",
        commit_info={
            "hash": commit_hash,
            "sha": commit_hash,
            "commit_sha": commit_hash,
            "tree_sha": committed_tree,
            "tree_verified": True,
        },
        checker_info=checker_info,
        team_profile=commit_team_profile,
    )
    metrics.record_event(
        "commit_step",
        result="COMMITTED",
        commit=commit_hash,
        **commit_event_base,
    )
    print(f"COMMITTED: {commit_hash}")
    return 0


def _check_team_declared_models(
    team_ctx: TeamContext | None,
    *,
    maker_model: str,
    checker_model: str,
    source_label: str,
) -> str | None:
    """TEAM-33: 宣言された maker / checker モデルと実際のモデルを比較し、不一致ならエラー文を返す。"""
    return check_team_declared_models(
        team_ctx,
        maker_model=maker_model,
        checker_model=checker_model,
        source_label=source_label,
    )


def _check_team_maker_delegation(
    team_ctx: TeamContext | None,
    *,
    maker_delegates: list[dict[str, Any]],
    source_label: str,
) -> str | None:
    """TEAM-35: 宣言された maker.delegation と委任先の整合を検証し、違反時はエラー文を返す。"""
    if team_ctx is None or team_ctx.maker is None:
        return None
    delegation = team_ctx.maker.get("delegation")
    if not delegation or delegation == "any" or not maker_delegates:
        return None
    if delegation == "forbidden":
        actual_desc = ", ".join(
            f"{d.get('model', '')} ({d.get('family', '')})" for d in maker_delegates
        )
        return (
            f"TEAM_PROFILE_MISMATCH: Team '{team_ctx.team_id}' maker delegation mismatch: "
            f"{source_label}: declared='forbidden', actual=[{actual_desc}]"
        )
    if delegation == "same-family":
        declared_family = str(team_ctx.maker.get("family", ""))
        bad = [
            d
            for d in maker_delegates
            if not declared_family
            or declared_family == "unknown"
            or str(d.get("family", "")) != declared_family
        ]
        if bad:
            bad_desc = ", ".join(
                f"{d.get('model', '')} ({d.get('family', '')})" for d in bad
            )
            return (
                f"TEAM_PROFILE_MISMATCH: Team '{team_ctx.team_id}' maker delegation mismatch: "
                f"{source_label}: declared='same-family' (maker family='{declared_family}'), "
                f"actual=[{bad_desc}]"
            )
    return None
