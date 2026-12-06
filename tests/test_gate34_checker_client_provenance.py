"""Unit tests for GATE-34: checker_client --extra-file and usage.json provenance."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIENT_PATH = REPO_ROOT / "scripts" / "checker_client.py"


def _load_checker_client() -> ModuleType:
    spec = importlib.util.spec_from_file_location("checker_client", CLIENT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeHTTPResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> Any:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


class TestGate34CheckerClientProvenance(unittest.TestCase):
    def test_no_extra_file_writes_provenance_and_empty_extra_files(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            # Use CRLF in spec_file to verify SHA-256 is computed on raw bytes.
            spec_bytes = b"SPEC\r\nLINE2"
            diff_bytes = b"DIFF\nLINE2"
            spec_file.write_bytes(spec_bytes)
            diff_file.write_bytes(diff_bytes)

            captured_prompts: list[str] = []
            api_response = {
                "id": "msg_gate34_001",
                "model": "claude-sonnet-5-5-20260101",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "OK\nDECISION: APPROVE"}],
                "usage": {"input_tokens": 200, "output_tokens": 15},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                payload = json.loads(req.data.decode("utf-8"))
                captured_prompts.append(payload["messages"][0]["content"])
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
            ):
                rc = client.main(
                    [
                        "--spec-file",
                        str(spec_file),
                        "--diff-file",
                        str(diff_file),
                        "--out",
                        str(out_file),
                        "--model",
                        "claude-sonnet-5-5",
                    ]
                )

            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_prompts), 1)
            self.assertEqual(
                captured_prompts[0],
                client.build_prompt(spec_bytes.decode("utf-8"), diff_bytes.decode("utf-8")),
            )

            usage = json.loads(Path(f"{out_file}.usage.json").read_text(encoding="utf-8"))
            self.assertEqual(usage["model"], "claude-sonnet-5-5-20260101")
            self.assertEqual(usage["input_tokens"], 200)
            self.assertEqual(usage["output_tokens"], 15)
            self.assertEqual(usage["request_model"], "claude-sonnet-5-5")
            self.assertEqual(usage["response_model"], "claude-sonnet-5-5-20260101")
            self.assertEqual(usage["response_id"], "msg_gate34_001")
            self.assertEqual(usage["stop_reason"], "end_turn")
            self.assertEqual(usage["spec_sha256"], hashlib.sha256(spec_bytes).hexdigest())
            self.assertEqual(usage["diff_sha256"], hashlib.sha256(diff_bytes).hexdigest())
            self.assertEqual(usage["extra_files"], [])
            self.assertEqual(
                usage["output_sha256"],
                hashlib.sha256(out_file.read_bytes()).hexdigest(),
            )
            self.assertEqual(usage["client"], "scripts/checker_client.py")

    def test_single_and_multiple_extra_files_preserve_order_and_basename_only(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            dir_a = tmp_path / "secret_dir_a"
            dir_b = tmp_path / "secret_dir_b"
            dir_a.mkdir()
            dir_b.mkdir()
            extra_1 = dir_a / "red_first.json"
            extra_2 = dir_b / "red_first.json"
            extra_3 = dir_b / "refactor.json"
            out_file = tmp_path / "review.txt"

            spec_file.write_text("SPEC", encoding="utf-8")
            diff_file.write_text("DIFF", encoding="utf-8")
            extra_1_bytes = b'{"step": 1}'
            extra_2_bytes = b'{"step": 2}'
            extra_3_bytes = b'{"moved": []}'
            extra_1.write_bytes(extra_1_bytes)
            extra_2.write_bytes(extra_2_bytes)
            extra_3.write_bytes(extra_3_bytes)

            captured_prompts: list[str] = []
            api_response = {
                "content": [{"type": "text", "text": "DECISION: APPROVE"}],
                "usage": {"input_tokens": 300, "output_tokens": 10},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                payload = json.loads(req.data.decode("utf-8"))
                captured_prompts.append(payload["messages"][0]["content"])
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
            ):
                rc = client.main(
                    [
                        "--spec-file",
                        str(spec_file),
                        "--diff-file",
                        str(diff_file),
                        "--extra-file",
                        str(extra_1),
                        "--extra-file",
                        str(extra_2),
                        "--extra-file",
                        str(extra_3),
                        "--out",
                        str(out_file),
                        "--model",
                        "claude-sonnet-5-5",
                    ]
                )

            self.assertEqual(rc, 0)
            prompt = captured_prompts[0]
            self.assertNotIn("secret_dir_a", prompt)
            self.assertNotIn("secret_dir_b", prompt)
            idx_diff = prompt.index("--- GIT DIFF ---\nDIFF")
            idx_e1 = prompt.index('--- red_first.json ---\n{"step": 1}')
            idx_e2 = prompt.index('--- red_first.json ---\n{"step": 2}')
            idx_e3 = prompt.index('--- refactor.json ---\n{"moved": []}')
            self.assertLess(idx_diff, idx_e1)
            self.assertLess(idx_e1, idx_e2)
            self.assertLess(idx_e2, idx_e3)

            usage = json.loads(Path(f"{out_file}.usage.json").read_text(encoding="utf-8"))
            self.assertIsNone(usage["response_model"])
            self.assertIsNone(usage["response_id"])
            self.assertIsNone(usage["stop_reason"])
            self.assertEqual(usage["model"], "claude-sonnet-5-5")
            self.assertEqual(usage["request_model"], "claude-sonnet-5-5")
            self.assertEqual(
                usage["extra_files"],
                [
                    {
                        "name": "red_first.json",
                        "sha256": hashlib.sha256(extra_1_bytes).hexdigest(),
                    },
                    {
                        "name": "red_first.json",
                        "sha256": hashlib.sha256(extra_2_bytes).hexdigest(),
                    },
                    {
                        "name": "refactor.json",
                        "sha256": hashlib.sha256(extra_3_bytes).hexdigest(),
                    },
                ],
            )

    def test_missing_or_non_utf8_extra_file_fails_without_writing_outputs(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            missing_extra = tmp_path / "missing.json"
            bad_utf8_extra = tmp_path / "bad_extra.json"
            bad_utf8_extra.write_bytes(b"\xff\xfe\x00\x01")

            for bad_path in (missing_extra, bad_utf8_extra):
                with self.subTest(bad_path=bad_path.name):
                    stderr_buf = io.StringIO()
                    with (
                        patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                        patch("urllib.request.urlopen") as mock_urlopen,
                        contextlib.redirect_stderr(stderr_buf),
                    ):
                        rc = client.main(
                            [
                                "--spec-file",
                                str(spec_file),
                                "--diff-file",
                                str(diff_file),
                                "--extra-file",
                                str(bad_path),
                                "--out",
                                str(out_file),
                            ]
                        )
                    self.assertEqual(rc, 1)
                    self.assertNotEqual(stderr_buf.getvalue(), "")
                    mock_urlopen.assert_not_called()
                    self.assertFalse(out_file.exists())
                    self.assertFalse(Path(f"{out_file}.usage.json").exists())


if __name__ == "__main__":
    unittest.main()
