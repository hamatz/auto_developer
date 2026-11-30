from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from auto_developer.audit import resolve_model_family_safe
from auto_developer.dispatcher import TaskDispatcher
from auto_developer.evidence import EvidenceStore, compute_canonical_diff
from auto_developer.guard import GitGuard
from auto_developer.manifest import (
    ManifestValidationError,
    TeamContext,
    TeamManifest,
    load_teams_manifest,
    resolve_team_context,
)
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


def _compute_canonical_diff(work_dir: Path, checkpoint: str) -> bytes:
    """GATE-5: compute_canonical_diff への委譲。"""
    return compute_canonical_diff(work_dir, checkpoint)


def _resolve_cli_run_models(
    *,
    is_mock: bool,
    maker_cmd: str,
    checker_cmd: str,
    raw_maker_model: object,
    raw_checker_model: object,
    enable_audit: bool = False,
    auditor_cmd: str = "",
    raw_auditor_model: object = None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Resolve CLI model identifiers and reject omitted models when external commands are given (DX-2)."""
    maker_model = _normalize_optional_model(raw_maker_model)
    checker_model = _normalize_optional_model(raw_checker_model)
    auditor_model = _normalize_optional_model(raw_auditor_model)
    if is_mock:
        return (
            maker_model or _DEFAULT_MOCK_MAKER_MODEL,
            checker_model or _DEFAULT_MOCK_CHECKER_MODEL,
            auditor_model or _DEFAULT_MOCK_AUDITOR_MODEL,
            None,
        )

    missing_models: list[str] = []
    if maker_cmd and not maker_model:
        missing_models.append("--maker-model")
    if checker_cmd and not checker_model:
        missing_models.append("--checker-model")
    if enable_audit and auditor_cmd and not auditor_model:
        missing_models.append("--auditor-model")
    if missing_models:
        flags = ", ".join(missing_models)
        err = (
            f"CONFIG ERROR: In production mode, model identifiers must be specified when external commands are configured ({flags}).\n"
            f"Please specify {flags}, or use --mock to run with simulated mock agents."
        )
        return None, None, None, err
    return maker_model, checker_model, auditor_model, None


_DEFAULT_MOCK_MAKER_MODEL = "gemini-3.8-flash"


_DEFAULT_MOCK_CHECKER_MODEL = "claude-opus-5.5"


_DEFAULT_MOCK_AUDITOR_MODEL = "claude-opus-5.5"


def _normalize_optional_model(value: object) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return None


def _validate_explicit_cli_families(
    *items: tuple[str, str | None, str | None],
) -> str | None:
    """Validate explicit --*-family CLI options against empty/unknown values and built-in detection."""
    for flag, model_name, raw_family in items:
        if raw_family is None:
            continue
        _, _, err = resolve_model_family_safe(model_name or "", raw_family)
        if err is not None:
            return f"PRE-FLIGHT MODEL POLICY ERROR ({flag}): {err}"
    return None


def _parse_maker_delegate_models(
    raw_specs: list[str] | None,
) -> tuple[list[dict[str, str]], list[str | None], str | None]:
    """--maker-delegate-model <model>[=<family>] の一覧を検証・解決する (TEAM-34)。"""
    if not raw_specs:
        return [], [], None
    delegates: list[dict[str, str]] = []
    explicit_families: list[str | None] = []
    for raw in raw_specs:
        if "=" in raw:
            raw_model, raw_family = raw.split("=", 1)
            explicit_fam: str | None = raw_family
        else:
            raw_model = raw
            explicit_fam = None
        model_name = raw_model.strip()
        if not model_name:
            return [], [], "delegate model identifier cannot be empty or whitespace"
        fam, fam_src, err = resolve_model_family_safe(model_name, explicit_fam)
        if err is not None:
            return [], [], err
        delegates.append({"model": model_name, "family": fam, "family_source": fam_src})
        explicit_families.append(explicit_fam)
    return delegates, explicit_families, None


DEFAULT_GITIGNORE_ENTRIES: tuple[str, ...] = (
    ".dev/",
    "logs/",
    "NIGHTLY_REPORT.md",
    ".venv/",
    "*.egg-info/",
    "__pycache__/",
    "*.py[cod]",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    ".env",
    ".env.*",
    "!.env.example",
)


def _ensure_gitignore_entries(target_dir: Path) -> None:
    """`.gitignore` に Auto Developer と Python の生成物を重複なく追記する。"""
    gitignore = target_dir / ".gitignore"
    if gitignore.exists():
        content = gitignore.read_text(encoding="utf-8")
        existing_lines = {line.strip() for line in content.splitlines()}
        to_add = [entry for entry in DEFAULT_GITIGNORE_ENTRIES if entry not in existing_lines]
        if to_add:
            prefix = ""
            if content:
                prefix = content if content.endswith("\n") else content + "\n"
                if not prefix.endswith("\n\n"):
                    prefix += "\n"
            updated = prefix + "# Auto Developer artifacts\n" + "\n".join(to_add) + "\n"
            gitignore.write_text(updated, encoding="utf-8")
            print(f"  ✓ Added {to_add} to .gitignore")
        else:
            print("  - .gitignore already contains Auto Developer artifacts, skipping")
    else:
        gitignore.write_text("\n".join(DEFAULT_GITIGNORE_ENTRIES) + "\n", encoding="utf-8")
        print("  ✓ Created .gitignore with Auto Developer artifacts")


def load_teams_manifest_or_error(
    work_dir: Path,
    *,
    manifest_path: Path | None = None,
) -> tuple[TeamManifest | None, int]:
    """teams.json を読み込み、検証失敗時は TEAMS_CONFIG_ERROR: を出して終了コード 2 を返す。"""
    try:
        manifest = load_teams_manifest(work_dir, manifest_path=manifest_path)
    except (FileNotFoundError, ManifestValidationError, OSError) as err:
        print(f"TEAMS_CONFIG_ERROR: {err}", file=sys.stderr)
        return None, 2
    return manifest, 0
