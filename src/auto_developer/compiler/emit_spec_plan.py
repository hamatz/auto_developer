"""SPEC の節・PLAN・チームの下書きを作る。"""

from __future__ import annotations

import copy
import json
from typing import Any

from auto_developer.boundary import _match_path
from auto_developer.compiler.base import EmitLang, _is_non_empty_str
from auto_developer.compiler.sources import _is_valid_line_range, _is_valid_relative_path


def render_draft_header(ir_filename: str, ir_sha256: str, lang: EmitLang = "ja") -> str:
    """Render the common human-readable draft header for emitted Markdown files (CMP-5)."""
    if lang == "en":
        return (
            "> **Note**: This file is a Spec Compiler draft. "
            "A human must review, approve, and copy it into `SPEC.md` and `PLAN.md` before committing (INV-12).\n"
            ">\n"
            f"> Source IR: `{ir_filename}` (`sha256:{ir_sha256}`)\n"
        )
    return (
        "> **注意**: このファイルは Spec Compiler の下書きです。"
        "人間が読んで承認し、人間が `SPEC.md`・`PLAN.md` に写してコミットしてください（INV-12）。\n"
        ">\n"
        f"> 元の IR: `{ir_filename}` (`sha256:{ir_sha256}`)\n"
    )


def _format_source_comment(src: Any) -> str | None:
    """Format a trace HTML comment from an IR source object (CMP-7/CMP-9)."""
    if not isinstance(src, dict):
        return None
    path = src.get("path")
    lines = src.get("lines")
    sha256 = src.get("sha256")
    if (
        not _is_valid_relative_path(path)
        or not _is_valid_line_range(lines)
        or not _is_non_empty_str(sha256)
    ):
        return None
    return f"<!-- source: {path}:L{lines[0]}-L{lines[1]} sha256:{sha256} -->"


