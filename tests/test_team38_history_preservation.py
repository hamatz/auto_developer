from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

tests_dir = str(Path(__file__).resolve().parent)
src_dir = str(Path(__file__).resolve().parents[1] / "src")
if tests_dir not in sys.path:
    sys.path.insert(0, tests_dir)
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)

from auto_developer.bundler import EvidenceBundler
from auto_developer.multi_team import cleanup_teams_job


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}:{existing_pp}" if existing_pp else src_dir
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _run_cli(repo_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(repo_dir), *args],
        cwd=repo_dir,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _init_multi_team_repo(repo_dir: Path) -> str:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test Runner")
    _git(repo_dir, "config", "user.email", "test@example.com")

    (repo_dir / ".gitignore").write_text(".dev/\nlogs/\nNIGHTLY_REPORT.md\n", encoding="utf-8")
    (repo_dir / "SPEC.md").write_text("# SPEC\n- TEAM-38\n", encoding="utf-8")
    (repo_dir / "PLAN.md").write_text("# Root PLAN\n\n## ステップ\n- [ ] 1. Root\n", encoding="utf-8")
    (repo_dir / "scripts").mkdir(parents=True, exist_ok=True)
    verify_sh = repo_dir / "scripts" / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_sh.chmod(0o755)

    (repo_dir / "src" / "core").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "ui").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "core" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo_dir / "src" / "ui" / "view.py").write_text("VIEW = 1\n", encoding="utf-8")

    (repo_dir / "plans").mkdir(parents=True, exist_ok=True)
    (repo_dir / "plans" / "core.md").write_text(
        "# PLAN (core)\n\n## ステップ\n- [ ] 1. Core task one\n",
        encoding="utf-8",
    )
    (repo_dir / "plans" / "ui.md").write_text(
        "# PLAN (ui)\n\n## ステップ\n- [ ] 1. UI task one\n",
        encoding="utf-8",
    )

    teams_payload = {
        "version": 1,
        "project": "demo",
        "base": {"ref": "main", "require_clean": True},
        "teams": [
            {"id": "core", "plan": "plans/core.md", "owns": ["src/core/**"], "depends_on": []},
            {"id": "ui", "plan": "plans/ui.md", "owns": ["src/ui/**"], "depends_on": []},
        ],
        "integration": {
            "strategy": "merge-sequential",
            "require_team_evidence": True,
            "reverify_after_merge": True,
            "update_main": False,
        },
    }
    (repo_dir / "teams.json").write_text(json.dumps(teams_payload, indent=2) + "\n", encoding="utf-8")

    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "initial commit")
    return _git(repo_dir, "rev-parse", "HEAD").stdout.strip()


def _complete_task_with_reject_then_approve(
    wt_dir: Path,
    task_id: str,
    rel_file: str,
    new_content: str,
    *,
    with_reject_first: bool = False,
) -> None:
    from review_test_helpers import record_test_review

    pf = _run_cli(wt_dir, "pre-flight")
    if pf.returncode != 0:
        raise AssertionError(f"pre-flight failed in {wt_dir}: {pf.stderr}")
    checkpoint = json.loads(pf.stdout)["checkpoint"]

    target = wt_dir / rel_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new_content, encoding="utf-8")

    if with_reject_first:
        vs1 = _run_cli(wt_dir, "verify-step", "--checkpoint", checkpoint, "--task-id", task_id)
        if vs1.returncode != 0:
            raise AssertionError(f"verify-step 1 failed in {wt_dir}: {vs1.stderr}\n{vs1.stdout}")
        rr1 = record_test_review(wt_dir, task_id, decision="REJECT", reason="Needs fix")
        if rr1.returncode != 0:
            raise AssertionError(f"record-review REJECT failed in {wt_dir}: {rr1.stderr}\n{rr1.stdout}")

    vs = _run_cli(wt_dir, "verify-step", "--checkpoint", checkpoint, "--task-id", task_id)
    if vs.returncode != 0:
        raise AssertionError(f"verify-step failed in {wt_dir}: {vs.stderr}\n{vs.stdout}")

    rr = record_test_review(wt_dir, task_id, decision="APPROVE", reason="Verified")
    if rr.returncode != 0:
        raise AssertionError(f"record-review failed in {wt_dir}: {rr.stderr}\n{rr.stdout}")

    cs = _run_cli(
        wt_dir,
        "commit-step",
        "--task-id",
        task_id,
        "--checkpoint",
        checkpoint,
        "--maker-model",
        "gemini-3.8-flash",
        "--checker-model",
        "claude-opus-5-5-medium",
        "--checker-decision",
        "APPROVE",
        "--checker-reason",
        "Verified",
    )
    if cs.returncode != 0:
        raise AssertionError(f"commit-step failed in {wt_dir}: {cs.stderr}\n{cs.stdout}")


