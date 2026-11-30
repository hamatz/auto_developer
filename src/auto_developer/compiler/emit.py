"""IR から下書きの一式を書き出す（--emit）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from auto_developer.compiler.base import CompileIssue, EmitLang
from auto_developer.compiler.check import check_ir_file
from auto_developer.compiler.emit_contract import render_acceptance_tests_md, render_contract_md
from auto_developer.compiler.emit_spec_plan import (
    partition_steps_by_team,
    render_plan_md,
    render_spec_section,
    render_team_plan_md,
    render_teams_json,
)


def _derive_ir_project_name(ir_path: Path) -> str:
    """Derive draft directory / project name by stripping `.json` and optional trailing `.ir` (CMP-13)."""
    name = ir_path.name
    base = name.removesuffix(".json") if name.endswith(".json") else ir_path.stem
    return base.removesuffix(".ir") or "draft"


def resolve_emit_out_dir(
    ir_path: Path,
    work_dir: Path,
    out_dir: Path | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve and validate --out-dir under <work_dir>/.dev/compile/ after resolving symlinks (INV-12)."""
    resolved_root = work_dir.resolve()
    compile_root = resolved_root / ".dev" / "compile"
    try:
        resolved_compile_root = compile_root.resolve()
    except (OSError, RuntimeError) as exc:
        return None, f"failed to resolve compile output root: {exc}"

    if not resolved_compile_root.is_relative_to(resolved_root):
        return None, f"compile output root escapes workspace root: {resolved_compile_root}"

    if out_dir is None:
        stem = _derive_ir_project_name(ir_path)
        candidate = compile_root / stem
    else:
        candidate = out_dir if out_dir.is_absolute() else (resolved_root / out_dir)

    try:
        resolved_out = candidate.resolve()
    except (OSError, RuntimeError) as exc:
        return None, f"failed to resolve output directory {candidate}: {exc}"

    if resolved_out == resolved_compile_root or not resolved_out.is_relative_to(resolved_compile_root):
        return (
            None,
            f"output directory must be a subdirectory under {resolved_compile_root} (resolved: {resolved_out})",
        )

    if resolved_out.exists() and not resolved_out.is_dir():
        return None, f"output path exists and is not a directory: {resolved_out}"

    return resolved_out, None


