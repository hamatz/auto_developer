#!/usr/bin/env python3
"""振る舞いを保つ変更（リファクタリング）を、工場の外で確かめるための道具。

`verify-step` の振る舞いを保つステップ（GATE-27・28・29）と同じ比べ方に、差し替え先の検査（DX-22）、
ruff・mypy、文書のコマンドの検査、全テストを加えて、1回で実行する。v0.12 の分割を工場の外で進めるときに使う。

使い方:
    python scripts/refactor_gate.py <チェックポイントのコミット> [--skip-tests]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(label: str, cmd: list[str]) -> bool:
    print(f"=== {label}: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=ROOT, check=False)
    ok = proc.returncode == 0
    print(f"--- {label}: {'OK' if ok else f'FAILED (exit {proc.returncode})'}", flush=True)
    return ok


def _refactor_check(checkpoint: str) -> bool:
    print(f"=== refactor_check（GATE-27・28・29）: checkpoint={checkpoint}", flush=True)
    sys.path.insert(0, str(ROOT / "src"))
    from auto_developer.refactor_check import run_refactor_check

    result = run_refactor_check(ROOT, checkpoint, "Refactor: (refactor_gate)", "PLAN.md")
    print(f"result: {result['result']}")
    for v in result["violations"]:
        print(f"  VIOLATION: {v['kind']} {v['file']}")
    print(f"counts: {result['counts']}")
    for key in ("moved", "modified", "added", "removed"):
        items = result.get(key) or []
        if items:
            print(f"{key}:")
            for item in items:
                if isinstance(item, dict):
                    print(f"  {item.get('from')} -> {item.get('to')}")
                else:
                    print(f"  {item}")
    if result.get("changed_test_files"):
        print(f"changed tests: {result['changed_test_files']}")
    ok = bool(result["result"] == "PRESERVED")
    print(f"--- refactor_check: {'OK' if ok else 'FAILED'}", flush=True)
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("checkpoint", help="比べる起点のコミット")
    ap.add_argument("--skip-tests", action="store_true", help="全テストを省く（途中の確かめ用）")
    args = ap.parse_args(argv)

    py = sys.executable
    results: dict[str, bool] = {}
    results["refactor_check"] = _refactor_check(args.checkpoint)
    results["patch_targets"] = _run("patch targets（DX-22）", [py, "scripts/check_patch_targets.py"])
    ruff = shutil.which("ruff")
    mypy = shutil.which("mypy")
    if ruff:
        results["ruff"] = _run("ruff", [ruff, "check", "."])
    if mypy:
        results["mypy linux"] = _run("mypy linux", [mypy, "--platform", "linux", "src", "scripts"])
        results["mypy darwin"] = _run("mypy darwin", [mypy, "--platform", "darwin", "src", "scripts"])
    results["cli reference"] = _run("docs/cli.md（DX-4）", [py, "scripts/gen_cli_reference.py", "--check"])
    results["doc commands"] = _run("doc commands（DX-14）", [py, "scripts/check_doc_commands.py"])
    if not args.skip_tests:
        results["tests"] = _run("all tests", [py, "scripts/run_tests_parallel.py"])

    print("\n=== summary")
    for name, ok in results.items():
        print(f"  {'OK    ' if ok else 'FAILED'} {name}")
    if not ruff or not mypy:
        print("  (ruff か mypy が見つからないので省いた)")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
