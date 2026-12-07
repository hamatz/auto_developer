from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.runner import parse_checker_decision, parse_checker_notes

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCH = REPO_ROOT / "scripts" / "nightly_orchestrator.py"
SPEC_TEXT = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "- [ ] **APP-1**: `ok()` は True を返す。\n"
)
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


class TestGate32CheckerNotes(unittest.TestCase):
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
        spec_file = io_dir / "spec_excerpt.md"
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

    def test_parse_checker_notes_rules(self) -> None:
        long_text = "A" * 600
        lines = [
            "  NOTE:   leading spaces trimmed  ",
            "note: lowercase ignored",
            "Note: mixed case ignored",
            "NOTE:   ",
            f"NOTE: {long_text}",
        ]
        for idx in range(3, 13):
            lines.append(f"NOTE: item {idx}")
        lines.append("DECISION: APPROVE")
        lines.append("NOTE: after decision")

        notes = parse_checker_notes("\n".join(lines))
        self.assertEqual(len(notes), 10)
        self.assertEqual(notes[0], "leading spaces trimmed")
        self.assertEqual(notes[1], "A" * 500)
        self.assertEqual(notes[2], "item 3")
        self.assertEqual(notes[9], "item 10")
        self.assertEqual(parse_checker_decision("\n".join(lines)), "APPROVE")

    def test_approve_with_notes_records_checker_notes_and_event_count(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
        self._verify_ok()

        note_lines = [f"  NOTE: minor observation {i}" for i in range(1, 12)]
        note_lines.append("note: should be ignored")
        note_lines.append("DECISION: APPROVE")
        out_file, diff_file, spec_file = self._prepare_review_inputs(
            "approve_notes", "\n".join(note_lines) + "\n"
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        hist_rec = json.loads((ev_dir / "task_1" / "history" / "1" / "review.json").read_text(encoding="utf-8"))
        expected = [f"minor observation {i}" for i in range(1, 11)]
        for rec in (review_rec, hist_rec):
            self.assertEqual(rec["decision"], "APPROVE")
            self.assertEqual(rec.get("checker_notes"), expected)

        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].get("notes_count"), 10)

    def test_reject_with_notes_and_reproduce_records_both(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
        self._verify_ok()

        cmd = f'{sys.executable} -c "import app; assert app.ok()"'
        checker_text = (
            "Defect found.\n"
            "NOTE: also consider adding type hints\n"
            f"REPRODUCE: {cmd}\n"
            "DECISION: REJECT\n"
        )
        out_file, diff_file, spec_file = self._prepare_review_inputs("reject_notes", checker_text)
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        hist_rec = json.loads((ev_dir / "task_1" / "history" / "1" / "review.json").read_text(encoding="utf-8"))
        for rec in (review_rec, hist_rec):
            self.assertEqual(rec["decision"], "REJECT")
            self.assertEqual(rec.get("checker_notes"), ["also consider adding type hints"])
            self.assertIn("reproduction", rec)

        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].get("notes_count"), 1)
        self.assertEqual(events[0].get("reproduction_results"), ["PROVEN"])

    def test_no_notes_and_json_decision_keep_record_and_event_shape_unchanged(self) -> None:
        (self.repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
        self._verify_ok()

        out_file, diff_file, spec_file = self._prepare_review_inputs(
            "json_approve", json.dumps({"decision": "APPROVE", "findings": []})
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        ev_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        review_rec = json.loads((ev_dir / "task_1.json").read_text(encoding="utf-8"))
        hist_rec = json.loads((ev_dir / "task_1" / "history" / "1" / "review.json").read_text(encoding="utf-8"))
        self.assertNotIn("checker_notes", review_rec)
        self.assertNotIn("checker_notes", hist_rec)

        events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(events), 1)
        self.assertNotIn("notes_count", events[0])

    def test_docs_include_note_instructions(self) -> None:
        for rel in ("skills/nightly-run/SKILL.md", "PROMPTS.md", "PROMPTS.en.md", "src/auto_developer/checker_client.py"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("NOTE:", text, f"{rel} must document NOTE:")


if __name__ == "__main__":
    unittest.main()