def _extract_holder_text(item: Any) -> str:
    """Extract display text from an IR string or source-holder dict."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("statement", "text", "title", "description"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val
    return ""


def render_spec_section(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `spec_section.md` draft from a validated IR dict (CMP-9)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "### 5.1 （フェーズの名前）" if lang == "ja" else "### 5.1 (Phase Name)",
        "",
    ]

    ac_by_id: dict[str, dict[str, Any]] = {}
    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for item in acc_list:
            if isinstance(item, dict):
                ac_id = item.get("id")
                if isinstance(ac_id, str) and ac_id not in ac_by_id:
                    ac_by_id[ac_id] = item

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        obs_label = "観測できる結果" if lang == "ja" else "Observable"
        for req in reqs:
            if not isinstance(req, dict):
                continue
            req_id = req.get("id", "")
            statement = req.get("statement", "")
            kind = req.get("kind", "new")
            if kind == "modify":
                marker = "（修正）" if lang == "ja" else " (modify)"
            else:
                marker = ""
            lines.append(f"- [ ] **{req_id}**{marker}: {statement}")

            src_comment = _format_source_comment(req.get("source"))
            if src_comment is not None:
                lines.append(f"  {src_comment}")

            acc_refs = req.get("acceptance")
            if isinstance(acc_refs, list):
                for ac_id in acc_refs:
                    if not isinstance(ac_id, str):
                        continue
                    ac_item = ac_by_id.get(ac_id)
                    if ac_item is None:
                        continue
                    lines.append(f"  - **{ac_id}**")
                    lines.append(f"    - Given: {ac_item.get('given', '')}")
                    lines.append(f"    - When: {ac_item.get('when', '')}")
                    lines.append(f"    - Then: {ac_item.get('then', '')}")
                    obs_raw = ac_item.get("observable")
                    obs_items = (
                        [x for x in obs_raw if isinstance(x, str) and x.strip()]
                        if isinstance(obs_raw, list)
                        else []
                    )
                    if len(obs_items) == 1:
                        lines.append(f"    - {obs_label}: {obs_items[0]}")
                    elif obs_items:
                        lines.append(f"    - {obs_label}:")
                        for obs in obs_items:
                            lines.append(f"      - {obs}")

    out_of_scope = data.get("out_of_scope")
    if isinstance(out_of_scope, list) and len(out_of_scope) > 0:
        lines.append("")
        lines.append(
            "## スコープ外（SPEC の 6 章に写す）"
            if lang == "ja"
            else "## Out of Scope (copy to SPEC section 6)"
        )
        lines.append("")
        for item in out_of_scope:
            text = _extract_holder_text(item)
            if text:
                lines.append(f"- {text}")
            if isinstance(item, dict):
                oos_comment = _format_source_comment(item.get("source"))
                if oos_comment is not None:
                    lines.append(f"  {oos_comment}")

    return "\n".join(lines) + "\n"


def _format_plan_step_lines(step: dict[str, Any], lang: EmitLang) -> list[str]:
    """Format a single IR step as a PLAN.md checklist item with indented target files."""
    n = step.get("n", "")
    title = step.get("title", "")
    reqs_raw = step.get("requirements")
    req_items = (
        [r for r in reqs_raw if isinstance(r, str) and r.strip()]
        if isinstance(reqs_raw, list)
        else []
    )
    if req_items:
        joined = ", ".join(req_items)
        req_suffix = f"（{joined}）" if lang == "ja" else f" ({joined})"
    else:
        req_suffix = ""
    lines = [f"- [ ] {n}. {title}{req_suffix}"]

    files_raw = step.get("files")
    if isinstance(files_raw, list):
        for file_path in files_raw:
            if isinstance(file_path, str) and file_path.strip():
                lines.append(f"  - `{file_path}`")
    return lines


def _collect_step_impact_tests(
    step: dict[str, Any],
    impact_by_req: dict[str, dict[str, Any]],
) -> list[str]:
    """Collect sorted unique test file paths (I-1 and I-2) for a step's requirements."""
    reqs_raw = step.get("requirements")
    req_ids = (
        [r for r in reqs_raw if isinstance(r, str) and r.strip()]
        if isinstance(reqs_raw, list)
        else []
    )
    paths: set[str] = set()
    for req_id in req_ids:
        req_entry = impact_by_req.get(req_id)
        if not isinstance(req_entry, dict):
            continue
        for match in req_entry.get("test_matches", []):
            if isinstance(match, dict) and isinstance(match.get("path"), str):
                paths.add(match["path"])
        for mock_test in req_entry.get("mock_tests", []):
            if isinstance(mock_test, dict) and isinstance(mock_test.get("path"), str):
                paths.add(mock_test["path"])
    return sorted(paths)


