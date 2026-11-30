from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from auto_developer.dispatcher import TaskDispatcher
from auto_developer.evidence import EvidenceStore
from auto_developer.guard import GitGuard
from auto_developer.manifest import ManifestValidationError, TeamContext, resolve_team_context
from auto_developer.reporter import MorningReporter
from auto_developer.verifier import DeterministicVerifier


@dataclass
class CommandContext:
    """cli.main が引数を解析した後に構築するサブコマンド実行コンテキスト。"""

    args: argparse.Namespace
    parser: argparse.ArgumentParser
    work_dir: Path
    plan_path: Path
    spec_path: Path
    verify_script: Path
    report_path: Path
    state_file: Path
    git_guard: GitGuard
    dispatcher: TaskDispatcher
    verifier: DeterministicVerifier
    reporter: MorningReporter
    evidence_store: EvidenceStore


def _resolve_cli_team_context(
    work_dir: Path,
    *,
    ref: str = "HEAD",
    explicit_team_id: str | None = None,
    explicit_owns: list[str] | None = None,
    explicit_plan: Path | None = None,
    allow_explicit_without_manifest: bool = False,
) -> tuple[TeamContext | None, int]:
    try:
        ctx = resolve_team_context(
            work_dir,
            ref=ref,
            explicit_team_id=explicit_team_id,
            explicit_owns=explicit_owns,
            explicit_plan=explicit_plan,
            allow_explicit_without_manifest=allow_explicit_without_manifest,
        )
    except ManifestValidationError as err:
        print(f"TEAMS_CONFIG_ERROR: {err}", file=sys.stderr)
        return None, 2
    return ctx, 0


def _format_inv4_fail_fast_message(
    task_id: str,
    checkpoint: str,
    fail_counts: dict[str, int],
) -> str:
    """GATE-15: INV-4 Fail-Fast 停止メッセージを生成する。"""
    return (
        f"INV4_FAIL_FAST: Task {task_id} has {fail_counts['total']} failures "
        f"(verify_failures={fail_counts['verify_failures']}, "
        f"checker_rejects={fail_counts['checker_rejects']}) since last commit/rollback. "
        f"Run `auto-dev rollback-step --checkpoint {checkpoint} --task-id {task_id} "
        f'--reason "INV-4 fail-fast"` to quarantine and halt.'
    )
