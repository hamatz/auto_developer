"""契約書と受け入れテストの一覧の下書きを作る。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from auto_developer.compiler.base import EmitLang, _is_non_empty_str
from auto_developer.compiler.emit_spec_plan import (
    _extract_holder_text,
    partition_steps_by_team,
    render_draft_header,
)
from auto_developer.compiler.sources import _is_valid_line_range, _is_valid_relative_path


def _format_source_ref(src: Any) -> str | None:
    """Format a human-readable source reference from an IR source object."""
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
    return f"`{path}:L{lines[0]}-L{lines[1]}` (`sha256:{sha256}`)"


def _escape_md_table_cell(val: str) -> str:
    """Escape pipes and newlines for a single-line Markdown table cell."""
    return val.replace("\r\n", " ").replace("\n", " ").replace("|", "\\|").strip()


def _format_observable_lines(obs_raw: Any, label: str, indent: str = "") -> list[str]:
    """Format an acceptance criterion's observable list consistently across drafts."""
    obs_items = (
        [x for x in obs_raw if isinstance(x, str) and x.strip()]
        if isinstance(obs_raw, list)
        else []
    )
    if len(obs_items) == 1:
        return [f"{indent}- {label}: {obs_items[0]}"]
    if obs_items:
        out = [f"{indent}- {label}:"]
        for obs in obs_items:
            out.append(f"{indent}  - {obs}")
        return out
    return []


