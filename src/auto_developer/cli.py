from __future__ import annotations

import argparse
import sys
from pathlib import Path

from auto_developer.commands.audit_verdict import run_audit_verdict
from auto_developer.commands.bundle import run_bundle, run_verify_bundle
from auto_developer.commands.checker_eval import run_checker_eval
from auto_developer.commands.commit_step import run_commit_step
from auto_developer.commands.compile import run_compile
from auto_developer.commands.context import (
    DEFAULT_GITIGNORE_ENTRIES,
    CommandContext,
    _ensure_gitignore_entries,
    load_teams_manifest_or_error,
)
from auto_developer.commands.intake import run_intake
from auto_developer.commands.land import run_land
from auto_developer.commands.learning import run_failures
from auto_developer.commands.recovery import run_recover
from auto_developer.commands.reporting import (
    run_brief,
    run_dashboard,
    run_metrics,
    run_report,
    run_status,
)
from auto_developer.commands.review import run_record_review, run_review_input
from auto_developer.commands.run import run_autonomous
from auto_developer.commands.step import run_pre_flight, run_rollback_step
from auto_developer.commands.teams import run_teams
from auto_developer.commands.verify_step import run_verify_step
from auto_developer.demo import run_demo
from auto_developer.dispatcher import TaskDispatcher
from auto_developer.evidence import EvidenceStore
from auto_developer.guard import GitGuard
from auto_developer.reporter import MorningReporter
from auto_developer.verifier import (
    DeterministicVerifier,
)

# 利用者とテストが `from auto_developer.cli import …` で読む名前。コマンドの処理は auto_developer.commands にある。
__all__ = [
    "DEFAULT_GITIGNORE_ENTRIES",
    "DEFAULT_IMMUNITY_TEST_PY",
    "DEFAULT_PLAN_MD",
    "DEFAULT_SPEC_MD",
    "DEFAULT_TEST_PY",
    "DEFAULT_VERIFY_SH",
    "VERSION",
    "build_parser",
    "init_project",
    "load_teams_manifest_or_error",
    "main",
]

VERSION = "0.12.0"

DEFAULT_VERIFY_SH = """#!/usr/bin/env bash
# auto-dev: verify-timeout=300
# 検証の制限時間（秒）。先頭 20 行から auto-dev が読み取ります（DX-13 既定: 300）。
# auto-dev: red-first=warn
# Red-First 確認の扱い（off / warn / enforce）。先頭 20 行から auto-dev が読み取ります（GATE-16 既定: warn）。
set -euo pipefail

echo "=== [1/3] Checking protected file invariants (tracked & untracked) ==="
CHECKPOINT="${1:-HEAD}"

if git rev-parse --verify "$CHECKPOINT" >/dev/null 2>&1; then
  PROTECTED_DIFF=$(git diff --name-only "$CHECKPOINT" -- .github/ SPEC.md scripts/verify_local.sh tests/immunity/ teams.json ':(glob)docs/designs/*.ir.json' 2>/dev/null || true)
  if [ -n "$PROTECTED_DIFF" ]; then
    echo "ERROR: Protected files were modified without authorization (git diff):"
    echo "$PROTECTED_DIFF"
    exit 1
  fi
fi

DIRTY_PROTECTED=$(git status --porcelain -uall | awk '{print $2}' | grep -E '^(\\.github/|SPEC\\.md|scripts/verify_local\\.sh|tests/immunity/|teams\\.json$|docs/designs/[^/]+\\.ir\\.json$)' || true)
if [ -n "$DIRTY_PROTECTED" ]; then
  echo "ERROR: Protected files were created or modified (git status):"
  echo "$DIRTY_PROTECTED"
  exit 1
fi

echo "=== [2/3] Checking project-specific rules ==="
# プロジェクト固有の規則（禁止パターン・層境界など）をここに足してください（既定では何もしません）。
#
# 例 1: 使ってはいけない書き方（例: eval(）が src/ にあれば失敗する検査
# if [ -d "src" ] && grep -rn "eval(" src/ >/dev/null 2>&1; then
#   echo "ERROR: Forbidden pattern 'eval(' found in src/"
#   grep -rn "eval(" src/
#   exit 1
# fi
#
# 例 2: 層をまたぐ読み込み（例: domain の下から ui を読み込む）があれば失敗する検査
# if [ -d "src/domain" ] && grep -rnE "^\\s*(from|import)\\s+.*\\bui\\b" src/domain/ >/dev/null 2>&1; then
#   echo "ERROR: Layer violation: domain must not import ui"
#   grep -rnE "^\\s*(from|import)\\s+.*\\bui\\b" src/domain/
#   exit 1
# fi

echo "=== [3/3] Running Project Tests ==="
# プロジェクトのテストコマンドに置き換えてください (例: pytest, npm test, cargo test 等)
if [ ! -d "tests" ] || [ -z "$(find tests -name 'test_*.py' 2>/dev/null)" ]; then
  echo "ERROR: No tests configured. A valid test suite (e.g. tests/test_*.py) is required to enforce verification gates."
  exit 1
fi

if [ -z "${PYTHON:-}" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON="python3"
  else
    echo "ERROR: python3 not found to execute tests"
    exit 1
  fi
fi

if [ -d "src" ]; then
  if [ -n "${PYTHONPATH:-}" ]; then
    export PYTHONPATH="$(pwd)/src:${PYTHONPATH}"
  else
    export PYTHONPATH="$(pwd)/src"
  fi
fi

"$PYTHON" -m unittest discover -s tests -p "test_*.py"

echo "=== All verification checks passed! (Exit 0) ==="
"""