def emit_ir_drafts(
    ir_path: Path,
    work_dir: Path | None = None,
    *,
    out_dir: Path | None = None,
    spec_path: Path | None = None,
    lang: EmitLang = "ja",
    force: bool = False,
) -> tuple[int, dict[str, Any], list[CompileIssue], str | None]:
    """Validate an IR file and emit deterministic draft artifacts under .dev/compile/ (CMP-5).

    Returns (exit_code, json_payload, issues, error_message).
    """
    resolved_root = (work_dir or Path.cwd()).resolve()
    resolved_out, out_err = resolve_emit_out_dir(ir_path, resolved_root, out_dir=out_dir)
    if out_err is not None or resolved_out is None:
        err_msg = out_err or "invalid output directory"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    check_exit, check_payload, issues = check_ir_file(
        ir_path, work_dir=resolved_root, spec_path=spec_path
    )
    if check_exit != 0:
        return check_exit, check_payload, issues, None

    try:
        has_existing = resolved_out.exists() and any(resolved_out.iterdir())
    except OSError as exc:
        err_msg = f"failed to inspect output directory {resolved_out}: {exc}"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    if has_existing and not force:
        err_msg = (
            f"output directory already contains files: {resolved_out} "
            "(use --force to overwrite generated files)"
        )
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    try:
        ir_bytes = ir_path.read_bytes()
        ir_data = json.loads(ir_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        err_msg = f"failed to read IR file {ir_path}: {exc}"
        return (
            2,
            {"error": err_msg, "files": []},
            [],
            err_msg,
        )

    from auto_developer.impact import analyze_ir_impact

    impact_exit, impact_payload, impact_issues, impact_err = analyze_ir_impact(
        ir_path, work_dir=resolved_root, allow_non_git=True
    )
    if impact_exit != 0:
        return impact_exit, impact_payload, impact_issues, impact_err

    ir_sha256 = hashlib.sha256(ir_bytes).hexdigest()
    check_bytes = (json.dumps(check_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    impact_bytes = (json.dumps(impact_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    spec_section_bytes = render_spec_section(
        ir_data, ir_path.name, ir_sha256, lang=lang
    ).encode("utf-8")
    plan_bytes = render_plan_md(
        ir_data, ir_path.name, ir_sha256, lang=lang, impact_payload=impact_payload
    ).encode("utf-8")
    contract_bytes = render_contract_md(
        ir_data,
        check_payload,
        ir_path.name,
        ir_sha256,
        lang=lang,
        impact_payload=impact_payload,
        work_dir=resolved_root,
    ).encode("utf-8")
    acceptance_bytes = render_acceptance_tests_md(
        ir_data, ir_path.name, ir_sha256, lang=lang
    ).encode("utf-8")

    files_to_write: list[tuple[str, bytes]] = [
        ("ir.json", ir_bytes),
        ("check.json", check_bytes),
        ("impact.json", impact_bytes),
        ("spec_section.md", spec_section_bytes),
        ("plan.md", plan_bytes),
        ("contract.md", contract_bytes),
        ("acceptance_tests.md", acceptance_bytes),
    ]

    teams_raw = ir_data.get("teams")
    has_teams = isinstance(teams_raw, list) and len(teams_raw) > 0
    if has_teams:
        project_name = _derive_ir_project_name(ir_path)
        teams_json_bytes = render_teams_json(ir_data, project_name).encode("utf-8")
        files_to_write.append(("teams.json", teams_json_bytes))
        steps_by_team, _ = partition_steps_by_team(ir_data)
        for team in teams_raw:
            if not isinstance(team, dict):
                continue
            tid = team.get("id")
            if (
                not isinstance(tid, str)
                or not tid.strip()
                or "/" in tid
                or "\\" in tid
                or ".." in tid
            ):
                err_msg = f"invalid team id for plan output: {tid!r}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            team_plan_bytes = render_team_plan_md(
                tid,
                steps_by_team.get(tid, []),
                ir_path.name,
                ir_sha256,
                lang=lang,
            ).encode("utf-8")
            files_to_write.append((f"plans/{tid}.md", team_plan_bytes))

    written_paths: list[str] = []
    try:
        if has_teams:
            plans_dir = resolved_out / "plans"
            if plans_dir.is_symlink():
                err_msg = f"refusing to write to symlink directory: {plans_dir}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            if plans_dir.exists() and not plans_dir.is_dir():
                err_msg = f"target path exists and is not a directory: {plans_dir}"
                return 2, {"error": err_msg, "files": []}, [], err_msg

        for rel_name, _ in files_to_write:
            target = resolved_out / rel_name
            if target.is_symlink():
                err_msg = f"refusing to write to symlink target: {target}"
                return 2, {"error": err_msg, "files": []}, [], err_msg
            if target.exists() and (target.is_dir() or not target.is_file()):
                err_msg = f"target path exists and is not a regular file: {target}"
                return 2, {"error": err_msg, "files": []}, [], err_msg

        resolved_out.mkdir(parents=True, exist_ok=True)
        for rel_name, content_bytes in files_to_write:
            target = resolved_out / rel_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content_bytes)
            written_paths.append(str(target))
    except OSError as exc:
        err_msg = f"failed to write draft output in {resolved_out}: {exc}"
        return 2, {"error": err_msg, "files": []}, [], err_msg

    payload: dict[str, Any] = {
        "out_dir": str(resolved_out),
        "lang": lang,
        "files": written_paths,
    }
    return 0, payload, issues, None
