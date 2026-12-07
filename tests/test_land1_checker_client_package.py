"""Tests for LAND-1: auto_developer.checker_client package & python -m auto_developer."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

from auto_developer import checker_client

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "checker_client.py"


class _FakeHTTPResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> Any:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


def _clean_subprocess_env(*, pythonpath: str | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    if pythonpath is None:
        env.pop("PYTHONPATH", None)
    else:
        env["PYTHONPATH"] = pythonpath
    return env


def _load_script_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("script_checker_client_land1", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestLand1CheckerClientPackage(unittest.TestCase):
    def test_package_checker_client_default_client_name_and_custom_client_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            spec_file.write_text("SPEC", encoding="utf-8")
            diff_file.write_text("DIFF", encoding="utf-8")

            api_response = {
                "id": "msg_land1",
                "model": "claude-sonnet-5-5-20260101",
                "content": [{"type": "text", "text": "DECISION: APPROVE"}],
                "usage": {"input_tokens": 11, "output_tokens": 7},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            out_default = tmp_path / "default.txt"
            out_custom = tmp_path / "custom.txt"
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-env"}, clear=False),
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
            ):
                rc1 = checker_client.run_checker(
                    spec_file=spec_file,
                    diff_file=diff_file,
                    out_file=out_default,
                )
                rc2 = checker_client.run_checker(
                    spec_file=spec_file,
                    diff_file=diff_file,
                    out_file=out_custom,
                    client_name="auto-dev land finish",
                )

            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            usage_default = json.loads(Path(f"{out_default}.usage.json").read_text(encoding="utf-8"))
            usage_custom = json.loads(Path(f"{out_custom}.usage.json").read_text(encoding="utf-8"))
            self.assertEqual(usage_default["client"], "auto_developer.checker_client")
            self.assertEqual(usage_custom["client"], "auto-dev land finish")

    def test_package_checker_client_explicit_api_key_and_empty_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-dotenv\n", encoding="utf-8")
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            captured_keys: list[str] = []
            api_response = {
                "content": [{"type": "text", "text": "DECISION: APPROVE"}],
                "usage": {"input_tokens": 5, "output_tokens": 3},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                headers = {k.lower(): v for k, v in req.header_items()}
                captured_keys.append(headers["x-api-key"])
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            out_explicit = tmp_path / "explicit.txt"
            out_empty = tmp_path / "empty.txt"
            stderr_buf = io.StringIO()
            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-env"}, clear=False),
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
                contextlib.redirect_stderr(stderr_buf),
            ):
                rc_explicit = checker_client.run_checker(
                    spec_file=spec_file,
                    diff_file=diff_file,
                    out_file=out_explicit,
                    repo_dir=tmp_path,
                    api_key="sk-ant-explicit",
                )
                rc_empty = checker_client.run_checker(
                    spec_file=spec_file,
                    diff_file=diff_file,
                    out_file=out_empty,
                    repo_dir=tmp_path,
                    api_key="",
                )

            self.assertEqual(rc_explicit, 0)
            self.assertEqual(captured_keys, ["sk-ant-explicit"])
            self.assertEqual(rc_empty, 1)
            self.assertIn("ANTHROPIC_API_KEY", stderr_buf.getvalue())
            self.assertFalse(out_empty.exists())

    def test_scripts_entry_loads_from_src_without_installed_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            proc = subprocess.run(
                [sys.executable, "-S", str(SCRIPT_PATH), "--help"],
                cwd=tmp_dir,
                env=_clean_subprocess_env(pythonpath=None),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Anthropic Checker API Client", proc.stdout)

    def test_scripts_entry_reexports_and_sets_script_client_name(self) -> None:
        script_mod = _load_script_module()
        self.assertEqual(script_mod.CHECKER_PROMPT, checker_client.CHECKER_PROMPT)
        self.assertTrue(callable(script_mod.build_prompt))
        self.assertTrue(callable(script_mod.main))

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            spec_file = tmp_path / "spec.md"
            diff_file = tmp_path / "diff.patch"
            out_file = tmp_path / "review.txt"
            spec_file.write_text("S", encoding="utf-8")
            diff_file.write_text("D", encoding="utf-8")

            api_response = {
                "content": [{"type": "text", "text": "DECISION: APPROVE"}],
                "usage": {"input_tokens": 5, "output_tokens": 3},
            }

            def fake_urlopen(req: Any, timeout: int = 0) -> _FakeHTTPResponse:
                return _FakeHTTPResponse(json.dumps(api_response).encode("utf-8"))

            with (
                patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-env"}, clear=False),
                patch("urllib.request.urlopen", side_effect=fake_urlopen),
            ):
                rc = script_mod.main(
                    [
                        "--spec-file",
                        str(spec_file),
                        "--diff-file",
                        str(diff_file),
                        "--out",
                        str(out_file),
                    ]
                )

            self.assertEqual(rc, 0)
            usage = json.loads(Path(f"{out_file}.usage.json").read_text(encoding="utf-8"))
            self.assertEqual(usage["client"], "scripts/checker_client.py")

    def test_python_m_auto_developer_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            proc = subprocess.run(
                [sys.executable, "-m", "auto_developer", "--version"],
                cwd=tmp_dir,
                env=_clean_subprocess_env(pythonpath=str(REPO_ROOT / "src")),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("auto-dev", proc.stdout)


if __name__ == "__main__":
    unittest.main()
