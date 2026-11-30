from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from auto_developer.dispatcher import TaskDispatcher
from auto_developer.evidence import EvidenceStore
from auto_developer.guard import GitGuard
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
