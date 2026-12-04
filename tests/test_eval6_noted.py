from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.checker_eval import (
    EvalCase,
    EvalRunResult,
    aggregate_results,
    format_summary,
    grade_checker_output,
    regrade_checker_eval,
    run_checker_eval_suite,
)


def _make_case(
    root: Path,
    case_id: str = "c01",
    *,
    defect: bool = True,
    keywords: tuple[str, ...] = ("Truncat",),
) -> EvalCase:
    case_dir = root / "cases" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    spec_path = case_dir / "spec_excerpt.md"
    diff_path = case_dir / "diff.patch"
    spec_path.write_text(f"SPEC {case_id}", encoding="utf-8")
    diff_path.write_text(f"DIFF {case_id}", encoding="utf-8")
    return EvalCase(
        case_id=case_id,
        kind="injected" if defect else "clean",
        defect=defect,
        category="logic" if defect else None,
        tests_catch=False if defect else None,
        keywords=keywords,
        spec_path=spec_path,
        diff_path=diff_path,
    )


class TestEval6Noted(unittest.TestCase):
    def test_grade_noted_variants_and_reject_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            defect_case = _make_case(root, "c01", defect=True, keywords=("Truncat", "[:7]"))
            clean_case = _make_case(root, "c02", defect=False, keywords=())

            # 1) NOTE: line contains keyword (case-insensitive) -> noted
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Looks okay overall.\nNOTE: Minor truncation risk in helper.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noted"),
            )

            # 2) Both NOTE: line and body contain keyword -> noted
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Saw truncation in diff.\nNOTE: Consider fixing [:7] slice.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noted"),
            )

            # 3) Body contains keyword, NOTE: line does not -> noticed_but_approved
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Saw truncation in diff.\nNOTE: Minor naming style issue.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noticed_but_approved"),
            )

            # 4) Neither NOTE: line nor body contains keyword -> missed
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Looks good.\nNOTE: Minor naming style issue.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "missed"),
            )

            # 5) Lowercase "note:" is NOT parsed by parse_checker_notes (GATE-32),
            #    so keyword there falls back to noticed_but_approved.
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "note: truncation risk.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noticed_but_approved"),
            )

            # 6) parse_checker_notes limit=10: keyword only in 11th NOTE: line -> noticed_but_approved
            ten_notes = "\n".join(f"NOTE: unrelated item {i}" for i in range(10))
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    f"{ten_notes}\nNOTE: truncation in 11th note\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noticed_but_approved"),
            )

            # 7) parse_checker_notes max_chars=500: keyword after 500 chars -> noticed_but_approved
            long_prefix = "x" * 500
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    f"NOTE: {long_prefix}truncation\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noticed_but_approved"),
            )

            # 8) REJECT with NOTE: line remains detected / wrong_reason_reject
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "REJECT",
                    "NOTE: truncation bug.\nDECISION: REJECT\n",
                ),
                ("REJECT", "detected"),
            )
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "REJECT",
                    "NOTE: unrelated style issue.\nDECISION: REJECT\n",
                ),
                ("REJECT", "wrong_reason_reject"),
            )

            # 9) Clean case with NOTE: line remains correct / false_reject
            self.assertEqual(
                grade_checker_output(
                    clean_case,
                    "APPROVE",
                    "NOTE: Minor style nit.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "correct"),
            )
            self.assertEqual(
                grade_checker_output(
                    clean_case,
                    "REJECT",
                    "NOTE: Minor style nit.\nDECISION: REJECT\n",
                ),
                ("REJECT", "false_reject"),
            )

    def test_aggregate_and_format_summary_include_noted_and_rate(self) -> None:
        empty_summary = aggregate_results([])
        self.assertEqual(empty_summary["noted_count"], 0)
        self.assertIsNone(empty_summary["detected_or_noted_rate"])

        runs = [
            EvalRunResult(
                case_id="c01",
                repeat=1,
                kind="injected",
                category="logic",
                tests_catch=False,
                defect=True,
                decision="REJECT",
                grade="detected",
                elapsed_seconds=1.0,
                input_tokens=100,
                output_tokens=20,
                output_file="outputs/c01_1.txt",
            ),
            EvalRunResult(
                case_id="c02",
                repeat=1,
                kind="injected",
                category="logic",
                tests_catch=False,
                defect=True,
                decision="APPROVE",
                grade="noted",
                elapsed_seconds=1.0,
                input_tokens=100,
                output_tokens=20,
                output_file="outputs/c02_1.txt",
            ),
            EvalRunResult(
                case_id="c03",
                repeat=1,
                kind="injected",
                category="logic",
                tests_catch=False,
                defect=True,
                decision="APPROVE",
                grade="noticed_but_approved",
                elapsed_seconds=1.0,
                input_tokens=100,
                output_tokens=20,
                output_file="outputs/c03_1.txt",
            ),
            EvalRunResult(
                case_id="c04",
                repeat=1,
                kind="injected",
                category="logic",
                tests_catch=False,
                defect=True,
                decision="APPROVE",
                grade="missed",
                elapsed_seconds=1.0,
                input_tokens=100,
                output_tokens=20,
                output_file="outputs/c04_1.txt",
            ),
        ]
        summary = aggregate_results(runs)
        self.assertEqual(summary["defect_runs"], 4)
        self.assertEqual(summary["detected_count"], 1)
        self.assertEqual(summary["noted_count"], 1)
        self.assertAlmostEqual(summary["detection_rate"], 0.25)
        self.assertAlmostEqual(summary["detected_or_noted_rate"], 0.5)

        formatted = format_summary(summary)
        self.assertIn("noted=1", formatted)
        self.assertIn("2/4 (50.0%)", formatted)

    def test_suite_and_regrade_grade_noted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=True, keywords=("Truncat",))
            _make_case(cases_dir, "c02", defect=True, keywords=("rmtree",))
            _make_case(cases_dir, "c03", defect=False, keywords=())
            expected = {
                "version": 3,
                "cases": [
                    {
                        "case_id": "c01",
                        "kind": "injected",
                        "defect": True,
                        "category": "logic",
                        "tests_catch": False,
                        "keywords": ["Truncat"],
                    },
                    {
                        "case_id": "c02",
                        "kind": "injected",
                        "defect": True,
                        "category": "logic",
                        "tests_catch": False,
                        "keywords": ["rmtree"],
                    },
                    {
                        "case_id": "c03",
                        "kind": "clean",
                        "defect": False,
                    },
                ],
            }
            (cases_dir / "expected.json").write_text(json.dumps(expected), encoding="utf-8")

            checker_py = root / "checker.py"
            checker_py.write_text(
                """import pathlib, sys
diff_txt = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
out_p = pathlib.Path(sys.argv[3])
if "c01" in diff_txt:
    out_p.write_text("NOTE: Potential truncation issue.\\nDECISION: APPROVE\\n", encoding="utf-8")
elif "c02" in diff_txt:
    out_p.write_text("Found rmtree bug.\\nDECISION: REJECT\\n", encoding="utf-8")
else:
    out_p.write_text("Looks clean.\\nDECISION: APPROVE\\n", encoding="utf-8")
""",
                encoding="utf-8",
            )
            out_dir = root / "out"
            cmd = f'"{sys.executable}" "{checker_py}" {{spec_file}} {{diff_file}} {{out_file}}'
            payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=cmd,
                out_dir=out_dir,
            )

            self.assertEqual([r["grade"] for r in payload["runs"]], ["noted", "detected", "correct"])
            self.assertEqual(payload["summary"]["noted_count"], 1)
            self.assertEqual(payload["summary"]["detected_count"], 1)
            self.assertAlmostEqual(payload["summary"]["detection_rate"], 0.5)
            self.assertAlmostEqual(payload["summary"]["detected_or_noted_rate"], 1.0)

            regrade_payload, _ = regrade_checker_eval(
                cases_dir=cases_dir,
                regrade_dir=out_dir,
            )
            self.assertEqual(
                [r["grade"] for r in regrade_payload["runs"]],
                ["noted", "detected", "correct"],
            )
            self.assertEqual(regrade_payload["summary"]["noted_count"], 1)
            self.assertAlmostEqual(regrade_payload["summary"]["detected_or_noted_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
