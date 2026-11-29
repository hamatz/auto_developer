"""GATE-25: PLAN.md の【機械】の行に要件 ID があり、SPEC.md の不変条件・実装済み要件に実在することを検証する静的検査テスト。"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_REQ_ID_RE = re.compile(r"\b([A-Z]+-\d+)\b")
_MECHANICAL_LINE_RE = re.compile(r"^\s*-\s*(【機械[^】]*】)")
_MECHANICAL_HEADER_RE = re.compile(r"^【機械:\s*([^】（）]+)(?:（[^】]*）)?】$")
_SPEC_INV_RE = re.compile(r"^- \*\*(INV-\d+)\b")
_SPEC_IMPL_RE = re.compile(r"^- \[x\] \*\*([A-Z]+-\d+)\b")


def extract_spec_enforced_ids(spec_text: str) -> set[str]:
    """SPEC.md の 3 章（不変条件）と 4 章（実装済み要件）から ID を抽出する。"""
    ids: set[str] = set()
    section: str | None = None
    for raw_line in spec_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            if re.match(r"^##\s+3\.", line):
                section = "invariants"
            elif re.match(r"^##\s+4\.", line):
                section = "implemented"
            else:
                section = None
            continue

        if section == "invariants":
            m = _SPEC_INV_RE.match(line)
            if m:
                ids.add(m.group(1))
        elif section == "implemented":
            m = _SPEC_IMPL_RE.match(line)
            if m:
                ids.add(m.group(1))
    return ids


def extract_workflow_section(plan_text: str) -> str:
    """PLAN.md から「## 作業手順」セクションの本文を抽出する。"""
    lines = plan_text.splitlines()
    in_section = False
    collected: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            if in_section:
                break
            if re.match(r"^##\s+作業手順(?:\s|（|$)", stripped):
                in_section = True
                continue
        elif in_section:
            collected.append(line)
    if not in_section:
        raise ValueError("PLAN.md に「## 作業手順」セクションが見つかりません")
    return "\n".join(collected)


def validate_plan_mechanical_markers(plan_text: str, spec_text: str) -> list[str]:
    """PLAN.md の【機械】行すべてに有効な要件 ID があることを検証し、違反リストを返す。"""
    workflow_text = extract_workflow_section(plan_text)
    enforced_ids = extract_spec_enforced_ids(spec_text)
    errors: list[str] = []
    mechanical_count = 0

    for lineno, line in enumerate(workflow_text.splitlines(), start=1):
        m_line = _MECHANICAL_LINE_RE.match(line)
        if not m_line:
            continue
        mechanical_count += 1
        marker = m_line.group(1)
        m_header = _MECHANICAL_HEADER_RE.match(marker)
        if not m_header:
            errors.append(
                f"作業手順 {lineno} 行目: {marker} に「【機械: <ID>】」形式の要件 ID がありません"
            )
            continue

        id_part = m_header.group(1)
        found_ids = _REQ_ID_RE.findall(id_part)
        if not found_ids:
            errors.append(
                f"作業手順 {lineno} 行目: {marker} に要件 ID（例: GATE-13, INV-6）がありません"
            )
            continue

        for req_id in found_ids:
            if req_id not in enforced_ids:
                errors.append(
                    f"作業手順 {lineno} 行目: {req_id} は SPEC.md の 3 章（不変条件）または 4 章（実装済み要件）に存在しません"
                )

    if mechanical_count == 0:
        errors.append("作業手順セクションに【機械】の行が1件もありません")

    return errors


class TestGate25MechanicalRequirementMapping(unittest.TestCase):
    """GATE-25 の静的検査テスト。"""

    def test_real_plan_and_spec_mechanical_markers_are_valid(self) -> None:
        plan_text = (REPO_ROOT / "PLAN.md").read_text(encoding="utf-8")
        spec_text = (REPO_ROOT / "SPEC.md").read_text(encoding="utf-8")
        errors = validate_plan_mechanical_markers(plan_text, spec_text)
        self.assertEqual(errors, [], "\n".join(errors))

    def test_missing_id_in_mechanical_marker_is_rejected(self) -> None:
        spec_text = "## 3. 不変条件\n- **INV-6 異系統の査読**: ...\n"
        plan_text = (
            "## 作業手順\n"
            "- 【機械】 Maker と Checker は別系統にする。\n"
            "- 【機械（GATE-21 の静的なテスト）】 テストの書き方。\n"
        )
        errors = validate_plan_mechanical_markers(plan_text, spec_text)
        self.assertEqual(len(errors), 2)

    def test_unknown_or_unimplemented_id_is_rejected(self) -> None:
        spec_text = (
            "## 3. 不変条件\n"
            "- **INV-1 保護ファイル不変**: ...\n"
            "## 4. 機能要件（実装済み）\n"
            "- [x] **GATE-5 査読の入力と記録**: ...\n"
            "## 5. 次のリリース（v0.11.0）で追加する要件\n"
            "- [ ] **GATE-25 【機械】の行と対応**: ...\n"
        )
        plan_text = (
            "## 作業手順\n"
            "- 【機械: GATE-25】 まだ未実装の要件を指している。\n"
            "- 【機械: DX-999】 存在しない要件を指している。\n"
        )
        errors = validate_plan_mechanical_markers(plan_text, spec_text)
        self.assertEqual(len(errors), 2)
        self.assertIn("GATE-25", errors[0])
        self.assertIn("DX-999", errors[1])

    def test_valid_multiple_ids_and_note_are_accepted(self) -> None:
        spec_text = (
            "## 3. 不変条件\n"
            "- **INV-6 異系統の査読**: ...\n"
            "## 4. 機能要件（実装済み）\n"
            "- [x] **GATE-16 Red-First の確認**: ...\n"
            "- [x] **GATE-17 Red-First の実行**: ...\n"
            "- [x] **GATE-13 査読の厳格化**: ...\n"
        )
        plan_text = (
            "## 作業手順\n"
            "- 【機械: INV-6】 別系統にする。\n"
            "- 【機械: GATE-16・GATE-17】 Red-First の確認。\n"
            "- 【機械: GATE-13（同じ入力で Checker を2回実行しないことだけは手順）】 査読記録の順序。\n"
            "- 【手順】 これは手順の行なので対象外。\n"
        )
        errors = validate_plan_mechanical_markers(plan_text, spec_text)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
