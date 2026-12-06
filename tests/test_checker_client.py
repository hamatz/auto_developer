"""Unit tests for scripts/checker_client.py (EVAL-1)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIENT_PATH = REPO_ROOT / "scripts" / "checker_client.py"
PROMPTS_PATH = REPO_ROOT / "PROMPTS.md"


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


def _extract_prompts_md_checker_block() -> str:
    content = PROMPTS_PATH.read_text(encoding="utf-8")
    match = re.search(
        r"### Checker 無記憶査読プロンプト\s*\n```text\n(.*?)\n```",
        content,
        re.DOTALL,
    )
    assert match is not None, "Checker prompt block not found in PROMPTS.md"
    return match.group(1)


class TestCheckerClient(unittest.TestCase):
    def test_checker_prompt_matches_prompts_md(self) -> None:
        client = _load_checker_client()
        self.assertEqual(client.CHECKER_PROMPT, _extract_prompts_md_checker_block())

    def test_build_prompt_order_and_no_file_paths(self) -> None:
        client = _load_checker_client()
        prompt = client.build_prompt("SPEC_BODY", "DIFF_BODY")
        self.assertTrue(prompt.startswith(client.CHECKER_PROMPT))
        spec_idx = prompt.index("--- SPEC.md ---\nSPEC_BODY")
        diff_idx = prompt.index("--- GIT DIFF ---\nDIFF_BODY")
        self.assertLess(spec_idx, diff_idx)

    def test_success_with_env_key_and_multiple_text_blocks(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "secret_spec_name.md"
            diff_file = tmp_path / "secret_diff_name.patch"
            out_file = tmp_path / "out" / "review.txt"
            spec_file.write_text("SPEC CONTENT", encoding="utf-8")
            diff_file.write_text("DIFF CONTENT", encoding="utf-8")

            captured_requests: list[tuple[Any, Any]] = []
            api_response = {
                "id": "msg_123",
                "model": "claude-sonnet-5-5-20260101",
                "content": [
                    {"type": "thinking", "thinking": "ignored"},
                    {"type": "text", "text": "問題ありません。\n"},
                    {"type": "text", "text": "DECISION: APPROVE"},
                ],
                "usage": {"input_tokens": 1234, "output_tokens": 56},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                captured_requests.append((req, timeout))
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            stderr_buf = io.StringIO()
            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-env-test"}, clear=False),
                    patch("urllib.request.urlopen", side_effect=fake_urlopen),
                    contextlib.redirect_stderr(stderr_buf),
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
                            "--max-tokens",
                            "8192",
                            "--timeout",
                            "120",
                        ]
                    )
            finally:
                os.chdir(old_cwd)

            self.assertEqual(rc, 0)
            self.assertEqual(stderr_buf.getvalue(), "")
            self.assertEqual(
                out_file.read_text(encoding="utf-8"),
                "問題ありません。\nDECISION: APPROVE",
            )

            usage_file = Path(f"{out_file}.usage.json")
            self.assertTrue(usage_file.is_file())
            usage = json.loads(usage_file.read_text(encoding="utf-8"))
            self.assertEqual(usage["model"], "claude-sonnet-5-5-20260101")
            self.assertEqual(usage["input_tokens"], 1234)
            self.assertEqual(usage["output_tokens"], 56)
            for key in (
                "request_model",
                "response_model",
                "response_id",
                "stop_reason",
                "spec_sha256",
                "diff_sha256",
                "extra_files",
                "output_sha256",
                "client",
            ):
                self.assertIn(key, usage)

            self.assertEqual(len(captured_requests), 1)
            req, timeout = captured_requests[0]
            self.assertEqual(req.full_url, "https://api.anthropic.com/v1/messages")
            self.assertEqual(timeout, 120)
            headers = {k.lower(): v for k, v in req.header_items()}
            self.assertEqual(headers["x-api-key"], "sk-ant-env-test")
            self.assertEqual(headers["anthropic-version"], "2023-06-01")
            self.assertEqual(headers["content-type"], "application/json")

            sent_payload = json.loads(req.data.decode("utf-8"))
            self.assertEqual(sent_payload["model"], "claude-sonnet-5-5")
            self.assertEqual(sent_payload["max_tokens"], 8192)
            user_content = sent_payload["messages"][0]["content"]
            self.assertIn("SPEC CONTENT", user_content)
            self.assertIn("DIFF CONTENT", user_content)
            self.assertNotIn("secret_spec_name", user_content)
            self.assertNotIn("secret_diff_name", user_content)

    def test_reads_api_key_from_dotenv_when_env_missing(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / ".env").write_text(
                "# comment\nANTHROPIC_API_KEY='sk-ant-dotenv-test'\n", encoding="utf-8"
            )
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            captured_headers: dict[str, str] = {}
            api_response = {
                "content": [{"type": "text", "text": "DECISION: APPROVE"}],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                captured_headers.update({k.lower(): v for k, v in req.header_items()})
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            env_without_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                with (
                    patch.dict(os.environ, env_without_key, clear=True),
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
                        ]
                    )
            finally:
                os.chdir(old_cwd)

            self.assertEqual(rc, 0)
            self.assertEqual(captured_headers["x-api-key"], "sk-ant-dotenv-test")
            self.assertTrue(out_file.is_file())
            self.assertTrue(Path(f"{out_file}.usage.json").is_file())

    def test_missing_api_key_fails_without_writing_outputs(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            env_without_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
            stderr_buf = io.StringIO()
            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                with (
                    patch.dict(os.environ, env_without_key, clear=True),
                    contextlib.redirect_stderr(stderr_buf),
                ):
                    rc = client.main(
                        [
                            "--spec-file",
                            str(spec_file),
                            "--diff-file",
                            str(diff_file),
                            "--out",
                            str(out_file),
                        ]
                    )
            finally:
                os.chdir(old_cwd)

            self.assertEqual(rc, 1)
            self.assertIn("ANTHROPIC_API_KEY", stderr_buf.getvalue())
            self.assertFalse(out_file.exists())
            self.assertFalse(Path(f"{out_file}.usage.json").exists())

    def test_unreadable_or_non_utf8_input_fails_without_writing_outputs(self) -> None:
        client = _load_checker_client()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            missing_spec = tmp_path / "missing.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            diff_file.write_text("D", encoding="utf-8")

            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                stderr_missing = io.StringIO()
                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    contextlib.redirect_stderr(stderr_missing),
                ):
                    rc_missing = client.main(
                        [
                            "--spec-file",
                            str(missing_spec),
                            "--diff-file",
                            str(diff_file),
                            "--out",
                            str(out_file),
                        ]
                    )
                self.assertEqual(rc_missing, 1)
                self.assertNotEqual(stderr_missing.getvalue(), "")
                self.assertFalse(out_file.exists())
                self.assertFalse(Path(f"{out_file}.usage.json").exists())

                bad_utf8_spec = tmp_path / "bad.md"
                bad_utf8_spec.write_bytes(b"\xff\xfe\x00\x01")
                stderr_utf8 = io.StringIO()
                with (
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False),
                    contextlib.redirect_stderr(stderr_utf8),
                ):
                    rc_utf8 = client.main(
                        [
                            "--spec-file",
                            str(bad_utf8_spec),
                            "--diff-file",
                            str(diff_file),
                            "--out",
                            str(out_file),
                        ]
                    )
                self.assertEqual(rc_utf8, 1)
                self.assertNotEqual(stderr_utf8.getvalue(), "")
                self.assertFalse(out_file.exists())
                self.assertFalse(Path(f"{out_file}.usage.json").exists())
            finally:
                os.chdir(old_cwd)

    def test_api_errors_fail_without_writing_outputs(self) -> None:
        client = _load_checker_client()
        error_cases: list[Any] = [
            urllib.error.HTTPError(
                "https://api.anthropic.com/v1/messages",
                500,
                "Internal Server Error",
                {},  # type: ignore[arg-type]
                io.BytesIO(b"server error"),
            ),
            TimeoutError("timed out"),
            urllib.error.URLError("connection refused"),
            _FakeHTTPResponse(b"not-json"),
            _FakeHTTPResponse(json.dumps(["not", "an", "object"]).encode("utf-8")),
            _FakeHTTPResponse(json.dumps({"content": []}).encode("utf-8")),
            _FakeHTTPResponse(
                json.dumps({"content": [{"type": "thinking", "thinking": "only"}]}).encode(
                    "utf-8"
                )
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            old_cwd = Path.cwd()
            try:
                os.chdir(tmp_path)
                for side_effect in error_cases:
                    with self.subTest(side_effect=repr(side_effect)):
                        stderr_buf = io.StringIO()
                        with (
                            patch.dict(
                                os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=False
                            ),
                            patch("urllib.request.urlopen", side_effect=[side_effect]),
                            contextlib.redirect_stderr(stderr_buf),
                        ):
                            rc = client.main(
                                [
                                    "--spec-file",
                                    str(spec_file),
                                    "--diff-file",
                                    str(diff_file),
                                    "--out",
                                    str(out_file),
                                ]
                            )
                        self.assertEqual(rc, 1)
                        self.assertNotEqual(stderr_buf.getvalue(), "")
                        self.assertFalse(out_file.exists())
                        self.assertFalse(Path(f"{out_file}.usage.json").exists())
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
