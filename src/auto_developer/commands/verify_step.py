from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_developer.boundary import BoundaryGuard
from auto_developer.commands.context import (
    CommandContext,
    _format_inv4_fail_fast_message,
    _resolve_cli_team_context,
)
from auto_developer.metrics import MetricsLog
from auto_developer.refactor_check import is_refactor_task, run_refactor_check
from auto_developer.verifier import (
    RED_FIRST_FILE_TIMEOUT_SEC,
    find_changed_test_files,
    is_red_first_task,
    resolve_red_first_mode,
    resolve_verify_timeout,
    verify_red_first_tests,
)

VERIFY_LOG_MAX_BYTES = 1024 * 1024
_VERIFY_ATTEMPT_FILE_RE = re.compile(r"^attempt_(\d+)\.txt$")


def _format_verify_script_label(work_dir: Path, verify_script: Path) -> str:
    """Return verify_script path relative to work_dir when inside it, else str(verify_script)."""
    resolved_work_dir = work_dir.resolve()
    resolved_script = verify_script.resolve()
    try:
        return resolved_script.relative_to(resolved_work_dir).as_posix()
    except ValueError:
        return str(verify_script)


def _write_verify_attempt_log(
    *,
    evidence_dir: Path,
    task_id: str,
    checkpoint: str,
    started_at: float,
    finished_at: float,
    exit_code: int,
    verify_script: str,
    output: str,
) -> Path:
    """Write per-attempt verification output under <evidence_dir>/verify_logs/task_<id>/attempt_<n>.txt."""
    task_log_dir = evidence_dir / "verify_logs" / f"task_{task_id}"
    task_log_dir.mkdir(parents=True, exist_ok=True)
    max_attempt = 0
    for entry in task_log_dir.iterdir():
        if not entry.is_file():
            continue
        match = _VERIFY_ATTEMPT_FILE_RE.match(entry.name)
        if match:
            max_attempt = max(max_attempt, int(match.group(1)))
    attempt_num = max_attempt + 1
    log_path = task_log_dir / f"attempt_{attempt_num}.txt"

    started_iso = datetime.fromtimestamp(started_at, tz=timezone.utc).isoformat()
    finished_iso = datetime.fromtimestamp(finished_at, tz=timezone.utc).isoformat()
    exit_code_desc = f"{exit_code} (timed out / 打ち切り)" if exit_code == 124 else str(exit_code)

    out_bytes = output.encode("utf-8", errors="replace")
    truncated_note = ""
    if len(out_bytes) > VERIFY_LOG_MAX_BYTES:
        body = out_bytes[-VERIFY_LOG_MAX_BYTES:].decode("utf-8", errors="replace")
        truncated_note = (
            f"truncated: output exceeded 1 MiB ({len(out_bytes)} bytes); "
            "head discarded, keeping trailing 1 MiB\n"
        )
    else:
        body = output

    header = (
        f"task_id: {task_id}\n"
        f"checkpoint: {checkpoint}\n"
        f"started_at: {started_iso}\n"
        f"finished_at: {finished_iso}\n"
        f"exit_code: {exit_code_desc}\n"
        f"verify_script: {verify_script}\n"
        f"{truncated_note}"
        "---\n"
    )
    log_path.write_text(f"{header}{body}\n" if body and not body.endswith("\n") else f"{header}{body}", encoding="utf-8")
    return log_path


