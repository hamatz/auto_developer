from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auto_developer.verifier import RedTestVerifier, verify_reproduce_commands

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCH = REPO_ROOT / "scripts" / "nightly_orchestrator.py"
SPEC_TEXT = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "- [ ] **APP-1**: `ok()` は True を返す。\n"
)
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


class TestPhase90Step3Gate26(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        self.io = base / "checker_io"
        self.io.mkdir()
        for cmd in (
            ["git", "init", "-b", "main"],
            ["git", "config", "user.name", "Tester"],
            ["git", "config", "user.email", "tester@example.com"],
        ):
            subprocess.run(cmd, cwd=self.repo, check=True, capture_output=True)
        self.plan = self.repo / "PLAN.md"
        self.plan.write_text("# PLAN\n\n## ステップ\n- [ ] 1. テストタスク\n", encoding="utf-8")
        (self.repo / "SPEC.md").write_text(SPEC_TEXT, encoding="utf-8")
        (self.repo / ".gitignore").write_text(".dev/\n", encoding="utf-8")
        self.verify = self.repo / "verify.sh"
        self.verify.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        self.verify.chmod(0o755)
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.repo, check=True, capture_output=True)
        self.checkpoint = self._head()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _head(self) -> str:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True, check=True
        ).stdout.strip()

    def _orch(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ORCH), "--plan", str(self.plan), *args],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def _verify_ok(self) -> None:
        res = self._orch(
            "--verify-script",
            str(self.verify),
            "verify-step",
            "--checkpoint",
            self.checkpoint,
            "--task-id",
            "1",
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def _prepare_review_inputs(self, subdir: str, checker_text: str) -> tuple[Path, Path, Path]:
        io_dir = self.io / subdir
        io_dir.mkdir(parents=True, exist_ok=True)
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(io_dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        diff_file = io_dir / "diff.patch"
        spec_file = io_dir / "spec.md"
        spec_file.write_text("- [ ] **APP-1**: `ok()` は True を返す。\n", encoding="utf-8")
        out_file = io_dir / "review.txt"
        out_file.write_text(checker_text, encoding="utf-8")
        return out_file, diff_file, spec_file

    def _record_review(self, out_file: Path, diff_file: Path, spec_file: Path) -> subprocess.CompletedProcess[str]:
        return self._orch(
            "record-review",
            "--task-id",
            "1",
            "--checker-output",
            str(out_file),
            "--diff-file",
            str(diff_file),
            "--spec-file",
            str(spec_file),
            "--maker-model",
            MAKER,
            "--checker-model",
            CHECKER,
            "--reason",
            "test review",
        )

    def _read_events(self) -> list[dict[str, object]]:
        events_path = self.repo / ".git" / "nightly_evidence" / "events.jsonl"
        lines = [line for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [json.loads(line) for line in lines]

    def test_reject_with_reproduce_executes_up_to_three_and_records_results(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
        self._verify_ok()

        cmd1 = f'{sys.executable} -c "import app; assert app.ok()"'
        cmd2 = f'{sys.executable} -c "print(\'passing\')"'
        cmd3 = f'{sys.executable} -c "import sys; print(\'A\' + \'X\' * 5000); sys.exit(2)"'
        cmd4 = f'{sys.executable} -c "import sys; sys.exit(3)"'
        checker_text = (
            "Found defect in app.ok().\n"
            f"REPRODUCE: {cmd1}\n"
            f"REPRODUCE: {cmd2}\n"
            f"REPRODUCE: {cmd3}\n"
            f"REPRODUCE: {cmd4}\n"
            "DECISION: REJECT\n"
        )
        out_file, diff_file, spec_file = self._prepare_review_inputs("reject_repro", checker_text)
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        repro_lines = [line for line in res.stdout.splitlines() if line.startswith("REPRODUCTION: ")]
        self.assertEqual(
            repro_lines,
            [
                f"REPRODUCTION: PROVEN {cmd1}",
                f"REPRODUCTION: UNPROVEN {cmd2}",
                f"REPRODUCTION: PROVEN {cmd3}",
            ],
        )

        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        hist_rec = json.loads((ev_dir / "task_1" / "history" / "1" / "review.json").read_text(encoding="utf-8"))
        for rec in (review_rec, hist_rec):
            self.assertEqual(rec["decision"], "REJECT")
            self.assertIn("reproduction", rec)
            repro = rec["reproduction"]
            self.assertEqual(len(repro), 3)
            self.assertEqual(repro[0]["command"], cmd1)
            self.assertEqual(repro[0]["result"], "PROVEN")
            self.assertNotEqual(repro[0]["exit_code"], 0)
            self.assertEqual(repro[1]["command"], cmd2)
            self.assertEqual(repro[1]["result"], "UNPROVEN")
            self.assertEqual(repro[1]["exit_code"], 0)
            self.assertEqual(repro[2]["command"], cmd3)
            self.assertEqual(repro[2]["result"], "PROVEN")
            self.assertEqual(repro[2]["exit_code"], 2)
            self.assertEqual(len(repro[2]["output"]), 4000)
            self.assertEqual(repro[2]["output"], "X" * 4000)

        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].get("reproduction_results"), ["PROVEN", "UNPROVEN", "PROVEN"])

    def test_reject_without_reproduce_keeps_record_and_event_shape_unchanged(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
        self._verify_ok()
        out_file, diff_file, spec_file = self._prepare_review_inputs(
            "reject_plain", "Missing docstring.\nDECISION: REJECT\n"
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("REPRODUCTION:", res.stdout)

        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        hist_rec = json.loads((ev_dir / "task_1" / "history" / "1" / "review.json").read_text(encoding="utf-8"))
        self.assertNotIn("reproduction", review_rec)
        self.assertNotIn("reproduction", hist_rec)

        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertNotIn("reproduction_results", events[0])

    def test_approve_or_undecided_ignores_reproduce_lines(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
        self._verify_ok()

        marker_approve = self.io / "should_not_exist_approve.txt"
        cmd_approve = f'{sys.executable} -c "from pathlib import Path; Path({str(marker_approve)!r}).write_text(\'x\')"'
        out_u, diff_u, spec_u = self._prepare_review_inputs(
            "undecided", f"REPRODUCE: {cmd_approve}\nNo decision here.\n"
        )
        res_u = self._record_review(out_u, diff_u, spec_u)
        self.assertEqual(res_u.returncode, 4)
        self.assertFalse(marker_approve.exists())
        self.assertNotIn("REPRODUCTION:", res_u.stdout)
        hist_u = json.loads(
            (self.repo / ".git" / "nightly_evidence" / "reviews" / "task_1" / "history" / "1" / "review.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertNotIn("reproduction", hist_u)

        out_a, diff_a, spec_a = self._prepare_review_inputs(
            "approve", f"REPRODUCE: {cmd_approve}\nDECISION: APPROVE\n"
        )
        res_a = self._record_review(out_a, diff_a, spec_a)
        self.assertEqual(res_a.returncode, 0, res_a.stderr)
        self.assertFalse(marker_approve.exists())
        self.assertNotIn("REPRODUCTION:", res_a.stdout)
        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        self.assertNotIn("reproduction", review_rec)
        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertNotIn("reproduction_results", events[0])

    def test_timeout_repo_modified_and_unavailable(self) -> None:
        timeout_res = verify_reproduce_commands(
            self.repo,
            [f'{sys.executable} -c "import time; time.sleep(5)"'],
            timeout_sec=1,
        )
        self.assertEqual(len(timeout_res), 1)
        self.assertEqual(timeout_res[0]["result"], "TIMEOUT")
        self.assertEqual(timeout_res[0]["exit_code"], 124)

        touched = self.repo / "touched_by_repro.txt"
        mod_res = verify_reproduce_commands(
            self.repo,
            [f'{sys.executable} -c "from pathlib import Path; Path({str(touched)!r}).write_text(\'tamper\')"'],
            timeout_sec=10,
        )
        self.assertEqual(len(mod_res), 1)
        self.assertEqual(mod_res[0]["result"], "REPO_MODIFIED")

        with mock.patch.object(RedTestVerifier, "_create_isolated_clone", side_effect=OSError("clone failed")):
            unavail_res = verify_reproduce_commands(self.repo, ["echo hi"], timeout_sec=10)
        self.assertEqual(len(unavail_res), 1)
        self.assertEqual(unavail_res[0]["result"], "UNAVAILABLE")
        self.assertIsNone(unavail_res[0]["exit_code"])

    def test_docs_include_reproduce_instructions(self) -> None:
        for rel in ("skills/nightly-run/SKILL.md", "PROMPTS.md", "PROMPTS.en.md"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("REPRODUCE:", text, f"{rel} must document REPRODUCE:")


if __name__ == "__main__":
    unittest.main()
