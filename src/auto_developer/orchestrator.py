from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from auto_developer.boundary import BoundaryGuard
from auto_developer.bundler import EvidenceBundler
from auto_developer.dispatcher import TaskDispatcher
from auto_developer.evidence import EvidenceStore
from auto_developer.guard import GitGuard
from auto_developer.manifest import (
    ManifestValidationError,
    build_team_profile_payload,
    check_team_declared_models,
    resolve_team_context,
)
from auto_developer.models import JobState, Task
from auto_developer.reporter import MorningReporter
from auto_developer.runner import MockRunnerAdapter, RunnerAdapter
from auto_developer.verifier import DeterministicVerifier, resolve_verify_timeout


class NightlyOrchestrator:
    """自律稼働パイプラインの親オーケストレーター。"""

    def __init__(
        self,
        repo_dir: Path | None = None,
        plan_path: Path | None = None,
        spec_path: Path | None = None,
        verify_script: Path | None = None,
        report_path: Path | None = None,
        state_path: Path | None = None,
        runner_adapter: RunnerAdapter | None = None,
        dry_run: bool = False,
        timeout_sec: int | None = None,
        timeout_source: str | None = None,
        resume: bool = False,
        team_id: str | None = None,
        owns_patterns: list[str] | None = None,
        maker_model: str | None = None,
        checker_model: str | None = None,
        allow_same_model_override: bool = False,
        auditor_runner: Any | None = None,
        auditor_model: str | None = None,
        auditor_cmd_template: str | None = None,
        fallback_models: list[str] | None = None,
        enable_audit_stage: bool = False,
        audit_baseline_commit: str | None = None,
        audit_paths: list[str] | None = None,
        audit_max_diff_bytes: int = 200_000,
        maker_family: str | None = None,
        checker_family: str | None = None,
        auditor_family: str | None = None,
    ) -> None:
        self.repo_dir = repo_dir or Path.cwd()
        self.plan_path = plan_path or (self.repo_dir / "PLAN.md")
        self.spec_path = spec_path or (self.repo_dir / "SPEC.md")
        self.verify_script = verify_script or (self.repo_dir / "scripts" / "verify_local.sh")
        self.report_path = report_path or (self.repo_dir / "NIGHTLY_REPORT.md")
        self.state_path = state_path or (self.repo_dir / ".dev" / "job_state.json")
        self.runner_adapter = runner_adapter or MockRunnerAdapter()
        self.dry_run = dry_run
        if timeout_sec is None:
            resolved_timeout, resolved_source = resolve_verify_timeout(None, self.verify_script)
            self.timeout_sec = resolved_timeout
            self.timeout_source = timeout_source or resolved_source
        else:
            self.timeout_sec = timeout_sec
            self.timeout_source = timeout_source or f"configured ({timeout_sec}s)"
        self.resume = resume
        self.team_id = team_id
        self.owns_patterns = owns_patterns
        self._explicit_plan_path = plan_path
        self._explicit_team_id = team_id
        self._explicit_owns_patterns = owns_patterns
        self._explicit_verify_script = verify_script
        self._explicit_timeout_sec = timeout_sec
        self._explicit_timeout_source = timeout_source
        self._team_profile: dict[str, Any] | None = None
        self._team_review_docs: list[tuple[str, str]] = []
        self.maker_model = maker_model
        self.checker_model = checker_model
        self.maker_family = maker_family
        self.checker_family = checker_family
        self.auditor_family = auditor_family
        self.allow_same_model_override = allow_same_model_override
        self.auditor_runner = auditor_runner
        self.auditor_model = auditor_model
        self.auditor_cmd_template = auditor_cmd_template
        self.fallback_models = list(fallback_models or [])
        self.enable_audit_stage = enable_audit_stage
        if audit_max_diff_bytes <= 0:
            raise ValueError("audit_max_diff_bytes must be a positive integer")
        self.audit_baseline_commit = audit_baseline_commit
        self.audit_paths: list[str] | None = list(audit_paths) if audit_paths is not None else None
        self.audit_max_diff_bytes: int = audit_max_diff_bytes

        self.git_guard = GitGuard(repo_dir=self.repo_dir)
        self.dispatcher = TaskDispatcher()
        self.verifier = DeterministicVerifier()
        self.reporter = MorningReporter(repo_dir=self.repo_dir)
        self.evidence_store = EvidenceStore(repo_dir=self.repo_dir)

    def _metrics(self) -> Any:
        from auto_developer.metrics import MetricsLog

        return MetricsLog(repo_dir=self.repo_dir, plan_path=self.plan_path, team_id=self.team_id)

    def _record_event(self, event: str, **kwargs: Any) -> None:
        try:
            self._metrics().record_event(event, **kwargs)
        except Exception as e:  # noqa: BLE001
            print(f"METRICS_WARNING: Failed to record metrics event '{event}': {e}", file=sys.stderr)

    def _resolve_model_families(self) -> tuple[str, str, str, str, str, str]:
        m_model = self.maker_model or ""
        c_model = self.checker_model or ""
        m_fam, m_src = ("unknown", "inferred")
        c_fam, c_src = ("unknown", "inferred")
        if m_model or c_model:
            try:
                from auto_developer.audit import resolve_model_family_safe

                if m_model:
                    m_fam, m_src, _ = resolve_model_family_safe(m_model, self.maker_family)
                if c_model:
                    c_fam, c_src, _ = resolve_model_family_safe(c_model, self.checker_family)
            except Exception as e:  # noqa: BLE001
                print(f"METRICS_WARNING: Failed to resolve model families: {e}", file=sys.stderr)
        return m_model, m_fam, m_src, c_model, c_fam, c_src

    def _run_and_record_verification(self, task_id: str, checkpoint: str, attempt: int) -> tuple[int, str]:
        t0 = time.time()
        code, out = self._run_verification_with_boundary(checkpoint)
        dur = round(time.time() - t0, 2)
        if code == 0:
            verify_result = "PASSED"
        elif "BOUNDARY VIOLATION after verification:" in out:
            verify_result = "BOUNDARY_VIOLATION"
        else:
            verify_result = "FAILED"
        self._record_event(
            "verify_step",
            task_id=task_id,
            checkpoint=checkpoint,
            result=verify_result,
            exit_code=code,
            duration_sec=dur,
            attempt=attempt,
        )
        return code, out

    def run(self) -> int:
        try:
            team_ctx = resolve_team_context(
                repo_dir=self.repo_dir,
                ref="HEAD",
                explicit_team_id=self._explicit_team_id,
                explicit_owns=self._explicit_owns_patterns,
                explicit_plan=self._explicit_plan_path,
                allow_explicit_without_manifest=True,
            )
        except ManifestValidationError as err:
            print(f"TEAMS_CONFIG_ERROR: {err}", file=sys.stderr)
            return 2
        self._team_profile = None
        self._team_review_docs = []
        if team_ctx is not None:
            self.team_id = team_ctx.team_id or None
            self.plan_path = team_ctx.plan_path
            self.owns_patterns = team_ctx.owns_patterns or None
            if self._explicit_verify_script is None and team_ctx.verify_script:
                self.verify_script = self.repo_dir / team_ctx.verify_script
                if self._explicit_timeout_sec is None:
                    try:
                        resolved_timeout, resolved_source = resolve_verify_timeout(
                            None, self.verify_script
                        )
                    except ValueError as timeout_err:
                        print(f"CONFIG ERROR: {timeout_err}", file=sys.stderr)
                        return 2
                    self.timeout_sec = resolved_timeout
                    self.timeout_source = self._explicit_timeout_source or resolved_source
            mismatch_msg = check_team_declared_models(
                team_ctx,
                maker_model=self.maker_model or "",
                checker_model=self.checker_model or "",
                source_label="run",
            )
            if mismatch_msg is not None:
                print(mismatch_msg, file=sys.stderr)
                return 4
            try:
                self._team_profile, doc_copies = build_team_profile_payload(self.repo_dir, team_ctx)
                self._team_review_docs = [
                    (doc_rel, doc_bytes.decode("utf-8", errors="replace"))
                    for doc_rel, doc_bytes in doc_copies
                ]
            except ManifestValidationError as profile_err:
                print(f"TEAM_PROFILE_ERROR: {profile_err}", file=sys.stderr)
                return 2

        from auto_developer.audit import resolve_model_family, verify_model_independence

        for fam_label, fam_model, fam_val in (
            ("maker_family", self.maker_model, self.maker_family),
            ("checker_family", self.checker_model, self.checker_family),
            ("auditor_family", self.auditor_model, self.auditor_family),
        ):
            if fam_val is not None:
                try:
                    resolve_model_family(fam_model or "", fam_val)
                except ValueError as err:
                    print(f"PRE-FLIGHT MODEL POLICY ERROR ({fam_label}): {err}", file=sys.stderr)
                    return 2

        if self.maker_model and self.checker_model:
            ok, reason = verify_model_independence(
                self.maker_model,
                self.checker_model,
                self.allow_same_model_override,
                maker_family=self.maker_family,
                auditor_family=self.checker_family,
            )
            if not ok:
                print(f"PRE-FLIGHT MODEL POLICY ERROR: {reason}", file=sys.stderr)
                return 2

        if self.enable_audit_stage:
            from auto_developer.runner import MockRunnerAdapter

            if (
                not self.auditor_runner
                and not self.auditor_cmd_template
                and not isinstance(self.runner_adapter, MockRunnerAdapter)
            ):
                print(
                    "PRE-FLIGHT CONFIG ERROR: In production mode with independent audit enabled, auditor_cmd_template must be provided.",
                    file=sys.stderr,
                )
                return 2

            if self.maker_model and self.auditor_model:
                ok, reason = verify_model_independence(
                    self.maker_model,
                    self.auditor_model,
                    self.allow_same_model_override,
                    maker_family=self.maker_family,
                    auditor_family=self.auditor_family,
                )
                if not ok:
                    print(f"PRE-FLIGHT AUDIT POLICY ERROR: {reason}", file=sys.stderr)
                    return 2

        if not self.plan_path.exists():
            print(f"PRE-FLIGHT ERROR: Plan file not found: {self.plan_path}", file=sys.stderr)
            return 2

        # 0. プロセス排他ロック (同一ワークスペースでの二重起動防止)
        import fcntl
        import os

        lock_file = self.repo_dir / ".dev" / "auto_developer.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(lock_file, "a+") as lock_fd:
                try:
                    fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    lock_fd.seek(0)
                    lock_fd.truncate()
                    lock_fd.write(str(os.getpid()))
                    lock_fd.flush()
                except (BlockingIOError, OSError):
                    print(
                        f"CONCURRENCY ERROR: Another auto-dev process is currently executing in {self.repo_dir}.\n"
                        f"Acquisition of exclusive lock {lock_file} failed. Exiting to prevent concurrent state corruption.",
                        file=sys.stderr,
                    )
                    return 2

                try:
                    return self._run_loop()
                finally:
                    try:
                        lock_fd.seek(0)
                        lock_fd.truncate()
                        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
        except OSError as e:
            print(f"LOCK ERROR: Could not open lock file {lock_file}: {e}", file=sys.stderr)
            return 2

    def _record_gate7_review(
        self,
        *,
        task_id: str,
        evidence: dict[str, Any],
        decision: str,
        checker_output_text: str,
        diff_bytes: bytes,
        spec_text: str,
        reason: str,
    ) -> dict[str, Any]:
        """GATE-7: Checker 起動時の入出力3ファイルを GATE-5 と同じ形式で Evidence 保存先へ記録する。"""
        with tempfile.TemporaryDirectory() as review_tmp:
            tmp_dir = Path(review_tmp)
            out_p = tmp_dir / "checker_output.txt"
            diff_p = tmp_dir / "diff.patch"
            spec_p = tmp_dir / "spec_excerpt.md"
            out_p.write_text(checker_output_text, encoding="utf-8")
            diff_p.write_bytes(diff_bytes)
            spec_p.write_text(spec_text, encoding="utf-8")
            c_fam_rec, c_src_rec = ("unknown", "inferred")
            m_fam_rec, m_src_rec = ("unknown", "inferred")
            if self.checker_model or self.maker_model:
                from auto_developer.audit import resolve_model_family

                if self.checker_model:
                    c_fam_rec, c_src_rec = resolve_model_family(self.checker_model, self.checker_family)
                if self.maker_model:
                    m_fam_rec, m_src_rec = resolve_model_family(self.maker_model, self.maker_family)
            return self.evidence_store.record_review(
                task_id=task_id,
                evidence=evidence,
                decision=decision,
                checker_output_path=out_p,
                diff_path=diff_p,
                spec_path=spec_p,
                maker_model=self.maker_model or "",
                maker_family=m_fam_rec,
                maker_family_source=m_src_rec,
                checker_model=self.checker_model or "",
                checker_family=c_fam_rec,
                checker_family_source=c_src_rec,
                reason=reason,
                team_profile=self._team_profile,
            )

    def _save_rejected_gate7_review(
        self,
        *,
        job_id: str,
        task_id: str,
        decision: str,
        checker_output_text: str,
        diff_bytes: bytes,
        spec_text: str,
        reason: str,
    ) -> None:
        """GATE-7: 不承認時の査読入出力3ファイルと GATE-5 形式の記録を上書きせず保存する（失敗・隔離結果を変えない）。"""
        import hashlib

        try:
            base_dir = self.evidence_store.evidence_dir / "reviews" / "rejected" / job_id / f"task_{task_id}"
            idx = 1
            while (base_dir / f"attempt_{idx}").exists():
                idx += 1
            attempt_dir = base_dir / f"attempt_{idx}"
            attempt_dir.mkdir(parents=True, exist_ok=False)

            out_p = attempt_dir / "checker_output.txt"
            diff_p = attempt_dir / "diff.patch"
            spec_p = attempt_dir / "spec_excerpt.md"
            out_p.write_text(checker_output_text, encoding="utf-8")
            diff_p.write_bytes(diff_bytes)
            spec_p.write_text(spec_text, encoding="utf-8")

            c_fam, c_src = ("unknown", "inferred")
            m_fam, m_src = ("unknown", "inferred")
            if self.checker_model or self.maker_model:
                from auto_developer.audit import resolve_model_family

                if self.checker_model:
                    c_fam, c_src = resolve_model_family(self.checker_model, self.checker_family)
                if self.maker_model:
                    m_fam, m_src = resolve_model_family(self.maker_model, self.maker_family)

            record = {
                "task_id": str(task_id),
                "evidence_token": "",
                "decision": decision,
                "checker_output_path": str(out_p),
                "checker_output_sha256": hashlib.sha256(out_p.read_bytes()).hexdigest(),
                "diff_path": str(diff_p),
                "diff_sha256": hashlib.sha256(diff_p.read_bytes()).hexdigest(),
                "spec_path": str(spec_p),
                "spec_sha256": hashlib.sha256(spec_p.read_bytes()).hexdigest(),
                "maker_model": self.maker_model or "",
                "maker_family": m_fam,
                "maker_family_source": m_src,
                "checker_model": self.checker_model or "",
                "checker_family": c_fam,
                "checker_family_source": c_src,
                "reason": reason,
                "recorded_at": time.time(),
            }
            if self._team_profile is not None:
                record["team_profile"] = self._team_profile
            (attempt_dir / "review.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:  # noqa: BLE001
            print(f"Warning: Failed to save rejected review artifacts: {e}", file=sys.stderr)

    def _run_loop(self) -> int:

        # 1. JobState の初期化または再開
        if self.resume and self.state_path.exists():
            job_state = JobState.load(self.state_path)
            if job_state.status == "COMPLETED":
                print("RESUME INFO: Job is already COMPLETED. Nothing to resume.")
                return 0
            if job_state.status == "FAILED":
                print(
                    f"RESUME ERROR: Job {job_state.job_id} previously ended with FAILED status. "
                    "Quarantined task must be inspected/resolved before starting a new run.",
                    file=sys.stderr,
                )
                return 2
            if not job_state.can_resume():
                print(
                    f"RESUME ERROR: Job {job_state.job_id} is in status '{job_state.status}' and cannot be resumed.",
                    file=sys.stderr,
                )
                return 2

            print(f"Resuming job {job_state.job_id} from phase {job_state.current_phase}")
            # HEAD 照合: 現在の作業ツリーの親コミット (HEAD) が保存された checkpoint_hash と一致するか
            current_head = self.git_guard.get_current_checkpoint()
            if job_state.checkpoint_hash and current_head != job_state.checkpoint_hash:
                print(
                    f"RESUME ERROR: Current git HEAD ({current_head}) does not match job checkpoint ({job_state.checkpoint_hash}).\n"
                    "Manual commits or branch changes detected. Refusing destructive rollback.",
                    file=sys.stderr,
                )
                return 2

            # クラッシュ時の残骸作業ツリーがあれば隔離退避してクリーン復元
            if job_state.checkpoint_hash and not self.dry_run:
                from auto_developer.guard import QuarantineObjectError

                print(f"Resetting uncommitted work back to checkpoint {job_state.checkpoint_hash} for safe resume...")
                try:
                    self.git_guard.quarantine_and_restore(
                        job_state.checkpoint_hash,
                        task_id=job_state.current_task_id or "interrupted",
                        job_id=job_state.job_id,
                        team_id=self.team_id or "",
                    )
                except QuarantineObjectError as exc:
                    print(f"QUARANTINE ERROR: {exc}", file=sys.stderr)
                    return 1
                if not job_state.base_branch:
                    job_state.base_branch = self.git_guard.get_current_branch()
        else:
            resolved_team_job_id: str | None = None
            if self.team_id:
                from auto_developer.multi_team import resolve_active_team_job_id

                resolved_team_job_id = resolve_active_team_job_id(self.repo_dir, team_id=self.team_id)
            job_id = resolved_team_job_id or f"job-{int(time.time())}"
            current_branch = self.git_guard.get_current_branch()
            job_state = JobState(job_id=job_id, status="RUNNING", base_branch=current_branch)
            if not self.dry_run:
                job_state.save(self.state_path)

        # 2. クリーンツリー事前検証
        if not self.dry_run:
            try:
                self.git_guard.assert_clean_working_tree()
            except RuntimeError as e:
                print(f"PRE-FLIGHT ERROR: {e}", file=sys.stderr)
                return 2

        initial_checkpoint = self.git_guard.get_current_checkpoint()
        tasks = self.dispatcher.parse_plan(self.plan_path)
        total_tasks = len(tasks)
        succeeded_tasks = job_state.completed_tasks

        print(f"=== Starting Autonomous Orchestrator (Job: {job_state.job_id}, Total Tasks: {total_tasks}, Dry-Run: {self.dry_run}) ===")

        try:
            return self._execute_tasks_and_finalize(
                job_state=job_state,
                initial_checkpoint=initial_checkpoint,
                tasks=tasks,
                total_tasks=total_tasks,
                succeeded_tasks=succeeded_tasks,
            )
        except Exception as exc:
            if not self.dry_run:
                try:
                    current_head = self.git_guard.get_current_checkpoint()
                except Exception:  # noqa: BLE001
                    current_head = initial_checkpoint
                self._write_report_then_create_bundle(
                    job_id=job_state.job_id,
                    summary_data={
                        "status": "FAILED (EXCEPTION)",
                        "total_tasks": total_tasks,
                        "succeeded_count": len(succeeded_tasks),
                        "quarantined_count": 1 if job_state.quarantined_task else 0,
                        "remaining_count": max(0, total_tasks - len(succeeded_tasks)),
                        "checkpoint": current_head,
                        "initial_checkpoint": initial_checkpoint,
                        "completed_tasks": succeeded_tasks,
                        "quarantined_task": job_state.quarantined_task,
                        "executive_summary": f"予期しない例外により実行が中断されました: {type(exc).__name__}: {exc}",
                    },
                    failure_context="after unexpected exception",
                )
            raise

    def _execute_tasks_and_finalize(
        self,
        *,
        job_state: JobState,
        initial_checkpoint: str,
        tasks: list[Task],
        total_tasks: int,
        succeeded_tasks: list[dict[str, Any]],
    ) -> int:
        while True:
            task = self.dispatcher.get_next_pending_task(tasks)
            if not task:
                print("All pending tasks completed!")
                break

            print(f"\n▶ Processing Task [{task.task_id}]: {task.title}")

            if self.dry_run:
                succeeded_tasks.append(
                    {"task_id": task.task_id, "title": task.title, "commit": "simulated_hash", "verifier": "dry-run"}
                )
                tasks = [
                    Task(t.task_id, t.title, t.line_number, True if t.task_id == task.task_id else t.is_completed, t.is_failed)
                    for t in tasks
                ]
                continue

            checkpoint = self.git_guard.get_current_checkpoint()
            job_state.current_task_id = task.task_id
            job_state.checkpoint_hash = checkpoint
            job_state.transition_phase("MAKER", attempt=1)
            job_state.save(self.state_path)

            # タスクごとの試行単位履歴
            task_attempts: list[dict[str, Any]] = []
            attempt_1_log: str = ""
            attempt_2_log: str = ""

            # Phase A: Maker 実装呼び出し
            print(f"  [Phase A: Maker] Running Maker for task {task.task_id}...")

            # 教訓の自動検索・注入 (FFF.4 / Level 7 Rule 10)
            from auto_developer.audit import LessonInjector

            injector = LessonInjector(repo_dir=self.repo_dir)
            matching_lessons = injector.find_relevant_lessons(task.title)
            lessons_injection = injector.format_injection(matching_lessons)
            if matching_lessons:
                print(
                    f"  [Level 7: Rule 10] Injected {len(matching_lessons)} relevant lessons from LESSONS.md into Maker context"
                )

            self._record_event(
                "task_start",
                task_id=task.task_id,
                checkpoint=checkpoint,
                attempt=1,
            )
            maker_code, maker_out = self.runner_adapter.run_maker(
                task,
                context={
                    "attempt": 1,
                    "lessons": lessons_injection,
                    "lesson_entries": [e.title for e in matching_lessons],
                },
            )
            if maker_code != 0:
                print(f"  Maker failed with exit {maker_code}:\n{maker_out}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "MAKER_CRASH",
                    maker_out,
                    attempt_1_log=maker_out,
                    attempts=[{"attempt": 1, "phase": "MAKER", "exit_code": maker_code, "output_summary": maker_out.splitlines()[-5:]}],
                )

            # Phase A-2: 差分存在検査 (No-Op Reject)
            if not self.git_guard.has_changes_since(checkpoint):
                print(f"  REJECT: Maker completed with exit 0 but produced no modifications for task {task.task_id}!", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "MAKER_NO_DIFF",
                    "Maker completed with exit 0 but produced no changes (diff or new files)",
                    attempt_1_log=maker_out,
                )

            # Phase B: 不変条件検査 (Circuit Breaker)
            allow_immunity = str(task.task_id).startswith("AUD-")
            if not self.git_guard.check_protected_files_untouched(
                checkpoint, allow_immunity_additions=allow_immunity
            ):
                violated_files = self.git_guard.get_modified_protected_files(
                    checkpoint, allow_immunity_additions=allow_immunity
                )
                reason_msg = (
                    f"Protected file modification detected: {', '.join(violated_files)}"
                    if violated_files
                    else "Protected file modification detected"
                )
                print(f"  CIRCUIT BREAKER: Protected file modified in task {task.task_id}!", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "PROTECTED_FILES",
                    reason_msg,
                    attempt_1_log=maker_out,
                )

            # Phase B-2: チーム領域（Boundary）検査
            violations = self._check_boundary(checkpoint)
            if violations:
                print(f"  BOUNDARY VIOLATION: Unauthorized modifications outside team owns: {violations}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "BOUNDARY_VIOLATION",
                    f"Unauthorized modifications outside team owns: {violations}",
                    attempt_1_log=maker_out,
                )

            # Phase B-3: AUDタスクの解決と免疫テスト自動昇格 (EEE.3)
            red_green_proof = None
            if str(task.task_id).startswith("AUD-"):
                from auto_developer.audit import AuditResolutionManager

                res_mgr = AuditResolutionManager(repo_dir=self.repo_dir)
                res = res_mgr.resolve_task(str(task.task_id))
                if not res.get("success"):
                    print(f"  AUDIT RESOLUTION ERROR: {res.get('reason')}", file=sys.stderr)
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "AUDIT_RESOLUTION_FAILED",
                        str(res.get("reason")),
                        attempt_1_log=maker_out,
                    )
                red_green_proof = res.get("proof")

            # 確定対象のツリーを検証前に反映（PLAN.md のタスク状態を completed に更新）
            self.dispatcher.mark_task_status(self.plan_path, task, status="completed")

            # Phase C: 決定論的検証 & 再試行 (Verification Gate)
            print(f"  [Phase C: Verifier] Running {self.verify_script}...")
            code, out = self._run_and_record_verification(task.task_id, checkpoint, attempt=1)
            last_out_lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
            task_attempts.append({
                "attempt": 1,
                "phase": "VERIFY",
                "exit_code": code,
                "output_summary": last_out_lines[-10:] if last_out_lines else [],
            })
            attempt_1_log = f"Maker (Attempt 1) exit {maker_code}\n{maker_out}\n\nVerifier (Attempt 1) exit {code}\n{out}"

            if code != 0:
                print(f"  Verification failed on attempt 1 (Exit {code}). Attempting 1 retry with Maker...", file=sys.stderr)
                job_state.transition_phase("MAKER", attempt=2)
                job_state.save(self.state_path)

                # Attempt 2: Maker retry with verification failure output
                self._record_event(
                    "task_start",
                    task_id=task.task_id,
                    checkpoint=checkpoint,
                    attempt=2,
                )
                maker_code2, maker_out2 = self.runner_adapter.run_maker(
                    task,
                    context={
                        "attempt": 2,
                        "prev_error": out,
                        "lessons": lessons_injection,
                        "lesson_entries": [e.title for e in matching_lessons],
                    },
                )
                if maker_code2 != 0:
                    task_attempts.append({
                        "attempt": 2,
                        "phase": "MAKER",
                        "exit_code": maker_code2,
                        "output_summary": maker_out2.splitlines()[-5:],
                    })
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "MAKER_CRASH",
                        maker_out2,
                        attempt_1_log=attempt_1_log,
                        attempt_2_log=maker_out2,
                        attempts=task_attempts,
                    )

                if not self.git_guard.has_changes_since(checkpoint):
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "MAKER_NO_DIFF",
                        "Maker retry produced no changes",
                        attempt_1_log=attempt_1_log,
                        attempt_2_log=maker_out2,
                        attempts=task_attempts,
                    )

                if not self.git_guard.check_protected_files_untouched(checkpoint):
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "INVARIANT_BREACH",
                        "Protected file modified on retry",
                        attempt_1_log=attempt_1_log,
                        attempt_2_log=maker_out2,
                        attempts=task_attempts,
                    )

                violations2 = self._check_boundary(checkpoint)
                if violations2:
                    print(f"  BOUNDARY VIOLATION on retry: {violations2}", file=sys.stderr)
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "BOUNDARY_VIOLATION",
                        f"Unauthorized modifications outside team owns on retry: {violations2}",
                        attempt_1_log=attempt_1_log,
                        attempt_2_log=maker_out2,
                        attempts=task_attempts,
                    )

                self.dispatcher.mark_task_status(self.plan_path, task, status="completed")
                code, out = self._run_and_record_verification(task.task_id, checkpoint, attempt=2)
                last_out_lines2 = [l.strip() for l in out.strip().splitlines() if l.strip()]
                task_attempts.append({
                    "attempt": 2,
                    "phase": "VERIFY",
                    "exit_code": code,
                    "output_summary": last_out_lines2[-10:] if last_out_lines2 else [],
                })
                attempt_2_log = f"Maker (Attempt 2) exit {maker_code2}\n{maker_out2}\n\nVerifier (Attempt 2) exit {code}\n{out}"

                if code != 0:
                    print(f"  Verification failed on attempt 2 (Exit {code}). Strict Fail-Fast triggered.", file=sys.stderr)
                    return self._handle_failure(
                        task,
                        checkpoint,
                        total_tasks,
                        succeeded_tasks,
                        job_state,
                        "VERIFIER_ERROR",
                        out,
                        attempt_1_log=attempt_1_log,
                        attempt_2_log=attempt_2_log,
                        attempts=task_attempts,
                    )

            # Phase D: 独立査読 (Checker Review)
            print("  [Phase D: Checker] Running independent review...")
            job_state.transition_phase("CHECKER")
            job_state.save(self.state_path)

            # GATE-7: 正規の差分を算出し、Checker に渡す
            from auto_developer.evidence import compute_canonical_diff
            from auto_developer.runner import CommandRunnerAdapter, parse_checker_decision

            canonical_diff_bytes = compute_canonical_diff(self.repo_dir, checkpoint)
            diff_text = canonical_diff_bytes.decode("utf-8", errors="replace")

            spec_text = self.spec_path.read_text(encoding="utf-8") if self.spec_path.exists() else ""
            reviewed_tree_sha = self.git_guard.get_working_tree_sha()
            secret_files = self.git_guard.find_secret_files_in_tree(checkpoint, reviewed_tree_sha)
            if secret_files:
                secret_msg = (
                    f"SECRET_FILE_IN_COMMIT: {', '.join(secret_files)} — remove or add to .gitignore before committing."
                )
                print(f"  {secret_msg}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "SECRET_FILE_IN_COMMIT",
                    secret_msg,
                    attempt_1_log=attempt_1_log,
                    attempt_2_log=attempt_2_log,
                    attempts=task_attempts,
                )
            reviewed_spec_sha = self.git_guard.get_spec_sha(self.spec_path)
            if isinstance(self.runner_adapter, CommandRunnerAdapter):
                self.runner_adapter.last_checker_output = ""
            if isinstance(self.runner_adapter, CommandRunnerAdapter) and self._team_review_docs:
                approved, checker_reason = self.runner_adapter.run_checker(
                    task,
                    diff=diff_text,
                    spec_content=spec_text,
                    review_docs=self._team_review_docs,
                )
            else:
                approved, checker_reason = self.runner_adapter.run_checker(task, diff=diff_text, spec_content=spec_text)
            raw_checker_output = (
                self.runner_adapter.last_checker_output
                if isinstance(self.runner_adapter, CommandRunnerAdapter)
                and self.runner_adapter.last_checker_output
                else checker_reason
            )
            parsed_dec = parse_checker_decision(raw_checker_output)
            m_model, m_fam, m_src, c_model, c_fam, c_src = self._resolve_model_families()
            if not approved or parsed_dec != "APPROVE":
                reject_reason = checker_reason
                if approved and parsed_dec != "APPROVE":
                    reject_reason = (
                        f"CHECKER_POLICY_VIOLATION: Checker output lacks unique DECISION: APPROVE line\n{checker_reason}"
                    )
                if not approved:
                    review_dec = "UNKNOWN" if parsed_dec == "UNKNOWN" else "REJECT"
                else:
                    review_dec = parsed_dec or "UNKNOWN"
                self._record_event(
                    "checker_review",
                    task_id=task.task_id,
                    decision=review_dec,
                    checker_model=c_model,
                    checker_family=c_fam,
                    checker_family_source=c_src,
                    maker_model=m_model,
                    maker_family=m_fam,
                    maker_family_source=m_src,
                    reason=reject_reason,
                )
                self._save_rejected_gate7_review(
                    job_id=job_state.job_id,
                    task_id=task.task_id,
                    decision=parsed_dec or "UNKNOWN",
                    checker_output_text=raw_checker_output,
                    diff_bytes=canonical_diff_bytes,
                    spec_text=spec_text,
                    reason=reject_reason,
                )
                print(f"  Checker REJECTED task {task.task_id}: {reject_reason}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "CHECKER_REJECT",
                    checker_reason,
                    attempt_1_log=attempt_1_log,
                    attempt_2_log=attempt_2_log,
                    attempts=task_attempts,
                )

            self._record_event(
                "checker_review",
                task_id=task.task_id,
                decision="APPROVE",
                checker_model=c_model,
                checker_family=c_fam,
                checker_family_source=c_src,
                maker_model=m_model,
                maker_family=m_fam,
                maker_family_source=m_src,
                reason=checker_reason,
            )

            # Phase E: 確定とコミット (Evidence & Commit)
            print("  [Phase E: Commit] Checker approved. Finalizing plan and issuing evidence...")
            job_state.transition_phase("COMMIT")

            # 1. すでに検証・査読を通過した作業ツリー全体の Tree SHA と SPEC SHA を取得
            final_tree_sha = self.git_guard.get_working_tree_sha()
            secret_files_final = self.git_guard.find_secret_files_in_tree(checkpoint, final_tree_sha)
            if secret_files_final:
                secret_msg = (
                    f"SECRET_FILE_IN_COMMIT: {', '.join(secret_files_final)} — remove or add to .gitignore before committing."
                )
                print(f"  {secret_msg}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "SECRET_FILE_IN_COMMIT",
                    secret_msg,
                    attempt_1_log=attempt_1_log,
                    attempt_2_log=attempt_2_log,
                    attempts=task_attempts,
                )
            spec_sha = self.git_guard.get_spec_sha(self.spec_path)

            # 2. 検証済みツリーに対する証跡を発行
            last_out_lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
            verification_meta: dict[str, Any] = {
                "exit_code": code,
                "output_summary": last_out_lines[-10:] if last_out_lines else [],
            }
            if red_green_proof:
                verification_meta["red_green_proof"] = red_green_proof
            issued_ev = self.evidence_store.issue_evidence(
                task.task_id,
                checkpoint,
                tree_sha=final_tree_sha,
                spec_sha=spec_sha,
                details={
                    "checker_decision": checker_reason,
                    "verification": verification_meta,
                    "attempts": task_attempts,
                },
            )
            final_violations = self._check_boundary(checkpoint)
            if final_violations:
                err_msg = f"BOUNDARY ERROR: Unauthorized files detected at commit gate: {final_violations}"
                print(f"  {err_msg}", file=sys.stderr)
                if attempt_2_log:
                    first_log = attempt_1_log
                    second_log = f"{attempt_2_log}\n\n[Phase E: Commit Gate]\n{err_msg}"
                else:
                    first_log = f"{attempt_1_log}\n\n[Phase E: Commit Gate]\n{err_msg}".strip()
                    second_log = ""
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "BOUNDARY_VIOLATION",
                    err_msg,
                    attempt_1_log=first_log,
                    attempt_2_log=second_log,
                    attempts=task_attempts,
                )
            if issued_ev.get("tree_sha") != reviewed_tree_sha or issued_ev.get("spec_sha") != reviewed_spec_sha:
                err_msg = (
                    f"Tree/SPEC SHA changed between Checker review ({reviewed_tree_sha[:8]}/{reviewed_spec_sha[:8]}) "
                    f"and Evidence issuance ({final_tree_sha[:8]}/{spec_sha[:8]})"
                )
                print(f"  EVIDENCE ERROR: {err_msg}", file=sys.stderr)
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "EVIDENCE_ERROR",
                    err_msg,
                    attempt_1_log=attempt_1_log,
                    attempt_2_log=attempt_2_log,
                    attempts=task_attempts,
                )
            review_rec = self._record_gate7_review(
                task_id=task.task_id,
                evidence=issued_ev,
                decision=parsed_dec,
                checker_output_text=raw_checker_output,
                diff_bytes=canonical_diff_bytes,
                spec_text=spec_text,
                reason=checker_reason,
            )

            # 3. 証跡の検証と消費（ツリー整合性照合）

            current_tree = self.git_guard.get_working_tree_sha()
            current_spec = self.git_guard.get_spec_sha(self.spec_path)
            if not self.evidence_store.verify_and_consume(
                task.task_id,
                checkpoint,
                expected_tree_sha=current_tree,
                expected_spec_sha=current_spec,
            ):
                err_msg = f"Could not verify evidence for task {task.task_id}"
                print(f"  EVIDENCE ERROR: {err_msg}", file=sys.stderr)
                self._record_event(
                    "commit_step",
                    result="EVIDENCE_ERROR",
                    commit=None,
                    task_id=task.task_id,
                    checker_decision="APPROVE",
                    checker_model=c_model,
                    checker_family=c_fam,
                    checker_family_source=c_src,
                    maker_model=m_model,
                    maker_family=m_fam,
                    maker_family_source=m_src,
                )
                self._write_report_then_create_bundle(
                    job_id=job_state.job_id,
                    summary_data={
                        "status": "FAILED (EVIDENCE_ERROR)",
                        "total_tasks": total_tasks,
                        "succeeded_count": len(succeeded_tasks),
                        "quarantined_count": 0,
                        "remaining_count": max(0, total_tasks - len(succeeded_tasks)),
                        "checkpoint": checkpoint,
                        "initial_checkpoint": initial_checkpoint,
                        "completed_tasks": succeeded_tasks,
                        "executive_summary": f"Evidence 検証エラーにより停止しました: {err_msg}",
                    },
                    failure_context="after evidence verification error",
                )
                return 3

            # 4. コミット実行（固定されたインデックスから直接コミット）
            try:
                commit_hash = self.git_guard.commit_task(task, tree_sha=current_tree)
            except (subprocess.CalledProcessError, OSError) as err:
                err_msg = f"Git commit failed for task {task.task_id}: {err}"
                print(f"  COMMIT ERROR: {err_msg}", file=sys.stderr)
                self._record_event(
                    "commit_step",
                    result="COMMIT_ERROR",
                    commit=None,
                    task_id=task.task_id,
                    checker_decision="APPROVE",
                    checker_model=c_model,
                    checker_family=c_fam,
                    checker_family_source=c_src,
                    maker_model=m_model,
                    maker_family=m_fam,
                    maker_family_source=m_src,
                )
                return self._handle_failure(
                    task,
                    checkpoint,
                    total_tasks,
                    succeeded_tasks,
                    job_state,
                    "COMMIT_ERROR",
                    err_msg,
                    attempt_1_log=attempt_1_log,
                    attempt_2_log=attempt_2_log,
                    attempts=task_attempts,
                )

            # 5. コミットされた Git Commit の Tree SHA と Evidence Tree SHA の完全一致を検証
            committed_tree_sha = self.git_guard.get_commit_tree_sha(commit_hash)
            if committed_tree_sha != final_tree_sha:
                err_msg = f"Committed tree {committed_tree_sha} does not match verified tree {final_tree_sha}"
                print(
                    f"  FATAL INVARIANT BREACH: {err_msg}!",
                    file=sys.stderr,
                )
                self._record_event(
                    "commit_step",
                    result="EVIDENCE_ERROR",
                    commit=commit_hash,
                    task_id=task.task_id,
                    checker_decision="APPROVE",
                    checker_model=c_model,
                    checker_family=c_fam,
                    checker_family_source=c_src,
                    maker_model=m_model,
                    maker_family=m_fam,
                    maker_family_source=m_src,
                )
                self._write_report_then_create_bundle(
                    job_id=job_state.job_id,
                    summary_data={
                        "status": "FAILED (INVARIANT_BREACH)",
                        "total_tasks": total_tasks,
                        "succeeded_count": len(succeeded_tasks),
                        "quarantined_count": 0,
                        "remaining_count": max(0, total_tasks - len(succeeded_tasks)),
                        "checkpoint": checkpoint,
                        "initial_checkpoint": initial_checkpoint,
                        "completed_tasks": succeeded_tasks,
                        "executive_summary": f"致命的不変条件違反により停止しました: {err_msg}",
                    },
                    failure_context="after commit tree mismatch",
                )
                return 3

            # 6. 永続監査レコード（Evidence Record）の保存 (機能N / P1-1, 機能U, GATE-7)
            checker_info: dict[str, Any] = {
                "decision": "APPROVE",
                "reason": checker_reason,
                "review": {
                    "output_sha256": review_rec["checker_output_sha256"],
                    "diff_sha256": review_rec["diff_sha256"],
                    "spec_sha256": review_rec["spec_sha256"],
                    "recorded_at": review_rec["recorded_at"],
                    "decision_source": "checker_output",
                },
            }
            if self.checker_model or self.maker_model:
                from auto_developer.audit import resolve_model_family

                if self.checker_model:
                    c_fam, c_src = resolve_model_family(self.checker_model, self.checker_family)
                    checker_info["model"] = self.checker_model
                    checker_info["family"] = c_fam
                    checker_info["family_source"] = c_src
                if self.maker_model:
                    m_fam, m_src = resolve_model_family(self.maker_model, self.maker_family)
                    checker_info["maker_model"] = self.maker_model
                    checker_info["maker_family"] = m_fam
                    checker_info["maker_family_source"] = m_src

            self.evidence_store.archive_record(
                task_id=task.task_id,
                status="COMPLETED",
                commit_info={
                    "hash": commit_hash,
                    "sha": commit_hash,
                    "commit_sha": commit_hash,
                    "tree_sha": committed_tree_sha,
                    "tree_verified": True,
                },
                checker_info=checker_info,
                verification_info=verification_meta,
                attempts=task_attempts,
                team_profile=self._team_profile,
            )

            self._record_event(
                "commit_step",
                result="COMMITTED",
                commit=commit_hash,
                task_id=task.task_id,
                checker_decision="APPROVE",
                checker_model=c_model,
                checker_family=c_fam,
                checker_family_source=c_src,
                maker_model=m_model,
                maker_family=m_fam,
                maker_family_source=m_src,
            )

            task_info = {
                "task_id": task.task_id,
                "title": task.title,
                "commit": commit_hash,
                "evidence_tree_sha": final_tree_sha,
                "committed_tree_sha": committed_tree_sha,
                "verifier": "verify_local.sh & Checker",
            }
            succeeded_tasks.append(task_info)
            job_state.completed_tasks = succeeded_tasks
            job_state.save(self.state_path)

            tasks = self.dispatcher.parse_plan(self.plan_path)

        # 完了処理
        job_state.status = "COMPLETED"
        job_state.current_task_id = None
        job_state.transition_phase("COMPLETED")
        if not self.dry_run:
            job_state.save(self.state_path)
            verify_cmd = "bash scripts/verify_local.sh" if (self.repo_dir / "scripts" / "verify_local.sh").exists() else "python3 -m unittest discover tests"

            # 成果物利用コマンド (Run) の自動推測
            run_cmd = None
            if (self.repo_dir / "src").is_dir():
                pkgs = [p.name for p in (self.repo_dir / "src").iterdir() if p.is_dir() and (p / "__main__.py").exists()]
                if pkgs:
                    run_cmd = f"python3 -m {pkgs[0]} --help"
            if not run_cmd:
                root_pkgs = [p.name for p in self.repo_dir.iterdir() if p.is_dir() and (p / "__main__.py").exists()]
                if root_pkgs:
                    run_cmd = f"python3 -m {root_pkgs[0]} --help"

            current_head = self.git_guard.get_current_checkpoint()

            # 独立監査ステージの自動実行 (RRR.2 / Sol氏 Phase 57 P1指摘)
            audit_stage_result: dict[str, Any] | None = None
            if self.enable_audit_stage and (self.auditor_runner or self.auditor_model):
                base_c = self.audit_baseline_commit or initial_checkpoint
                print(f"\n[Independent Audit Stage] Running repository audit against baseline {base_c[:7]}...")
                audit_stage_result = self.run_audit_stage(baseline_commit=base_c, target_commit=current_head)

            # 意思決定支援型 Morning Brief サマリーの組み立て (機能P, 機能R, RPT-8)
            is_audit_only = (
                len(succeeded_tasks) == 0
                and audit_stage_result is not None
                and audit_stage_result.get("status") != "SKIPPED"
            )
            if is_audit_only:
                exec_summary = f"監査だけの実行（計画のタスクは {total_tasks} 件すべて完了済み）"
            elif len(succeeded_tasks) == total_tasks:
                exec_summary = f"全 {len(succeeded_tasks)} 件のタスクが検証ゲートおよび独立Checker査読を通過し、正常に完了しました。"
            else:
                exec_summary = f"{len(succeeded_tasks)} / {total_tasks} 件のタスクが正常に完了しました。"

            self._write_report_then_create_bundle(
                job_id=job_state.job_id,
                summary_data={
                    "status": "COMPLETED",
                    "total_tasks": total_tasks,
                    "succeeded_count": len(succeeded_tasks),
                    "quarantined_count": 0,
                    "remaining_count": 0,
                    "checkpoint": current_head,
                    "initial_checkpoint": initial_checkpoint,
                    "final_commit": current_head,
                    "completed_tasks": succeeded_tasks,
                    "executive_summary": exec_summary,
                    "run_command": run_cmd,
                    "verify_command": verify_cmd,
                    "audit_stage": audit_stage_result,
                },
            )
            print(f"\nExecution complete! Report written to {self.report_path}")
        else:
            print(f"\n[DRY-RUN] Execution simulation complete. {len(succeeded_tasks)} tasks simulated. Report was not modified.")
        return 0

    def run_audit_stage(
        self,
        baseline_commit: str,
        target_commit: str = "HEAD",
        auditor_runner: Any | None = None,
        audit_paths: list[str] | None = None,
        audit_max_diff_bytes: int | None = None,
    ) -> dict[str, Any]:
        """ジョブ完了時に外部独立監査役を起動し、多層防壁で選別した真正指摘を次期 PLAN.md に登録する (RRR.2)。"""
        import inspect

        from auto_developer.audit import IndependentAuditRunner
        from auto_developer.dispatcher import AuditDispatcher
        from auto_developer.verifier import RedTestVerifier

        effective_audit_paths = audit_paths if audit_paths is not None else self.audit_paths
        effective_max_bytes = (
            audit_max_diff_bytes if audit_max_diff_bytes is not None else self.audit_max_diff_bytes
        )
        if effective_max_bytes <= 0:
            raise ValueError("audit_max_diff_bytes must be a positive integer")

        auditor = auditor_runner or self.auditor_runner
        if not auditor and (self.auditor_model or self.auditor_cmd_template):
            auditor = IndependentAuditRunner(
                auditor_cmd_template=self.auditor_cmd_template or "",
                model_name=self.auditor_model or "claude-opus-5.5",
                fallback_models=self.fallback_models,
                maker_model=self.maker_model,
                maker_family=self.maker_family,
                auditor_family=self.auditor_family,
                audit_paths=effective_audit_paths,
                audit_max_diff_bytes=effective_max_bytes,
            )

        if not auditor:
            self._record_audit_stage_event(
                status="SKIPPED",
                findings=[],
                screen_res={},
                audit_metadata={},
            )
            return {"status": "SKIPPED", "reason": "No auditor configured"}

        findings: list[Any] = []
        screen_res: dict[str, Any] = {}
        audit_metadata: dict[str, Any] = {}
        try:
            verifier = RedTestVerifier(repo_dir=self.repo_dir)
            dispatcher = AuditDispatcher(repo_dir=self.repo_dir, verifier=verifier)

            repo_kwargs: dict[str, Any] = {
                "repo_dir": self.repo_dir,
                "target_commit": target_commit,
                "baseline_commit": baseline_commit,
            }
            if effective_audit_paths is not None:
                repo_kwargs["audit_paths"] = effective_audit_paths
            try:
                sig = inspect.signature(auditor.audit_repository)
                if "audit_max_diff_bytes" in sig.parameters:
                    repo_kwargs["audit_max_diff_bytes"] = effective_max_bytes
            except (TypeError, ValueError):
                pass

            findings = auditor.audit_repository(**repo_kwargs)
            screen_res = auditor.screen_and_dispatch_findings(
                findings=findings,
                dispatcher=dispatcher,
                plan_path=self.plan_path,
            )
            audit_metadata = getattr(auditor, "last_run_metadata", {}) or {}
            rec_audit_paths = audit_metadata.get("audit_paths", effective_audit_paths or [])
            rec_diff_files_count = int(audit_metadata.get("diff_files_count", 0) or 0)
            rec_out_of_scope_files_count = int(audit_metadata.get("out_of_scope_files_count", 0) or 0)
            rec_diff_bytes = int(audit_metadata.get("diff_bytes", 0) or 0)
            rec_empty_diff = bool(audit_metadata.get("empty_diff", False))
            rec_chunks = audit_metadata.get("chunks")

            # 監査証跡レコードの保存 (SSS.4 / AUDIT-7)
            audit_rec_dir = self.repo_dir / ".git" / "nightly_evidence" / "records"
            if not audit_rec_dir.exists():
                audit_rec_dir = self.repo_dir / ".dev" / "evidence" / "records"
            try:
                audit_rec_dir.mkdir(parents=True, exist_ok=True)
                audit_stage_file = audit_rec_dir / "audit_stage.json"
                stage_payload: dict[str, Any] = {
                    "status": "SUCCESS",
                    "mode": audit_metadata.get("mode", "LIVE"),
                    "provider": audit_metadata.get("provider"),
                    "provider_request_id": audit_metadata.get("provider_request_id"),
                    "audit_paths": rec_audit_paths,
                    "audit_max_diff_bytes": audit_metadata.get("audit_max_diff_bytes", effective_max_bytes),
                    "diff_files_count": rec_diff_files_count,
                    "out_of_scope_files_count": rec_out_of_scope_files_count,
                    "diff_bytes": rec_diff_bytes,
                    "empty_diff": rec_empty_diff,
                    "audit_metadata": audit_metadata,
                    "dispatched_count": len(screen_res["dispatched"]),
                    "rejected_count": len(screen_res["rejected"]),
                    "backlogged_count": len(screen_res.get("backlogged", [])),
                    "escalated_count": len(screen_res.get("escalated", [])),
                    "duplicate_count": len(screen_res.get("duplicates", [])),
                    "timestamp": time.time(),
                }
                if isinstance(rec_chunks, list):
                    stage_payload["chunks"] = rec_chunks
                audit_stage_file.write_text(
                    json.dumps(stage_payload, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass

            result: dict[str, Any] = {
                "status": "SUCCESS",
                "dispatched": screen_res["dispatched"],
                "rejected": screen_res["rejected"],
                "backlogged": screen_res.get("backlogged", []),
                "escalated": screen_res.get("escalated", []),
                "duplicates": screen_res.get("duplicates", []),
                "total_processed": screen_res["total_processed"],
                "genuine_count": screen_res["genuine_count"],
                "rejected_count": screen_res["rejected_count"],
                "duplicate_count": len(screen_res.get("duplicates", [])),
                "baseline_commit": baseline_commit,
                "target_commit": target_commit,
                "audit_paths": rec_audit_paths,
                "audit_max_diff_bytes": audit_metadata.get("audit_max_diff_bytes", effective_max_bytes),
                "diff_files_count": rec_diff_files_count,
                "out_of_scope_files_count": rec_out_of_scope_files_count,
                "diff_bytes": rec_diff_bytes,
                "empty_diff": rec_empty_diff,
                "audit_metadata": audit_metadata,
            }
            if isinstance(rec_chunks, list):
                result["chunks"] = rec_chunks
            self._record_audit_stage_event(
                status="SUCCESS",
                findings=findings,
                screen_res=screen_res,
                audit_metadata=audit_metadata,
            )
            return result
        except (subprocess.SubprocessError, OSError, ValueError, RuntimeError, KeyError, TypeError) as e:
            # 外部監査役の失敗時にも通常開発成果物は破棄せず安全に保全する (Fail-Safe)
            err_msg = str(e)
            is_pending = any(
                marker in err_msg
                for marker in (
                    "NO_INDEPENDENT_AUDITOR_AVAILABLE",
                    "AUDIT_CHUNK_FAILED",
                    "AUDIT_CHUNK_MISMATCH",
                    "AUDIT_INTERRUPTED",
                    "AUDIT_PARSE_ERROR",
                )
            )
            status = "AUDIT_PENDING" if is_pending else "AUDIT_FAILED"
            print(f"Warning: Independent audit stage {status.lower()}: {err_msg}", file=sys.stderr)
            failed_meta = getattr(auditor, "last_run_metadata", {}) or {}
            meta_dict = failed_meta if isinstance(failed_meta, dict) else {}
            failed_chunks = meta_dict.get("chunks")
            fail_audit_paths = meta_dict.get("audit_paths", effective_audit_paths or [])
            fail_max_bytes = meta_dict.get("audit_max_diff_bytes", effective_max_bytes)
            fail_diff_files_count = meta_dict.get("diff_files_count")
            fail_out_of_scope_files_count = meta_dict.get("out_of_scope_files_count")
            fail_diff_bytes = meta_dict.get("diff_bytes")
            fail_empty_diff = bool(meta_dict.get("empty_diff", False))
            fail_total_chunks = meta_dict.get("total_chunks")
            fail_executed_chunks = meta_dict.get("executed_chunks")
            fail_not_executed_chunks = meta_dict.get("not_executed_chunks")
            fail_chunk_index = meta_dict.get("failed_chunk_index")

            audit_rec_dir = self.repo_dir / ".git" / "nightly_evidence" / "records"
            if not audit_rec_dir.exists():
                audit_rec_dir = self.repo_dir / ".dev" / "evidence" / "records"
            try:
                audit_rec_dir.mkdir(parents=True, exist_ok=True)
                err_payload: dict[str, Any] = {
                    "status": status,
                    "mode": meta_dict.get("mode", "LIVE"),
                    "provider": meta_dict.get("provider"),
                    "provider_request_id": meta_dict.get("provider_request_id"),
                    "error": err_msg,
                    "baseline_commit": baseline_commit,
                    "target_commit": target_commit,
                    "audit_paths": fail_audit_paths,
                    "audit_max_diff_bytes": fail_max_bytes,
                    "empty_diff": fail_empty_diff,
                    "timestamp": time.time(),
                }
                if fail_diff_files_count is not None:
                    err_payload["diff_files_count"] = int(fail_diff_files_count)
                if fail_out_of_scope_files_count is not None:
                    err_payload["out_of_scope_files_count"] = int(fail_out_of_scope_files_count)
                if fail_diff_bytes is not None:
                    err_payload["diff_bytes"] = int(fail_diff_bytes)
                if fail_total_chunks is not None:
                    err_payload["total_chunks"] = int(fail_total_chunks)
                if isinstance(fail_executed_chunks, list):
                    err_payload["executed_chunks"] = fail_executed_chunks
                if isinstance(fail_not_executed_chunks, list):
                    err_payload["not_executed_chunks"] = fail_not_executed_chunks
                if isinstance(failed_chunks, list):
                    err_payload["chunks"] = failed_chunks
                if fail_chunk_index is not None:
                    err_payload["failed_chunk_index"] = fail_chunk_index
                if meta_dict:
                    err_payload["audit_metadata"] = meta_dict
                (audit_rec_dir / "audit_stage.json").write_text(
                    json.dumps(err_payload, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass

            self._record_audit_stage_event(
                status=status,
                findings=[],
                screen_res={},
                audit_metadata=meta_dict,
            )
            ret: dict[str, Any] = {
                "status": status,
                "error": err_msg,
                "baseline_commit": baseline_commit,
                "target_commit": target_commit,
                "findings": [],
                "audit_paths": fail_audit_paths,
                "audit_max_diff_bytes": fail_max_bytes,
                "empty_diff": fail_empty_diff,
            }
            if fail_diff_files_count is not None:
                ret["diff_files_count"] = int(fail_diff_files_count)
            if fail_diff_bytes is not None:
                ret["diff_bytes"] = int(fail_diff_bytes)
            if fail_total_chunks is not None:
                ret["total_chunks"] = int(fail_total_chunks)
            if isinstance(fail_executed_chunks, list):
                ret["executed_chunks"] = fail_executed_chunks
            if isinstance(fail_not_executed_chunks, list):
                ret["not_executed_chunks"] = fail_not_executed_chunks
            if fail_chunk_index is not None:
                ret["failed_chunk_index"] = fail_chunk_index
            if isinstance(failed_chunks, list):
                ret["chunks"] = failed_chunks
            if meta_dict:
                ret["audit_metadata"] = meta_dict
            return ret

    def _record_audit_stage_event(
        self,
        status: str,
        findings: list[Any],
        screen_res: dict[str, Any],
        audit_metadata: dict[str, Any],
    ) -> None:
        """audit_stage イベントを安全に記録する (XXX.3 非干渉保証)。"""
        try:
            findings_by_severity: dict[str, int] = {}
            for f in findings:
                sev = getattr(f, "severity", None) or (f.get("severity") if isinstance(f, dict) else None)
                if sev:
                    findings_by_severity[sev] = findings_by_severity.get(sev, 0) + 1

            usage = audit_metadata.get("usage")
            input_tokens = None
            output_tokens = None
            if isinstance(usage, dict):
                in_tok = usage.get("input_tokens")
                if in_tok is None:
                    in_tok = usage.get("prompt_tokens")
                input_tokens = in_tok

                out_tok = usage.get("output_tokens")
                if out_tok is None:
                    out_tok = usage.get("completion_tokens")
                output_tokens = out_tok

            if input_tokens is None:
                input_tokens = audit_metadata.get("input_tokens")
            if output_tokens is None:
                output_tokens = audit_metadata.get("output_tokens")

            event_extra: dict[str, Any] = {}
            if audit_metadata.get("auditor_family") is not None:
                event_extra["auditor_family"] = audit_metadata.get("auditor_family")
            if audit_metadata.get("auditor_family_source") is not None:
                event_extra["auditor_family_source"] = audit_metadata.get("auditor_family_source")
            if audit_metadata.get("maker_family") is not None:
                event_extra["maker_family"] = audit_metadata.get("maker_family")
            if audit_metadata.get("maker_family_source") is not None:
                event_extra["maker_family_source"] = audit_metadata.get("maker_family_source")

            self._metrics().record_event(
                "audit_stage",
                status=status,
                findings_by_severity=findings_by_severity,
                dispatched=len(screen_res.get("dispatched", [])),
                backlogged=len(screen_res.get("backlogged", [])),
                escalated=len(screen_res.get("escalated", [])),
                duplicate=len(screen_res.get("duplicates", [])),
                rejected=len(screen_res.get("rejected", [])),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                **event_extra,
            )
        except Exception as ex:  # noqa: BLE001
            print(f"METRICS_WARNING: Failed to record audit_stage event: {ex}", file=sys.stderr)

    def _run_verification_with_boundary(self, checkpoint: str) -> tuple[int, str]:
        """検証スクリプトを実行し、成功時は Evidence 発行前に担当範囲を再検査する。"""
        code, out = self.verifier.run_verification(
            self.verify_script,
            timeout_sec=self.timeout_sec,
            cwd=self.repo_dir,
            timeout_source=self.timeout_source,
        )
        if code != 0:
            return code, out
        post_violations = self._check_boundary(checkpoint)
        if post_violations:
            msg = (
                "BOUNDARY VIOLATION after verification: Unauthorized modifications outside team owns: "
                f"{post_violations}\n"
                "検証で生成されたファイルなら .gitignore に追加してください。"
            )
            print(f"  {msg}", file=sys.stderr)
            combined = f"{out}\n{msg}".strip() if out.strip() else msg
            return 1, combined
        return 0, out

    def _check_boundary(self, checkpoint: str) -> list[str]:
        """チーム所有スコープ（owns）が指定されている場合、領空侵犯を検査し違反ファイルリストを返す。"""
        if not self.owns_patterns:
            return []
        guard = BoundaryGuard(
            repo_dir=self.repo_dir,
            owns_patterns=self.owns_patterns,
            base_checkpoint=checkpoint,
        )
        res = guard.inspect_changes()
        return res.violations

    def _resolve_bundle_paths(self, job_id: str) -> tuple[Path, str]:
        """Bundle の出力先絶対パスとリポジトリからの相対パスを決定する (RPT-6)。"""
        bundle_dest_path = self.repo_dir / ".dev" / "bundles" / f"bundle_{job_id}.zip"
        try:
            bundle_rel_path = str(bundle_dest_path.resolve().relative_to(self.repo_dir.resolve()))
        except ValueError:
            bundle_rel_path = str(bundle_dest_path)
        return bundle_dest_path, bundle_rel_path

    def _write_report_then_create_bundle(
        self,
        *,
        job_id: str,
        summary_data: dict[str, Any],
        failure_context: str = "",
    ) -> None:
        """Bundle 出力先を先に決め、そのパスを含むレポートを書いてから Bundle を作成する (RPT-6)。"""
        bundle_dest_path, bundle_rel_path = self._resolve_bundle_paths(job_id)
        report_payload = dict(summary_data)
        report_payload["bundle_path"] = bundle_rel_path

        try:
            self.reporter.write_report(
                self.report_path,
                report_payload,
                plan_path=self.plan_path,
            )
        except Exception as e:  # noqa: BLE001
            ctx = f" {failure_context}" if failure_context else ""
            print(
                f"Warning: Failed to write report{ctx}: {e}; skipping evidence bundle creation",
                file=sys.stderr,
            )
            return

        try:
            bundler = EvidenceBundler(repo_dir=self.repo_dir, plan_path=self.plan_path)
            bundler.create_bundle(dest_path=bundle_dest_path, job_id=job_id)
        except Exception as e:  # noqa: BLE001
            ctx = f" {failure_context}" if failure_context else ""
            print(f"Warning: Failed to create evidence bundle{ctx}: {e}", file=sys.stderr)

    def _handle_failure(
        self,
        task: Task,
        checkpoint: str,
        total_tasks: int,
        succeeded_tasks: list[dict[str, Any]],
        job_state: JobState,
        phase: str,
        reason: str,
        attempt_1_log: str | None = None,
        attempt_2_log: str | None = None,
        attempts: list[dict[str, Any]] | None = None,
    ) -> int:
        self.evidence_store.clear_evidence(task.task_id)
        job_state.status = "FAILED"
        job_state.transition_phase("QUARANTINE")
        self.dispatcher.mark_task_status(self.plan_path, task, status="failed")
        from auto_developer.guard import QuarantineObjectError, format_snapshot_only_files_lines

        try:
            quarantine_branch = self.git_guard.quarantine_and_restore(
                checkpoint,
                task_id=task.task_id,
                job_id=job_state.job_id,
                team_id=self.team_id or "",
            )
        except QuarantineObjectError as exc:
            log_path = self.repo_dir / "logs" / "nightly" / f"task_{task.task_id}_failure.log"
            self.reporter.write_failure_log(
                log_path,
                {
                    "task_id": task.task_id,
                    "title": task.title,
                    "checkpoint": checkpoint,
                    "quarantined_branch": "",
                    "snapshot_path": None,
                    "snapshot_only_files": [],
                    "snapshot_only_error": str(exc),
                    "failure_phase": phase,
                    "reason": f"{reason} ({exc})",
                    "attempt_1_log": attempt_1_log or str(exc),
                    "attempt_2_log": attempt_2_log or "(none)",
                    "attempts": attempts or [],
                },
            )
            print(f"QUARANTINE ERROR: {exc}")
            return 1
        snapshot_path = self.git_guard.last_quarantine_snapshot
        snapshot_only_files = list(self.git_guard.last_snapshot_only_files)
        snapshot_only_error = self.git_guard.last_snapshot_only_error
        git_object_files = list(self.git_guard.last_git_object_files)
        self._record_event(
            "rollback_step",
            task_id=task.task_id,
            checkpoint=checkpoint,
            quarantine_branch=quarantine_branch or None,
            reason=reason,
        )

        log_path = self.repo_dir / "logs" / "nightly" / f"task_{task.task_id}_failure.log"
        self.reporter.write_failure_log(
            log_path,
            {
                "task_id": task.task_id,
                "title": task.title,
                "checkpoint": checkpoint,
                "quarantined_branch": quarantine_branch,
                "snapshot_path": str(snapshot_path) if snapshot_path else None,
                "snapshot_only_files": snapshot_only_files,
                "snapshot_only_error": snapshot_only_error,
                "git_object_files": git_object_files,
                "failure_phase": phase,
                "reason": reason,
                "attempt_1_log": attempt_1_log or reason,
                "attempt_2_log": attempt_2_log or "(none)",
                "attempts": attempts or [],
            },
        )
        for snap_line in format_snapshot_only_files_lines(
            snapshot_path,
            snapshot_only_files,
            repo_dir=self.repo_dir,
            error_reason=snapshot_only_error,
            git_object_files=git_object_files,
        ):
            print(snap_line)
        quarantined_info: dict[str, Any] = {
            "task_id": task.task_id,
            "phase": phase,
            "quarantined_branch": quarantine_branch,
            "snapshot_path": str(snapshot_path) if snapshot_path else None,
            "snapshot_only_files": snapshot_only_files,
            "snapshot_only_error": snapshot_only_error,
            "git_object_files": git_object_files,
            "log_path": str(log_path),
            "root_cause_summary": reason[:300],
            "attempts": attempts or [],
        }
        if self.checker_model:
            quarantined_info["checker_model"] = self.checker_model
        if self.maker_model:
            quarantined_info["maker_model"] = self.maker_model
        job_state.quarantined_task = quarantined_info
        job_state.save(self.state_path)

        self._write_report_then_create_bundle(
            job_id=job_state.job_id,
            summary_data={
                "status": "STOPPED (FAIL-FAST)",
                "total_tasks": total_tasks,
                "succeeded_count": len(succeeded_tasks),
                "quarantined_count": 1,
                "remaining_count": total_tasks - len(succeeded_tasks) - 1,
                "checkpoint": checkpoint,
                "completed_tasks": succeeded_tasks,
                "quarantined_task": quarantined_info,
            },
            failure_context="during failure quarantine",
        )
        return 1
