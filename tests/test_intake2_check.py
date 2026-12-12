"""Tests for INTAKE-2: auto-dev intake check."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return env


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


VALID_BRIEF = """\
# Brief

| ID | シナリオ |
| --- | --- |
| S-1 | ユーザーが開いて挨拶を見る |
| S-2 | ボタンを押して件数を増やす |
"""

VALID_SPEC = """\
# SPEC

## 要件
- [ ] **APP-1 挨拶を表示する**（シナリオ: S-1）: 初期画面に Hello を出す。
- [ ] **APP-2 件数を増やす**（シナリオ: S-2）: クリックごとに +1 する。

## 不変条件
- 外部通信を行わない。
"""

VALID_PLAN = """\
# PLAN

## 現在の目標
- Phase 1: demo app

## ステップ
- [ ] 1. 挨拶表示を実装する（Red: Hello が表示されない）（APP-1）
- [ ] 2. カウンターを実装する（Red: 件数が増えない）（APP-2）
"""


def _setup_intake(
    work: Path,
    *,
    name: str = "demo",
    brief: str | None = VALID_BRIEF,
    spec: str | None = VALID_SPEC,
    plan: str | None = VALID_PLAN,
    approve: bool = True,
) -> Path:
    self_rc = _run_cli(work, "intake", "start", "--name", name).returncode
    assert self_rc == 0
    idir = work / ".dev" / "intake" / name
    if brief is not None:
        (idir / "brief.md").write_text(brief, encoding="utf-8")
    if spec is not None:
        (idir / "draft" / "SPEC.md").write_text(spec, encoding="utf-8")
    if plan is not None:
        (idir / "draft" / "PLAN.md").write_text(plan, encoding="utf-8")
    if approve and brief is not None:
        assert _run_cli(work, "intake", "approve", "--name", name).returncode == 0
    return idir


class TestIntake2Check(unittest.TestCase):
    def test_valid_intake_returns_ok_exit_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _setup_intake(work)
            proc = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "OK")
            self.assertEqual(payload["errors"], [])

    def test_invalid_name_returns_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            proc = _run_cli(work, "intake", "check", "--name", "Bad_Name")
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    def test_missing_files_and_stale_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _setup_intake(work, approve=False)
            p_unapproved = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(p_unapproved.returncode, 3)
            self.assertEqual(json.loads(p_unapproved.stdout)["status"], "NG")

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            idir = _setup_intake(work)
            (idir / "brief.md").write_text(VALID_BRIEF + "\n追記\n", encoding="utf-8")
            p_stale = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(p_stale.returncode, 3)
            errors = json.loads(p_stale.stdout)["errors"]
            self.assertTrue(any("approval" in e.lower() or "brief" in e.lower() for e in errors))

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            _setup_intake(work, spec=None, plan=None)
            p_missing = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(p_missing.returncode, 3)
            self.assertGreaterEqual(len(json.loads(p_missing.stdout)["errors"]), 2)

    def test_scenario_and_requirement_link_checks(self) -> None:
        cases = {
            "no_scenarios": (
                "# Brief\n\nNo table here.\n",
                VALID_SPEC,
                VALID_PLAN,
            ),
            "dup_scenario": (
                "| S-1 | a |\n| S-1 | b |\n",
                VALID_SPEC,
                VALID_PLAN,
            ),
            "dup_req": (
                VALID_BRIEF,
                "# SPEC\n\n- [ ] **APP-1 A**（シナリオ: S-1）\n- [ ] **APP-1 B**（シナリオ: S-2）\n\n## 不変条件\n",
                VALID_PLAN,
            ),
            "missing_scenario_ref": (
                VALID_BRIEF,
                "# SPEC\n\n- [ ] **APP-1 A**\n- [ ] **APP-2 B**（シナリオ: S-2）\n\n## 不変条件\n",
                VALID_PLAN,
            ),
            "unknown_scenario_ref": (
                VALID_BRIEF,
                "# SPEC\n\n- [ ] **APP-1 A**（シナリオ: S-1, S-9）\n- [ ] **APP-2 B**（シナリオ: S-2）\n\n## 不変条件\n",
                VALID_PLAN,
            ),
            "uncovered_scenario": (
                VALID_BRIEF + "| S-3 | 未カバー |\n",
                VALID_SPEC,
                VALID_PLAN,
            ),
            "missing_invariants": (
                VALID_BRIEF,
                "# SPEC\n\n- [ ] **APP-1 A**（シナリオ: S-1）\n- [ ] **APP-2 B**（シナリオ: S-2）\n",
                VALID_PLAN,
            ),
            "missing_plan_sections": (
                VALID_BRIEF,
                VALID_SPEC,
                "# PLAN\n\n- [ ] 1. foo（Red: bar）（APP-1, APP-2）\n",
            ),
            "missing_red": (
                VALID_BRIEF,
                VALID_SPEC,
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n- [ ] 1. foo（APP-1, APP-2）\n",
            ),
            "unknown_req_in_plan": (
                VALID_BRIEF,
                VALID_SPEC,
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n- [ ] 1. foo（Red: bar）（APP-1, APP-9）\n",
            ),
            "uncovered_req_in_plan": (
                VALID_BRIEF,
                VALID_SPEC,
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n- [ ] 1. foo（Red: bar）（APP-1）\n",
            ),
        }
        for label, (brief, spec, plan) in cases.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                _setup_intake(work, brief=brief, spec=spec, plan=plan)
                proc = _run_cli(work, "intake", "check", "--name", "demo")
                self.assertEqual(proc.returncode, 3, f"{label}: {proc.stdout}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "NG")
                self.assertTrue(payload["errors"])

    def test_step_title_and_red_length_boundaries(self) -> None:
        body_60 = "あ" * 60
        body_61 = "あ" * 61
        red_60 = "い" * 60
        red_61 = "い" * 61

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            plan_ok = (
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n"
                f"- [ ] 1. {body_60}（Red: {red_60}）（APP-1, APP-2）\n"
            )
            _setup_intake(work, plan=plan_ok)
            proc = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(proc.returncode, 0, proc.stdout)

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            plan_body_long = (
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n"
                f"- [ ] 1. {body_61}（Red: short）（APP-1, APP-2）\n"
            )
            _setup_intake(work, plan=plan_body_long)
            proc = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(proc.returncode, 3, proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["status"], "NG")

        with tempfile.TemporaryDirectory() as tmp_dir:
            work = Path(tmp_dir)
            plan_red_long = (
                "# PLAN\n\n## 現在の目標\n- demo\n\n## ステップ\n"
                f"- [ ] 1. short（Red: {red_61}）（APP-1, APP-2）\n"
            )
            _setup_intake(work, plan=plan_red_long)
            proc = _run_cli(work, "intake", "check", "--name", "demo")
            self.assertEqual(proc.returncode, 3, proc.stdout)
            self.assertEqual(json.loads(proc.stdout)["status"], "NG")

    def test_unresolved_markers_rejected_in_any_file(self) -> None:
        for marker in ("TBD", "TODO", "未定", "要確認", "??", "？？"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as tmp_dir:
                work = Path(tmp_dir)
                _setup_intake(work, spec=VALID_SPEC + f"\n{marker}\n")
                proc = _run_cli(work, "intake", "check", "--name", "demo")
                self.assertEqual(proc.returncode, 3, f"{marker}: {proc.stdout}")
                errors = json.loads(proc.stdout)["errors"]
                self.assertTrue(any(marker in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
