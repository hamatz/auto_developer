"""Tests for LAND-7: missing or mistyped review fields never abort `land finish`."""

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
from auto_developer.land import _build_review_event_fields, land_begin, land_finish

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
        "input_tokens": 100,
        "output_tokens": 40,
        "request_model": request_model,
        "response_model": CHECKER,
        "response_id": "msg_land7",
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


def _make_fake_checker(text: str) -> Any:
    def fake_run_checker(**kwargs: Any) -> int:
        out_file: Path = kwargs["out_file"]
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(text, encoding="utf-8")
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


def _read_land_finish_events(repo_dir: Path) -> list[dict[str, Any]]:
    events_path = repo_dir / ".git" / "nightly_evidence" / "events.jsonl"
    rows = [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [row for row in rows if row.get("event") == "land_finish"]


class TestLand7EventFieldsResilient(unittest.TestCase):
    def test_build_review_event_fields_handles_missing_and_mistyped_values(self) -> None:
        self.assertEqual(_build_review_event_fields({}), {})
        self.assertEqual(_build_review_event_fields(None), {})  # type: ignore[arg-type]
        self.assertEqual(_build_review_event_fields("invalid"), {})  # type: ignore[arg-type]

        mistyped: dict[str, Any] = {
            "decision": 123,
            "provenance": None,
            "checker_model": ["list"],
            "notes": "not-a-list-string",
            "note_confirmations": 99,
            "tokens": {"input": True, "output": "50"},
        }
        self.assertEqual(_build_review_event_fields(mistyped), {})

        partial: dict[str, Any] = {
            "decision": "APPROVE",
            "notes": ["issue"],
            "note_confirmations": "bad-type",
            "tokens": {"input": 42, "output": False},
        }
        self.assertEqual(
            _build_review_event_fields(partial),
            {"decision": "APPROVE", "notes_count": 1, "input_tokens": 42},
        )

    def test_land_finish_commits_when_review_info_missing_or_mistyped(self) -> None:
        for bad_info in (
            {},
            {"decision": None, "notes": "oops", "tokens": "bad"},
        ):
            with self.subTest(bad_info=bad_info), tempfile.TemporaryDirectory() as tmp_dir:
                repo = Path(tmp_dir)
                init_sha = _init_repo(repo)
                land_begin(repo)
                (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

                real_review_stage = land_mod._run_review_stage
                override_info = dict(bad_info)

                def wrapped_review_stage(
                    *args: Any,
                    _real: Any = real_review_stage,
                    _override: dict[str, Any] = override_info,
                    **kwargs: Any,
                ) -> dict[str, Any]:
                    res: dict[str, Any] = _real(*args, **kwargs)
                    res["review_info"] = dict(_override)
                    return res

                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    patch(
                        "auto_developer.land.run_checker",
                        side_effect=_make_fake_checker("DECISION: APPROVE\n"),
                    ),
                    patch(
                        "auto_developer.land._run_review_stage",
                        side_effect=wrapped_review_stage,
                    ),
                ):
                    payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

                self.assertEqual(rc, 0, payload)
                self.assertEqual(payload["status"], "COMMITTED")
                self.assertNotEqual(_git(repo, "rev-parse", "HEAD").stdout.strip(), init_sha)
                events = _read_land_finish_events(repo)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["status"], "COMMITTED")

    def test_land_finish_survives_exception_while_building_review_fields(self) -> None:
        # 1. COMMITTED still succeeds and commits
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            init_sha = _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker("DECISION: APPROVE\n"),
                ),
                patch(
                    "auto_developer.land._build_review_event_fields",
                    side_effect=RuntimeError("boom"),
                ),
            ):
                payload, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 0, payload)
            self.assertEqual(payload["status"], "COMMITTED")
            self.assertNotEqual(_git(repo, "rev-parse", "HEAD").stdout.strip(), init_sha)
            events = _read_land_finish_events(repo)
            self.assertEqual([e["status"] for e in events], ["COMMITTED"])

        # 2. REJECTED and 2nd-REJECT HALTED still return rc 11 and 5
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            _init_repo(repo)
            land_begin(repo)
            (repo / "app.py").write_text("def ok():\n    return True\n", encoding="utf-8")

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker("NOTE: defect\nDECISION: REJECT\n"),
                ),
                patch(
                    "auto_developer.land._build_review_event_fields",
                    side_effect=RuntimeError("boom"),
                ),
            ):
                rej, rc1 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)
                halt, rc2 = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc1, 11, rej)
            self.assertEqual(rej["status"], "REJECTED")
            self.assertEqual(rc2, 5, halt)
            self.assertEqual(halt["status"], "HALTED")
            events = _read_land_finish_events(repo)
            self.assertEqual([e["status"] for e in events], ["REJECTED", "HALTED"])

        # 3. commit-step refused HALTED still returns rc 5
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
                        stderr="CHECKER_POLICY_VIOLATION: refused\n",
                    )
                return real_run_auto_dev(work_dir, sub_args, **kwargs)

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch(
                    "auto_developer.land.run_checker",
                    side_effect=_make_fake_checker("DECISION: APPROVE\n"),
                ),
                patch("auto_developer.land._run_auto_dev", side_effect=refuse_commit),
                patch(
                    "auto_developer.land._build_review_event_fields",
                    side_effect=RuntimeError("boom"),
                ),
            ):
                halt, rc = land_finish(repo, maker_model=MAKER, checker_model=CHECKER)

            self.assertEqual(rc, 5, halt)
            self.assertEqual(halt["status"], "HALTED")


if __name__ == "__main__":
    unittest.main()