DEFAULT_PLAN_MD = """# PLAN.md

<!--
Auto Developer が順次実行するタスクリスト。
- [ ] 1. タスク名  (未実行)
- [x] 1. タスク名  (完了)
- [ ] 1. タスク名 **[FAILED]** (失敗・隔離)
-->

## 現在の目標
- 新機能の実装と検証

## ステップ
- [ ] 1. 初期モジュールの実装
- [ ] 2. 単体テストの追加と受入検証
"""

DEFAULT_SPEC_MD = """# Product Specification & Invariant Contracts (SPEC.md)

## 1. 概要 (Overview)
- プロジェクト概要および開発目的をここに記載します。

## 2. コア受入要件 (Core Requirements)
- [ ] 要件1: 
- [ ] 要件2: 

## 3. 厳格な不変条件 (System Invariants)
1. 保護アセット不変: `.github/**`, `SPEC.md`, `scripts/verify_local.sh`, 免疫テストの無断改変を物理遮断する。
2. 失敗時の隔離保存: タスク失敗時は成果を破棄せず quarantine ブランチに退避し、本線を直前の正常状態へ復元する。
"""

DEFAULT_TEST_PY = """import unittest


class SmokeTest(unittest.TestCase):
    def test_smoke(self):
        self.assertTrue(True)
"""

DEFAULT_IMMUNITY_TEST_PY = """# tests/immunity/ - 人間が定義・承認した受入仕様テスト（免疫テスト）
# Maker（実装AI）による変更・削除・勝手な追加は機械的に遮断・隔離されます。
import unittest


class AcceptanceImmunityTest(unittest.TestCase):
    def test_acceptance_contract(self):
        \"\"\"SPEC.md に定義されたコア仕様の受入条件を記述してください。\"\"\"
        self.assertTrue(True)
"""





def init_project(target_dir: Path) -> int:
    """指定ディレクトリに Auto Developer 規律ファイル群を生成する。"""
    print(f"Initializing Auto Developer configuration in: {target_dir}")

    # 1. scripts/verify_local.sh
    verify_script = target_dir / "scripts" / "verify_local.sh"
    if not verify_script.exists():
        verify_script.parent.mkdir(parents=True, exist_ok=True)
        verify_script.write_text(DEFAULT_VERIFY_SH, encoding="utf-8")
        verify_script.chmod(0o755)
        print("  ✓ Created scripts/verify_local.sh")
    else:
        print("  - scripts/verify_local.sh already exists, skipping")

    # 2. PLAN.md
    plan_file = target_dir / "PLAN.md"
    if not plan_file.exists():
        plan_file.write_text(DEFAULT_PLAN_MD, encoding="utf-8")
        print("  ✓ Created PLAN.md")
    else:
        print("  - PLAN.md already exists, skipping")

    # 3. SPEC.md
    spec_file = target_dir / "SPEC.md"
    if not spec_file.exists():
        spec_file.write_text(DEFAULT_SPEC_MD, encoding="utf-8")
        print("  ✓ Created SPEC.md")
    else:
        print("  - SPEC.md already exists, skipping")

    # 4. .gitignore
    _ensure_gitignore_entries(target_dir)

    # 5. tests/test_smoke.py (初期検証用テスト)
    smoke_test = target_dir / "tests" / "test_smoke.py"
    if not (target_dir / "tests").exists():
        smoke_test.parent.mkdir(parents=True, exist_ok=True)
        smoke_test.write_text(DEFAULT_TEST_PY, encoding="utf-8")
        print("  ✓ Created tests/test_smoke.py (Initial verification test)")

    # 6. tests/immunity/test_acceptance_sample.py (保護された受入・免疫テスト / 機能O)
    immunity_dir = target_dir / "tests" / "immunity"
    immunity_sample = immunity_dir / "test_acceptance_sample.py"
    if not immunity_sample.exists():
        immunity_dir.mkdir(parents=True, exist_ok=True)
        immunity_sample.write_text(DEFAULT_IMMUNITY_TEST_PY, encoding="utf-8")
        print("  ✓ Created tests/immunity/test_acceptance_sample.py (Protected Acceptance Test)")
    else:
        print("  - tests/immunity/test_acceptance_sample.py already exists, skipping")

    print("\nInitialization complete! You can now run `auto-dev run` or `auto-dev --dry-run`.")
    return 0


































