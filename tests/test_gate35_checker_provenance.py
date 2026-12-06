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


class TestGate35CheckerProvenance(unittest.TestCase):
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
        self._verify_ok()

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

    def _prepare_review_inputs(
        self, subdir: str, checker_bytes: bytes = b"Looks good.\nDECISION: APPROVE\n"
    ) -> tuple[Path, Path, Path]:
        io_dir = self.io / subdir
        io_dir.mkdir(parents=True, exist_ok=True)
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(io_dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        diff_file = io_dir / "diff.patch"
        spec_file = io_dir / "spec_excerpt.md"
        out_file = io_dir / "review.txt"
        out_file.write_bytes(checker_bytes)
        return out_file, diff_file, spec_file

    def _make_usage(
        self,
        out_file: Path,
        diff_file: Path,
        spec_file: Path,
        **overrides: Any,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "model": CHECKER,
            "input_tokens": 100,
            "output_tokens": 20,
            "request_model": CHECKER,
            "response_model": f"{CHECKER}-20260101",
            "response_id": "msg_01ABC",
            "stop_reason": "end_turn",
            "spec_sha256": _sha256(spec_file),
            "diff_sha256": _sha256(diff_file),
            "extra_files": [{"name": "red_first.json", "sha256": "deadbeef"}],
            "output_sha256": _sha256(out_file),
        }
        data.update(overrides)
        return data

    def _record_review(
        self,
        out_file: Path,
        diff_file: Path,
        spec_file: Path,
        *,
        checker_model: str = CHECKER,
        checker_family: str | None = None,
        checker_usage: Path | None = None,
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
            "gate35 test",
        ]
        if checker_family is not None:
            cmd.extend(["--checker-family", checker_family])
        if checker_usage is not None:
            cmd.extend(["--checker-usage", str(checker_usage)])
        return self._orch(*cmd)

    def _read_latest_review(self) -> dict[str, Any]:
        p = self.repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json"
        data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        return data

    def _read_history_review(self, seq: int = 1) -> dict[str, Any]:
        p = self.repo / ".git" / "nightly_evidence" / "reviews" / "task_1" / "history" / str(seq) / "review.json"
        data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        return data

    def _read_events(self) -> list[dict[str, Any]]:
        p = self.repo / ".git" / "nightly_evidence" / "events.jsonl"
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _assert_no_review_written(self) -> None:
        reviews_dir = self.repo / ".git" / "nightly_evidence" / "reviews"
        self.assertFalse((reviews_dir / "task_1.json").exists())
        self.assertFalse((reviews_dir / "task_1" / "history" / "1" / "review.json").exists())

    def test_absent_when_no_usage_file(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("absent")
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        expected = {"status": "ABSENT"}
        self.assertEqual(self._read_latest_review().get("checker_provenance"), expected)
        self.assertEqual(self._read_history_review().get("checker_provenance"), expected)

        review_events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(review_events), 1)
        self.assertEqual(review_events[0].get("checker_provenance"), "ABSENT")

    def test_verified_via_sidecar_usage_file(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("sidecar")
        usage_path = Path(f"{out_file}.usage.json")
        usage_data = self._make_usage(out_file, diff_file, spec_file)
        usage_path.write_text(json.dumps(usage_data), encoding="utf-8")

        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)

        expected = {
            "status": "VERIFIED",
            "request_model": CHECKER,
            "response_model": f"{CHECKER}-20260101",
            "response_id": "msg_01ABC",
            "stop_reason": "end_turn",
            "extra_files": [{"name": "red_first.json", "sha256": "deadbeef"}],
        }
        self.assertEqual(self._read_latest_review().get("checker_provenance"), expected)
        self.assertEqual(self._read_history_review().get("checker_provenance"), expected)

        review_events = [e for e in self._read_events() if e.get("event") == "checker_review"]
        self.assertEqual(len(review_events), 1)
        self.assertEqual(review_events[0].get("checker_provenance"), "VERIFIED")

    def test_verified_via_explicit_checker_usage_path(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("explicit")
        custom_usage = self.io / "explicit" / "custom_provenance.json"
        custom_usage.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file)),
            encoding="utf-8",
        )

        res = self._record_review(out_file, diff_file, spec_file, checker_usage=custom_usage)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._read_latest_review()["checker_provenance"]["status"], "VERIFIED")

    def test_explicit_checker_usage_missing_fails_with_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("explicit_missing")
        missing = self.io / "explicit_missing" / "missing.usage.json"

        res = self._record_review(out_file, diff_file, spec_file, checker_usage=missing)
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self._assert_no_review_written()

    def test_invalid_json_and_missing_fields_fail_with_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("invalid_json")
        usage_path = Path(f"{out_file}.usage.json")
        usage_path.write_text("{not valid json", encoding="utf-8")

        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self._assert_no_review_written()

        for required_key in ("output_sha256", "spec_sha256", "diff_sha256", "request_model"):
            with self.subTest(missing_key=required_key):
                data = self._make_usage(out_file, diff_file, spec_file)
                del data[required_key]
                usage_path.write_text(json.dumps(data), encoding="utf-8")
                res = self._record_review(out_file, diff_file, spec_file)
                self.assertEqual(res.returncode, 4)
                self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
                self.assertIn(required_key, res.stderr)
                self._assert_no_review_written()

    def test_hash_mismatches_fail_with_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs(
            "hash_mismatch", checker_bytes=b"Looks good.\r\nDECISION: APPROVE\r\n"
        )
        usage_path = Path(f"{out_file}.usage.json")

        # 1. Exact byte check: LF hash must not match CRLF file
        lf_hash = hashlib.sha256(b"Looks good.\nDECISION: APPROVE\n").hexdigest()
        usage_path.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file, output_sha256=lf_hash)),
            encoding="utf-8",
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self.assertIn("output_sha256", res.stderr)
        self._assert_no_review_written()

        # 2. spec_sha256 and diff_sha256 mismatches
        for key in ("spec_sha256", "diff_sha256"):
            with self.subTest(key=key):
                data = self._make_usage(out_file, diff_file, spec_file, **{key: "0" * 64})
                usage_path.write_text(json.dumps(data), encoding="utf-8")
                res = self._record_review(out_file, diff_file, spec_file)
                self.assertEqual(res.returncode, 4)
                self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
                self.assertIn(key, res.stderr)
                self._assert_no_review_written()

    def test_request_and_response_model_mismatches_fail_with_rc4(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("model_mismatch")
        usage_path = Path(f"{out_file}.usage.json")

        # request_model mismatch
        usage_path.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file, request_model="claude-opus-4-1")),
            encoding="utf-8",
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self.assertIn("request_model", res.stderr)
        self._assert_no_review_written()

        # response_model family mismatch
        usage_path.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file, response_model="gemini-2.5-pro")),
            encoding="utf-8",
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res.stderr)
        self.assertIn("response_model", res.stderr)
        self._assert_no_review_written()

    def test_response_model_none_is_verified(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("resp_none")
        usage_path = Path(f"{out_file}.usage.json")
        usage_path.write_text(
            json.dumps(
                self._make_usage(
                    out_file,
                    diff_file,
                    spec_file,
                    response_model=None,
                    response_id=None,
                    stop_reason=None,
                )
            ),
            encoding="utf-8",
        )
        res = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res.returncode, 0, res.stderr)
        prov = self._read_latest_review()["checker_provenance"]
        self.assertEqual(prov["status"], "VERIFIED")
        self.assertIsNone(prov["response_model"])

    def test_response_model_with_explicit_checker_family(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs("explicit_fam")
        usage_path = Path(f"{out_file}.usage.json")

        # Custom checker model with explicit family 'claude', response_model is claude
        usage_path.write_text(
            json.dumps(
                self._make_usage(
                    out_file,
                    diff_file,
                    spec_file,
                    request_model="my-custom-checker",
                    response_model="claude-sonnet-5-5",
                )
            ),
            encoding="utf-8",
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

        # Same custom checker model + explicit family 'claude', but response_model is gemini -> rc=4
        usage_path.write_text(
            json.dumps(
                self._make_usage(
                    out_file,
                    diff_file,
                    spec_file,
                    request_model="my-custom-checker",
                    response_model="gemini-2.5-pro",
                )
            ),
            encoding="utf-8",
        )
        res2 = self._record_review(
            out_file,
            diff_file,
            spec_file,
            checker_model="my-custom-checker",
            checker_family="claude",
        )
        self.assertEqual(res2.returncode, 4)
        self.assertIn("CHECKER_POLICY_VIOLATION:", res2.stderr)

    def test_undecided_output_still_verifies_provenance(self) -> None:
        out_file, diff_file, spec_file = self._prepare_review_inputs(
            "undecided", checker_bytes=b"No decision line here.\n"
        )
        usage_path = Path(f"{out_file}.usage.json")

        # 1. Mismatched provenance -> rc=4 and NO history record written
        usage_path.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file, output_sha256="f" * 64)),
            encoding="utf-8",
        )
        res_bad = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res_bad.returncode, 4)
        self.assertIn("output_sha256", res_bad.stderr)
        self._assert_no_review_written()

        # 2. Valid provenance -> rc=4 (missing DECISION), history record HAS VERIFIED provenance
        usage_path.write_text(
            json.dumps(self._make_usage(out_file, diff_file, spec_file)),
            encoding="utf-8",
        )
        res_ok = self._record_review(out_file, diff_file, spec_file)
        self.assertEqual(res_ok.returncode, 4)
        self.assertIn("DECISION", res_ok.stderr)
        hist = self._read_history_review(1)
        self.assertEqual(hist["checker_provenance"]["status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
