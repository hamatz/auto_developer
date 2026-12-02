from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.audit import IndependentAuditRunner
from auto_developer.evidence import resolve_evidence_records_dir
from auto_developer.orchestrator import NightlyOrchestrator


def _init_repo(repo_dir: Path) -> tuple[str, str]:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test Runner"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True)

    (repo_dir / ".gitignore").write_text(".dev/\nlogs/\nNIGHTLY_REPORT.md\n__pycache__/\n", encoding="utf-8")
    (repo_dir / "SPEC.md").write_text("# Spec\nMust work.\n", encoding="utf-8")
    (repo_dir / "PLAN.md").write_text("# Plan\n- [x] 1. Done\n", encoding="utf-8")
    (repo_dir / "src").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "a.py").write_text("A = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-m", "baseline"], cwd=repo_dir, check=True, capture_output=True)
    baseline_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_dir, capture_output=True, text=True, check=True
    ).stdout.strip()

    (repo_dir / "src" / "a.py").write_text("A = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-m", "change a"], cwd=repo_dir, check=True, capture_output=True)
    target_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_dir, capture_output=True, text=True, check=True
    ).stdout.strip()
    return baseline_sha, target_sha


def _make_auditor_script(script_dir: Path, *, fail: bool) -> Path:
    script_path = script_dir / ("auditor_fail.py" if fail else "auditor_ok.py")
    if fail:
        script_path.write_text(
            "import json\n"
            "print(json.dumps({'mode': 'LIVE', 'status': 'COMPLETED', 'stop_reason': 'max_tokens', "
            "'provider_request_id': 'msg_fail', 'usage': {'input_tokens': 10, 'output_tokens': 100}, 'findings': []}))\n",
            encoding="utf-8",
        )
    else:
        script_path.write_text(
            "import json\n"
            "print(json.dumps({'mode': 'LIVE', 'status': 'COMPLETED', 'stop_reason': 'end_turn', "
            "'provider_request_id': 'msg_ok', 'usage': {'input_tokens': 10, 'output_tokens': 20}, 'findings': []}))\n",
            encoding="utf-8",
        )
    return script_path


class TestAudit12RecordLocation(unittest.TestCase):
    """AUDIT-12: 独立監査の記録 audit_stage.json は成功・失敗ともに resolve_evidence_records_dir に書く。"""

    def test_normal_repo_without_existing_records_dir_writes_success_to_git_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as script_tmp:
            repo = Path(tmp)
            baseline_sha, target_sha = _init_repo(repo)
            expected_dir = resolve_evidence_records_dir(repo)
            self.assertEqual(expected_dir, repo / ".git" / "nightly_evidence" / "records")
            self.assertFalse(expected_dir.exists())

            script = _make_auditor_script(Path(script_tmp), fail=False)
            runner = IndependentAuditRunner(
                auditor_cmd_template=f"{sys.executable} {script} {{prompt_file}}",
                model_name="claude-opus-5-5",
                maker_model="gemini-4-hydrogen-medium",
                audit_paths=["src/"],
            )
            orch = NightlyOrchestrator(
                repo_dir=repo,
                enable_audit_stage=True,
                auditor_runner=runner,
                audit_baseline_commit=baseline_sha,
                audit_paths=["src/"],
            )
            res = orch.run_audit_stage(baseline_commit=baseline_sha, target_commit=target_sha)
            self.assertEqual(res["status"], "SUCCESS")

            expected_file = expected_dir / "audit_stage.json"
            self.assertTrue(expected_file.exists(), f"Expected {expected_file} to exist")
            data = json.loads(expected_file.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "SUCCESS")
            self.assertFalse((repo / ".dev" / "evidence" / "records" / "audit_stage.json").exists())

    def test_normal_repo_without_existing_records_dir_writes_failure_to_git_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as script_tmp:
            repo = Path(tmp)
            baseline_sha, target_sha = _init_repo(repo)
            expected_dir = resolve_evidence_records_dir(repo)
            self.assertFalse(expected_dir.exists())

            script = _make_auditor_script(Path(script_tmp), fail=True)
            runner = IndependentAuditRunner(
                auditor_cmd_template=f"{sys.executable} {script} {{prompt_file}}",
                model_name="claude-opus-5-5",
                maker_model="gemini-4-hydrogen-medium",
                audit_paths=["src/"],
            )
            orch = NightlyOrchestrator(
                repo_dir=repo,
                enable_audit_stage=True,
                auditor_runner=runner,
                audit_baseline_commit=baseline_sha,
                audit_paths=["src/"],
            )
            res = orch.run_audit_stage(baseline_commit=baseline_sha, target_commit=target_sha)
            self.assertEqual(res["status"], "AUDIT_PENDING")

            expected_file = expected_dir / "audit_stage.json"
            self.assertTrue(expected_file.exists(), f"Expected {expected_file} to exist")
            data = json.loads(expected_file.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "AUDIT_PENDING")
            self.assertFalse((repo / ".dev" / "evidence" / "records" / "audit_stage.json").exists())

    def test_worktree_writes_success_and_failure_to_resolve_evidence_records_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as script_tmp:
            base = Path(tmp)
            main_repo = base / "main"
            main_repo.mkdir()
            baseline_sha, target_sha = _init_repo(main_repo)

            wt_repo = base / "wt"
            subprocess.run(
                ["git", "worktree", "add", "-b", "wt-branch", str(wt_repo), "HEAD"],
                cwd=main_repo,
                check=True,
                capture_output=True,
            )
            expected_dir = resolve_evidence_records_dir(wt_repo)
            self.assertEqual(expected_dir, wt_repo / ".dev" / "evidence")

            ok_script = _make_auditor_script(Path(script_tmp), fail=False)
            runner_ok = IndependentAuditRunner(
                auditor_cmd_template=f"{sys.executable} {ok_script} {{prompt_file}}",
                model_name="claude-opus-5-5",
                maker_model="gemini-4-hydrogen-medium",
                audit_paths=["src/"],
            )
            orch_ok = NightlyOrchestrator(
                repo_dir=wt_repo,
                enable_audit_stage=True,
                auditor_runner=runner_ok,
                audit_baseline_commit=baseline_sha,
                audit_paths=["src/"],
            )
            res_ok = orch_ok.run_audit_stage(baseline_commit=baseline_sha, target_commit=target_sha)
            self.assertEqual(res_ok["status"], "SUCCESS")
            self.assertTrue((expected_dir / "audit_stage.json").exists())
            self.assertFalse((wt_repo / ".dev" / "evidence" / "records" / "audit_stage.json").exists())

            (expected_dir / "audit_stage.json").unlink()

            fail_script = _make_auditor_script(Path(script_tmp), fail=True)
            runner_fail = IndependentAuditRunner(
                auditor_cmd_template=f"{sys.executable} {fail_script} {{prompt_file}}",
                model_name="claude-opus-5-5",
                maker_model="gemini-4-hydrogen-medium",
                audit_paths=["src/"],
            )
            orch_fail = NightlyOrchestrator(
                repo_dir=wt_repo,
                enable_audit_stage=True,
                auditor_runner=runner_fail,
                audit_baseline_commit=baseline_sha,
                audit_paths=["src/"],
            )
            res_fail = orch_fail.run_audit_stage(baseline_commit=baseline_sha, target_commit=target_sha)
            self.assertEqual(res_fail["status"], "AUDIT_PENDING")
            self.assertTrue((expected_dir / "audit_stage.json").exists())
            self.assertFalse((wt_repo / ".dev" / "evidence" / "records" / "audit_stage.json").exists())


if __name__ == "__main__":
    unittest.main()