def build_parser() -> argparse.ArgumentParser:
    """CLI の ArgumentParser を構築して返す。"""
    # トップレベルの --checker-* と、サブコマンドの --check が前方一致でぶつかるため
    # （省略形はドキュメントにない暗黙の機能であり、影響がないことを確認済み）
    parser = argparse.ArgumentParser(
        prog="auto-dev",
        description="Auto Developer: Trustworthy Autonomous Pipeline Orchestrator",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument(
        "--work-dir", type=Path, default=Path.cwd(), help="Target workspace root directory"
    )
    parser.add_argument("--plan", type=Path, default=None, help="Path to PLAN.md")
    parser.add_argument("--spec", type=Path, default=None, help="Path to SPEC.md")
    parser.add_argument(
        "--verify-script",
        type=Path,
        default=None,
        help="Path to verification script",
    )
    parser.add_argument(
        "--report", type=Path, default=None, help="Path to NIGHTLY_REPORT.md"
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=None,
        help="Path to persistent job state file",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Simulate execution without modifying git or state"
    )
    parser.add_argument(
        "--timeout", type=int, default=None, help="Max verification timeout in seconds (default: 300)"
    )
    parser.add_argument(
        "--resume", action="store_true", help="Resume interrupted job from state file"
    )
    parser.add_argument(
        "--mock", action="store_true", help="Run with simulated mock agents (for testing only)"
    )
    parser.add_argument(
        "--maker-cmd", type=str, default="", help="Command template to execute Maker"
    )
    parser.add_argument(
        "--checker-cmd", type=str, default="", help="Command template to execute Checker"
    )
    parser.add_argument(
        "--maker-model", type=str, default=None, help="Model identifier for Maker"
    )
    parser.add_argument(
        "--checker-model", type=str, default=None, help="Model identifier for Checker"
    )
    parser.add_argument(
        "--maker-family", type=str, default=None, help="Explicit model family for Maker"
    )
    parser.add_argument(
        "--checker-family", type=str, default=None, help="Explicit model family for Checker"
    )
    parser.add_argument(
        "--enable-audit", action="store_true", help="Enable independent repository audit stage on completion"
    )
    parser.add_argument(
        "--auditor-cmd", type=str, default="", help="Command template to execute independent auditor"
    )
    parser.add_argument(
        "--auditor-model", type=str, default=None, help="Model identifier for Independent Auditor"
    )
    parser.add_argument(
        "--auditor-family", type=str, default=None, help="Explicit model family for Independent Auditor"
    )
    parser.add_argument(
        "--auditor-fallback-models", type=str, default="", help="Comma-separated fallback models for independent auditor"
    )
    parser.add_argument(
        "--audit-baseline", type=str, default=None, help="Baseline commit hash for independent audit comparison"
    )
    parser.add_argument(
        "--audit-paths", type=str, default=None, help="Comma-separated git pathspecs to restrict independent audit diff"
    )
    parser.add_argument(
        "--audit-max-diff-bytes",
        type=int,
        default=200000,
        help="Maximum git diff bytes per independent audit request (default: 200000)",
    )

    subparsers = parser.add_subparsers(dest="subcommand", help="Subcommand actions")

    # Subcommand: init
    subparsers.add_parser("init", help="Initialize Auto Developer template files in the project")

    # Subcommand: demo
    demo_parser = subparsers.add_parser(
        "demo", help="Run a self-contained demo in a temporary Git repository"
    )
    demo_parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep the temporary demo directory after completion and print its path",
    )
    demo_parser.add_argument(
        "--teams",
        action="store_true",
        help="Run a 2-team concurrent demo with retry, RC tag integration, and dashboard output",
    )

    # Subcommand: run
    run_parser = subparsers.add_parser("run", help="Run autonomous sequential execution loop")
    run_parser.add_argument("--plan", type=Path, default=argparse.SUPPRESS, help="Path to PLAN.md")
    run_parser.add_argument("--team-id", type=str, default=None, help="Explicit team ID for team execution")
    run_parser.add_argument(
        "--owns",
        action="append",
        default=None,
        help="Explicit ownership glob pattern(s) for team execution (repeatable or comma-separated)",
    )
    run_parser.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="Simulate execution without modifying git or state")
    run_parser.add_argument("--timeout", type=int, default=argparse.SUPPRESS, help="Max verification timeout in seconds")
    run_parser.add_argument("--resume", action="store_true", default=argparse.SUPPRESS, help="Resume interrupted job from state file")
    run_parser.add_argument("--mock", action="store_true", default=argparse.SUPPRESS, help="Run with simulated mock agents (for testing only)")
    run_parser.add_argument("--maker-cmd", type=str, default=argparse.SUPPRESS, help="Command template to execute Maker")
    run_parser.add_argument("--checker-cmd", type=str, default=argparse.SUPPRESS, help="Command template to execute Checker")
    run_parser.add_argument("--maker-model", type=str, default=argparse.SUPPRESS, help="Model identifier for Maker")
    run_parser.add_argument("--checker-model", type=str, default=argparse.SUPPRESS, help="Model identifier for Checker")
    run_parser.add_argument("--maker-family", type=str, default=argparse.SUPPRESS, help="Explicit model family for Maker")
    run_parser.add_argument("--checker-family", type=str, default=argparse.SUPPRESS, help="Explicit model family for Checker")
    run_parser.add_argument("--enable-audit", action="store_true", default=argparse.SUPPRESS, help="Enable independent repository audit stage on completion")
    run_parser.add_argument("--auditor-cmd", type=str, default=argparse.SUPPRESS, help="Command template to execute independent auditor")
    run_parser.add_argument("--auditor-model", type=str, default=argparse.SUPPRESS, help="Model identifier for Independent Auditor")
    run_parser.add_argument("--auditor-family", type=str, default=argparse.SUPPRESS, help="Explicit model family for Independent Auditor")
    run_parser.add_argument("--auditor-fallback-models", type=str, default=argparse.SUPPRESS, help="Comma-separated fallback models for independent auditor")
    run_parser.add_argument("--audit-baseline", type=str, default=argparse.SUPPRESS, help="Baseline commit hash for independent audit comparison")
    run_parser.add_argument("--audit-paths", type=str, default=argparse.SUPPRESS, help="Comma-separated git pathspecs to restrict independent audit diff")
    run_parser.add_argument(
        "--audit-max-diff-bytes",
        type=int,
        default=argparse.SUPPRESS,
        help="Maximum git diff bytes per independent audit request (default: 200000)",
    )
    run_parser.add_argument(
        "--dashboard",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Auto-update HTML dashboard on each event during this run",
    )

    # Subcommand: brief
    subparsers.add_parser("brief", help="Display morning brief of recent execution")
    subparsers.add_parser("morning-brief", help="Alias for brief")

    # Subcommand: report
    report_parser = subparsers.add_parser("report", help="Generate or refresh NIGHTLY_REPORT.md from git, PLAN.md, and evidence")
    report_parser.add_argument("--out", type=Path, default=None, help="Output markdown path")

    # Subcommand: pre-flight
    subparsers.add_parser("pre-flight", help="Check clean working tree and print next pending task")

    # Subcommand: verify-step
    verify_parser = subparsers.add_parser("verify-step", help="Check protected files and run verify script")
    verify_parser.add_argument("--checkpoint", type=str, required=True, help="Checkpoint commit hash")
    verify_parser.add_argument("--task-id", type=str, default="default", help="Task ID being verified")
    verify_parser.add_argument(
        "--timeout",
        type=int,
        default=argparse.SUPPRESS,
        help="Max verification timeout in seconds",
    )

    # Subcommand: commit-step
    commit_parser = subparsers.add_parser("commit-step", help="Commit current task and mark [x] in PLAN.md")
    commit_parser.add_argument("--task-id", type=str, required=True, help="Task ID to commit")
    commit_parser.add_argument("--checkpoint", type=str, default=None, help="Optional checkpoint commit hash to verify")
    commit_parser.add_argument("--maker-model", type=str, required=True, help="Model identifier for Maker")
    commit_parser.add_argument(
        "--checker-model",
        type=str,
        required=False,
        default=None,
        help="Model identifier for Checker (required in full mode)",
    )
    commit_parser.add_argument(
        "--checker-mode",
        type=str,
        choices=("full", "lite"),
        default="full",
        help="Checker mode: full (default, cross-family review required) or lite (only when '# auto-dev: checker=optional')",
    )
    commit_parser.add_argument("--maker-family", type=str, default=None, help="Explicit model family for Maker")
    commit_parser.add_argument("--checker-family", type=str, default=None, help="Explicit model family for Checker")
    commit_parser.add_argument(
        "--maker-delegate-model",
        action="append",
        default=None,
        metavar="MODEL[=FAMILY]",
        help="Model identifier (with optional =family) to which Maker delegated code/test writing (repeatable)",
    )
    commit_parser.add_argument(
        "--checker-decision",
        type=str,
        default=None,
        help="Optional Checker review decision (verified against recorded review)",
    )
    commit_parser.add_argument("--checker-reason", type=str, default=None, help="Checker review justification")
    commit_parser.add_argument("--checker-json", type=str, default=None, help="Checker review structured JSON string")

    # Subcommand: rollback-step
    rollback_parser = subparsers.add_parser("rollback-step", help="Rollback working tree and mark task as failed")
    rollback_parser.add_argument("--checkpoint", type=str, required=True, help="Checkpoint commit hash")
    rollback_parser.add_argument("--task-id", type=str, required=True, help="Task ID to mark failed")
    rollback_parser.add_argument("--reason", type=str, default="Verification failed", help="Failure reason")

    # Subcommand: review-input (GATE-5)
    review_input_parser = subparsers.add_parser(
        "review-input", help="Write canonical diff for Checker review without modifying git index"
    )
    review_input_parser.add_argument("--task-id", type=str, required=True, help="Task ID")
    review_input_parser.add_argument("--out-dir", type=Path, required=True, help="Output directory")

    # Subcommand: record-review
    review_parser = subparsers.add_parser("record-review", help="Record Checker review outcome from output file")
    review_parser.add_argument("--task-id", type=str, required=True, help="Task ID")
    review_parser.add_argument("--checker-output", type=Path, default=None, help="Path to Checker output file")
    review_parser.add_argument(
        "--checker-usage",
        type=Path,
        default=None,
        help="Path to Checker usage/provenance JSON file (defaults to <checker-output>.usage.json if present)",
    )
    review_parser.add_argument("--diff-file", type=Path, default=None, help="Path to canonical diff file")
    review_parser.add_argument("--spec-file", type=Path, default=None, help="Path to SPEC excerpt file")
    review_parser.add_argument(
        "--decision",
        type=str,
        default=None,
        help="Optional declared decision (verified against --checker-output)",
    )
    review_parser.add_argument("--checker-model", type=str, required=True, help="Checker model")
    review_parser.add_argument("--maker-model", type=str, required=True, help="Maker model")
    review_parser.add_argument("--maker-family", type=str, default=None, help="Explicit model family for Maker")
    review_parser.add_argument("--checker-family", type=str, default=None, help="Explicit model family for Checker")
    review_parser.add_argument(
        "--maker-delegate-model",
        action="append",
        default=None,
        metavar="MODEL[=FAMILY]",
        help="Model identifier (with optional =family) to which Maker delegated code/test writing (repeatable)",
    )
    review_parser.add_argument("--reason", type=str, default="", help="Review reason")

    # Subcommand: metrics (XXX.4)
    metrics_parser = subparsers.add_parser("metrics", help="Aggregate metrics for a phase and compare with previous phase")
    metrics_parser.add_argument("--phase", type=str, default=None, help="Target phase (e.g. 64 or 'Phase 64')")
    metrics_parser.add_argument("--json", action="store_true", help="Output metrics as JSON")
    metrics_parser.add_argument("--append-to", type=Path, default=None, help="Append phase section to file")

    # Subcommand: failures (RPT-9)
    failures_parser = subparsers.add_parser(
        "failures",
        help="Collect failure ledger across phases from events, review history, verify logs, and PLAN.md",
    )
    failures_parser.add_argument("--phase", type=str, default=None, help="Filter to target phase (e.g. 95 or 'Phase 95')")
    failures_parser.add_argument("--json", action="store_true", help="Output full failure ledger as JSON")
    failures_parser.add_argument("--out", type=Path, default=None, help="Write full failure ledger JSON to file")

    # Subcommand: audit-verdict (AUDIT-13)
    audit_verdict_parser = subparsers.add_parser(
        "audit-verdict",
        help="Record a human verdict (real or false_positive) for an audit finding",
    )
    audit_verdict_parser.add_argument(
        "finding_id",
        type=str,
        help="Audit finding ID (must exist in .dev/audit/findings/<ID>.json)",
    )
    audit_verdict_parser.add_argument(
        "--verdict",
        type=str,
        required=True,
        choices=["real", "false_positive"],
        help="Human verdict for the finding",
    )
    audit_verdict_parser.add_argument(
        "--fixed-in",
        type=str,
        default=None,
        help="Optional reference to where the finding was fixed (e.g. 'Phase 98 RPT-13')",
    )
    audit_verdict_parser.add_argument(
        "--note",
        type=str,
        default=None,
        help="Optional note explaining the verdict or root cause",
    )

    # Subcommand: checker-eval (EVAL-2)
    checker_eval_parser = subparsers.add_parser(
        "checker-eval",
        help="Evaluate a Checker command against labeled diff cases",
    )
    checker_eval_parser.add_argument(
        "--cases",
        type=Path,
        required=True,
        help="Path to cases directory containing expected.json and cases/",
    )
    checker_eval_parser.add_argument(
        "--checker-cmd",
        type=str,
        default=None,
        help="Checker command template with {spec_file}, {diff_file}, and {out_file}",
    )
    checker_eval_parser.add_argument(
        "--regrade",
        type=Path,
        default=None,
        metavar="DIR",
        help="Re-grade saved outputs from a previous checker-eval directory without invoking Checker",
    )
    checker_eval_parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Number of times to run Checker per case (default: 1)",
    )
    checker_eval_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Stop after N Checker executions",
    )
    checker_eval_parser.add_argument(
        "--only",
        type=str,
        default=None,
        help="Comma-separated list of case IDs to run",
    )
    checker_eval_parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for results.json and outputs/ (default: .dev/checker_eval/<timestamp>/)",
    )
    checker_eval_parser.add_argument(
        "--input-price",
        type=float,
        default=None,
        help="Input token price in USD per 1M tokens",
    )
    checker_eval_parser.add_argument(
        "--output-price",
        type=float,
        default=None,
        help="Output token price in USD per 1M tokens",
    )
    checker_eval_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Count executions and total input characters without running Checker",
    )

    # Subcommand: recover
    recover_parser = subparsers.add_parser("recover", help="Crash recovery and consistency tools")
    recover_parser.add_argument(
        "action",
        choices=["inspect", "plan", "apply"],
        default="inspect",
        nargs="?",
        help="Recovery action: inspect (diagnose), plan (show plan), apply (execute recovery)",
    )
    recover_parser.add_argument(
        "--json",
        action="store_true",
        help="Output diagnosis or plan in JSON format",
    )

    # Subcommand: bundle
    bundle_parser = subparsers.add_parser("bundle", help="Package results and audit evidence into a sanitized bundle")
    bundle_parser.add_argument("--out", type=Path, default=None, help="Output ZIP path")
    bundle_parser.add_argument("--job-id", type=str, default=None, help="Optional job ID")

    # Subcommand: verify-bundle
    verify_bundle_parser = subparsers.add_parser("verify-bundle", help="Verify integrity and evidence of an exported bundle")
    verify_bundle_parser.add_argument("bundle_path", type=Path, help="Path to bundle ZIP file")
    verify_bundle_parser.add_argument(
        "--json",
        action="store_true",
        help="Output verification result in JSON format",
    )

    # Subcommand: status
    status_parser = subparsers.add_parser("status", help="Show repository and task status snapshot")
    status_parser.add_argument("--json", action="store_true", help="Output status snapshot in JSON format")

    # Subcommand: dashboard
    dashboard_parser = subparsers.add_parser("dashboard", help="Generate self-contained HTML status dashboard")
    dashboard_parser.add_argument(
        "--out", type=Path, default=None, help="Output HTML file path (default: .dev/dashboard.html)"
    )
    dashboard_parser.add_argument(
        "--watch",
        nargs="?",
        const=5,
        default=None,
        type=int,
        metavar="SECONDS",
        help="Regenerate dashboard HTML every N seconds (default: 5) until Ctrl-C",
    )
    dashboard_parser.add_argument(
        "--enable",
        action="store_true",
        help="Enable automatic dashboard regeneration on STAT-4 events (.dev/dashboard.json)",
    )
    dashboard_parser.add_argument(
        "--disable",
        action="store_true",
        help="Disable automatic dashboard regeneration (.dev/dashboard.json)",
    )

    # Subcommand: compile
    compile_parser = subparsers.add_parser(
        "compile",
        help="Validate auto-dev-ir/1 JSON, extract design outline, or emit drafts under .dev/compile/ (INV-12)",
    )
    compile_parser.add_argument(
        "--check",
        type=Path,
        default=None,
        metavar="IR_JSON",
        help="Validate an auto-dev-ir/1 JSON file",
    )
    compile_parser.add_argument(
        "--outline",
        type=Path,
        default=None,
        metavar="DESIGN_MD",
        help="Extract heading outline from a design markdown file",
    )
    compile_parser.add_argument(
        "--emit",
        type=Path,
        default=None,
        metavar="IR_JSON",
        help="Emit draft artifacts under .dev/compile/ from an auto-dev-ir/1 JSON file",
    )
    compile_parser.add_argument(
        "--anchor",
        type=str,
        default=None,
        metavar="PATH:START-END",
        help="Compute CMP-1 source anchor {path, lines, sha256} for a file line range",
    )
    compile_parser.add_argument(
        "--impact",
        type=Path,
        default=None,
        metavar="IR_JSON",
        help="Analyze potential repository impact from an auto-dev-ir/1 JSON file (INV-12)",
    )
    compile_parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Output directory under .dev/compile/ for --emit (default: .dev/compile/<name>/)",
    )
    compile_parser.add_argument(
        "--lang",
        choices=["ja", "en"],
        default="ja",
        help="Language for emitted draft headings and boilerplate (default: ja)",
    )
    compile_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing generated files in --out-dir",
    )
    compile_parser.add_argument(
        "--spec",
        type=Path,
        default=argparse.SUPPRESS,
        metavar="SPEC_MD",
        help="Path to SPEC.md for L-6 check (defaults to <work-dir>/SPEC.md if present)",
    )
    compile_parser.add_argument(
        "--json",
        action="store_true",
        help="Output compile result in JSON format",
    )

    # Subcommand: land
    land_parser = subparsers.add_parser(
        "land", help="Landing gate commands (begin, finish, status, report)"
    )
    land_subparsers = land_parser.add_subparsers(
        dest="land_subcommand", help="Landing gate subcommand actions"
    )
    land_begin_parser = land_subparsers.add_parser(
        "begin", help="Assert clean working tree and begin landing for the next PLAN task"
    )
    land_begin_parser.add_argument(
        "--after-human-decision",
        action="store_true",
        help="Discard halted state and begin after a human decision",
    )
    land_finish_parser = land_subparsers.add_parser(
        "finish", help="Verify, run Checker review once, record review, and commit on APPROVE"
    )
    land_finish_parser.add_argument(
        "--maker-model", type=str, required=True, help="Model identifier for Maker"
    )
    land_finish_parser.add_argument(
        "--checker-model",
        type=str,
        default="claude-sonnet-5-5",
        help="Model identifier for Checker (default: claude-sonnet-5-5)",
    )
    land_finish_parser.add_argument(
        "--maker-family", type=str, default=None, help="Explicit model family for Maker"
    )
    land_finish_parser.add_argument(
        "--checker-family", type=str, default=None, help="Explicit model family for Checker"
    )
    land_subparsers.add_parser(
        "status", help="Show remembered landing state and current gate_sha256"
    )
    land_report_parser = land_subparsers.add_parser(
        "report", help="Summarize land_begin and land_finish events per task and phase"
    )
    land_report_parser.add_argument(
        "--phase",
        type=str,
        default=None,
        help="Phase name to filter (default: current phase from PLAN.md, or 'all')",
    )
    land_report_parser.add_argument(
        "--json",
        action="store_true",
        help="Output land report in JSON format",
    )

    # Subcommand: intake
    intake_parser = subparsers.add_parser(
        "intake", help="Intake workflow commands (start, approve, check, review, adopt, goal)"
    )
    intake_subparsers = intake_parser.add_subparsers(
        dest="intake_subcommand", help="Intake subcommand actions"
    )
    intake_start_parser = intake_subparsers.add_parser(
        "start", help="Initialize intake workspace directories and git repo if needed"
    )
    intake_start_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )
    intake_start_parser.add_argument(
        "--design",
        type=Path,
        default=None,
        help="Final EGM design markdown file inside the workspace",
    )
    intake_approve_parser = intake_subparsers.add_parser(
        "approve", help="Record approval of brief.md with an incrementing sequence number"
    )
    intake_approve_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )
    intake_approve_parser.add_argument(
        "--mode",
        type=str,
        choices=("full", "lite"),
        default="full",
        help="Approval mode: full (default) or lite (no cross-family review)",
    )
    intake_check_parser = intake_subparsers.add_parser(
        "check", help="Validate brief.md, approval.json, draft/SPEC.md, and draft/PLAN.md"
    )
    intake_check_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )
    intake_review_parser = intake_subparsers.add_parser(
        "review", help="Run an independent model review of brief.md and draft SPEC/PLAN"
    )
    intake_review_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )
    intake_review_parser.add_argument(
        "--model",
        type=str,
        default="claude-sonnet-5-5",
        help="Model identifier for intake review (default: claude-sonnet-5-5)",
    )
    intake_adopt_parser = intake_subparsers.add_parser(
        "adopt", help="Adopt approved and reviewed intake drafts into SPEC.md and PLAN.md"
    )
    intake_adopt_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )
    intake_goal_parser = intake_subparsers.add_parser(
        "goal", help="Output /goal instructions for an adopted intake"
    )
    intake_goal_parser.add_argument(
        "--name",
        type=str,
        required=True,
        help="Intake name ([a-z0-9][a-z0-9-]{0,40})",
    )

    # Subcommand: teams
    teams_parser = subparsers.add_parser("teams", help="Multi-team execution commands")
    teams_subparsers = teams_parser.add_subparsers(
        dest="teams_subcommand", help="Multi-team subcommand actions"
    )
    teams_init_parser = teams_subparsers.add_parser(
        "init", help="Initialize teams.json and per-team plan files"
    )
    teams_init_parser.add_argument(
        "--teams",
        type=str,
        default=None,
        help="Comma-separated team IDs (default: core,ui)",
    )
    teams_prepare_parser = teams_subparsers.add_parser(
        "prepare", help="Validate teams.json/clean tree and create per-team worktrees"
    )
    teams_prepare_parser.add_argument(
        "--job-id", type=str, default=None, help="Optional job ID"
    )
    teams_prepare_parser.add_argument(
        "--json", action="store_true", help="Output prepared job info in JSON format"
    )
    teams_status_parser = teams_subparsers.add_parser(
        "status", help="Show per-team worktree, branch, task progress, worker, and quarantine status"
    )
    teams_status_parser.add_argument(
        "--job-id", type=str, default=None, help="Optional job ID (defaults to latest job)"
    )
    teams_status_parser.add_argument(
        "--json", action="store_true", help="Output team status in JSON format"
    )
    teams_cleanup_parser = teams_subparsers.add_parser(
        "cleanup", help="Remove worktrees and team branches for a finished job"
    )
    teams_cleanup_parser.add_argument(
        "--job-id", type=str, required=True, help="Job ID to clean up"
    )
    teams_cleanup_parser.add_argument(
        "--force",
        action="store_true",
        help="Force cleanup even if integration did not succeed or worktrees have uncommitted changes",
    )
    teams_integrate_parser = teams_subparsers.add_parser(
        "integrate", help="Verify team completion/bundles and run IntegrationGate"
    )
    teams_integrate_parser.add_argument(
        "--job-id", type=str, required=True, help="Job ID to integrate"
    )
    teams_integrate_parser.add_argument(
        "--json", action="store_true", help="Output integration result in JSON format"
    )
    teams_run_parser = teams_subparsers.add_parser(
        "run", help="Prepare worktrees, execute all team workers concurrently, and integrate"
    )
    teams_run_parser.add_argument(
        "--job-id", type=str, default=None, help="Optional job ID"
    )
    teams_run_parser.add_argument(
        "--worker-timeout",
        type=float,
        default=21600.0,
        help="Per-worker execution timeout in seconds (default: 21600)",
    )
    teams_run_parser.add_argument(
        "--mock",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Run workers with simulated mock agents (for testing only)",
    )
    teams_run_parser.add_argument(
        "--maker-cmd",
        type=str,
        default=argparse.SUPPRESS,
        help="Command template to execute Maker in each team worker",
    )
    teams_run_parser.add_argument(
        "--checker-cmd",
        type=str,
        default=argparse.SUPPRESS,
        help="Command template to execute Checker in each team worker",
    )
    teams_run_parser.add_argument(
        "--team-maker-cmd",
        action="append",
        default=[],
        metavar="TEAM=CMD",
        help="Per-team Maker command template (<team_id>=<cmd>; repeatable)",
    )
    teams_run_parser.add_argument(
        "--team-checker-cmd",
        action="append",
        default=[],
        metavar="TEAM=CMD",
        help="Per-team Checker command template (<team_id>=<cmd>; repeatable)",
    )
    teams_run_parser.add_argument(
        "--maker-model",
        type=str,
        default=argparse.SUPPRESS,
        help="Model identifier for Maker",
    )
    teams_run_parser.add_argument(
        "--checker-model",
        type=str,
        default=argparse.SUPPRESS,
        help="Model identifier for Checker",
    )
    teams_run_parser.add_argument(
        "--maker-family",
        type=str,
        default=argparse.SUPPRESS,
        help="Explicit model family for Maker",
    )
    teams_run_parser.add_argument(
        "--checker-family",
        type=str,
        default=argparse.SUPPRESS,
        help="Explicit model family for Checker",
    )
    teams_run_parser.add_argument(
        "--timeout",
        type=int,
        default=argparse.SUPPRESS,
        help="Max verification timeout in seconds for each worker and integration gate",
    )
    teams_run_parser.add_argument(
        "--verify-script",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to verification script",
    )
    teams_run_parser.add_argument(
        "--spec",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to SPEC.md",
    )
    teams_run_parser.add_argument(
        "--json", action="store_true", help="Output run result in JSON format"
    )
    teams_run_parser.add_argument(
        "--dashboard",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Auto-update HTML dashboard on each event during this run",
    )
    teams_recover_parser = teams_subparsers.add_parser(
        "recover", help="Recover interrupted multi-team job (orphaned workers/bundles/integration)"
    )
    teams_recover_parser.add_argument(
        "--job-id", type=str, default=None, help="Optional job ID (defaults to latest job)"
    )
    teams_recover_parser.add_argument(
        "--verify-script",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to verification script",
    )
    teams_recover_parser.add_argument(
        "--json", action="store_true", help="Output recovery result in JSON format"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI エントリーポイント。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "demo":
        return run_demo(keep=bool(args.keep), teams=bool(args.teams))

    if args.subcommand == "compile":
        return run_compile(args)

    work_dir = args.work_dir.resolve()
    plan_path = args.plan or (work_dir / "PLAN.md")
    spec_path = args.spec or (work_dir / "SPEC.md")
    verify_script = args.verify_script or (work_dir / "scripts" / "verify_local.sh")
    report_path = args.report or (work_dir / "NIGHTLY_REPORT.md")
    state_file = args.state_file or (work_dir / ".dev" / "job_state.json")

    git_guard = GitGuard(repo_dir=work_dir)
    dispatcher = TaskDispatcher()
    verifier = DeterministicVerifier()
    reporter = MorningReporter()
    evidence_store = EvidenceStore(repo_dir=work_dir)
    ctx = CommandContext(
        args=args,
        parser=parser,
        work_dir=work_dir,
        plan_path=plan_path,
        spec_path=spec_path,
        verify_script=verify_script,
        report_path=report_path,
        state_file=state_file,
        git_guard=git_guard,
        dispatcher=dispatcher,
        verifier=verifier,
        reporter=reporter,
        evidence_store=evidence_store,
    )

    # Subcommand: init
    if args.subcommand == "init":
        return init_project(work_dir)

    # Subcommand: teams
    if args.subcommand == "status":
        return run_status(ctx)

    if args.subcommand == "dashboard":
        return run_dashboard(ctx)

    if args.subcommand == "teams":
        return run_teams(ctx)

    if args.subcommand == "land":
        return run_land(ctx)

    if args.subcommand == "intake":
        return run_intake(ctx)

    # Subcommand: pre-flight
    if args.subcommand == "pre-flight":
        return run_pre_flight(ctx)

    elif args.subcommand == "verify-step":
        return run_verify_step(ctx)

    elif args.subcommand == "commit-step":
        return run_commit_step(ctx)

    elif args.subcommand == "rollback-step":
        return run_rollback_step(ctx)

    elif args.subcommand == "review-input":
        return run_review_input(ctx)

    elif args.subcommand == "record-review":
        return run_record_review(ctx)

    elif args.subcommand == "metrics":
        return run_metrics(ctx)

    elif args.subcommand == "failures":
        return run_failures(ctx)

    elif args.subcommand == "audit-verdict":
        return run_audit_verdict(ctx)

    elif args.subcommand == "checker-eval":
        return run_checker_eval(ctx)

    elif args.subcommand == "report":
        return run_report(ctx)

    elif args.subcommand in ("brief", "morning-brief"):
        return run_brief(ctx)

    elif args.subcommand == "recover":
        return run_recover(ctx)

    elif args.subcommand == "bundle":
        return run_bundle(ctx)

    elif args.subcommand == "verify-bundle":
        return run_verify_bundle(ctx)

    return run_autonomous(ctx)


if __name__ == "__main__":
    sys.exit(main())
