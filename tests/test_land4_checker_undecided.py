"""Tests for LAND-4: CHECKER_UNDECIDED marker in record-review and land finish retry."""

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

from auto_developer.land import land_begin, land_finish

REPO_ROOT = Path(__file__).resolve().parent.parent
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_root = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing}" if existing else src_root
    return env


def _run_auto_dev_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer", "--work-dir", str(cwd), *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=True,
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


def _write_usage_for(
    *,
    spec_file: Path,
    diff_file: Path,
    out_file: Path,
    extra_files: Sequence[Path] | None,
    request_model: str,
    client_name: str,
    bad_output_sha: bool = False,
) -> None:
    usage = {
        "model": "claude-sonnet-5-5",
        "input_tokens": 50,
        "output_tokens": 20,
        "request_model": request_model,
        "response_model": "claude-sonnet-5-5",
        "response_id": "msg_land4",
        "stop_reason": "end_turn",
        "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(),
        "diff_sha256": hashlib.sha256(diff_file.read_bytes()).hexdigest(),
        "extra_files": [
            {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in (extra_files or ())
        ],
        "output_sha256": "0" * 64
        if bad_output_sha
        else hashlib.sha256(out_file.read_bytes()).hexdigest(),
        "client": client_name,
    }
    out_file.with_name(f"{out_file.name}.usage.json").write_text(
        json.dumps(usage, indent=2) + "\n",
        encoding="utf-8",
    )


class TestLand4CheckerUndecided(unittest.TestCase):
    def test_record_review_undecided_emits_marker_before_policy_violation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            v_proc = _run_auto_dev_cli(
                repo, "verify-step", "--checkpoint", head, "--task-id", "1"
            )
            self.assertEqual(v_proc.returncode, 0, v_proc.stderr)

            rdir = repo / ".dev" / "review_in"
            ri_proc = _run_auto_dev_cli(
                repo, "review-input", "--task-id", "1", "--out-dir", str(rdir)
            )
            self.assertEqual(ri_proc.returncode, 0, ri_proc.stderr)

            out_file = rdir / "checker_output.txt"
            out_file.write_text("truncated output without verdict", encoding="utf-8")
            _write_usage_for(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            rr_proc = _run_auto_dev_cli(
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
            )
            self.assertEqual(rr_proc.returncode, 4)
            lines = [line.strip() for line in rr_proc.stderr.splitlines() if line.strip()]
            self.assertIn("CHECKER_UNDECIDED: 1", lines)
            idx_undecided = lines.index("CHECKER_UNDECIDED: 1")
            idx_policy = next(
                i for i, line in enumerate(lines) if line.startswith("CHECKER_POLICY_VIOLATION:")
            )
            self.assertEqual(idx_undecided + 1, idx_policy)

    def test_record_review_provenance_mismatch_and_decided_do_not_emit_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            head = _init_repo(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            self.assertEqual(
                _run_auto_dev_cli(
                    repo, "verify-step", "--checkpoint", head, "--task-id", "1"
                ).returncode,
                0,
            )
            rdir = repo / ".dev" / "review_in"
            self.assertEqual(
                _run_auto_dev_cli(
                    repo, "review-input", "--task-id", "1", "--out-dir", str(rdir)
                ).returncode,
                0,
            )

            out_file = rdir / "checker_output.txt"
            out_file.write_text("truncated", encoding="utf-8")
            _write_usage_for(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
                bad_output_sha=True,
            )
            bad_prov = _run_auto_dev_cli(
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
            )
            self.assertEqual(bad_prov.returncode, 4)
            self.assertNotIn("CHECKER_UNDECIDED:", bad_prov.stderr)

            out_file.write_text("Looks good.\nDECISION: APPROVE\n", encoding="utf-8")
            _write_usage_for(
                spec_file=rdir / "spec_excerpt.md",
                diff_file=rdir / "diff.patch",
                out_file=out_file,
                extra_files=(),
                request_model=CHECKER,
                client_name="scripts/checker_client.py",
            )
            ok_proc = _run_auto_dev_cli(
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
            )
            self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
            self.assertNotIn("CHECKER_UNDECIDED:", ok_proc.stderr)

    def test_land_finish_retries_only_on_checker_undecided_marker(self) -> None:
        # 1. Marker present even without "DECISION" in stderr -> retries once and commits
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            from auto_developer import land as land_mod

            real_run_auto_dev = land_mod._run_auto_dev
            rr_calls = 0

            def intercept_run_auto_dev(
                work_dir: Path,
                sub_args: Sequence[str],
                **kwargs: Any,
            ) -> subprocess.CompletedProcess[str]:
                nonlocal rr_calls
                if sub_args and sub_args[0] == "record-review":
                    rr_calls += 1
                    if rr_calls == 1:
                        return subprocess.CompletedProcess(
                            args=list(sub_args),
                            returncode=4,
                            stdout="",
                            stderr="CHECKER_UNDECIDED: 1\nCHECKER_POLICY_VIOLATION: custom wording without keyword\n",
                        )
                return real_run_auto_dev(work_dir, sub_args, **kwargs)

            outputs = iter(["Truncated", "Looks good.\nDECISION: APPROVE\n"])
            checker_calls = 0

            def fake_run_checker(**kwargs: Any) -> int:
                nonlocal checker_calls
                checker_calls += 1
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(next(outputs), encoding="utf-8")
                _write_usage_for(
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
                patch("auto_developer.land._run_auto_dev", side_effect=intercept_run_auto_dev),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["status"], "COMMITTED")
            self.assertEqual(checker_calls, 2)

        # 2. Exit 4 containing "DECISION" in stderr but NO CHECKER_UNDECIDED: marker -> does NOT retry
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            from auto_developer import land as land_mod

            real_run_auto_dev = land_mod._run_auto_dev

            def intercept_no_marker(
                work_dir: Path,
                sub_args: Sequence[str],
                **kwargs: Any,
            ) -> subprocess.CompletedProcess[str]:
                if sub_args and sub_args[0] == "record-review":
                    return subprocess.CompletedProcess(
                        args=list(sub_args),
                        returncode=4,
                        stdout="",
                        stderr="CHECKER_POLICY_VIOLATION: DECISION mismatch without undecided marker\n",
                    )
                return real_run_auto_dev(work_dir, sub_args, **kwargs)

            checker_calls = 0

            def fake_run_checker(**kwargs: Any) -> int:
                nonlocal checker_calls
                checker_calls += 1
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("DECISION: APPROVE\n", encoding="utf-8")
                _write_usage_for(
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
                patch("auto_developer.land._run_auto_dev", side_effect=intercept_no_marker),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 5)
            self.assertEqual(payload["status"], "HALTED")
            self.assertIsNone(payload["rollback"])
            self.assertEqual(checker_calls, 1)

        # 3. End-to-end with real record-review: undecided twice -> 2 calls and HALTED without rollback
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")
            checker_calls = 0

            def always_undecided(**kwargs: Any) -> int:
                nonlocal checker_calls
                checker_calls += 1
                out_file: Path = kwargs["out_file"]
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text("No decision", encoding="utf-8")
                _write_usage_for(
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
                patch("auto_developer.land.run_checker", side_effect=always_undecided),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 5)
            self.assertEqual(payload["status"], "HALTED")
            self.assertIsNone(payload["rollback"])
            self.assertEqual(checker_calls, 2)


if __name__ == "__main__":
    unittest.main()
