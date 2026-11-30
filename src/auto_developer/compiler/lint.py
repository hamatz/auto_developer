"""IR の規則の検査（L1〜L11）。"""

from __future__ import annotations

import json
import re
from typing import Any

from auto_developer.boundary import _match_path
from auto_developer.compiler.base import (
    REQ_ID_RE,
    CompileIssue,
    _add_error,
    _add_warning,
    _is_non_empty_str,
)
from auto_developer.compiler.outline import _FENCE_CLOSE_RE, _FENCE_OPEN_RE
from auto_developer.compiler.schema import _validate_element_source
from auto_developer.manifest import (
    ManifestValidationError,
    _parse_team_model,
    _parse_team_skills,
    _validate_repo_rel_file_path,
)

_UNRESOLVED_MARKER_RE = re.compile(r"(?<![A-Za-z])(?:TBD|TODO)(?![A-Za-z])|要検討|未定", re.IGNORECASE)


_SPEC_SECTION4_HEADING_RE = re.compile(r"^\s*##\s+4(?:\.|\s|$)")


_SPEC_H2_HEADING_RE = re.compile(r"^\s*##(?!#)\s+")


_SPEC_REQ_LINE_RE = re.compile(r"^\s*-\s+\[[xX]\]\s+\*\*([A-Z]+-[0-9]+)(?:\s|\*\*)")