class TestTeam38HistoryPreservation(unittest.TestCase):
    """TEAM-38: チームのタスク経過記録 (.dev/metrics/events.jsonl と .dev/evidence/reviews/) の保全テスト。"""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmp_dir.name)
        self.base_commit = _init_multi_team_repo(self.repo_dir)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_integrate_and_cleanup_preserve_events_and_review_history_with_sha256(self) -> None:
        job_id = "job-team38-int"
        prep = _run_cli(self.repo_dir, "teams", "prepare", "--job-id", job_id)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        core_wt = self.repo_dir / ".dev" / "worktrees" / "core"
        ui_wt = self.repo_dir / ".dev" / "worktrees" / "ui"

        _complete_task_with_reject_then_approve(
            core_wt, "1", "src/core/app.py", "VALUE = 42\n", with_reject_first=True
        )
        _complete_task_with_reject_then_approve(
            ui_wt, "1", "src/ui/view.py", "VIEW = 99\n", with_reject_first=False
        )

        # Snapshot original worktree history files before integrate/cleanup
        core_events = (core_wt / ".dev" / "metrics" / "events.jsonl").read_bytes()
        core_review_files = {
            p.relative_to(core_wt).as_posix(): p.read_bytes()
            for p in sorted((core_wt / ".dev" / "evidence" / "reviews").rglob("*"))
            if p.is_file()
        }
        self.assertGreater(len(core_review_files), 0)
        self.assertTrue(
            any("/history/" in rel for rel in core_review_files),
            f"Expected review history files in core_wt, got: {list(core_review_files)}",
        )

        res = _run_cli(self.repo_dir, "teams", "integrate", "--job-id", job_id)
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")

        # Bundle remains valid and unchanged in format
        core_zip = self.repo_dir / ".dev" / "integration_jobs" / job_id / "evidence" / "core.zip"
        self.assertTrue(core_zip.is_file())
        self.assertTrue(EvidenceBundler(self.repo_dir).verify_bundle(core_zip).is_valid)

        # Cleanup removes worktrees
        cln = _run_cli(self.repo_dir, "teams", "cleanup", "--job-id", job_id)
        self.assertEqual(cln.returncode, 0, f"stdout={cln.stdout}\nstderr={cln.stderr}")
        self.assertFalse(core_wt.exists())
        self.assertFalse(ui_wt.exists())

        # History files remain in .dev/integration_jobs/<job_id>/history/<team_id>/
        core_hist_dir = self.repo_dir / ".dev" / "integration_jobs" / job_id / "history" / "core"
        copied_events = core_hist_dir / ".dev" / "metrics" / "events.jsonl"
        self.assertTrue(copied_events.is_file(), f"Missing preserved events.jsonl at {copied_events}")
        self.assertEqual(copied_events.read_bytes(), core_events)

        for rel, content in core_review_files.items():
            copied = core_hist_dir / rel
            self.assertTrue(copied.is_file(), f"Missing preserved review file: {copied}")
            self.assertEqual(copied.read_bytes(), content)

        # job.json records history_files with path and sha256 for each team
        job_json = json.loads(
            (self.repo_dir / ".dev" / "integration_jobs" / job_id / "job.json").read_text(encoding="utf-8")
        )
        by_team = {t["team_id"]: t for t in job_json["teams"]}
        self.assertIn("history_files", by_team["core"])
        self.assertIn("history_files", by_team["ui"])

        core_entries = {item["path"]: item["sha256"] for item in by_team["core"]["history_files"]}
        self.assertIn(".dev/metrics/events.jsonl", core_entries)
        self.assertEqual(
            core_entries[".dev/metrics/events.jsonl"],
            hashlib.sha256(core_events).hexdigest(),
        )
        for rel, content in core_review_files.items():
            self.assertIn(rel, core_entries)
            self.assertEqual(core_entries[rel], hashlib.sha256(content).hexdigest())

    def test_cleanup_force_unintegrated_job_preserves_history(self) -> None:
        from review_test_helpers import record_test_review

        job_id = "job-team38-force"
        prep = _run_cli(self.repo_dir, "teams", "prepare", "--job-id", job_id)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        core_wt = self.repo_dir / ".dev" / "worktrees" / "core"
        pf = _run_cli(core_wt, "pre-flight")
        self.assertEqual(pf.returncode, 0, pf.stderr)
        checkpoint = json.loads(pf.stdout)["checkpoint"]
        (core_wt / "src" / "core" / "app.py").write_text("VALUE = 77\n", encoding="utf-8")
        vs = _run_cli(core_wt, "verify-step", "--checkpoint", checkpoint, "--task-id", "1")
        self.assertEqual(vs.returncode, 0, vs.stderr)
        rr = record_test_review(core_wt, "1", decision="REJECT", reason="Rejected before integrate")
        self.assertEqual(rr.returncode, 0, rr.stderr)

        orig_events = (core_wt / ".dev" / "metrics" / "events.jsonl").read_bytes()
        orig_review = (core_wt / ".dev" / "evidence" / "reviews" / "task_1.json").read_bytes()

        # Cleanup --force without ever running teams integrate
        cln = _run_cli(self.repo_dir, "teams", "cleanup", "--job-id", job_id, "--force")
        self.assertEqual(cln.returncode, 0, f"stdout={cln.stdout}\nstderr={cln.stderr}")
        self.assertFalse(core_wt.exists())

        core_hist_dir = self.repo_dir / ".dev" / "integration_jobs" / job_id / "history" / "core"
        self.assertEqual((core_hist_dir / ".dev" / "metrics" / "events.jsonl").read_bytes(), orig_events)
        self.assertEqual((core_hist_dir / ".dev" / "evidence" / "reviews" / "task_1.json").read_bytes(), orig_review)

        job_json = json.loads(
            (self.repo_dir / ".dev" / "integration_jobs" / job_id / "job.json").read_text(encoding="utf-8")
        )
        by_team = {t["team_id"]: t for t in job_json["teams"]}
        core_entries = {item["path"]: item["sha256"] for item in by_team["core"]["history_files"]}
        self.assertEqual(core_entries[".dev/metrics/events.jsonl"], hashlib.sha256(orig_events).hexdigest())
        self.assertEqual(core_entries[".dev/evidence/reviews/task_1.json"], hashlib.sha256(orig_review).hexdigest())

    def test_cleanup_without_force_aborts_when_history_preservation_fails(self) -> None:
        job_id = "job-team38-abort"
        prep = _run_cli(self.repo_dir, "teams", "prepare", "--job-id", job_id)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        core_wt = self.repo_dir / ".dev" / "worktrees" / "core"
        ui_wt = self.repo_dir / ".dev" / "worktrees" / "ui"
        _complete_task_with_reject_then_approve(core_wt, "1", "src/core/app.py", "VALUE = 11\n")
        _complete_task_with_reject_then_approve(ui_wt, "1", "src/ui/view.py", "VIEW = 22\n")

        res = _run_cli(self.repo_dir, "teams", "integrate", "--job-id", job_id)
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")

        # Remove history directory so cleanup has to copy it again
        hist_root = self.repo_dir / ".dev" / "integration_jobs" / job_id / "history"
        if hist_root.exists():
            shutil.rmtree(hist_root)

        with mock.patch(
            "auto_developer.multi_team._preserve_team_history",
            side_effect=OSError("simulated copy failure"),
        ):
            _, code, err = cleanup_teams_job(self.repo_dir, job_id, force=False)

        self.assertNotEqual(code, 0)
        self.assertTrue(err.startswith("TEAM_CLEANUP_ERROR:"), f"Unexpected error: {err}")
        self.assertTrue(core_wt.exists(), "Worktree should not be deleted when history copy fails without --force")
        self.assertTrue(ui_wt.exists(), "Worktree should not be deleted when history copy fails without --force")

        # With --force, cleanup should still proceed even if history copy fails
        with mock.patch(
            "auto_developer.multi_team._preserve_team_history",
            side_effect=OSError("simulated copy failure"),
        ):
            _, force_code, force_err = cleanup_teams_job(self.repo_dir, job_id, force=True)

        self.assertEqual(force_code, 0, force_err)
        self.assertFalse(core_wt.exists())
        self.assertFalse(ui_wt.exists())


if __name__ == "__main__":
    unittest.main()
