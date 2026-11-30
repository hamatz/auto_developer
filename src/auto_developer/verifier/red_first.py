"""Red-First の確認（GATE-16〜24）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from auto_developer.verifier.candidate import RedTestVerifier, RedVerificationResult
from auto_developer.verifier.config import RED_FIRST_FILE_TIMEOUT_SEC

_RED_FIRST_CONFIRMED_REASONS = frozenset(
    {"GENUINE_RED", "IMPORT_ERROR", "UNHANDLED_EXCEPTION", "SETUP_ERROR"}
)


_RED_FIRST_SANDBOX_REASONS = frozenset({"SANDBOX_UNAVAILABLE", "ROOT_EXECUTION_FORBIDDEN"})


def _classify_red_first_file_result(res: RedVerificationResult) -> str:
    """RedVerificationResult の reason を GATE-20 のチェックポイント単位の判定へ変換する。"""
    if res.reason == "REPO_MODIFIED":
        return "REPO_MODIFIED"
    if res.reason in _RED_FIRST_CONFIRMED_REASONS:
        return "CONFIRMED"
    if res.reason == "TIMEOUT":
        return "TIMEOUT"
    return "NOT_RED"


def _classify_red_first_current_result(res: RedVerificationResult) -> tuple[str, str, str]:
    """GATE-20: 今の作業ツリーでの実行結果を (file_result, current_result, current_reason) へ変換する。"""
    if res.reason == "REPO_MODIFIED":
        return "REPO_MODIFIED", "REPO_MODIFIED", res.reason
    if res.reason == "TIMEOUT":
        return "TIMEOUT", "TIMEOUT", res.reason
    if res.reason == "ALREADY_GREEN":
        return "CONFIRMED", "PASSED", res.reason
    return "NOT_GREEN", "FAILED", res.reason


def verify_red_first_tests(
    repo_dir: Path,
    checkpoint: str,
    test_files: list[str],
    timeout_sec: int = RED_FIRST_FILE_TIMEOUT_SEC,
) -> dict[str, Any]:
    """GATE-20: 対象テストファイルをチェックポイントと今の作業ツリーの一時クローンで実行し集計する。"""
    if not test_files:
        return {"result": "NO_TEST_CHANGES", "runner": "clone", "file_results": []}

    verifier = RedTestVerifier(repo_dir=repo_dir)
    file_results: list[dict[str, Any]] = []
    for rel_path in test_files:
        test_path = repo_dir / rel_path
        try:
            test_code = test_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            file_results.append(
                {
                    "file": rel_path,
                    "result": "NOT_RED",
                    "reason": "EXECUTION_ERROR",
                    "reason_detail": f"Failed to read test file: {e}",
                    "current_result": "SKIPPED",
                    "current_reason": "SKIPPED",
                }
            )
            continue
        cp_res = verifier.verify_red_first_test(
            rel_path,
            test_code,
            timeout_sec=timeout_sec,
            commit=checkpoint,
        )
        cp_status = _classify_red_first_file_result(cp_res)
        if cp_status != "CONFIRMED":
            file_result = cp_status
            current_result = "SKIPPED"
            current_reason = "SKIPPED"
            display_reason = cp_res.reason
            display_detail = cp_res.reason_detail
        else:
            cur_res = verifier.verify_red_first_test(
                rel_path,
                test_code,
                timeout_sec=timeout_sec,
                commit=None,
            )
            file_result, current_result, current_reason = _classify_red_first_current_result(cur_res)
            display_reason = cur_res.reason if file_result == "REPO_MODIFIED" else cp_res.reason
            display_detail = cur_res.reason_detail if file_result == "REPO_MODIFIED" else cp_res.reason_detail

        file_results.append(
            {
                "file": rel_path,
                "result": file_result,
                "reason": display_reason,
                "reason_detail": display_detail,
                "current_result": current_result,
                "current_reason": current_reason,
            }
        )

    statuses = [entry["result"] for entry in file_results]
    if "REPO_MODIFIED" in statuses:
        overall = "REPO_MODIFIED"
    elif "CONFIRMED" in statuses:
        overall = "CONFIRMED"
    elif "TIMEOUT" in statuses:
        overall = "TIMEOUT"
    elif "NOT_GREEN" in statuses:
        overall = "NOT_GREEN"
    else:
        overall = "NOT_RED"

    return {
        "result": overall,
        "runner": "clone",
        "file_results": file_results,
    }
