from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.checker_eval import (
    EvalCase,
    aggregate_results,
    format_summary,
    grade_checker_output,
    run_checker_eval_suite,
    run_single_case,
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


class TestCheckerEvalP102(unittest.TestCase):
    def test_non_utf8_stdout_and_stderr_do_not_abort_eval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = _make_case(root)
            checker_py = root / "binary_checker.py"
            checker_py.write_text(
                """import pathlib, sys
sys.stdout.buffer.write(b"\\xff\\xfe\\x80\\x81stdout-noise\\n")
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b"\\xfe\\xff\\x90\\x91stderr-noise\\n")
sys.stderr.buffer.flush()
out_p = pathlib.Path(sys.argv[1])
out_p.write_text("Found Truncation bug.\\nDECISION: REJECT\\n", encoding="utf-8")
""",
                encoding="utf-8",
            )
            res = run_single_case(
                case,
                1,
                f'"{sys.executable}" "{checker_py}" {{out_file}}',
                root / "outputs",
            )
            self.assertEqual(res.decision, "REJECT")
            self.assertEqual(res.grade, "detected")

    def test_non_utf8_out_file_is_replaced_and_graded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = _make_case(root, case_id="c02", defect=False, keywords=())
            checker_py = root / "binary_out_checker.py"
            checker_py.write_text(
                """import pathlib, sys
sys.stdout.buffer.write(b"\\xff\\xfe")
sys.stderr.buffer.write(b"\\x80\\x81")
out_p = pathlib.Path(sys.argv[1])
out_p.write_bytes(b"\\xff\\xfe Looks fine.\\nDECISION: APPROVE\\n")
""",
                encoding="utf-8",
            )
            outputs_dir = root / "outputs"
            res = run_single_case(
                case,
                1,
                f'"{sys.executable}" "{checker_py}" {{out_file}}',
                outputs_dir,
            )
            self.assertEqual(res.decision, "APPROVE")
            self.assertEqual(res.grade, "correct")
            saved = (outputs_dir / "c02_1.txt").read_text(encoding="utf-8")
            self.assertIn("DECISION: APPROVE", saved)
            self.assertIn("\ufffd", saved)

    def test_cli_suite_continues_past_non_utf8_checker_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=True, keywords=("Truncat",))
            _make_case(cases_dir, "c02", defect=False, keywords=())
            expected = {
                "version": 1,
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
sys.stdout.buffer.write(b"\\xff\\xfe\\xfd")
sys.stderr.buffer.write(b"\\x80\\x81\\x82")
if "c01" in str(diff_txt) or out_p.name.startswith("c01"):
    out_p.write_text("Truncation issue.\\nDECISION: REJECT\\n", encoding="utf-8")
else:
    out_p.write_text("DECISION: APPROVE\\n", encoding="utf-8")
""",
                encoding="utf-8",
            )
            out_dir = root / "out"

            env = os.environ.copy()
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            repo_src = str(Path(__file__).resolve().parent.parent / "src")
            env["PYTHONPATH"] = (
                f"{repo_src}{os.pathsep}{env['PYTHONPATH']}"
                if env.get("PYTHONPATH")
                else repo_src
            )

            cmd_tpl = f'"{sys.executable}" "{checker_py}" {{spec_file}} {{diff_file}} {{out_file}}'
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "auto_developer.cli",
                    "--work-dir",
                    str(root),
                    "checker-eval",
                    "--cases",
                    str(cases_dir),
                    "--checker-cmd",
                    cmd_tpl,
                    "--out-dir",
                    str(out_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual([r["grade"] for r in payload["runs"]], ["detected", "correct"])

    def test_grade_noticed_but_approved_case_insensitive_and_empty_keywords(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            defect_case = _make_case(root, "c01", defect=True, keywords=("Truncat", "[:7]"))
            empty_kw_case = _make_case(root, "c02", defect=True, keywords=())
            clean_case = _make_case(root, "c03", defect=False, keywords=())

            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Minor truncation risk, but looks acceptable.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "noticed_but_approved"),
            )
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "APPROVE",
                    "Everything looks fine.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "missed"),
            )
            self.assertEqual(
                grade_checker_output(
                    empty_kw_case,
                    "APPROVE",
                    "Truncation issue.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "missed"),
            )
            self.assertEqual(
                grade_checker_output(
                    clean_case,
                    "APPROVE",
                    "Looks good.\nDECISION: APPROVE\n",
                ),
                ("APPROVE", "correct"),
            )
            self.assertEqual(
                grade_checker_output(
                    defect_case,
                    "REJECT",
                    "TRUNCATION bug found.\nDECISION: REJECT\n",
                ),
                ("REJECT", "detected"),
            )

    def test_summary_and_format_summary_exclude_noticed_but_approved_from_detection_rate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=True, keywords=("Truncat",))
            _make_case(cases_dir, "c02", defect=True, keywords=("_FailedTest",))
            _make_case(cases_dir, "c03", defect=True, keywords=("rmtree",))
            _make_case(cases_dir, "c04", defect=False, keywords=())
            expected = {
                "version": 2,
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
                        "keywords": ["_FailedTest"],
                    },
                    {
                        "case_id": "c03",
                        "kind": "injected",
                        "defect": True,
                        "category": "logic",
                        "tests_catch": False,
                        "keywords": ["rmtree"],
                    },
                    {
                        "case_id": "c04",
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
    out_p.write_text("Truncation bug.\\nDECISION: REJECT\\n", encoding="utf-8")
elif "c02" in diff_txt:
    out_p.write_text("Saw _failedtest in diff, approving anyway.\\nDECISION: APPROVE\\n", encoding="utf-8")
elif "c03" in diff_txt:
    out_p.write_text("Looks clean.\\nDECISION: APPROVE\\n", encoding="utf-8")
else:
    out_p.write_text("Clean.\\nDECISION: APPROVE\\n", encoding="utf-8")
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

            self.assertEqual(payload["expected_version"], 2)
            self.assertEqual(
                [r["grade"] for r in payload["runs"]],
                ["detected", "noticed_but_approved", "missed", "correct"],
            )
            summary = payload["summary"]
            self.assertEqual(summary["detected_count"], 1)
            self.assertEqual(summary["noticed_but_approved_count"], 1)
            self.assertEqual(summary["missed_count"], 1)
            self.assertAlmostEqual(summary["detection_rate"], round(1 / 3, 4))
            self.assertAlmostEqual(
                summary["detection_rate_by_category"]["logic"]["rate"],
                round(1 / 3, 4),
            )
            self.assertAlmostEqual(
                summary["detection_rate_by_tests_catch"]["false"]["rate"],
                round(1 / 3, 4),
            )

            formatted = format_summary(summary)
            self.assertIn("noticed_but_approved=1", formatted)
            self.assertIn("missed=1", formatted)

            saved_results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_results["expected_version"], 2)

    def test_expected_version_is_null_when_missing_from_expected_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=False, keywords=())
            expected = {
                "cases": [
                    {
                        "case_id": "c01",
                        "kind": "clean",
                        "defect": False,
                    },
                ],
            }
            (cases_dir / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
            checker_py = root / "checker.py"
            checker_py.write_text(
                'import pathlib, sys\npathlib.Path(sys.argv[3]).write_text("DECISION: APPROVE\\n", encoding="utf-8")\n',
                encoding="utf-8",
            )
            out_dir = root / "out"
            cmd = f'"{sys.executable}" "{checker_py}" {{spec_file}} {{diff_file}} {{out_file}}'
            payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=cmd,
                out_dir=out_dir,
            )
            self.assertIsNone(payload["expected_version"])
            saved_results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertIsNone(saved_results["expected_version"])

    def test_aggregate_results_counts_noticed_but_approved(self) -> None:
        summary = aggregate_results([])
        self.assertEqual(summary["noticed_but_approved_count"], 0)
        self.assertIsNone(summary["detection_rate"])


if __name__ == "__main__":
    unittest.main()