def _render_impact_section_lines(
    impact_payload: dict[str, Any] | None,
    lang: EmitLang,
) -> list[str]:
    """Render the `## 影響分析` / `## Impact Analysis` section for `contract.md` (CMP-14)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    lines: list[str] = [
        "",
        "## 影響分析" if lang == "ja" else "## Impact Analysis",
        "",
    ]
    if not isinstance(impact_payload, dict):
        lines.append(none_text)
        return lines

    reqs_raw = impact_payload.get("requirements")
    reqs = [r for r in reqs_raw if isinstance(r, dict)] if isinstance(reqs_raw, list) else []
    if not reqs:
        lines.append(none_text)
    else:
        for req in reqs:
            req_id = str(req.get("id", ""))
            lines.append(f"### {req_id}")
            lines.append("")
            if not req.get("searched"):
                note = req.get("note") or "指紋がないので調べていない"
                msg = note if lang == "ja" else "Not searched (no fingerprints specified)"
                lines.append(f"- {msg}")
                lines.append("")
                continue

            fps = [fp for fp in req.get("fingerprints", []) if isinstance(fp, str)]
            fps_str = ", ".join(f"`{fp}`" for fp in fps) if fps else none_text
            lines.append(f"- {'指紋' if lang == 'ja' else 'Fingerprints'}: {fps_str}")

            code_matches = req.get("code_matches", [])
            lines.append(f"- {'コード候補 (I-1)' if lang == 'ja' else 'Code candidates (I-1)'}:")
            if code_matches:
                for m in code_matches:
                    lines.append(f"  - `{m['path']}:{m['line']}` [{m['kind']}] (`{m['fingerprint']}`)")
            else:
                lines.append(f"  - {none_text}")

            test_matches = req.get("test_matches", [])
            lines.append(f"- {'テスト候補 (I-1)' if lang == 'ja' else 'Test candidates (I-1)'}:")
            if test_matches:
                for m in test_matches:
                    lines.append(f"  - `{m['path']}:{m['line']}` [{m['kind']}] (`{m['fingerprint']}`)")
            else:
                lines.append(f"  - {none_text}")

            mock_tests = req.get("mock_tests", [])
            lines.append(
                f"- {'モック・呼び出し回数テスト (I-2)' if lang == 'ja' else 'Mock/call-count tests (I-2)'}:"
            )
            if mock_tests:
                for mt in mock_tests:
                    sigs = ", ".join(mt.get("signals", []))
                    mt_fps = ", ".join(mt.get("fingerprints", []))
                    lines.append(
                        f"  - `{mt['path']}:{mt['line']}` `{mt['function']}` [{sigs}] ({mt_fps})"
                    )
            else:
                lines.append(f"  - {none_text}")

            entry_points = req.get("entry_points", [])
            lines.append(f"- {'入口候補 (I-4)' if lang == 'ja' else 'Entry points (I-4)'}:")
            if entry_points:
                for ep in entry_points:
                    ep_lines = ", ".join(str(n) for n in ep.get("lines", []))
                    ep_fps = ", ".join(ep.get("fingerprints", []))
                    lines.append(
                        f"  - `{ep['path']}` [{ep['category']}] lines {ep_lines} ({ep_fps})"
                    )
            else:
                lines.append(f"  - {none_text}")
            lines.append("")

    record_tests = impact_payload.get("record_tests", [])
    lines.append(
        "### 記録を合成しているテスト (I-3)"
        if lang == "ja"
        else "### Record-Synthesizing Tests (I-3)"
    )
    lines.append("")
    if isinstance(record_tests, list) and record_tests:
        for rt in record_tests:
            if not isinstance(rt, dict):
                continue
            writers = ", ".join(rt.get("writers", []))
            markers = ", ".join(rt.get("markers", []))
            lines.append(f"- `{rt['path']}` [{writers}] ({markers})")
    else:
        lines.append(none_text)

    return lines


def _collect_missing_team_profile_paths(
    data: dict[str, Any],
    work_dir: Path | None,
) -> list[str]:
    """Return deduplicated repo-relative paths from team profiles missing in `work_dir`."""
    if work_dir is None:
        return []
    teams_raw = data.get("teams")
    if not isinstance(teams_raw, list):
        return []

    missing: list[str] = []
    seen_missing: set[str] = set()

    def _check_path(raw: Any, *, allow_dir: bool) -> None:
        if not isinstance(raw, str) or not raw.strip():
            return
        rel = raw.strip()
        if rel in seen_missing:
            return
        target = work_dir / rel
        exists = target.is_file() or (allow_dir and target.is_dir())
        if not exists:
            seen_missing.add(rel)
            missing.append(rel)

    def _check_skills(raw_skills: Any) -> None:
        if not isinstance(raw_skills, list):
            return
        for item in raw_skills:
            if isinstance(item, dict):
                _check_path(item.get("path"), allow_dir=True)

    for team in teams_raw:
        if not isinstance(team, dict):
            continue
        review_docs = team.get("review_docs")
        if isinstance(review_docs, list):
            for doc in review_docs:
                _check_path(doc, allow_dir=False)
        _check_path(team.get("verify_script"), allow_dir=False)
        _check_skills(team.get("skills"))
        for role_key in ("maker", "checker"):
            role_val = team.get(role_key)
            if isinstance(role_val, dict):
                _check_skills(role_val.get("skills"))

    return missing


def _format_team_model_summary(model_cfg: dict[str, Any]) -> str:
    """Format a team maker/checker dict for `contract.md`."""
    model_name = str(model_cfg.get("model", "")).strip()
    extras: list[str] = []
    family = model_cfg.get("family")
    if isinstance(family, str) and family.strip():
        extras.append(f"family={family.strip()}")
    delegation = model_cfg.get("delegation")
    if isinstance(delegation, str) and delegation.strip():
        extras.append(f"delegation={delegation.strip()}")
    if extras:
        return f"`{model_name}` ({', '.join(extras)})"
    return f"`{model_name}`"


def _render_team_split_proposal_lines(
    data: dict[str, Any],
    lang: EmitLang,
) -> list[str]:
    """Render `## チームの分け方の提案` / `## Team Split Proposal` section for `contract.md` (CMP-18)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    src_label = "元の場所" if lang == "ja" else "Source"
    lines: list[str] = [
        "",
        "## チームの分け方の提案" if lang == "ja" else "## Team Split Proposal",
        "",
    ]

    team_split = data.get("team_split")
    teams_raw = data.get("teams")
    teams = [t for t in teams_raw if isinstance(t, dict)] if isinstance(teams_raw, list) else []

    if not isinstance(team_split, dict) and not teams:
        lines.append(
            "単一チーム（IR にチームの分け方の判断がない）"
            if lang == "ja"
            else "Single team (no team_split decision in IR)."
        )
        return lines

    if isinstance(team_split, dict):
        decision = team_split.get("decision", "")
        reason = team_split.get("reason", "")
        lines.append(f"- {'判断' if lang == 'ja' else 'Decision'}: `{decision}`")
        lines.append(f"- {'理由' if lang == 'ja' else 'Reason'}: {reason}")
        ts_src = _format_source_ref(team_split.get("source"))
        if ts_src is not None:
            lines.append(f"- {src_label}: {ts_src}")

    if teams:
        if isinstance(team_split, dict):
            lines.append("")
        for team in teams:
            tid = str(team.get("id", ""))
            owns_raw = team.get("owns")
            owns_items = (
                [f"`{p}`" for p in owns_raw if isinstance(p, str) and p.strip()]
                if isinstance(owns_raw, list)
                else []
            )
            owns_str = ", ".join(owns_items) if owns_items else none_text
            lines.append(f"- **{tid}**")
            lines.append(f"  - {'担当範囲' if lang == 'ja' else 'Owns'}: {owns_str}")

            rationale = team.get("rationale")
            if isinstance(rationale, str) and rationale.strip():
                lines.append(f"  - {'理由' if lang == 'ja' else 'Rationale'}: {rationale.strip()}")

            has_profile = False
            skills_raw = team.get("skills")
            if isinstance(skills_raw, list) and skills_raw:
                skill_strs: list[str] = []
                for s in skills_raw:
                    if not isinstance(s, dict):
                        continue
                    s_name = str(s.get("name", "")).strip()
                    s_ver = str(s.get("version", "")).strip()
                    s_path = s.get("path")
                    if isinstance(s_path, str) and s_path.strip():
                        skill_strs.append(f"`{s_name}@{s_ver}` (`{s_path.strip()}`)")
                    else:
                        skill_strs.append(f"`{s_name}@{s_ver}`")
                if skill_strs:
                    has_profile = True
                    lines.append(
                        f"  - {'スキル' if lang == 'ja' else 'Skills'}: {', '.join(skill_strs)}"
                    )

            maker_raw = team.get("maker")
            if isinstance(maker_raw, dict):
                has_profile = True
                lines.append(f"  - maker: {_format_team_model_summary(maker_raw)}")

            checker_raw = team.get("checker")
            if isinstance(checker_raw, dict):
                has_profile = True
                lines.append(f"  - checker: {_format_team_model_summary(checker_raw)}")

            review_docs_raw = team.get("review_docs")
            if isinstance(review_docs_raw, list) and review_docs_raw:
                docs_items = [f"`{d}`" for d in review_docs_raw if isinstance(d, str) and d.strip()]
                if docs_items:
                    has_profile = True
                    lines.append(
                        f"  - {'査読文書' if lang == 'ja' else 'Review docs'}: {', '.join(docs_items)}"
                    )

            verify_raw = team.get("verify_script")
            if isinstance(verify_raw, str) and verify_raw.strip():
                has_profile = True
                lines.append(
                    f"  - {'検証スクリプト' if lang == 'ja' else 'Verify script'}: `{verify_raw.strip()}`"
                )

            if not has_profile:
                lines.append(f"  - {'持ち物' if lang == 'ja' else 'Profile'}: {none_text}")

    return lines


