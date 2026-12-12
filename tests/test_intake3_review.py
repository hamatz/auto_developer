"""Tests for INTAKE-3: auto-dev intake review."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from auto_developer.checker_client import CheckerClientError

VALID_BRIEF = """\
# Brief

| ID | シナリオ |
| --- | --- |
| S-1 | ユーザーが開いて挨拶を見る |
"""

VALID_SPEC = """\
# SPEC

## 要件
- [ ] **APP-1 挨拶を表示する**（シナリオ: S-1）: 初期画面に Hello を出す。

## 不変条件
- 外部通信を行わない。
"""

VALID_PLAN = """\
# PLAN

## 現在の目標
- Phase 1: demo app

## ステップ
- [ ] 1. 挨拶表示を実装する（Red: Hello が表示されない）（APP-1）
"""


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _run_cli(cwd: Path, *args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = _clean_env()
    if env_override is not None:
        env.update(env_override)
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _fake_usage(
    model: str = "claude-sonnet-5-5",
    input_tokens: int = 300,
    output_tokens: int = 80,
    response_id: str = "msg_intake_test",
) -> dict[str, Any]:
    return {
        "model": model,
        "request_model": model,
        "response_model": model,
        "response_id": response_id,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "stop_reason": "end_turn",
    }


def _read_events(repo_dir: Path) -> list[dict[str, Any]]:
    events_path = repo_dir / ".git" / "nightly_evidence" / "events.jsonl"
    if not events_path.is_file():
        return []
    return [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestIntake3Review(unittest.TestCase):
    def _prepare_ready_intake(self, work: Path, name: str = "demo") -> Path:
        self.assertEqual(_run_cli(work, "intake", "start", "--name", name).returncode, 0)
        idir = work / ".dev" / "intake" / name
        (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
        (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
        (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
        self.assertEqual(_run_cli(work, "intake", "approve", "--name", name).returncode, 0)
        return idir

    def test_cli_check_ng_and_no_api_key_return_expected_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir, tempfile.TemporaryDirectory() as fake_home:
            work = Path(tmp_dir)
            self.assertEqual(_run_cli(work, "intake", "start", "--name", "demo").returncode, 0)
            env = _clean_env()
            env.pop("ANTHROPIC_API_KEY", None)
            env["HOME"] = fake_home

            ng_proc = subprocess.run(
                [sys.executable, "-m", "auto_developer", "--work-dir", str(work), "intake", "review", "--name", "demo"],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ng_proc.returncode, 3, ng_proc.stdout + ng_proc.stderr)
            self.assertEqual(json.loads(ng_proc.stdout)["status"], "NG")

            idir = work / ".dev" / "intake" / "demo"
            (idir / "brief.md").write_text(VALID_BRIEF, encoding="utf-8")
            (idir / "draft" / "SPEC.md").write_text(VALID_SPEC, encoding="utf-8")
            (idir / "draft" / "PLAN.md").write_text(VALID_PLAN, encoding="utf-8")
            self.assertEqual(_run_cli(work, "intake", "approve", "--name", "demo").returncode, 0)

            no_key = subprocess.run(
                [sys.executable, "-m", "auto_developer", "--work-dir", str(work), "intake", "review", "--name", "demo"],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(no_key.returncode, 2, no_key.stdout + no_key.stderr)
            self.assertEqual(json.loads(no_key.stdout)["status"], "NO_API_KEY")

    def test_review_history_question_gate_and_events(self) -> None:
        from auto_developer.intake import intake_approve, intake_review

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            idir = self._prepare_ready_intake(work)
            responses = iter(
                [
                    (
                        (
                            "QUESTION: 挨拶の言語は英語ですか？\n"
                            "NOTE: 軽微な確認事項です。\n"
                            "DECISION: REJECT\n"
                        ),
                        _fake_usage(response_id="msg_1", input_tokens=100, output_tokens=20),
                    ),
                    (
                        "NOTE: 下書きの表現を直してください。\nDECISION: REJECT\n",
                        _fake_usage(response_id="msg_2", input_tokens=150, output_tokens=30),
                    ),
                    (
                        "DECISION: APPROVE\n",
                        _fake_usage(response_id="msg_3", input_tokens=200, output_tokens=40),
                    ),
                ]
            )
            captured_prompts: list[str] = []

            def fake_call(**kwargs: Any) -> tuple[str, dict[str, Any]]:
                captured_prompts.append(kwargs["prompt_text"])
                return next(responses)

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("auto_developer.intake.call_anthropic_messages", side_effect=fake_call),
            ):
                # 1. REJECT with QUESTION (approval_seq=1)
                r1, rc1 = intake_review(work, name="demo")
                self.assertEqual(rc1, 4)
                self.assertEqual(r1["seq"], 1)
                self.assertEqual(r1["decision"], "REJECT")
                self.assertEqual(r1["questions"], ["挨拶の言語は英語ですか？"])
                self.assertEqual(r1["notes"], ["軽微な確認事項です。"])
                self.assertEqual(r1["approval_seq"], 1)
                self.assertEqual(
                    r1["brief_sha256"],
                    hashlib.sha256((idir / "brief.md").read_bytes()).hexdigest(),
                )
                self.assertIn("--- brief.md ---", captured_prompts[0])
                self.assertIn("--- SPEC.md ---", captured_prompts[0])
                self.assertIn("--- PLAN.md ---", captured_prompts[0])

                # 2. Retry WITHOUT re-approve -> QUESTIONS_PENDING (exit 5), API not called
                blocked, rc_blocked = intake_review(work, name="demo")
                self.assertEqual(rc_blocked, 5)
                self.assertEqual(blocked["status"], "QUESTIONS_PENDING")
                self.assertEqual(blocked["questions"], ["挨拶の言語は英語ですか？"])
                self.assertEqual(len(captured_prompts), 1)

                # 3. Re-approve (seq=2) -> REJECT without QUESTION
                app2, app2_rc = intake_approve(work, name="demo")
                self.assertEqual(app2_rc, 0)
                self.assertEqual(app2["seq"], 2)

                r2, rc2 = intake_review(work, name="demo")
                self.assertEqual(rc2, 4)
                self.assertEqual(r2["seq"], 2)
                self.assertEqual(r2["decision"], "REJECT")
                self.assertEqual(r2["questions"], [])
                self.assertEqual(r2["approval_seq"], 2)

                # 4. Retry WITHOUT re-approve allowed because r2 had no QUESTION -> APPROVE
                r3, rc3 = intake_review(work, name="demo")
                self.assertEqual(rc3, 0)
                self.assertEqual(r3["seq"], 3)
                self.assertEqual(r3["decision"], "APPROVE")

            # Verify history preserved and root review.json is latest copy
            for seq, expected_dec in ((1, "REJECT"), (2, "REJECT"), (3, "APPROVE")):
                hist_json = json.loads(
                    (idir / "reviews" / str(seq) / "review.json").read_text(encoding="utf-8")
                )
                self.assertEqual(hist_json["decision"], expected_dec)
                self.assertTrue((idir / "reviews" / str(seq) / "review.txt").is_file())
            latest_json = json.loads((idir / "review.json").read_text(encoding="utf-8"))
            self.assertEqual(latest_json["seq"], 3)
            self.assertEqual(latest_json["decision"], "APPROVE")

            rev_events = [e for e in _read_events(work) if e.get("event") == "intake_review"]
            self.assertEqual(len(rev_events), 3)
            self.assertEqual([e["seq"] for e in rev_events], [1, 2, 3])
            self.assertEqual([e["questions_count"] for e in rev_events], [1, 0, 0])
            self.assertEqual(rev_events[2]["input_tokens"], 200)
            self.assertEqual(rev_events[2]["output_tokens"], 40)

    def test_undecided_question_cap_seq_gap_and_api_error(self) -> None:
        from auto_developer.intake import intake_review

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            idir = self._prepare_ready_intake(work)
            (idir / "reviews" / "5").mkdir(parents=True)

            many_questions = "\n".join(f"QUESTION: Q{i}" for i in range(1, 8)) + "\n"
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.intake.call_anthropic_messages",
                    return_value=(many_questions, _fake_usage(response_id="msg_u")),
                ),
            ):
                rec, rc = intake_review(work, name="demo")
            self.assertEqual(rc, 4)
            self.assertEqual(rec["seq"], 6)
            self.assertEqual(rec["decision"], "UNDECIDED")
            self.assertEqual(rec["questions"], ["Q1", "Q2", "Q3", "Q4", "Q5"])

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.intake.call_anthropic_messages",
                    side_effect=CheckerClientError("boom"),
                ),
            ):
                err_rec, err_rc = intake_review(work, name="demo")
            self.assertEqual(err_rc, 1)
            self.assertEqual(err_rec["status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
