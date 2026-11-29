from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

tests_dir = str(Path(__file__).resolve().parent)
src_dir = str(Path(__file__).resolve().parents[1] / "src")
if tests_dir not in sys.path:
    sys.path.insert(0, tests_dir)
if src_dir not in sys.path:
    sys.path.insert(0, src_dir)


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
    (repo_dir / "SPEC.md").write_text("# SPEC\n- TEAM-43\n", encoding="utf-8")
    (repo_dir / "PLAN.md").write_text("# Root PLAN\n\n## ステップ\n- [ ] 1. Root\n", encoding="utf-8")
    (repo_dir / "scripts").mkdir(parents=True, exist_ok=True)
    verify_sh = repo_dir / "scripts" / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\necho verify-ok\nexit 0\n", encoding="utf-8")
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


def _complete_task(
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


class TestTeam43VerifyLogsHistory(unittest.TestCase):
    """TEAM-43: チームの worktree の検証ログ (.dev/evidence/verify_logs/) の保全テスト。"""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmp_dir.name)
        self.base_commit = _init_multi_team_repo(self.repo_dir)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_integrate_and_cleanup_preserve_verify_logs_with_sha256(self) -> None:
        job_id = "job-team43-int"
        prep = _run_cli(self.repo_dir, "teams", "prepare", "--job-id", job_id)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        core_wt = self.repo_dir / ".dev" / "worktrees" / "core"
        ui_wt = self.repo_dir / ".dev" / "worktrees" / "ui"

        _complete_task(
            core_wt, "1", "src/core/app.py", "VALUE = 42\n", with_reject_first=True
        )
        _complete_task(
            ui_wt, "1", "src/ui/view.py", "VIEW = 99\n", with_reject_first=False
        )

        core_logs_dir = core_wt / ".dev" / "evidence" / "verify_logs"
        core_log_files = {
            p.relative_to(core_wt).as_posix(): p.read_bytes()
            for p in sorted(core_logs_dir.rglob("*"))
            if p.is_file()
        }
        self.assertEqual(
            sorted(core_log_files.keys()),
            [
                ".dev/evidence/verify_logs/task_1/attempt_1.txt",
                ".dev/evidence/verify_logs/task_1/attempt_2.txt",
            ],
        )

        res = _run_cli(self.repo_dir, "teams", "integrate", "--job-id", job_id)
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")

        cln = _run_cli(self.repo_dir, "teams", "cleanup", "--job-id", job_id)
        self.assertEqual(cln.returncode, 0, f"stdout={cln.stdout}\nstderr={cln.stderr}")
        self.assertFalse(core_wt.exists())
        self.assertFalse(ui_wt.exists())

        core_hist_dir = self.repo_dir / ".dev" / "integration_jobs" / job_id / "history" / "core"
        for rel, content in core_log_files.items():
            copied = core_hist_dir / rel
            self.assertTrue(copied.is_file(), f"Missing preserved verify log: {copied}")
            self.assertEqual(copied.read_bytes(), content)

        job_json = json.loads(
            (self.repo_dir / ".dev" / "integration_jobs" / job_id / "job.json").read_text(encoding="utf-8")
        )
        by_team = {t["team_id"]: t for t in job_json["teams"]}
        core_entries = {item["path"]: item["sha256"] for item in by_team["core"]["history_files"]}
        for rel, content in core_log_files.items():
            self.assertIn(rel, core_entries)
            self.assertEqual(core_entries[rel], hashlib.sha256(content).hexdigest())

    def test_cleanup_force_without_integrate_preserves_verify_logs(self) -> None:
        job_id = "job-team43-force"
        prep = _run_cli(self.repo_dir, "teams", "prepare", "--job-id", job_id)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        core_wt = self.repo_dir / ".dev" / "worktrees" / "core"
        pf = _run_cli(core_wt, "pre-flight")
        self.assertEqual(pf.returncode, 0, pf.stderr)
        checkpoint = json.loads(pf.stdout)["checkpoint"]
        (core_wt / "src" / "core" / "app.py").write_text("VALUE = 77\n", encoding="utf-8")
        vs = _run_cli(core_wt, "verify-step", "--checkpoint", checkpoint, "--task-id", "1")
        self.assertEqual(vs.returncode, 0, vs.stderr)

        orig_log_rel = ".dev/evidence/verify_logs/task_1/attempt_1.txt"
        orig_log_bytes = (core_wt / orig_log_rel).read_bytes()

        cln = _run_cli(self.repo_dir, "teams", "cleanup", "--job-id", job_id, "--force")
        self.assertEqual(cln.returncode, 0, f"stdout={cln.stdout}\nstderr={cln.stderr}")
        self.assertFalse(core_wt.exists())

        core_hist_dir = self.repo_dir / ".dev" / "integration_jobs" / job_id / "history" / "core"
        copied_log = core_hist_dir / orig_log_rel
        self.assertTrue(copied_log.is_file(), f"Missing preserved verify log: {copied_log}")
        self.assertEqual(copied_log.read_bytes(), orig_log_bytes)

        job_json = json.loads(
            (self.repo_dir / ".dev" / "integration_jobs" / job_id / "job.json").read_text(encoding="utf-8")
        )
        by_team = {t["team_id"]: t for t in job_json["teams"]}
        core_entries = {item["path"]: item["sha256"] for item in by_team["core"]["history_files"]}
        self.assertIn(orig_log_rel, core_entries)
        self.assertEqual(core_entries[orig_log_rel], hashlib.sha256(orig_log_bytes).hexdigest())


if __name__ == "__main__":
    unittest.main()
