"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from auto_developer.commands.context import (
    CommandContext,
    _ensure_gitignore_entries,
    _resolve_cli_run_models,
    _validate_explicit_cli_families,
    load_teams_manifest_or_error,
)
from auto_developer.manifest import ManifestValidationError, TeamManifest, load_teams_manifest
from auto_developer.multi_team import (
    cleanup_teams_job,
    format_teams_integrate_text,
    format_teams_recover_text,
    format_teams_run_text,
    format_teams_status_text,
    get_teams_status,
    integrate_teams_job,
    parse_team_cmd_overrides,
    prepare_teams_job,
    recover_teams_job,
    run_teams_job,
)
from auto_developer.reporter import MorningReporter


def run_teams(ctx: CommandContext) -> int:
    """teams サブコマンド の処理。"""
    args = ctx.args
    parser = ctx.parser
    work_dir = ctx.work_dir
    plan_path = ctx.plan_path
    report_path = ctx.report_path
    reporter = ctx.reporter

    if args.teams_subcommand == "init":
        if args.teams is not None:
            raw_ids = [s.strip() for s in args.teams.split(",") if s.strip()]
            if not raw_ids:
                print(
                    "TEAMS_CONFIG_ERROR: --teams must specify at least one team ID.",
                    file=sys.stderr,
                )
                return 2
            return init_teams_project(work_dir, team_ids=raw_ids)
        return init_teams_project(work_dir, team_ids=None)
    if args.teams_subcommand == "prepare":
        prep_payload, prep_code, prep_err = prepare_teams_job(
            work_dir, job_id=args.job_id
        )
        if prep_payload is None:
            print(prep_err, file=sys.stderr)
            return prep_code
        if args.json:
            print(json.dumps(prep_payload, ensure_ascii=False, indent=2))
        else:
            print(f"Job ID: {prep_payload['job_id']}")
            print(
                f"Base Ref: {prep_payload['base_ref']} ({str(prep_payload['base_commit'])[:7]})"
            )
            print("Worktrees prepared:")
            for t in prep_payload["teams"]:
                print(
                    f"  - {t['team_id']}: {t['worktree_path']} (branch: {t['branch']})"
                )
        return 0
    if args.teams_subcommand == "status":
        status_payload, status_code, status_err = get_teams_status(
            work_dir, job_id=args.job_id
        )
        if status_payload is None:
            print(status_err, file=sys.stderr)
            return status_code
        if args.json:
            print(json.dumps(status_payload, ensure_ascii=False, indent=2))
        else:
            print(format_teams_status_text(status_payload))
        return 0
    if args.teams_subcommand == "cleanup":
        cln_payload, cln_code, cln_err = cleanup_teams_job(
            work_dir, job_id=args.job_id, force=args.force
        )
        if cln_payload is None:
            print(cln_err, file=sys.stderr)
            return cln_code
        print(
            f"Cleaned up job '{cln_payload['job_id']}': "
            f"removed {len(cln_payload['removed_worktrees'])} worktree(s), "
            f"{len(cln_payload['removed_branches'])} branch(es)."
        )
        q_map = cln_payload.get("quarantine_branches") or {}
        if q_map:
            for q_tid, q_branch in q_map.items():
                print(f"  Quarantined '{q_tid}' work to branch: {q_branch}")
        return 0
    if args.teams_subcommand == "integrate":
        int_payload, int_code, int_err = integrate_teams_job(
            work_dir,
            job_id=args.job_id,
            verify_script=args.verify_script,
            timeout_sec=args.timeout,
        )
        if int_payload is None:
            if int_code != 2:
                _refresh_team_report_best_effort(
                    reporter, report_path, work_dir, plan_path, force_create=False
                )
            print(int_err, file=sys.stderr)
            return int_code
        _refresh_team_report_best_effort(
            reporter, report_path, work_dir, plan_path, force_create=True
        )
        if args.json:
            print(json.dumps(int_payload, ensure_ascii=False, indent=2))
        else:
            print(format_teams_integrate_text(int_payload))
        return 0
    if args.teams_subcommand == "run":
        teams_is_mock = bool(getattr(args, "mock", False))
        teams_dashboard = bool(getattr(args, "dashboard", False))
        teams_maker_cmd = getattr(args, "maker_cmd", "")
        teams_checker_cmd = getattr(args, "checker_cmd", "")
        teams_team_maker_cmds = list(getattr(args, "team_maker_cmd", []) or [])
        teams_team_checker_cmds = list(getattr(args, "team_checker_cmd", []) or [])
        teams_maker_family = getattr(args, "maker_family", None)
        teams_checker_family = getattr(args, "checker_family", None)
        if teams_team_maker_cmds or teams_team_checker_cmds:
            try:
                _manifest = load_teams_manifest(work_dir)
            except (FileNotFoundError, ManifestValidationError, OSError) as manifest_err:
                print(f"TEAMS_CONFIG_ERROR: {manifest_err}", file=sys.stderr)
                return 2
            _valid_ids = {t.id for t in _manifest.teams}
            _, _tm_err = parse_team_cmd_overrides(
                teams_team_maker_cmds,
                flag_name="--team-maker-cmd",
                valid_team_ids=_valid_ids,
            )
            if _tm_err is not None:
                print(_tm_err, file=sys.stderr)
                return 2
            _, _tc_err = parse_team_cmd_overrides(
                teams_team_checker_cmds,
                flag_name="--team-checker-cmd",
                valid_team_ids=_valid_ids,
            )
            if _tc_err is not None:
                print(_tc_err, file=sys.stderr)
                return 2
        has_any_maker_cmd = bool(teams_maker_cmd or teams_team_maker_cmds)
        has_any_checker_cmd = bool(teams_checker_cmd or teams_team_checker_cmds)
        if not teams_is_mock and (not has_any_maker_cmd or not has_any_checker_cmd):
            run_payload, run_code, run_err = run_teams_job(
                work_dir,
                job_id=args.job_id,
                maker_cmd=teams_maker_cmd,
                checker_cmd=teams_checker_cmd,
                team_maker_cmds=teams_team_maker_cmds,
                team_checker_cmds=teams_team_checker_cmds,
                maker_model=None,
                checker_model=None,
                maker_family=teams_maker_family,
                checker_family=teams_checker_family,
                is_mock=False,
                worker_timeout=args.worker_timeout,
                verify_timeout=args.timeout,
                verify_script=args.verify_script,
                spec_path=args.spec,
                dashboard=teams_dashboard,
            )
        else:
            if teams_is_mock:
                eff_maker_cmd = teams_maker_cmd
                eff_checker_cmd = teams_checker_cmd
            else:
                needs_maker_model, needs_checker_model = _teams_run_needs_global_models(
                    work_dir,
                    maker_cmd=teams_maker_cmd,
                    checker_cmd=teams_checker_cmd,
                    has_team_maker_cmds=bool(teams_team_maker_cmds),
                    has_team_checker_cmds=bool(teams_team_checker_cmds),
                )
                eff_maker_cmd = (teams_maker_cmd or "<team-cmd>") if needs_maker_model else ""
                eff_checker_cmd = (
                    (teams_checker_cmd or "<team-cmd>") if needs_checker_model else ""
                )
            teams_maker_model, teams_checker_model, _, teams_model_err = _resolve_cli_run_models(
                is_mock=teams_is_mock,
                maker_cmd=eff_maker_cmd,
                checker_cmd=eff_checker_cmd,
                raw_maker_model=getattr(args, "maker_model", None),
                raw_checker_model=getattr(args, "checker_model", None),
            )
            if teams_model_err is not None:
                print(teams_model_err, file=sys.stderr)
                return 2
            teams_fam_err = _validate_explicit_cli_families(
                ("--maker-family", teams_maker_model, teams_maker_family),
                ("--checker-family", teams_checker_model, teams_checker_family),
            )
            if teams_fam_err is not None:
                print(teams_fam_err, file=sys.stderr)
                return 2
            run_payload, run_code, run_err = run_teams_job(
                work_dir,
                job_id=args.job_id,
                maker_cmd=teams_maker_cmd,
                checker_cmd=teams_checker_cmd,
                team_maker_cmds=teams_team_maker_cmds,
                team_checker_cmds=teams_team_checker_cmds,
                maker_model=teams_maker_model,
                checker_model=teams_checker_model,
                maker_family=teams_maker_family,
                checker_family=teams_checker_family,
                is_mock=teams_is_mock,
                worker_timeout=args.worker_timeout,
                verify_timeout=args.timeout,
                verify_script=args.verify_script,
                spec_path=args.spec,
                dashboard=teams_dashboard,
            )
        if run_code != 2:
            _refresh_team_report_best_effort(
                reporter,
                report_path,
                work_dir,
                plan_path,
                force_create=run_payload is not None,
            )
        if run_payload is None:
            print(run_err, file=sys.stderr)
            return run_code
        if args.json:
            print(json.dumps(run_payload, ensure_ascii=False, indent=2))
        else:
            print(format_teams_run_text(run_payload))
        return 0
    if args.teams_subcommand == "recover":
        rec_payload, rec_code, rec_err = recover_teams_job(
            work_dir,
            job_id=args.job_id,
            verify_script=args.verify_script,
        )
        if rec_payload is not None:
            _refresh_team_report_best_effort(
                reporter,
                report_path,
                work_dir,
                plan_path,
                force_create=rec_code == 0,
            )
            if args.json:
                print(json.dumps(rec_payload, ensure_ascii=False, indent=2))
            else:
                print(format_teams_recover_text(rec_payload))
            return rec_code
        print(rec_err, file=sys.stderr)
        return rec_code
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction) and "teams" in action.choices:
            action.choices["teams"].print_help()
            break
    return 2


