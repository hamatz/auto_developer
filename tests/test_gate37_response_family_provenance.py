from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ORCH = REPO_ROOT / "scripts" / "nightly_orchestrator.py"
SPEC_TEXT = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "- [ ] **APP-1**: `ok()` は True を返す。\n"
)
MAKER = "gemini-4-hydrogen-medium"
CHECKER = "claude-sonnet-5-5"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestGate37ResponseFamilyProvenance(unittest.TestCase):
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
        self.checkpoint = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True, check=True
        ).stdout.strip()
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

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _orch(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ORCH), "--plan", str(self.plan), *args],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def _prepare_inputs(self, subdir: str) -> tuple[Path, Path, Path]:
        io_dir = self.io / subdir
        io_dir.mkdir(parents=True, exist_ok=True)
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(io_dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        diff_file = io_dir / "diff.patch"
        spec_file = io_dir / "spec_excerpt.md"
        out_file = io_dir / "review.txt"
        out_file.write_bytes(b"Looks good.\nDECISION: APPROVE\n")
        return out_file, diff_file, spec_file

    def _write_usage(
        self,
        out_file: Path,
        diff_file: Path,
        spec_file: Path,
        *,
        request_model: str,
        response_model: str | None,
    ) -> Path:
        usage_path = Path(f"{out_file}.usage.json")
        data: dict[str, Any] = {
            "model": request_model,
            "input_tokens": 100,
            "output_tokens": 20,
            "request_model": request_model,
            "response_model": response_model,
            "response_id": "msg_01XYZ",
            "stop_reason": "end_turn",
            "spec_sha256": _sha256(spec_file),
            "diff_sha256": _sha256(diff_file),
            "output_sha256": _sha256(out_file),
        }
        usage_path.write_text(json.dumps(data), encoding="utf-8")
        return usage_path

    def _record_review(
        self,
        out_file: Path,
        diff_file: Path,
        spec_file: Path,
        *,
        checker_model: str,
        checker_family: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = [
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
            checker_model,
            "--reason",
            "gate37 test",
        ]
        if checker_family is not None:
            cmd.extend(["--checker-family", checker_family])
        return self._orch(*cmd)

    def _assert_no_review_written(self) -> None:
        reviews_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        self.assertFalse((reviews_dir / "task_1.json").exists())
        self.assertFalse((reviews_dir / "task_1" / "history" / "1" / "review.json").exists())

    def _read_latest_review(self) -> dict[str, Any]:
        p = self.repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json"
        data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        return data

    def test_unknown_response_model_with_explicit_checker_family_fails_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("unknown_resp_explicit_fam")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model="my-custom-checker",
            response_model="mystery-model-9",
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="my-custom-checker",
            checker_family="claude",
        )
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self._assert_no_review_written()

    def test_unknown_response_model_and_unknown_checker_model_fails_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("both_unknown")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model="mystery-checker-1",
            response_model="mystery-model-2",
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="mystery-checker-1",
            checker_family=None,
        )
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self._assert_no_review_written()

    def test_known_dated_response_model_matches_explicit_checker_family(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("known_dated_explicit_fam")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model="my-custom-checker",
            response_model="claude-sonnet-5-5-20260101",
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="my-custom-checker",
            checker_family="claude",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._read_latest_review()["checker_provenance"]["status"], "VERIFIED")

    def test_known_different_family_response_model_fails_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("different_fam")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model="my-custom-checker",
            response_model="gemini-2.5-pro",
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="my-custom-checker",
            checker_family="claude",
        )
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self._assert_no_review_written()

    def test_known_response_model_without_checker_family_is_verified(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("known_no_fam")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model=CHECKER,
            response_model=f"{CHECKER}-20260101",
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model=CHECKER,
            checker_family=None,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._read_latest_review()["checker_provenance"]["status"], "VERIFIED")

    def test_response_model_none_with_explicit_checker_family_is_verified(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("resp_none_explicit_fam")
        self._write_usage(
            out_file,
            diff_file,
            spec_file,
            request_model="my-custom-checker",
            response_model=None,
        )
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="my-custom-checker",
            checker_family="claude",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        prov = self._read_latest_review()["checker_provenance"]
        self.assertEqual(prov["status"], "VERIFIED")
        self.assertIsNone(prov["response_model"])

    def test_absent_when_no_usage_file(self) -> None:
        out_file, diff_file, spec_file = self._prepare_inputs("absent")
        res = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model=CHECKER,
            checker_family=None,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._read_latest_review()["checker_provenance"], {"status": "ABSENT"})


if __name__ == "__main__":
    unittest.main()