def render_contract_md(
    data: dict[str, Any],
    check_payload: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
    impact_payload: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> str:
    """Render `contract.md` draft from a validated IR dict and check output (CMP-11, CMP-14)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    src_label = "元の場所" if lang == "ja" else "Source"

    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "## 目的" if lang == "ja" else "## Purpose",
        "",
    ]

    purpose = data.get("purpose")
    purpose_text = _extract_holder_text(purpose) if purpose is not None else ""
    if purpose_text:
        lines.append(purpose_text)
    else:
        lines.append(none_text)
    if isinstance(purpose, dict):
        purpose_src = _format_source_ref(purpose.get("source"))
        if purpose_src is not None:
            lines.append("")
            lines.append(f"- {src_label}: {purpose_src}")

    lines.extend(
        [
            "",
            "## 人間が判断すること" if lang == "ja" else "## Human Decisions Required",
            "",
        ]
    )

    warnings_raw = check_payload.get("warnings")
    if isinstance(warnings_raw, list):
        for warn in warnings_raw:
            if not isinstance(warn, dict):
                continue
            rule = warn.get("rule", "WARN")
            location = warn.get("location", "")
            message = warn.get("message", "")
            lines.append(f"- [WARN {rule}] `{location}`: {message}")

    _, cross_team_steps = partition_steps_by_team(data)
    for step in cross_team_steps:
        n = step.get("n", "")
        title = step.get("title", "")
        files_raw = step.get("files")
        files_list = (
            [f"`{f}`" for f in files_raw if isinstance(f, str) and f.strip()]
            if isinstance(files_raw, list)
            else []
        )
        files_str = ", ".join(files_list) if files_list else none_text
        if lang == "ja":
            lines.append(f"- ステップ {n}: {title}（複数チームにまたがる: {files_str}）")
        else:
            lines.append(f"- Step {n}: {title} (spans multiple teams: {files_str})")

    if lang == "ja":
        lines.append("- 影響分析の候補を確かめ、既存テストを変えるかどうかを決める。")
    else:
        lines.append(
            "- Review the impact analysis candidates and decide whether to modify existing tests."
        )

    teams_raw = data.get("teams")
    if isinstance(teams_raw, list) and len(teams_raw) >= 2:
        if lang == "ja":
            lines.append(
                "- チームの分け方と持ち物を確かめ、`teams.json` を人間が書いてコミットする（保護ファイル）"
            )
        else:
            lines.append(
                "- Review the team split and profiles, then write and commit `teams.json` as a human (protected file)."
            )

    missing_profile_paths = _collect_missing_team_profile_paths(data, work_dir)
    if missing_profile_paths:
        missing_str = ", ".join(f"`{p}`" for p in missing_profile_paths)
        if lang == "ja":
            lines.append(
                f"- チームの持ち物が指すファイルが作業ディレクトリにないため、用意してから使う: {missing_str}"
            )
        else:
            lines.append(
                f"- Prepare missing files referenced by team profiles before use: {missing_str}"
            )

    lines.extend(_render_team_split_proposal_lines(data, lang))

    lines.extend(
        [
            "",
            "## 要件の一覧" if lang == "ja" else "## Requirements",
            "",
        ]
    )
    if lang == "ja":
        lines.append("| ID | 種別 | 要件 | 受入条件 | 元の場所 |")
    else:
        lines.append("| ID | Kind | Statement | Acceptance | Source |")
    lines.append("| --- | --- | --- | --- | --- |")

    reqs_raw = data.get("requirements")
    if isinstance(reqs_raw, list):
        for req in reqs_raw:
            if not isinstance(req, dict):
                continue
            req_id = _escape_md_table_cell(str(req.get("id", "")))
            kind_raw = str(req.get("kind", "new"))
            if lang == "ja":
                kind_label = "修正" if kind_raw == "modify" else ("新規" if kind_raw == "new" else kind_raw)
            else:
                kind_label = kind_raw
            stmt = _escape_md_table_cell(str(req.get("statement", "")))
            acc_raw = req.get("acceptance")
            acc_str = (
                ", ".join(str(a) for a in acc_raw if isinstance(a, str) and a.strip())
                if isinstance(acc_raw, list)
                else ""
            )
            acc_cell = _escape_md_table_cell(acc_str) if acc_str else "-"
            src_ref = _format_source_ref(req.get("source"))
            src_cell = _escape_md_table_cell(src_ref) if src_ref is not None else "-"
            lines.append(f"| {req_id} | {kind_label} | {stmt} | {acc_cell} | {src_cell} |")

    lines.extend(
        [
            "",
            "## 判断" if lang == "ja" else "## Decisions",
            "",
            (
                "以下は不変条件（INV）の候補です。"
                if lang == "ja"
                else "The following decisions are candidates for invariants (INV)."
            ),
            "",
        ]
    )
    decisions_raw = data.get("decisions")
    decisions = [d for d in decisions_raw if isinstance(d, dict)] if isinstance(decisions_raw, list) else []
    if not decisions:
        lines.append(none_text)
    else:
        for dec in decisions:
            dec_id = dec.get("id", "")
            stmt = dec.get("statement", "")
            lines.append(f"- **{dec_id}**: {stmt}")
            forbids_raw = dec.get("forbids")
            forbids_items = (
                [f"`{p}`" for p in forbids_raw if isinstance(p, str) and p.strip()]
                if isinstance(forbids_raw, list)
                else []
            )
            if forbids_items:
                forbids_label = "禁じる語句" if lang == "ja" else "Forbids"
                lines.append(f"  - {forbids_label}: {', '.join(forbids_items)}")
            dec_src = _format_source_ref(dec.get("source"))
            if dec_src is not None:
                lines.append(f"  - {src_label}: {dec_src}")

    lines.extend(
        [
            "",
            "## 検討した代案" if lang == "ja" else "## Alternatives Considered",
            "",
        ]
    )
    alts_raw = data.get("alternatives")
    alts = list(alts_raw) if isinstance(alts_raw, list) else []
    if not alts:
        lines.append(none_text)
    else:
        for alt in alts:
            alt_text = _extract_holder_text(alt)
            if alt_text:
                lines.append(f"- {alt_text}")
            if isinstance(alt, dict):
                alt_src = _format_source_ref(alt.get("source"))
                if alt_src is not None:
                    lines.append(f"  - {src_label}: {alt_src}")

    lines.extend(_render_impact_section_lines(impact_payload, lang))

    lines.extend(
        [
            "",
            "## 元の文書" if lang == "ja" else "## Source Documents",
            "",
        ]
    )
    sources_raw = data.get("source")
    sources = [s for s in sources_raw if isinstance(s, dict)] if isinstance(sources_raw, list) else []
    if not sources:
        lines.append(none_text)
    else:
        for src in sources:
            path = src.get("path", "")
            sha = src.get("sha256", "")
            lines.append(f"- `{path}` (`sha256:{sha}`)")

    return "\n".join(lines) + "\n"


def render_acceptance_tests_md(
    data: dict[str, Any],
    ir_filename: str,
    ir_sha256: str,
    lang: EmitLang = "ja",
) -> str:
    """Render `acceptance_tests.md` draft from a validated IR dict (CMP-12)."""
    none_text = "（なし）" if lang == "ja" else "(none)"
    obs_label = "観測できる結果" if lang == "ja" else "Observable"
    ref_label = "参照する要件" if lang == "ja" else "Referenced by"
    src_label = "元の場所" if lang == "ja" else "Source"

    lines: list[str] = [
        render_draft_header(ir_filename, ir_sha256, lang=lang).rstrip("\n"),
        "",
        "# 受入テストの案" if lang == "ja" else "# Acceptance Test Proposals",
    ]

    reqs_by_ac: dict[str, list[str]] = {}
    reqs_raw = data.get("requirements")
    if isinstance(reqs_raw, list):
        for req in reqs_raw:
            if not isinstance(req, dict):
                continue
            req_id = req.get("id")
            acc_refs = req.get("acceptance")
            if not isinstance(req_id, str) or not isinstance(acc_refs, list):
                continue
            for ac_id in acc_refs:
                if isinstance(ac_id, str):
                    reqs_by_ac.setdefault(ac_id, [])
                    if req_id not in reqs_by_ac[ac_id]:
                        reqs_by_ac[ac_id].append(req_id)

    acc_raw = data.get("acceptance")
    acc_list = [a for a in acc_raw if isinstance(a, dict)] if isinstance(acc_raw, list) else []
    if not acc_list:
        lines.extend(["", none_text])
        return "\n".join(lines) + "\n"

    for item in acc_list:
        ac_id = str(item.get("id", ""))
        lines.extend(["", f"## {ac_id}", ""])
        lines.append(f"- Given: {item.get('given', '')}")
        lines.append(f"- When: {item.get('when', '')}")
        lines.append(f"- Then: {item.get('then', '')}")
        lines.extend(_format_observable_lines(item.get("observable"), obs_label))
        ref_reqs = reqs_by_ac.get(ac_id, [])
        ref_str = ", ".join(ref_reqs) if ref_reqs else none_text
        lines.append(f"- {ref_label}: {ref_str}")
        ac_src = _format_source_ref(item.get("source"))
        if ac_src is not None:
            lines.append(f"- {src_label}: {ac_src}")

    return "\n".join(lines) + "\n"
