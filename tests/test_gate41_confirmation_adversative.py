"""Tests for GATE-41: adversative clause tail check and '否めない' in confirmation classification."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from auto_developer.runner import is_confirmation_note, split_checker_notes


class TestGate41ConfirmationAdversative(unittest.TestCase):
    def test_labeled_and_regression_fixtures(self) -> None:
        notes_dir = REPO_ROOT / "tests" / "fixtures" / "checker_notes"
        labeled = json.loads((notes_dir / "labeled_notes.json").read_text(encoding="utf-8"))["notes"]
        regressions = json.loads((notes_dir / "regressions.json").read_text(encoding="utf-8"))[
            "notes"
        ]

        problem_fps = [
            e["id"] for e in labeled if e["label"] == "problem" and is_confirmation_note(e["note"])
        ]
        confirm_hits = [
            e["id"]
            for e in labeled
            if e["label"] == "confirmation" and is_confirmation_note(e["note"])
        ]
        regression_fps = [
            e["id"]
            for e in regressions
            if e["label"] == "problem" and is_confirmation_note(e["note"])
        ]

        self.assertEqual(problem_fps, [])
        self.assertGreaterEqual(len(confirm_hits), 23)
        self.assertEqual(regression_fps, [], f"Regression NOTE(s) misclassified: {regression_fps}")

    def test_adversative_connectors_only_inspect_trailing_clause(self) -> None:
        adversatives = (
            "が、",
            "けど、",
            "けれど、",
            "けれども、",
            "ものの、",
            "一方で、",
            "一方、",
            "とはいえ、",
        )
        for sep in adversatives:
            with self.subTest(sep=sep, case="positive_before_problem_after"):
                note = f"変更は範囲内{sep}テストの網羅が不足している"
                self.assertFalse(is_confirmation_note(note))
            with self.subTest(sep=sep, case="neutral_before_positive_after"):
                note = f"変更行は少ない{sep}仕様どおりで問題ありません。"
                self.assertTrue(is_confirmation_note(note))

    def test_weak_confirmation_before_adversative_still_confirmed(self) -> None:
        self.assertTrue(is_confirmation_note("弱い確認だが、確認としては足りる。"))

    def test_multiple_adversatives_use_last_connector_only(self) -> None:
        self.assertFalse(
            is_confirmation_note("要件に沿っているが、変更は範囲内だが、挙動の再点検が残る。")
        )
        self.assertTrue(
            is_confirmation_note("行数は少しあるが、方針と沿うものの、全体としては問題ありません。")
        )

    def test_adversative_in_earlier_sentence_does_not_truncate_last_sentence(self) -> None:
        self.assertTrue(
            is_confirmation_note(
                "一部は書き換えたが、影響はない。全体として変更は適切です。"
            )
        )

    def test_inamenai_anywhere_rejects_confirmation(self) -> None:
        self.assertFalse(is_confirmation_note("問題ない面もあるが、無理があることは否めない。"))
        self.assertFalse(is_confirmation_note("過剰適合の懸念は否めない。変更自体は適切です。"))
        _, confirmations = split_checker_notes(
            "NOTE: 範囲内として許容するが、過剰適合している面は否めない。\nDECISION: APPROVE\n"
        )
        self.assertEqual(confirmations, [])


if __name__ == "__main__":
    unittest.main()
