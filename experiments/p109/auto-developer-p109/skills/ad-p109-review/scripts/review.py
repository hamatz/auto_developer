#!/usr/bin/env python3
"""Phase 109: review the current changes with a different-family Checker (Claude) and verify provenance.

Exit codes: 0 = done (see decision/provenance), 1 = error, 2 = no API key, 3 = provenance mismatch,
4 = refused (secret-like file in the diff, or nothing to review).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
USER_ENV = Path.home() / ".config" / "auto-developer" / ".env"
SECRET_RE = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|id_rsa.*|credentials\.json)$")
# Sonnet 5.5 price per 1M tokens (USD): input 2, output 10 (CONTEXT.md 0.5)
PRICE = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}


def _git(args: list[str], cwd: Path, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout


def _read_key_file(path: Path) -> str | None:
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("ANTHROPIC_API_KEY="):
                v = line.split("=", 1)[1].strip().strip("'\"")
                if v:
                    return v
    except OSError:
        pass
    return None


def resolve_key(workspace: Path) -> tuple[str | None, str]:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"], "environment"
    k = _read_key_file(USER_ENV)
    if k:
        return k, "user_config"
    k = _read_key_file(workspace / ".env")
    if k:
        return k, "workspace .env"
    return None, "none"


def build_diff(workspace: Path, base: str) -> tuple[str, list[str]]:
    changed = [l for l in _git(["diff", "--name-only", base], workspace).splitlines() if l]
    untracked = [l for l in _git(["ls-files", "--others", "--exclude-standard"], workspace).splitlines() if l]
    secrets = [f for f in changed + untracked if SECRET_RE.search(f)]
    if secrets:
        return "", secrets
    parts = [_git(["diff", "--no-color", base], workspace)]
    for f in untracked:
        p = subprocess.run(["git", "diff", "--no-color", "--no-index", "/dev/null", f],
                           cwd=workspace, capture_output=True, text=True, check=False)
        parts.append(p.stdout)
    return "".join(parts), []


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def family(model: str) -> str:
    m = (model or "").lower()
    for fam in ("claude", "gemini", "gpt", "openai"):
        if fam in m:
            return "openai" if fam == "gpt" else fam
    return "unknown"


def parse_decision(text: str) -> str | None:
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    decisions = [l for l in lines if l in ("DECISION: APPROVE", "DECISION: REJECT")]
    if len(decisions) == 1 and lines and lines[-1] == decisions[0]:
        return decisions[0].split(": ", 1)[1]
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="HEAD", help="git revision to diff against (default HEAD)")
    ap.add_argument("--spec-file", help="requirements / acceptance criteria for this change")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--maker-model", default="gemini (Antigravity)", help="model that wrote the change")
    ap.add_argument("--out-dir", help="default: $TMPDIR/auto_developer_p109/<timestamp>")
    args = ap.parse_args()

    workspace = Path(_git(["rev-parse", "--show-toplevel"], Path.cwd()).strip())
    if family(args.model) == family(args.maker_model) and family(args.model) != "unknown":
        print(json.dumps({"error": "Checker must be a different model family from the Maker (INV-6)"}))
        return 4

    key, key_source = resolve_key(workspace)
    if not key:
        print(json.dumps({"error": "NO_API_KEY", "hint": f"Put ANTHROPIC_API_KEY=... in {USER_ENV}"}, ensure_ascii=False))
        return 2

    diff_text, secrets = build_diff(workspace, args.base)
    if secrets:
        print(json.dumps({"error": "SECRET_FILES_IN_DIFF", "files": secrets}, ensure_ascii=False))
        return 4
    if not diff_text.strip():
        print(json.dumps({"error": "NOTHING_TO_REVIEW", "base": args.base}))
        return 4

    out_dir = Path(args.out_dir) if args.out_dir else (
        Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_p109" / time.strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    diff_file = out_dir / "diff.patch"
    diff_file.write_text(diff_text, encoding="utf-8")
    spec_file = out_dir / "spec_excerpt.md"
    if args.spec_file:
        spec_file.write_bytes(Path(args.spec_file).read_bytes())
    else:
        spec_file.write_text("（Phase 109 の試し: 要件の文書は渡していない。差分そのものの欠陥を見る）\n", encoding="utf-8")
    out_file = out_dir / "checker_output.txt"

    env = dict(os.environ, ANTHROPIC_API_KEY=key)
    t0 = time.time()
    p = subprocess.run([sys.executable, str(HERE / "checker_client.py"), "--model", args.model,
                        "--spec-file", str(spec_file), "--diff-file", str(diff_file), "--out", str(out_file)],
                       cwd=workspace, env=env, capture_output=True, text=True, check=False)
    elapsed = round(time.time() - t0, 1)
    if p.returncode != 0:
        print(json.dumps({"error": "CHECKER_CLIENT_FAILED", "stderr": p.stderr.strip()[-500:]}, ensure_ascii=False))
        return 1

    usage = json.loads((out_dir / "checker_output.txt.usage.json").read_text(encoding="utf-8"))
    output_text = out_file.read_text(encoding="utf-8")
    problems = []
    if usage.get("request_model") != args.model:
        problems.append(f"request_model {usage.get('request_model')} != {args.model}")
    if family(usage.get("response_model", "")) != family(args.model):
        problems.append(f"response_model family {usage.get('response_model')} != {family(args.model)}")
    if family(usage.get("response_model", "")) == "unknown":
        problems.append("response_model family unknown")
    if usage.get("diff_sha256") != sha256_file(diff_file):
        problems.append("diff_sha256 mismatch")
    if usage.get("spec_sha256") != sha256_file(spec_file):
        problems.append("spec_sha256 mismatch")
    if usage.get("output_sha256") != sha256_file(out_file):
        problems.append("output_sha256 mismatch")
    if not usage.get("response_id"):
        problems.append("response_id missing")

    pin, pout = PRICE.get(args.model, (0.0, 0.0))
    cost = (usage.get("input_tokens", 0) * pin + usage.get("output_tokens", 0) * pout) / 1_000_000
    notes = [l.strip()[5:].strip() for l in output_text.splitlines() if l.strip().startswith("NOTE:")]
    result = {
        "decision": parse_decision(output_text) or "UNDECIDED",
        "provenance": "VERIFIED" if not problems else "MISMATCH",
        "provenance_problems": problems,
        "maker_model": args.maker_model,
        "checker_request_model": usage.get("request_model"),
        "checker_response_model": usage.get("response_model"),
        "response_id": usage.get("response_id"),
        "api_key_source": key_source,
        "tokens": {"input": usage.get("input_tokens"), "output": usage.get("output_tokens")},
        "cost_usd_estimate": round(cost, 4),
        "elapsed_sec": elapsed,
        "notes": notes,
        "out_dir": str(out_dir),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not problems else 3


if __name__ == "__main__":
    sys.exit(main())