def render_plan_md(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
    impact_payload: dict[str, Any] | None = None,
) -> str:
    """Render `plan.md` draft from a validated IR dict (CMP-10, CMP-14)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "## ステップ" if lang == "ja" else "## Steps",
        "",
    ]

    steps_raw = data.get("steps")
    steps = [s for s in steps_raw if isinstance(s, dict)] if isinstance(steps_raw, list) else []
    for step in steps:
        lines.extend(_format_plan_step_lines(step, lang))

    impact_by_req: dict[str, dict[str, Any]] = {}
    if isinstance(impact_payload, dict):
        for req_entry in impact_payload.get("requirements", []):
            if isinstance(req_entry, dict) and isinstance(req_entry.get("id"), str):
                impact_by_req[req_entry["id"]] = req_entry

    lines.extend(
        [
            "",
            "## 既存テスト変更の理由" if lang == "ja" else "## Reasons for Existing Test Changes",
            "",
        ]
    )
    for step in steps:
        n = step.get("n", "")
        title = step.get("title", "")
        if lang == "ja":
            lines.append(
                f"- ステップ {n}（{title}）: （影響分析の後に、人間が書く。既定は「既存テストは変更しない」）"
            )
        else:
            lines.append(
                f"- Step {n} ({title}): (Written by a human after impact analysis. "
                'Default: "Do not modify existing tests.")'
            )
        candidate_paths = _collect_step_impact_tests(step, impact_by_req)
        if candidate_paths:
            joined = ", ".join(f"`{p}`" for p in candidate_paths)
            if lang == "ja":
                lines.append(f"  - 影響の候補: {joined}")
            else:
                lines.append(f"  - Impact candidates: {joined}")
        else:
            lines.append("  - 影響の候補なし" if lang == "ja" else "  - No impact candidates")

    if lang == "ja":
        lines.extend(
            [
                "- このフェーズで前のステップが作ったテストの資料は、後のステップの検査に合わせて直してよい（アサーションは変えない）。",
                "- 免疫テスト（`tests/immunity/**`）は変更しない。",
                "- CLI を変えたステップでは `docs/cli.md` を作り直す。",
            ]
        )
    else:
        lines.extend(
            [
                "- Test fixtures created by earlier steps in this phase may be adjusted to match later steps' checks (without changing assertions).",
                "- Do not modify immunity tests (`tests/immunity/**`).",
                "- Regenerate `docs/cli.md` in any step that changes the CLI.",
            ]
        )

    return "\n".join(lines) + "\n"


def partition_steps_by_team(
    data: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Assign each IR step to a single team if all its files match that team's owns (L-7).

    Returns (steps_by_team_id, cross_team_steps).
    """
    teams_raw = data.get("teams")
    if not isinstance(teams_raw, list) or len(teams_raw) == 0:
        return {}, []

    team_entries: list[tuple[str, list[str]]] = []
    steps_by_team: dict[str, list[dict[str, Any]]] = {}
    for team in teams_raw:
        if not isinstance(team, dict):
            continue
        tid = team.get("id")
        owns = team.get("owns")
        if not isinstance(tid, str) or not tid.strip() or not isinstance(owns, list):
            continue
        patterns = [p for p in owns if isinstance(p, str) and p.strip()]
        team_entries.append((tid, patterns))
        steps_by_team[tid] = []

    steps_raw = data.get("steps")
    steps = [s for s in steps_raw if isinstance(s, dict)] if isinstance(steps_raw, list) else []
    cross_team_steps: list[dict[str, Any]] = []

    for step in steps:
        files_raw = step.get("files")
        files = (
            [f for f in files_raw if isinstance(f, str) and f.strip()]
            if isinstance(files_raw, list)
            else []
        )
        if not files:
            cross_team_steps.append(step)
            continue
        owners = [
            tid
            for tid, patterns in team_entries
            if all(any(_match_path(file_path, pat) for pat in patterns) for file_path in files)
        ]
        if len(owners) == 1:
            steps_by_team[owners[0]].append(step)
        else:
            cross_team_steps.append(step)

    return steps_by_team, cross_team_steps


def render_teams_json(data: dict[str, Any], project_name: str) -> str:
    """Render `teams.json` draft compatible with `load_teams_manifest` (CMP-10)."""
    teams_raw = data.get("teams")
    teams_payload: list[dict[str, Any]] = []
    if isinstance(teams_raw, list):
        for team in teams_raw:
            if not isinstance(team, dict):
                continue
            tid = team.get("id")
            if not isinstance(tid, str) or not tid.strip():
                continue
            owns_raw = team.get("owns")
            owns = (
                [p.strip() for p in owns_raw if isinstance(p, str) and p.strip()]
                if isinstance(owns_raw, list)
                else []
            )
            entry: dict[str, Any] = {
                "id": tid,
                "owns": owns,
                "plan": f"plans/{tid}.md",
                "depends_on": [],
            }
            for field in ("skills", "maker", "checker", "review_docs", "verify_script"):
                if field in team and team[field] is not None:
                    entry[field] = copy.deepcopy(team[field])
            teams_payload.append(entry)
    payload = {
        "version": 1,
        "project": project_name,
        "teams": teams_payload,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def render_team_plan_md(
    team_id: str,
    steps: list[dict[str, Any]],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `plans/<id>.md` containing only steps owned by `team_id` (CMP-10)."""
    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        f"# {team_id}",
        "",
        "## ステップ" if lang == "ja" else "## Steps",
        "",
    ]
    for step in steps:
        lines.extend(_format_plan_step_lines(step, lang))
    return "\n".join(lines) + "\n"
