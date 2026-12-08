"""Tests for GATE-40: separating Checker confirmation NOTEs from problem NOTEs."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from auto_developer.land import land_begin, land_finish
from auto_developer.runner import (
    is_confirmation_note,
    parse_checker_notes,
    split_checker_notes,
)

MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _init_repo(repo_dir: Path) -> str:
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Tester")
    _git(repo_dir, "config", "user.email", "tester@example.com")
    (repo_dir / "SPEC.md").write_text(
        "# SPEC\n\n### 5.1 Phase 1\n- [ ] **APP-1**: ok() returns True.\n",
        encoding="utf-8",
    )
    (repo_dir / "PLAN.md").write_text(
        "# PLAN\n\n## 現在の目標\n- Phase 1: demo\n\n## ステップ\n- [ ] 1. Add ok() (APP-1)\n",
        encoding="utf-8",
    )
    (repo_dir / ".gitignore").write_text(".dev/\n", encoding="utf-8")
    scripts_dir = repo_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    verify_script = scripts_dir / "verify_local.sh"
    verify_script.write_text(
        "#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit 0\n",
        encoding="utf-8",
    )
    verify_script.chmod(0o755)
    (repo_dir / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "init")
    return _git(repo_dir, "rev-parse", "HEAD").stdout.strip()


def _write_usage(
    *,
    spec_file: Path,
    diff_file: Path,
    out_file: Path,
    extra_files: Sequence[Path] | None,
    request_model: str,
    client_name: str,
) -> None:
    usage = {
        "model": CHECKER,
        "input_tokens": 120,
        "output_tokens": 45,
        "request_model": request_model,
        "response_model": CHECKER,
        "response_id": "msg_gate40",
        "stop_reason": "end_turn",
        "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(),
        "diff_sha256": hashlib.sha256(diff_file.read_bytes()).hexdigest(),
        "extra_files": [
            {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in (extra_files or ())
        ],
        "output_sha256": hashlib.sha256(out_file.read_bytes()).hexdigest(),
        "client": client_name,
    }
    out_file.with_name(f"{out_file.name}.usage.json").write_text(
        json.dumps(usage, indent=2) + "\n",
        encoding="utf-8",
    )


class TestGate40ConfirmationNotes(unittest.TestCase):
    def test_labeled_corpus_zero_false_positives_and_high_recall(self) -> None:
        fixture_path = REPO_ROOT / "tests" / "fixtures" / "checker_notes" / "labeled_notes.json"
        entries = json.loads(fixture_path.read_text(encoding="utf-8"))["notes"]

        problem_fps = [
            entry["id"]
            for entry in entries
            if entry["label"] == "problem" and is_confirmation_note(entry["note"])
        ]
        confirm_hits = [
            entry["id"]
            for entry in entries
            if entry["label"] == "confirmation" and is_confirmation_note(entry["note"])
        ]

        self.assertEqual(problem_fps, [], f"Misclassified problem NOTEs: {problem_fps}")
        self.assertGreaterEqual(
            len(confirm_hits),
            23,
            f"Expected >= 23 confirmation hits, got {len(confirm_hits)}",
        )

    def test_is_confirmation_note_edge_cases(self) -> None:
        self.assertFalse(is_confirmation_note(""))
        self.assertFalse(is_confirmation_note("   "))
        self.assertTrue(is_confirmation_note("SPEC どおりで問題ありません"))
        self.assertTrue(is_confirmation_note("変更は範囲内に収まっています。適切です"))
        self.assertFalse(is_confirmation_note("問題ありませんが、壊れるおそれがあります。"))
        self.assertFalse(is_confirmation_note("ただし境界条件は見ていません。確認済みです。"))
        self.assertFalse(is_confirmation_note("テストが弱いので改善が必要です。問題ありません。"))
        self.assertFalse(is_confirmation_note("English note saying looks good and no problem."))

    def test_split_checker_notes_preserves_parse_checker_notes(self) -> None:
        output = (
            "NOTE: 仕様どおりで問題ありません。\n"
            "NOTE: 境界値の検証が抜けており壊れるおそれがあります。\n"
            "NOTE: 既存テストへの変更はなく確認済みです。\n"
            "DECISION: APPROVE\n"
        )
        all_notes = parse_checker_notes(output)
        problems, confirmations = split_checker_notes(output)
        self.assertEqual(len(all_notes), 3)
        self.assertEqual(
            problems,
            ["境界値の検証が抜けており壊れるおそれがあります。"],
        )
        self.assertEqual(
            confirmations,
            [
                "仕様どおりで問題ありません。",
                "既存テストへの変更はなく確認済みです。",
            ],
        )

    def test_record_review_splits_confirmations_and_excludes_from_notes_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            v_proc = _run_cli(repo, "verify-step", "--checkpoint", head, "--task-id", "1")
            self.assertEqual(v_proc.returncode, 0, v_proc.stderr)

            rdir = repo / ".dev" / "review_in"
            ri_proc = _run_cli(repo, "review-input", "--task-id", "1", "--out-dir", str(rdir))
            self.assertEqual(ri_proc.returncode, 0, ri_proc.stderr)

            out_file = rdir / "checker_output.txt"
            out_file.write_text(
                "NOTE: 変更は SPEC どおりで問題ありません。\n"
                "NOTE: 例外系のテストが弱く、壊れるおそれがあります。\n"
                "NOTE: 既存テストへの改ざんや無効化はなく確認済みです。\n"
                "DECISION: APPROVE\n",
                encoding="utf-8",
            )
            _write_usage(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            rr_proc = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(rdir / "diff.patch"),
                "--spec-file",
                str(rdir / "spec_excerpt.md"),
                "--maker-model",
                MAKER,
                "--checker-model",
                CHECKER,
                "--reason",
                "gate40 mixed notes test",
            )
            self.assertEqual(rr_proc.returncode, 0, rr_proc.stderr)

            record = json.loads(
                (repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                record["checker_notes"],
                ["例外系のテストが弱く、壊れるおそれがあります。"],
            )
            self.assertEqual(
                record["checker_note_confirmations"],
                [
                    "変更は SPEC どおりで問題ありません。",
                    "既存テストへの改ざんや無効化はなく確認済みです。",
                ],
            )

            events = [
                json.loads(line)
                for line in (repo / ".git" / "nightly_evidence" / "events.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            review_events = [e for e in events if e.get("event") == "checker_review"]
            self.assertEqual(len(review_events), 1)
            self.assertEqual(review_events[0].get("notes_count"), 1)
            self.assertEqual(review_events[0].get("note_confirmations_count"), 2)

    def test_record_review_only_confirmations_omits_notes_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            self.assertEqual(
                _run_cli(repo, "verify-step", "--checkpoint", head, "--task-id", "1").returncode,
                0,
            )
            rdir = repo / ".dev" / "review_in"
            self.assertEqual(
                _run_cli(repo, "review-input", "--task-id", "1", "--out-dir", str(rdir)).returncode,
                0,
            )
            out_file = rdir / "checker_output.txt"
            out_file.write_text(
                "NOTE: 変更内容は SPEC どおりで問題ありません。\nDECISION: APPROVE\n",
                encoding="utf-8",
            )
            _write_usage(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            rr_proc = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(rdir / "diff.patch"),
                "--spec-file",
                str(rdir / "spec_excerpt.md"),
                "--maker-model",
                MAKER,
                "--checker-model",
                CHECKER,
                "--reason",
                "gate40 confirmation only",
            )
            self.assertEqual(rr_proc.returncode, 0, rr_proc.stderr)

            record = json.loads(
                (repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertNotIn("checker_notes", record)
            self.assertEqual(
                record["checker_note_confirmations"],
                ["変更内容は SPEC どおりで問題ありません。"],
            )

            events = [
                json.loads(line)
                for line in (repo / ".git" / "nightly_evidence" / "events.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            review_events = [e for e in events if e.get("event") == "checker_review"]
            self.assertNotIn("notes_count", review_events[-1])
            self.assertEqual(review_events[-1].get("note_confirmations_count"), 1)

    def test_land_finish_splits_review_notes_and_note_confirmations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            def fake_run_checker(**kwargs: Any) -> int:
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(
                    "NOTE: 変更は SPEC どおりで問題ありません。\n"
                    "NOTE: 境界値の検査が漏れており壊れるおそれがあります。\n"
                    "DECISION: APPROVE\n",
                    encoding="utf-8",
                )
                _write_usage(
                    spec_file=kwargs["spec_file"],
                    diff_file=kwargs["diff_file"],
                    out_file=out_file,
                    extra_files=kwargs.get("extra_files"),
                    request_model=kwargs["model"],
                    client_name=kwargs["client_name"],
                )
                return 0

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.land.run_checker", side_effect=fake_run_checker),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["status"], "COMMITTED")
            self.assertEqual(
                payload["notes"],
                ["境界値の検査が漏れており壊れるおそれがあります。"],
            )
            self.assertEqual(
                payload["review"]["notes"],
                ["境界値の検査が漏れており壊れるおそれがあります。"],
            )
            self.assertEqual(
                payload["review"]["note_confirmations"],
                ["変更は SPEC どおりで問題ありません。"],
            )

    def test_record_review_undecided_and_reject_preserve_confirmations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            self.assertEqual(
                _run_cli(repo, "verify-step", "--checkpoint", head, "--task-id", "1").returncode,
                0,
            )
            rdir = repo / ".dev" / "review_in"
            self.assertEqual(
                _run_cli(repo, "review-input", "--task-id", "1", "--out-dir", str(rdir)).returncode,
                0,
            )

            undecided_file = rdir / "undecided.txt"
            undecided_file.write_text(
                "NOTE: 変更は SPEC どおりで問題ありません。\n途中終了\n",
                encoding="utf-8",
            )
            _write_usage(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=undecided_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            u_proc = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(undecided_file),
                "--diff-file",
                str(rdir / "diff.patch"),
                "--spec-file",
                str(rdir / "spec_excerpt.md"),
                "--maker-model",
                MAKER,
                "--checker-model",
                CHECKER,
                "--reason",
                "undecided confirmation check",
            )
            self.assertEqual(u_proc.returncode, 4, u_proc.stderr)
            u_record = json.loads(
                (
                    repo
                    / ".git"
                    / "nightly_evidence"
                    / "reviews"
                    / "task_1"
                    / "history"
                    / "1"
                    / "review.json"
                ).read_text(encoding="utf-8")
            )
            self.assertNotIn("checker_notes", u_record)
            self.assertEqual(
                u_record["checker_note_confirmations"],
                ["変更は SPEC どおりで問題ありません。"],
            )

            reject_file = rdir / "reject.txt"
            reject_file.write_text(
                "NOTE: 既存コードの範囲には問題ありません。\n"
                "NOTE: 要件の一部が未実装のため差し戻します。\n"
                "DECISION: REJECT\n",
                encoding="utf-8",
            )
            _write_usage(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=reject_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            r_proc = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(reject_file),
                "--diff-file",
                str(rdir / "diff.patch"),
                "--spec-file",
                str(rdir / "spec_excerpt.md"),
                "--maker-model",
                MAKER,
                "--checker-model",
                CHECKER,
                "--reason",
                "reject confirmation check",
            )
            self.assertEqual(r_proc.returncode, 0, r_proc.stderr)
            r_record = json.loads(
                (repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                r_record["checker_notes"],
                ["要件の一部が未実装のため差し戻します。"],
            )
            self.assertEqual(
                r_record["checker_note_confirmations"],
                ["既存コードの範囲には問題ありません。"],
            )


if __name__ == "__main__":
    unittest.main()
