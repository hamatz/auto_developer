"""監査の指摘の解決（Red の再検証と、BACKLOG・PLAN への振り分け）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from auto_developer.audit.base import AuditFinding


class AuditResolutionManager:
    """AUDタスク解決時のBefore Red / After Green検証、Evidence拘束、および免疫テスト自動昇格を管理する (EEE.3)。"""

    def __init__(self, repo_dir: Path | None = None) -> None:
        from auto_developer.audit_store import AuditStore

        self.repo_dir = repo_dir or Path.cwd()
        self.audit_store = AuditStore(repo_dir=self.repo_dir)

    def _get_head_commit_sha(self) -> str:
        """Git リポジトリの最新 HEAD コミット SHA を取得する。"""
        import subprocess

        try:
            res = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=self.repo_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        return "unknown"

    def extract_finding_id(self, task_id: str) -> str | None:
        if task_id.startswith("AUD-"):
            return task_id[4:]
        return None

    def resolve_task(self, task_id: str) -> dict[str, Any]:
        """AUDタスクのBefore Red / After Greenを実コミット上で検証し、免疫テストとして自動昇格配置する (HHH.1)。"""
        import hashlib
        import re
        import subprocess
        import time

        from auto_developer.verifier import RedTestVerifier

        finding_id = self.extract_finding_id(task_id)
        if not finding_id:
            return {"success": False, "reason": f"Task ID '{task_id}' is not an AUD task"}

        finding = self.audit_store.get_finding(finding_id)
        if not finding:
            return {"success": False, "reason": f"Finding '{finding_id}' not found in audit store"}

        # 0. Git リポジトリおよび作業ツリーのクリーン性検証 (HHH.1)
        is_git_repo = (self.repo_dir / ".git").is_dir()
        if not is_git_repo:
            return {
                "success": False,
                "reason": "UNCOMMITTED_AFTER_STATE: Repository is not a git repository",
                "error": "UNCOMMITTED_AFTER_STATE",
            }

        status_proc = subprocess.run(
            ["git", "status", "--porcelain", "-z"],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if status_proc.returncode != 0:
            return {
                "success": False,
                "reason": "UNCOMMITTED_AFTER_STATE: Failed to inspect git status",
                "error": "UNCOMMITTED_AFTER_STATE",
            }

        uncommitted_files: list[str] = []
        st_tokens = [tok for tok in status_proc.stdout.split("\0") if tok]
        st_idx = 0
        while st_idx < len(st_tokens):
            tok = st_tokens[st_idx]
            if len(tok) < 4:
                st_idx += 1
                continue
            xy = tok[:2]
            file_path = tok[3:]
            if file_path and not file_path.startswith(".dev/") and file_path != ".dev":
                uncommitted_files.append(file_path)
            if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
                st_idx += 2
            else:
                st_idx += 1

        if uncommitted_files:
            return {
                "success": False,
                "reason": f"UNCOMMITTED_AFTER_STATE: Working tree contains uncommitted changes: {uncommitted_files}",
                "error": "UNCOMMITTED_AFTER_STATE",
            }

        # 1. Before Commit の実在性検証 (HHH.1)
        before_commit = (finding.before_commit_sha or "").strip()
        if not before_commit or before_commit == "unknown":
            return {
                "success": False,
                "reason": f"INVALID_BEFORE_COMMIT: finding.before_commit_sha is invalid or missing ('{before_commit}')",
                "error": "INVALID_BEFORE_COMMIT",
            }

        cat_proc = subprocess.run(
            ["git", "cat-file", "-e", f"{before_commit}^{{commit}}"],
            cwd=self.repo_dir,
            capture_output=True,
            check=False,
        )
        if cat_proc.returncode != 0:
            return {
                "success": False,
                "reason": f"INVALID_BEFORE_COMMIT: before_commit_sha '{before_commit}' is not a valid commit in git",
                "error": "INVALID_BEFORE_COMMIT",
            }

        # 2. After Commit の前進および子孫関係の検証 (HHH.1)
        after_commit = self._get_head_commit_sha()
        if not after_commit or after_commit == "unknown":
            return {
                "success": False,
                "reason": "INVALID_AFTER_COMMIT: Failed to obtain valid HEAD commit",
                "error": "INVALID_AFTER_COMMIT",
            }

        if after_commit == before_commit:
            return {
                "success": False,
                "reason": f"NO_COMMIT_ADVANCE: after_commit '{after_commit}' is identical to before_commit",
                "error": "NO_COMMIT_ADVANCE",
            }

        ancestor_proc = subprocess.run(
            ["git", "merge-base", "--is-ancestor", before_commit, after_commit],
            cwd=self.repo_dir,
            capture_output=True,
            check=False,
        )
        if ancestor_proc.returncode != 0:
            return {
                "success": False,
                "reason": f"NO_COMMIT_ADVANCE: after_commit '{after_commit}' is not a descendant of before_commit '{before_commit}'",
                "error": "NO_COMMIT_ADVANCE",
            }

        # 3. Before Red 真正性の検証 (FFF.2)
        if finding.status not in ("VERIFIED_RED", "DISPATCHED"):
            return {
                "success": False,
                "reason": (
                    f"UNVERIFIED_BEFORE_RED: Finding '{finding_id}' has status '{finding.status}', "
                    "expected 'VERIFIED_RED' or 'DISPATCHED'"
                ),
                "error": "UNVERIFIED_BEFORE_RED",
            }

        if finding.red_verification_reason != "GENUINE_RED":
            return {
                "success": False,
                "reason": (
                    f"UNVERIFIED_BEFORE_RED: Finding '{finding_id}' lacks verified genuine red proof "
                    f"(red_verification_reason='{finding.red_verification_reason}')"
                ),
                "error": "UNVERIFIED_BEFORE_RED",
            }

        repro_code = self.audit_store.get_repro_test(finding_id)
        if not repro_code:
            repro_code = finding.reproduction_test_code
        if not repro_code:
            return {
                "success": False,
                "reason": f"No reproduction test code found for finding '{finding_id}'",
            }

        # 再現テストコードの改ざん検知
        if finding.code_hash:
            actual_repro_hash = hashlib.sha256(repro_code.encode("utf-8")).hexdigest()
            if actual_repro_hash != finding.code_hash:
                return {
                    "success": False,
                    "reason": (
                        f"TAMPERED_REPRO_TEST: reproduction test code hash mismatch "
                        f"(expected={finding.code_hash[:8]}, actual={actual_repro_hash[:8]})"
                    ),
                    "error": "TAMPERED_REPRO_TEST",
                }

        # 4. 修正前コミット (Before Red) および修正後コミット (After Green) の隔離環境での再実証 (HHH.1)
        verifier = RedTestVerifier(repo_dir=self.repo_dir)

        before_verification = verifier.verify_candidate_test(repro_code, commit=before_commit)
        if not (before_verification.is_reproduced and before_verification.reason == "GENUINE_RED"):
            return {
                "success": False,
                "reason": (
                    f"BEFORE_RED_NOT_REPRODUCED: test did not genuinely reproduce red on before_commit '{before_commit[:8]}' "
                    f"(reason={before_verification.reason}, exit={before_verification.exit_code}):\n{before_verification.output}"
                ),
                "error": "BEFORE_RED_NOT_REPRODUCED",
            }

        after_verification = verifier.verify_candidate_test(repro_code, commit=after_commit)
        if not (after_verification.reason == "ALREADY_GREEN" and after_verification.exit_code == 0):
            return {
                "success": False,
                "reason": (
                    f"AFTER_GREEN_FAILED: test still failed or produced error on after_commit '{after_commit[:8]}' "
                    f"(reason={after_verification.reason}, exit={after_verification.exit_code}):\n{after_verification.output}"
                ),
                "error": "AFTER_GREEN_FAILED",
            }

        # 5. 免疫テストとしての昇格・配置 (非破壊的確定 FFF.1)
        safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", finding_id)
        immunity_rel_path = f"tests/immunity/test_immunity_{safe_name}.py"
        target_path = self.repo_dir / immunity_rel_path
        target_path.parent.mkdir(parents=True, exist_ok=True)

        is_already_promoted = False
        if target_path.exists():
            existing_content = target_path.read_text(encoding="utf-8")
            existing_hash = hashlib.sha256(existing_content.encode("utf-8")).hexdigest()
            candidate_hash = hashlib.sha256(repro_code.encode("utf-8")).hexdigest()
            if existing_hash != candidate_hash:
                return {
                    "success": False,
                    "reason": (
                        f"IMMUNITY_COLLISION: target immunity test '{immunity_rel_path}' already exists "
                        f"with different content (hash={existing_hash[:8]} vs candidate={candidate_hash[:8]}). "
                        "Refusing to overwrite existing immunity test."
                    ),
                    "error": "IMMUNITY_COLLISION",
                }
            is_already_promoted = True

        if not is_already_promoted:
            target_path.write_text(repro_code, encoding="utf-8")

        # 6. 免疫テスト安全性の機械的検証 (AST 検査 & 不干渉)
        from auto_developer.guard import GitGuard, validate_test_ast

        if not validate_test_ast(target_path):
            if not is_already_promoted:
                target_path.unlink(missing_ok=True)
            return {
                "success": False,
                "reason": "PROMOTION_FAILED: Promoted test failed AST safety validation",
            }

        guard = GitGuard(repo_dir=self.repo_dir)
        if not guard.verify_mutual_non_interference(immunity_rel_path):
            if not is_already_promoted:
                target_path.unlink(missing_ok=True)
            return {
                "success": False,
                "reason": "PROMOTION_FAILED: Promoted test interfered with existing test suite",
            }

        proof = {
            "finding_id": finding_id,
            "before_commit": before_commit,
            "after_commit": after_commit,
            "repro_test_sha256": finding.code_hash or hashlib.sha256(repro_code.encode("utf-8")).hexdigest(),
            "before_status": "VERIFIED_RED",
            "after_status": "GREEN",
            "before_result": {
                "reason": before_verification.reason,
                "exit_code": before_verification.exit_code,
                "tests_run": before_verification.tests_run,
                "failures": before_verification.failures,
                "errors": before_verification.errors,
                "output_hash": hashlib.sha256(before_verification.output.encode("utf-8")).hexdigest(),
            },
            "after_result": {
                "reason": after_verification.reason,
                "exit_code": after_verification.exit_code,
                "tests_run": after_verification.tests_run,
                "failures": after_verification.failures,
                "errors": after_verification.errors,
                "output_hash": hashlib.sha256(after_verification.output.encode("utf-8")).hexdigest(),
            },
            "before_red_reason": before_verification.reason,
            "after_green_reason": after_verification.reason,
            "immunity_test_path": immunity_rel_path,
            "resolved_at": time.time(),
        }

        # 7. LESSONS.md への自動教訓記録 (EEE.4 / FFF.3: Fail-Closed)
        lesson_recorded = self.record_lesson(finding, proof)
        if not lesson_recorded:
            finding.status = "LEARNING_RECORD_FAILED"
            self.audit_store.save_finding(finding)
            return {
                "success": False,
                "reason": "LEARNING_RECORD_FAILED: Failed to record lesson in LESSONS.md",
                "error": "LEARNING_RECORD_FAILED",
                "proof": proof,
            }

        finding.status = "RESOLVED"
        self.audit_store.save_finding(finding)

        return {
            "success": True,
            "proof": proof,
            "finding": finding.to_dict(),
            "immunity_test_path": immunity_rel_path,
        }

    def record_lesson(
        self,
        finding: AuditFinding,
        proof: dict[str, Any],
        lessons_path: Path | None = None,
    ) -> bool:
        """解決されたAUD指摘から LESSONS.md に構造化された教訓を自動追記する (EEE.4)。"""
        from datetime import datetime

        target_path = lessons_path or (self.repo_dir / "LESSONS.md")
        if not target_path.exists():
            return False

        content = target_path.read_text(encoding="utf-8")
        token = f"[{finding.finding_id}]"
        if token in content:
            return True  # 既に記録済み (二重追記防止)

        today_str = datetime.now().strftime("%Y-%m-%d")
        before_commit = proof.get("before_commit", "unknown")
        after_commit = proof.get("after_commit", "unknown")
        test_sha = proof.get("repro_test_sha256", "unknown")
        new_lesson = (
            f"### [{today_str}] [{finding.finding_id}] {finding.description}\n"
            f"- Context: {finding.location} (Severity: {finding.severity}, Spec: {finding.spec_reference})\n"
            f"- Trap: {finding.description}\n"
            f"- Rule: Ensure compliance with {finding.spec_reference} to prevent regression of {finding.finding_id}.\n"
            f"- Rung: 検査 & 作り（自動昇格免疫テスト）\n"
            f"- Immunity Test: {proof.get('immunity_test_path', 'unknown')}\n"
            f"- Proof: Verified Before Red ({proof.get('before_status', 'VERIFIED_RED')}) on commit {before_commit} "
            f"and After Green ({proof.get('after_status', 'GREEN')}) on commit {after_commit} "
            f"[test_sha256: {test_sha}]\n\n"
        )

        header = "## 恒久教訓インデックス\n"
        if header in content:
            parts = content.split(header, 1)
            updated_content = parts[0] + header + "\n" + new_lesson + parts[1].lstrip("\n")
        else:
            updated_content = content.rstrip() + "\n\n" + header + "\n" + new_lesson

        target_path.write_text(updated_content, encoding="utf-8")
        return True
