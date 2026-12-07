"""Anthropic Messages API client for memoryless Checker review (EVAL-1 / LAND-1).

Calls the Anthropic Messages API using only the Python standard library,
combining the Checker prompt from PROMPTS.md with a SPEC excerpt and git diff.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_MAX_TOKENS = 16384
DEFAULT_TIMEOUT = 600
DEFAULT_CLIENT_NAME = "auto_developer.checker_client"

CHECKER_PROMPT = """\
あなたは独立査読エージェント（Checker）です。
入力は SPEC.md と git diff のみです（実装時の会話ログは読みません）。
SPEC.md の仕様範囲を超えた余計な抽象化・機能追加がないか、テストが不当に改ざん・無効化されていないか、不要コードの混入がないかを検査してください。
振る舞いを保つステップ（`Refactor:`）では `refactor.json` も渡されます。`moved` の定義は中身（構文木のハッシュ）が変わっていないためロジックの査読は要りません。`modified`・`added`・`removed`・`module_level_changed` を重点的に見、振る舞いが変わる変更（例外の型、出力の文言、呼び出しの順序、既定値など）を見つけたら REJECT してください。
REJECT の場合は具体的な差戻し理由を書いてください。また、欠陥がある間は失敗するコマンド（失敗するテストの実行など）があれば、`REPRODUCE: <コマンド>` の行で3つまで書いてください（ネットワークを使わず、リポジトリの外のファイルを変えないコマンドに限ります）。
止めるほどではないが問題だと思う点があれば、判定にかかわらず `NOTE: <内容>` の行で10行まで書いてください（判定行より前に書きます。NOTE は判定を変えません。SPEC どおりであることの確認など、問題でないことは NOTE に書きません）。
出力の最後の行には、判定行として次のどちらか一方だけを、他の文字を付けずに単独で書いてください（同じ行に説明を続けない。APPROVE と REJECT の両方を書かない）。
判定行の書式: 「DECISION: APPROVE」または「DECISION: REJECT」"""

__all__ = [
    "ANTHROPIC_API_URL",
    "ANTHROPIC_VERSION",
    "CHECKER_PROMPT",
    "DEFAULT_CLIENT_NAME",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "CheckerClientError",
    "build_parser",
    "build_prompt",
    "call_anthropic_messages",
    "main",
    "resolve_api_key",
    "run_checker",
]


def _load_env_file(repo_dir: Path) -> dict[str, str]:
    """Load key-value pairs from .env file if it exists."""
    env_vars: dict[str, str] = {}
    candidate = repo_dir / ".env"
    if candidate.is_file():
        try:
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip("'\"")
                    if k and v:
                        env_vars[k] = v
        except OSError:
            pass
    return env_vars


def resolve_api_key(repo_dir: Path) -> str | None:
    """Resolve ANTHROPIC_API_KEY from environment or .env in repo_dir."""
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    if env_key:
        return env_key
    file_env = _load_env_file(repo_dir)
    return file_env.get("ANTHROPIC_API_KEY")


def build_prompt(
    spec_text: str,
    diff_text: str,
    extra_sections: Sequence[tuple[str, str]] | None = None,
) -> str:
    """Build the memoryless Checker prompt from SPEC excerpt, git diff, and optional extra files."""
    base = (
        f"{CHECKER_PROMPT}\n\n"
        f"--- SPEC.md ---\n{spec_text}\n\n"
        f"--- GIT DIFF ---\n{diff_text}"
    )
    if not extra_sections:
        return base
    extra_parts = [f"--- {name} ---\n{text}" for name, text in extra_sections]
    return base + "\n\n" + "\n\n".join(extra_parts)


class CheckerClientError(Exception):
    """Raised when Checker client input, configuration, or API call fails."""


def _read_utf8_file_with_sha256(path: Path, label: str) -> tuple[str, str]:
    """Read a UTF-8 text file and return (decoded_text, sha256_hex)."""
    try:
        raw_bytes = path.read_bytes()
        text = raw_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CheckerClientError(f"Failed to read {label}: {exc}") from exc
    return text, hashlib.sha256(raw_bytes).hexdigest()


def _extract_text_and_usage(
    resp_json: Any, requested_model: str
) -> tuple[str, dict[str, Any]]:
    """Validate Anthropic response JSON and extract concatenated text and usage."""
    if not isinstance(resp_json, dict):
        raise CheckerClientError("Invalid API response: top-level JSON is not an object")

    content = resp_json.get("content")
    if not isinstance(content, list):
        raise CheckerClientError("Invalid API response: missing or non-list 'content'")

    text_parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text")
            if not isinstance(text, str):
                raise CheckerClientError("Invalid API response: text block missing string 'text'")
            text_parts.append(text)

    if not text_parts:
        raise CheckerClientError("Invalid API response: no 'text' content blocks found")

    raw_usage = resp_json.get("usage")
    usage_dict = raw_usage if isinstance(raw_usage, dict) else {}
    input_tokens = usage_dict.get("input_tokens", 0)
    output_tokens = usage_dict.get("output_tokens", 0)
    if (
        not isinstance(input_tokens, int)
        or isinstance(input_tokens, bool)
        or not isinstance(output_tokens, int)
        or isinstance(output_tokens, bool)
    ):
        raise CheckerClientError("Invalid API response: 'usage' token counts must be integers")

    raw_model = resp_json.get("model")
    response_model = raw_model if isinstance(raw_model, str) and raw_model else None
    model_name = response_model if response_model is not None else requested_model

    raw_id = resp_json.get("id")
    response_id = raw_id if isinstance(raw_id, str) and raw_id else None

    raw_stop_reason = resp_json.get("stop_reason")
    stop_reason = raw_stop_reason if isinstance(raw_stop_reason, str) and raw_stop_reason else None

    usage_out: dict[str, Any] = {
        "model": model_name,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "request_model": requested_model,
        "response_model": response_model,
        "response_id": response_id,
        "stop_reason": stop_reason,
    }
    return "".join(text_parts), usage_out


def call_anthropic_messages(
    *,
    api_key: str,
    prompt_text: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: int = DEFAULT_TIMEOUT,
) -> tuple[str, dict[str, Any]]:
    """Send a Messages API request to Anthropic and return (text, usage_dict)."""
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt_text}],
    }
    req = urllib.request.Request(
        ANTHROPIC_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
            "user-agent": "auto_developer/0.12.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise CheckerClientError(f"HTTP error {exc.code}: {err_body[:200]}") from exc
    except (urllib.error.URLError, OSError, TimeoutError, UnicodeDecodeError) as exc:
        raise CheckerClientError(f"API request failed: {exc}") from exc

    try:
        resp_json = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise CheckerClientError(f"Invalid JSON in API response: {exc}") from exc

    return _extract_text_and_usage(resp_json, model)


def run_checker(
    *,
    spec_file: Path,
    diff_file: Path,
    out_file: Path,
    extra_files: Sequence[Path] | None = None,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: int = DEFAULT_TIMEOUT,
    repo_dir: Path | None = None,
    client_name: str = DEFAULT_CLIENT_NAME,
    api_key: str | None = None,
) -> int:
    """Execute Checker review and write response and usage files on success."""
    base_dir = repo_dir if repo_dir is not None else Path.cwd()
    resolved_key = api_key if api_key is not None else resolve_api_key(base_dir)
    if not resolved_key:
        print(
            "Error: ANTHROPIC_API_KEY is not set in environment or .env",
            file=sys.stderr,
        )
        return 1

    extra_sections: list[tuple[str, str]] = []
    extra_entries: list[dict[str, str]] = []
    try:
        spec_text, spec_sha256 = _read_utf8_file_with_sha256(spec_file, "spec-file")
        diff_text, diff_sha256 = _read_utf8_file_with_sha256(diff_file, "diff-file")
        for extra_path in extra_files or ():
            extra_text, extra_sha256 = _read_utf8_file_with_sha256(
                extra_path, f"extra-file ({extra_path.name})"
            )
            extra_sections.append((extra_path.name, extra_text))
            extra_entries.append({"name": extra_path.name, "sha256": extra_sha256})
    except CheckerClientError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    prompt_text = build_prompt(spec_text, diff_text, extra_sections=extra_sections)

    try:
        response_text, usage_out = call_anthropic_messages(
            api_key=resolved_key,
            prompt_text=prompt_text,
            model=model,
            max_tokens=max_tokens,
            timeout=timeout,
        )
    except CheckerClientError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_bytes = response_text.encode("utf-8")
    usage_out["spec_sha256"] = spec_sha256
    usage_out["diff_sha256"] = diff_sha256
    usage_out["extra_files"] = extra_entries
    usage_out["output_sha256"] = hashlib.sha256(output_bytes).hexdigest()
    usage_out["client"] = client_name

    usage_file = out_file.with_name(f"{out_file.name}.usage.json")
    try:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(output_bytes)
        usage_file.write_text(
            json.dumps(usage_out, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"Error: Failed to write output files: {exc}", file=sys.stderr)
        return 1

    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for checker_client."""
    parser = argparse.ArgumentParser(description="Anthropic Checker API Client")
    parser.add_argument("--spec-file", required=True, help="Path to SPEC excerpt file")
    parser.add_argument("--diff-file", required=True, help="Path to git diff file")
    parser.add_argument(
        "--extra-file",
        action="append",
        default=[],
        help="Path to additional context file (can be specified multiple times)",
    )
    parser.add_argument("--out", required=True, help="Path to write Checker response")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Anthropic model name")
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="Max tokens for completion",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help="HTTP timeout in seconds",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    client_name: str = DEFAULT_CLIENT_NAME,
) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_checker(
        spec_file=Path(args.spec_file),
        diff_file=Path(args.diff_file),
        out_file=Path(args.out),
        extra_files=[Path(p) for p in args.extra_file],
        model=args.model,
        max_tokens=args.max_tokens,
        timeout=args.timeout,
        client_name=client_name,
    )