def _refresh_team_report_best_effort(
    reporter: MorningReporter,
    report_path: Path,
    work_dir: Path,
    plan_path: Path,
    *,
    force_create: bool,
) -> None:
    """マルチチーム実行後の NIGHTLY_REPORT.md を更新する（非致命）。"""
    import subprocess as _sp

    should_refresh = force_create or report_path.exists()
    if not should_refresh:
        chk_ign = _sp.run(
            ["git", "check-ignore", "-q", str(report_path)],
            cwd=work_dir,
            capture_output=True,
            check=False,
        )
        should_refresh = chk_ign.returncode == 0
    if not should_refresh:
        return
    try:
        reporter.generate_standalone_report(
            report_path=report_path,
            repo_dir=work_dir,
            plan_path=plan_path,
        )
    except Exception as e:  # noqa: BLE001
        print(f"REPORT_WARNING: Failed to refresh report: {e}", file=sys.stderr)


def init_teams_project(target_dir: Path, team_ids: list[str] | None = None) -> int:
    """teams.json の雛形と各チームの plans/<team_id>.md を作成する（既存ファイルは上書きしない）。"""
    print(f"Initializing multi-team configuration in: {target_dir}")
    teams_json_path = target_dir / "teams.json"

    if teams_json_path.exists():
        manifest, err_code = load_teams_manifest_or_error(target_dir, manifest_path=teams_json_path)
        if manifest is None:
            return err_code
        print("  - teams.json already exists, skipping")
        if team_ids is not None:
            if len(team_ids) != len(set(team_ids)):
                print("TEAMS_CONFIG_ERROR: Duplicate team ID in --teams.", file=sys.stderr)
                return 2
            existing_ids = {t.id for t in manifest.teams}
            unknown = [tid for tid in team_ids if tid not in existing_ids]
            if unknown:
                print(
                    f"TEAMS_CONFIG_ERROR: teams.json already exists without teams {unknown}.",
                    file=sys.stderr,
                )
                return 2
            selected = set(team_ids)
            team_plans = [(team.id, team.plan) for team in manifest.teams if team.id in selected]
        else:
            team_plans = [(team.id, team.plan) for team in manifest.teams]
    else:
        detected_branch = _detect_current_git_branch(target_dir)
        base_ref = detected_branch if detected_branch is not None else "main"
        ids_to_use = list(team_ids) if team_ids is not None else ["core", "ui"]
        manifest_payload = {
            "version": 1,
            "project": target_dir.name or "auto-developer-project",
            "base": {
                "ref": base_ref,
                "require_clean": True,
            },
            "teams": [
                {
                    "id": tid,
                    "plan": f"plans/{tid}.md",
                    "owns": [f"src/{tid}/**"],
                    "depends_on": [],
                }
                for tid in ids_to_use
            ],
            "integration": {
                "strategy": "merge-sequential",
                "require_team_evidence": True,
                "reverify_after_merge": True,
                "update_main": False,
            },
        }
        try:
            validated = TeamManifest.from_dict(manifest_payload, allow_depends_on=False)
        except ManifestValidationError as err:
            print(f"TEAMS_CONFIG_ERROR: {err}", file=sys.stderr)
            return 2

        if detected_branch is None:
            print(
                "  ! Warning: Could not determine current git branch "
                "(detached HEAD or non-git directory); defaulting base.ref to 'main'.",
                file=sys.stderr,
            )

        teams_json_path.write_text(
            json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print("  ✓ Created teams.json")
        team_plans = [(team.id, team.plan) for team in validated.teams]

    for tid, plan_rel in team_plans:
        plan_file = target_dir / plan_rel
        if not plan_file.exists():
            plan_file.parent.mkdir(parents=True, exist_ok=True)
            plan_file.write_text(_build_team_plan_template(tid), encoding="utf-8")
            print(f"  ✓ Created {plan_rel}")
        else:
            print(f"  - {plan_rel} already exists, skipping")

    _ensure_gitignore_entries(target_dir)
    return 0


def _build_team_plan_template(team_id: str) -> str:
    return (
        f"# PLAN ({team_id})\n\n"
        "<!--\n"
        f"チーム '{team_id}' のタスクリスト。\n"
        "- [ ] 1. タスク名  (未実行)\n"
        "- [x] 1. タスク名  (完了)\n"
        "- [ ] 1. タスク名 **[FAILED]** (失敗・隔離)\n"
        "-->\n\n"
        "## 現在の目標\n"
        f"- チーム `{team_id}` の実装と検証\n\n"
        "## ステップ\n"
        "- [ ] 1. 初期モジュールの実装\n"
        "- [ ] 2. 単体テストの追加と検証\n"
    )


def _detect_current_git_branch(target_dir: Path) -> str | None:
    """現在の Git ブランチ名を返す（コミット前の unborn HEAD を含む）。取得できない場合は None。"""
    try:
        proc = subprocess.run(
            ["git", "symbolic-ref", "--short", "HEAD"],
            cwd=target_dir,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    branch = proc.stdout.strip()
    return branch or None


def _teams_run_needs_global_models(
    work_dir: Path,
    *,
    maker_cmd: str,
    checker_cmd: str,
    has_team_maker_cmds: bool = False,
    has_team_checker_cmds: bool = False,
) -> tuple[bool, bool]:
    """teams.json の宣言を確認し、teams run で全体の maker/checker モデルが要るかを返す (TEAM-44)。"""
    has_maker = bool(maker_cmd) or has_team_maker_cmds
    has_checker = bool(checker_cmd) or has_team_checker_cmds
    try:
        manifest = load_teams_manifest(work_dir)
    except (FileNotFoundError, ManifestValidationError, OSError):
        return has_maker, has_checker
    if not manifest.teams:
        return has_maker, has_checker
    needs_maker = has_maker and any(team.maker is None for team in manifest.teams)
    needs_checker = has_checker and any(team.checker is None for team in manifest.teams)
    return needs_maker, needs_checker