def run_verify_step(ctx: CommandContext) -> int:
    """verify-step サブコマンドの処理。"""
    args = ctx.args
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    spec_path = ctx.spec_path
    verify_script = ctx.verify_script
    git_guard = ctx.git_guard
    dispatcher = ctx.dispatcher
    verifier = ctx.verifier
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
    args.checkpoint = rev_proc.stdout.strip()
    team_ctx, ctx_err = _resolve_cli_team_context(
        work_dir,
        ref=args.checkpoint or "HEAD",
        explicit_plan=args.plan,
    )
    if ctx_err != 0:
        return ctx_err
    effective_plan_path = team_ctx.plan_path if team_ctx else plan_path
    effective_verify_script = (
        args.verify_script
        if args.verify_script is not None
        else (
            (work_dir / team_ctx.verify_script)
            if (team_ctx is not None and team_ctx.verify_script)
            else verify_script
        )
    )
    metrics = MetricsLog(
        repo_dir=work_dir,
        plan_path=effective_plan_path,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    start_time = time.time()
    phase = metrics.get_current_phase()
    tasks = dispatcher.parse_plan(effective_plan_path)
    target = next((t for t in tasks if t.task_id == args.task_id), None)
    if not target:
        print(f"ERROR: Task {args.task_id} not found in {effective_plan_path}", file=sys.stderr)
        return 1

    try:
        verify_timeout, verify_timeout_source = resolve_verify_timeout(args.timeout, effective_verify_script)
        red_first_mode = resolve_red_first_mode(effective_verify_script)
    except ValueError as timeout_err:
        print(f"CONFIG ERROR: {timeout_err}", file=sys.stderr)
        return 2

    fail_counts = metrics.count_task_failures_since_reset(
        args.task_id,
        phase=phase,
        team_id=team_ctx.team_id if team_ctx else None,
    )
    if fail_counts["total"] >= 2:
        print(
            _format_inv4_fail_fast_message(args.task_id, args.checkpoint, fail_counts),
            file=sys.stderr,
        )
        attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
        metrics.record_event(
            "verify_step",
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            result="FAIL_FAST_STOPPED",
            exit_code=1,
            duration_sec=round(time.time() - start_time, 2),
            attempt=attempt,
            phase=phase,
        )
        return 1

    original_plan_content = effective_plan_path.read_text(encoding="utf-8")
    # 検証対象の最終ツリーに PLAN.md の完了反映を含める
    dispatcher.mark_task_status(effective_plan_path, target, status="completed")

    if not git_guard.check_protected_files_untouched(args.checkpoint):
        effective_plan_path.write_text(original_plan_content, encoding="utf-8")
        print(f"CIRCUIT BREAKER: Protected file modified since {args.checkpoint}", file=sys.stderr)
        attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
        metrics.record_event(
            "verify_step",
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            result="CIRCUIT_BREAKER",
            exit_code=10,
            duration_sec=round(time.time() - start_time, 2),
            attempt=attempt,
            phase=phase,
        )
        return 10

    if team_ctx is not None:
        boundary_res = BoundaryGuard(
            repo_dir=work_dir,
            owns_patterns=team_ctx.owns_patterns,
            base_checkpoint=args.checkpoint,
        ).inspect_changes()
        if not boundary_res.allowed:
            effective_plan_path.write_text(original_plan_content, encoding="utf-8")
            print(
                f"BOUNDARY VIOLATION: Unauthorized modifications outside team '{team_ctx.team_id}' owns: "
                f"{boundary_res.violations}",
                file=sys.stderr,
            )
            attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
            metrics.record_event(
                "verify_step",
                task_id=args.task_id,
                checkpoint=args.checkpoint,
                result="BOUNDARY_VIOLATION",
                exit_code=11,
                duration_sec=round(time.time() - start_time, 2),
                attempt=attempt,
                phase=phase,
            )
            return 11

    red_first_payload: dict[str, Any] | None = None
    if red_first_mode != "off":
        if is_red_first_task(target.title) and not is_refactor_task(target.title):
            try:
                target_test_files = find_changed_test_files(work_dir, args.checkpoint)
            except RuntimeError as rf_err:
                effective_plan_path.write_text(original_plan_content, encoding="utf-8")
                print(f"RED_FIRST_ERROR: {rf_err}", file=sys.stderr)
                return 2
            if not target_test_files:
                rf_result = "NO_TEST_CHANGES"
                rf_runner = "clone"
                rf_file_results: list[dict[str, Any]] = []
            else:
                rf_check = verify_red_first_tests(
                    work_dir,
                    args.checkpoint,
                    target_test_files,
                    timeout_sec=RED_FIRST_FILE_TIMEOUT_SEC,
                )
                rf_result = str(rf_check["result"])
                rf_runner = str(rf_check.get("runner", "clone"))
                rf_file_results = list(rf_check["file_results"])
            red_first_payload = {
                "mode": red_first_mode,
                "runner": rf_runner,
                "result": rf_result,
                "test_files": target_test_files,
                "file_results": rf_file_results,
            }
            rf_attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
            metrics.record_event(
                "red_first",
                task_id=args.task_id,
                checkpoint=args.checkpoint,
                mode=red_first_mode,
                runner=rf_runner,
                result=rf_result,
                test_files=target_test_files,
                file_results=rf_file_results,
                attempt=rf_attempt,
                phase=phase,
            )
            if rf_result != "CONFIRMED":
                rf_summary = (
                    ", ".join(
                        f"{r['file']}={r['result']}(checkpoint={r['reason']}, current={r.get('current_result', 'SKIPPED')}:{r.get('current_reason', 'SKIPPED')})"
                        for r in rf_file_results
                    )
                    if rf_file_results
                    else "no changed test files"
                )
                if red_first_mode == "warn":
                    print(
                        f"RED_FIRST_WARNING: result={rf_result} files={target_test_files} ({rf_summary})",
                        file=sys.stderr,
                    )
                elif red_first_mode == "enforce":
                    effective_plan_path.write_text(original_plan_content, encoding="utf-8")
                    print(
                        f"RED_FIRST_NOT_CONFIRMED: result={rf_result} files={target_test_files} ({rf_summary})",
                        file=sys.stderr,
                    )
                    duration_sec = round(time.time() - start_time, 2)
                    attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
                    metrics.record_event(
                        "verify_step",
                        task_id=args.task_id,
                        checkpoint=args.checkpoint,
                        result="RED_FIRST_NOT_CONFIRMED",
                        exit_code=1,
                        duration_sec=duration_sec,
                        attempt=attempt,
                        phase=phase,
                    )
                    return 1
        else:
            red_first_payload = {
                "mode": red_first_mode,
                "result": "SKIPPED",
                "test_files": [],
                "file_results": [],
            }

    refactor_payload: dict[str, Any] | None = None
    if is_refactor_task(target.title):
        try:
            plan_rel_path = effective_plan_path.resolve().relative_to(work_dir.resolve()).as_posix()
        except ValueError:
            plan_rel_path = "PLAN.md"
        try:
            refactor_payload = run_refactor_check(
                work_dir,
                args.checkpoint,
                target.title,
                plan_rel_path=plan_rel_path,
            )
        except RuntimeError as rc_err:
            effective_plan_path.write_text(original_plan_content, encoding="utf-8")
            print(f"REFACTOR_CHECK_ERROR: {rc_err}", file=sys.stderr)
            return 2
        rc_attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
        metrics.record_event(
            "refactor_check",
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            result=refactor_payload["result"],
            violations=refactor_payload["violations"],
            counts=refactor_payload["counts"],
            attempt=rc_attempt,
            phase=phase,
        )
        if refactor_payload["result"] != "PRESERVED":
            effective_plan_path.write_text(original_plan_content, encoding="utf-8")
            violation_summary = ", ".join(
                f"{v['file']}={v['kind']}" for v in refactor_payload["violations"]
            )
            print(f"REFACTOR_CHECK_FAILED: {violation_summary}", file=sys.stderr)
            duration_sec = round(time.time() - start_time, 2)
            attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
            metrics.record_event(
                "verify_step",
                task_id=args.task_id,
                checkpoint=args.checkpoint,
                result="REFACTOR_CHECK_FAILED",
                exit_code=1,
                duration_sec=duration_sec,
                attempt=attempt,
                phase=phase,
            )
            return 1

    verify_started_at = time.time()
    code, out = verifier.run_verification(
        effective_verify_script,
        timeout_sec=verify_timeout,
        cwd=work_dir,
        timeout_source=verify_timeout_source,
    )
    verify_finished_at = time.time()
    duration_sec = round(verify_finished_at - start_time, 2)
    attempt = metrics.count_verify_attempts(args.task_id, args.checkpoint, phase=phase) + 1
    verify_script_label = _format_verify_script_label(work_dir, effective_verify_script)
    try:
        verify_log_path = _write_verify_attempt_log(
            evidence_dir=evidence_store.evidence_dir,
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            started_at=verify_started_at,
            finished_at=verify_finished_at,
            exit_code=code,
            verify_script=verify_script_label,
            output=out,
        )
        verify_log_notice = f"VERIFY_LOG: {verify_log_path}"
    except Exception as log_err:  # noqa: BLE001
        verify_log_notice = f"VERIFY_LOG_WARNING: Failed to write verification log: {log_err}"
    if code != 0:
        effective_plan_path.write_text(original_plan_content, encoding="utf-8")
        print(f"VERIFICATION FAILED (Exit {code}):\n{out}", file=sys.stderr)
        print(verify_log_notice, file=sys.stderr)
        metrics.record_event(
            "verify_step",
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            result="FAILED",
            exit_code=code,
            duration_sec=duration_sec,
            attempt=attempt,
            phase=phase,
        )
        return code
    if team_ctx is not None:
        post_boundary_res = BoundaryGuard(
            repo_dir=work_dir,
            owns_patterns=team_ctx.owns_patterns,
            base_checkpoint=args.checkpoint,
        ).inspect_changes()
        if not post_boundary_res.allowed:
            effective_plan_path.write_text(original_plan_content, encoding="utf-8")
            evidence_store.clear_evidence(task_id=args.task_id)
            violated_list = "\n".join(f"  - {f}" for f in post_boundary_res.violations)
            print(
                f"BOUNDARY VIOLATION: Unauthorized modifications outside team '{team_ctx.team_id}' owns "
                f"detected after verification:\n{violated_list}\n"
                "検証で生成されたファイルなら .gitignore に追加してください。",
                file=sys.stderr,
            )
            print(verify_log_notice, file=sys.stderr)
            metrics.record_event(
                "verify_step",
                task_id=args.task_id,
                checkpoint=args.checkpoint,
                result="BOUNDARY_VIOLATION",
                exit_code=1,
                duration_sec=duration_sec,
                attempt=attempt,
                phase=phase,
            )
            return 1
    tree_sha = git_guard.get_working_tree_sha()
    secret_files = git_guard.find_secret_files_in_tree(args.checkpoint, tree_sha)
    if secret_files:
        effective_plan_path.write_text(original_plan_content, encoding="utf-8")
        print(
            f"SECRET_FILE_IN_COMMIT: {', '.join(secret_files)} — remove or add to .gitignore before verifying.",
            file=sys.stderr,
        )
        print(verify_log_notice, file=sys.stderr)
        metrics.record_event(
            "verify_step",
            task_id=args.task_id,
            checkpoint=args.checkpoint,
            result="FAILED",
            exit_code=1,
            duration_sec=duration_sec,
            attempt=attempt,
            phase=phase,
        )
        return 1
    spec_sha = git_guard.get_spec_sha(spec_path)
    out_lines = [line.strip() for line in out.strip().splitlines() if line.strip()]
    resolved_script = effective_verify_script.resolve()
    verify_script_sha256 = (
        hashlib.sha256(resolved_script.read_bytes()).hexdigest()
        if resolved_script.is_file()
        else ""
    )
    evidence = evidence_store.issue_evidence(
        task_id=args.task_id,
        checkpoint=args.checkpoint,
        tree_sha=tree_sha,
        spec_sha=spec_sha,
        details={
            "verification": {
                "exit_code": code,
                "output_summary": out_lines[-10:] if out_lines else [],
                "verify_script": verify_script_label,
                "verify_script_sha256": verify_script_sha256,
            }
        },
        red_first=red_first_payload,
        refactor=refactor_payload,
    )
    metrics.record_event(
        "verify_step",
        task_id=args.task_id,
        checkpoint=args.checkpoint,
        result="PASSED",
        exit_code=0,
        duration_sec=duration_sec,
        attempt=attempt,
        phase=phase,
    )
    print(f"VERIFICATION PASSED (Evidence Token: {evidence['token']})")
    print(verify_log_notice, file=sys.stderr)
    return 0