def _lint_l1_acceptance(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-1: Every requirement must have >=1 acceptance, and each referenced AC must have >=1 observable."""
    ac_by_id: dict[str, tuple[int, dict[str, Any]]] = {}
    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for ac_idx, item in enumerate(acc_list):
            if isinstance(item, dict):
                ac_id = item.get("id")
                if isinstance(ac_id, str) and ac_id not in ac_by_id:
                    ac_by_id[ac_id] = (ac_idx, item)

    reqs = data.get("requirements")
    if not isinstance(reqs, list):
        return

    reported_ac_indices: set[int] = set()
    for req_idx, req in enumerate(reqs):
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        acc_refs = req.get("acceptance")
        if not isinstance(acc_refs, list):
            continue
        if len(acc_refs) == 0:
            _add_error(
                errors,
                f"requirements[{req_idx}].acceptance",
                f"requirement {req_id!r} must reference at least one acceptance criterion",
                rule="L-1",
            )
            continue
        for ac_id in acc_refs:
            if not isinstance(ac_id, str) or ac_id not in ac_by_id:
                continue
            ac_idx, ac_item = ac_by_id[ac_id]
            if ac_idx in reported_ac_indices:
                continue
            observable = ac_item.get("observable")
            if isinstance(observable, list) and not any(
                isinstance(x, str) and x.strip() for x in observable
            ):
                reported_ac_indices.add(ac_idx)
                _add_error(
                    errors,
                    f"acceptance[{ac_idx}].observable",
                    f"acceptance criterion {ac_id!r} must define at least one observable result",
                    rule="L-1",
                )


def _lint_l8_traceability(data: dict[str, Any], warnings: list[CompileIssue]) -> None:
    """L-8: Warn on requirements not linked to any step and steps not linked to any requirement."""
    req_entries: list[tuple[int, str]] = []
    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for req_idx, req in enumerate(reqs):
            if isinstance(req, dict):
                req_id = req.get("id")
                if isinstance(req_id, str) and REQ_ID_RE.fullmatch(req_id):
                    req_entries.append((req_idx, req_id))

    valid_req_ids = {rid for _, rid in req_entries}
    covered_req_ids: set[str] = set()

    steps = data.get("steps")
    if isinstance(steps, list):
        for step_idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            step_reqs = step.get("requirements")
            if not isinstance(step_reqs, list):
                continue
            linked = [r for r in step_reqs if isinstance(r, str) and r in valid_req_ids]
            covered_req_ids.update(linked)
            if valid_req_ids and not linked:
                step_n = step.get("n", step_idx + 1)
                _add_warning(
                    warnings,
                    f"steps[{step_idx}].requirements",
                    f"step {step_n} is not linked to any requirement",
                    rule="L-8",
                )

    for req_idx, req_id in req_entries:
        if req_id not in covered_req_ids:
            _add_warning(
                warnings,
                f"requirements[{req_idx}]",
                f"requirement {req_id!r} is not linked to any step",
                rule="L-8",
            )


def _check_unresolved_marker(val: Any, location: str, errors: list[CompileIssue]) -> None:
    if isinstance(val, str):
        match = _UNRESOLVED_MARKER_RE.search(val)
        if match:
            _add_error(
                errors,
                location,
                f"contains unresolved marker {match.group(0)!r}",
                rule="L-9",
            )


def _lint_l9_unresolved(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-9: Non-empty open_questions or unresolved markers (TBD/TODO/要検討/未定)."""
    open_questions = data.get("open_questions")
    if isinstance(open_questions, list) and len(open_questions) > 0:
        _add_error(
            errors,
            "open_questions",
            f"open_questions must be empty ({len(open_questions)} remaining)",
            rule="L-9",
        )

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for idx, req in enumerate(reqs):
            if isinstance(req, dict):
                _check_unresolved_marker(req.get("statement"), f"requirements[{idx}].statement", errors)

    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for idx, item in enumerate(acc_list):
            if isinstance(item, dict):
                for field in ("given", "when", "then"):
                    _check_unresolved_marker(item.get(field), f"acceptance[{idx}].{field}", errors)
                obs = item.get("observable")
                if isinstance(obs, list):
                    for o_idx, o_val in enumerate(obs):
                        _check_unresolved_marker(o_val, f"acceptance[{idx}].observable[{o_idx}]", errors)

    steps = data.get("steps")
    if isinstance(steps, list):
        for idx, step in enumerate(steps):
            if isinstance(step, dict):
                _check_unresolved_marker(step.get("title"), f"steps[{idx}].title", errors)


def _lint_l5_forbids(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-5: Decision forbids phrases must not appear verbatim (case-sensitive) in req/acceptance."""
    forbid_entries: list[tuple[int, str, int, str]] = []
    decisions = data.get("decisions")
    if isinstance(decisions, list):
        for dec_idx, dec in enumerate(decisions):
            if not isinstance(dec, dict):
                continue
            dec_id = dec.get("id")
            dec_id_str = dec_id if isinstance(dec_id, str) else f"decisions[{dec_idx}]"
            forbids = dec.get("forbids")
            if not isinstance(forbids, list):
                continue
            for f_idx, phrase in enumerate(forbids):
                if isinstance(phrase, str) and phrase.strip():
                    forbid_entries.append((dec_idx, dec_id_str, f_idx, phrase))

    if not forbid_entries:
        return

    reqs = data.get("requirements")
    if isinstance(reqs, list):
        for req_idx, req in enumerate(reqs):
            if not isinstance(req, dict):
                continue
            statement = req.get("statement")
            if not isinstance(statement, str):
                continue
            for dec_idx, dec_id_str, f_idx, phrase in forbid_entries:
                if phrase in statement:
                    _add_error(
                        errors,
                        f"requirements[{req_idx}].statement",
                        f"conflicts with decisions[{dec_idx}] ({dec_id_str}) forbids[{f_idx}] {phrase!r}",
                        rule="L-5",
                    )

    acc_list = data.get("acceptance")
    if isinstance(acc_list, list):
        for ac_idx, item in enumerate(acc_list):
            if not isinstance(item, dict):
                continue
            for field in ("given", "when", "then"):
                val = item.get(field)
                if not isinstance(val, str):
                    continue
                for dec_idx, dec_id_str, f_idx, phrase in forbid_entries:
                    if phrase in val:
                        _add_error(
                            errors,
                            f"acceptance[{ac_idx}].{field}",
                            f"conflicts with decisions[{dec_idx}] ({dec_id_str}) forbids[{f_idx}] {phrase!r}",
                            rule="L-5",
                        )


def _parse_spec_section4_ids(spec_text: str) -> set[str]:
    """Extract requirement IDs (`- [x] **<ID> `) from section 4 of SPEC.md."""
    ids: set[str] = set()
    in_section4 = False
    fence_char: str | None = None
    fence_len = 0

    for raw_line in spec_text.splitlines():
        if fence_char is not None:
            close_match = _FENCE_CLOSE_RE.match(raw_line)
            if close_match:
                marker = close_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0
            continue

        open_match = _FENCE_OPEN_RE.match(raw_line)
        if open_match:
            marker = open_match.group(1)
            info = open_match.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        if not in_section4:
            if _SPEC_SECTION4_HEADING_RE.match(raw_line):
                in_section4 = True
            continue

        if _SPEC_H2_HEADING_RE.match(raw_line):
            break

        req_match = _SPEC_REQ_LINE_RE.match(raw_line)
        if req_match:
            ids.add(req_match.group(1))

    return ids


def _lint_l6_spec_overlap(
    data: dict[str, Any],
    spec_section4_ids: set[str] | None,
    warnings: list[CompileIssue],
) -> None:
    """L-6: Warn if requirement ID/kind conflicts with SPEC.md section 4."""
    if spec_section4_ids is None:
        return

    reqs = data.get("requirements")
    if not isinstance(reqs, list):
        return

    for idx, req in enumerate(reqs):
        if not isinstance(req, dict):
            continue
        req_id = req.get("id")
        kind = req.get("kind")
        if not isinstance(req_id, str) or not REQ_ID_RE.fullmatch(req_id):
            continue
        if req_id in spec_section4_ids and kind != "modify":
            _add_warning(
                warnings,
                f"requirements[{idx}].kind",
                f"requirement {req_id!r} already exists in SPEC.md section 4; kind should be 'modify'",
                rule="L-6",
            )
        elif kind == "modify" and req_id not in spec_section4_ids:
            _add_warning(
                warnings,
                f"requirements[{idx}].kind",
                f"requirement {req_id!r} has kind 'modify' but is not in SPEC.md section 4",
                rule="L-6",
            )


def _lint_l7_teams(data: dict[str, Any], errors: list[CompileIssue]) -> None:
    """L-7: When teams[] is non-empty, each step file must match exactly one team's owns."""
    teams = data.get("teams")
    if not isinstance(teams, list) or len(teams) == 0:
        return

    team_entries: list[tuple[str, list[str]]] = []
    for t_idx, team in enumerate(teams):
        if not isinstance(team, dict):
            continue
        team_id = team.get("id")
        owns = team.get("owns")
        if not isinstance(owns, list):
            continue
        tid = team_id if isinstance(team_id, str) and team_id.strip() else f"teams[{t_idx}]"
        patterns = [p for p in owns if isinstance(p, str) and p.strip()]
        team_entries.append((tid, patterns))

    if not team_entries:
        return

    steps = data.get("steps")
    if not isinstance(steps, list):
        return

    for s_idx, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        files = step.get("files")
        if not isinstance(files, list):
            continue
        for f_idx, file_path in enumerate(files):
            if not isinstance(file_path, str) or not file_path.strip():
                continue
            owners = [
                tid
                for tid, patterns in team_entries
                if any(_match_path(file_path, pat) for pat in patterns)
            ]
            if len(owners) == 0:
                _add_error(
                    errors,
                    f"steps[{s_idx}].files[{f_idx}]",
                    f"file {file_path!r} is not owned by any team",
                    rule="L-7",
                )
            elif len(owners) > 1:
                _add_error(
                    errors,
                    f"steps[{s_idx}].files[{f_idx}]",
                    f"file {file_path!r} is owned by multiple teams: {', '.join(owners)}",
                    rule="L-7",
                )


def _lint_l10_team_split(
    data: dict[str, Any],
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
) -> None:
    """L-10: Validate team_split shape, team count consistency, and split rationale."""
    teams = data.get("teams")
    team_count = len(teams) if isinstance(teams, list) else 0
    team_split = data.get("team_split")

    if team_split is not None:
        if not isinstance(team_split, dict):
            _add_error(
                errors,
                "team_split",
                "must be an object {decision, reason, source?}",
                rule="L-10",
            )
        else:
            decision = team_split.get("decision")
            if decision not in ("single", "teams"):
                _add_error(
                    errors,
                    "team_split.decision",
                    "must be 'single' or 'teams'",
                    rule="L-10",
                )
            elif decision == "teams" and team_count < 2:
                _add_error(
                    errors,
                    "team_split.decision",
                    f"decision is 'teams' but teams[] has {team_count} entries (need >= 2)",
                    rule="L-10",
                )
            elif decision == "single" and team_count >= 2:
                _add_error(
                    errors,
                    "team_split.decision",
                    f"decision is 'single' but teams[] has {team_count} entries (expected < 2)",
                    rule="L-10",
                )

            if not _is_non_empty_str(team_split.get("reason")):
                _add_error(
                    errors,
                    "team_split.reason",
                    "must be a non-empty string",
                    rule="L-10",
                )

            if "source" in team_split and team_split["source"] is not None:
                _validate_element_source(team_split["source"], "team_split.source", errors)

    if team_count >= 2:
        if team_split is None:
            _add_warning(
                warnings,
                "team_split",
                "teams[] has 2+ teams without team_split",
                rule="L-10",
            )
        if isinstance(teams, list):
            for idx, team in enumerate(teams):
                if isinstance(team, dict) and "rationale" not in team:
                    _add_warning(
                        warnings,
                        f"teams[{idx}].rationale",
                        "team in multi-team split is missing rationale",
                        rule="L-10",
                    )


def _normalize_team_profile_for_l11(team: dict[str, Any], idx: int) -> tuple[Any, ...]:
    """Return a canonical comparable key for a team's 5 profile fields."""
    raw_id = team.get("id")
    tid = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else f"teams[{idx}]"

    skills = _parse_team_skills(team.get("skills"), tid)
    skills_key = tuple(sorted((s["name"], s["version"], s.get("path", "")) for s in skills))

    maker = _parse_team_model(team.get("maker"), tid, "maker")
    maker_key = json.dumps(maker, sort_keys=True) if maker is not None else ""

    checker = _parse_team_model(team.get("checker"), tid, "checker")
    checker_key = json.dumps(checker, sort_keys=True) if checker is not None else ""

    review_docs_raw = team.get("review_docs")
    if review_docs_raw is None:
        review_docs_key: tuple[str, ...] = ()
    elif isinstance(review_docs_raw, list):
        review_docs_key = tuple(
            sorted(
                _validate_repo_rel_file_path(doc_item, tid, f"review_docs[{r_idx}]")
                for r_idx, doc_item in enumerate(review_docs_raw)
            )
        )
    else:
        raise ManifestValidationError(f"Team '{tid}' field 'review_docs' must be a list")

    verify_raw = team.get("verify_script")
    verify_key = (
        _validate_repo_rel_file_path(verify_raw, tid, "verify_script")
        if verify_raw is not None
        else ""
    )

    return (skills_key, maker_key, checker_key, review_docs_key, verify_key)


def _lint_l11_same_team_profiles(data: dict[str, Any], warnings: list[CompileIssue]) -> None:
    """L-11: Warn when teams[] has 2+ teams and all share identical profiles."""
    teams = data.get("teams")
    if not isinstance(teams, list) or len(teams) < 2:
        return
    if not all(isinstance(t, dict) for t in teams):
        return

    try:
        profiles = [_normalize_team_profile_for_l11(t, idx) for idx, t in enumerate(teams)]
    except ManifestValidationError:
        return

    if len(set(profiles)) == 1:
        _add_warning(
            warnings,
            "teams",
            "all teams have identical profiles (skills, maker, checker, review_docs, verify_script); consider single team",
            rule="L-11",
        )


def lint_ir(
    data: dict[str, Any],
    errors: list[CompileIssue],
    warnings: list[CompileIssue],
    *,
    spec_section4_ids: set[str] | None = None,
) -> None:
    """Run deterministic CMP-3 lints on an IR dict."""
    _lint_l1_acceptance(data, errors)
    _lint_l5_forbids(data, errors)
    _lint_l6_spec_overlap(data, spec_section4_ids, warnings)
    _lint_l7_teams(data, errors)
    _lint_l8_traceability(data, warnings)
    _lint_l9_unresolved(data, errors)
    _lint_l10_team_split(data, errors, warnings)
    _lint_l11_same_team_profiles(data, warnings)
