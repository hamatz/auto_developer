"""Tests for LAND-6: land_finish events record Checker review details and REJECTED elapsed_sec."""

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

from auto_developer import land as land_mod
from auto_developer.land import land_begin, land_finish

MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"
REVIEW_EVENT_KEYS = (
    "decision",
    "provenance",
    "checker_model",
    "input_tokens",
    "output_tokens",
    "notes_count",
    "note_confirmations_count",
)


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


def _init_repo(repo_dir: Path, *, verify_exit: int = 0) -> None:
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
        f"#!/usr/bin/env bash\n# auto-dev: red-first=off\nexit {verify_exit}\n",
        encoding="utf-8",
    )
    verify_script.chmod(0o755)
    (repo_dir / "app.py").write_text("def ok():\n    return False\n", encoding="utf-8")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "init")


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
        "response_id": "msg_land6",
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


def _read_land_finish_events(repo_dir: Path) -> list[dict[str, Any]]:
    events_path = repo_dir / ".git" / "nightly_evidence" / "events.jsonl"
    rows = [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [row for row in rows if row.get("event") == "land_finish"]


def _make_fake_checker(text: str, *, write_usage: bool = True) -> Any:
    def fake_run_checker(**kwargs: Any) -> int:
        out_file: Path = kwargs["out_file"]
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(text, encoding="utf-8")
        if write_usage:
            _write_usage(
                spec_file=kwargs["spec_file"],
                diff_file=kwargs["diff_file"],
                out_file=out_file,
                extra_files=kwargs.get("extra_files"),
                request_model=kwargs["model"],
                client_name=kwargs["client_name"],
            )
        return 0

    return fake_run_checker


class TestLand6FinishEvents(unittest.TestCase):
    def test_committed_event_includes_review_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            checker_text = (
                "NOTE: 変更は SPEC どおりで問題ありません。\n"
                "NOTE: 境界条件の検討がやや不足しており壊れるおそれがあります。\n"
                "DECISION: APPROVE\n"
            )
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker(checker_text),
                ),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 0, payload)
            events = _read_land_finish_events(repo)
            self.assertEqual(len(events), 1)
            ev = events[0]
            self.assertEqual(ev["status"], "COMMITTED")
            self.assertEqual(ev["decision"], "APPROVE")
            self.assertEqual(ev["provenance"], "VERIFIED")
            self.assertEqual(ev["checker_model"], CHECKER)
            self.assertEqual(ev["input_tokens"], 120)
            self.assertEqual(ev["output_tokens"], 45)
            self.assertEqual(ev["notes_count"], 1)
            self.assertEqual(ev["note_confirmations_count"], 1)
            self.assertIsInstance(ev["elapsed_sec"], float)

    def test_rejected_and_second_reject_halted_events_include_review_fields_and_elapsed(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            reject_text = (
                "NOTE: 既存テストへの改ざんや無効化はなく確認済みです。\n"
                "NOTE: 戻り値の契約が満たされておらず壊れるおそれがあります。\n"
                "DECISION: REJECT\n"
            )
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker(reject_text),
                ),
            ):
                rej_payload, rej_rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                halt_payload, halt_rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rej_rc, 11, rej_payload)
            self.assertEqual(halt_rc, 5, halt_payload)
            events = _read_land_finish_events(repo)
            self.assertEqual(len(events), 2)

            first = events[0]
            self.assertEqual(first["status"], "REJECTED")
            self.assertEqual(first["decision"], "REJECT")
            self.assertEqual(first["provenance"], "VERIFIED")
            self.assertEqual(first["checker_model"], CHECKER)
            self.assertEqual(first["input_tokens"], 120)
            self.assertEqual(first["output_tokens"], 45)
            self.assertEqual(first["notes_count"], 1)
            self.assertEqual(first["note_confirmations_count"], 1)
            self.assertIsInstance(first["elapsed_sec"], float)

            second = events[1]
            self.assertEqual(second["status"], "HALTED")
            self.assertEqual(second["decision"], "REJECT")
            self.assertEqual(second["provenance"], "VERIFIED")
            self.assertEqual(second["checker_model"], CHECKER)
            self.assertEqual(second["input_tokens"], 120)
            self.assertEqual(second["output_tokens"], 45)
            self.assertEqual(second["notes_count"], 1)
            self.assertEqual(second["note_confirmations_count"], 1)

    def test_commit_step_refused_halted_event_includes_review_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            real_run_auto_dev = land_mod._run_auto_dev

            def refuse_commit(
                work_dir: Path,
                sub_args: Sequence[str],
                **kwargs: Any,
            ) -> subprocess.CompletedProcess[str]:
                if sub_args and sub_args[0] == "commit-step":
                    return subprocess.CompletedProcess(
                        args=list(sub_args),
                        returncode=4,
                        stdout="",
                        stderr="CHECKER_POLICY_VIOLATION: simulated failure\n",
                    )
                return real_run_auto_dev(work_dir, sub_args, **kwargs)

            approve_text = "NOTE: 変更内容は SPEC どおりで問題ありません。\nDECISION: APPROVE\n"
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker(approve_text),
                ),
                patch("auto_developer.land._run_auto_dev", side_effect=refuse_commit),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 5, payload)
            events = _read_land_finish_events(repo)
            self.assertEqual(len(events), 1)
            ev = events[0]
            self.assertEqual(ev["status"], "HALTED")
            self.assertEqual(ev["decision"], "APPROVE")
            self.assertEqual(ev["provenance"], "VERIFIED")
            self.assertEqual(ev["checker_model"], CHECKER)
            self.assertEqual(ev["input_tokens"], 120)
            self.assertEqual(ev["output_tokens"], 45)
            self.assertEqual(ev["notes_count"], 0)
            self.assertEqual(ev["note_confirmations_count"], 1)

    def test_pre_review_verify_failed_and_halted_omit_review_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as home_dir:
            repo = Path(tmp_dir)
            _init_repo(repo, verify_exit=1)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            # 鍵の有無（人間のホームの ~/.config/auto-developer/.env など）に頼らない（PLAN の【手順】）
            with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test", "HOME": home_dir}, clear=False):
                p1, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                p2, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc1, 10, p1)
            self.assertEqual(rc2, 5, p2)
            events = _read_land_finish_events(repo)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["status"], "VERIFY_FAILED")
            self.assertEqual(events[1]["status"], "HALTED")
            for ev in events:
                for key in REVIEW_EVENT_KEYS:
                    self.assertNotIn(key, ev)

    def test_absent_usage_file_records_absent_provenance_without_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            real_run_auto_dev = land_mod._run_auto_dev

            def allow_absent_rr(
                work_dir: Path,
                sub_args: Sequence[str],
                **kwargs: Any,
            ) -> subprocess.CompletedProcess[str]:
                if sub_args and sub_args[0] == "record-review":
                    return subprocess.CompletedProcess(
                        args=list(sub_args),
                        returncode=0,
                        stdout="",
                        stderr="",
                    )
                return real_run_auto_dev(work_dir, sub_args, **kwargs)

            approve_text = "NOTE: 変更内容は SPEC どおりで問題ありません。\nDECISION: APPROVE\n"
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker(approve_text, write_usage=False),
                ),
                patch("auto_developer.land._run_auto_dev", side_effect=allow_absent_rr),
            ):
                rej_or_ok, _ = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            # commit-step may reject because record-review didn't write review record,
            # producing post-review HALTED with review_fields; either way event must record ABSENT!
            self.assertIn(rej_or_ok["status"], ("COMMITTED", "HALTED"))
            events = _read_land_finish_events(repo)
            self.assertEqual(len(events), 1)
            ev = events[0]
            self.assertEqual(ev["decision"], "APPROVE")
            self.assertEqual(ev["provenance"], "ABSENT")
            self.assertEqual(ev["checker_model"], CHECKER)
            self.assertEqual(ev["notes_count"], 0)
            self.assertEqual(ev["note_confirmations_count"], 1)
            self.assertNotIn("input_tokens", ev)
            self.assertNotIn("output_tokens", ev)


if __name__ == "__main__":
    unittest.main()
