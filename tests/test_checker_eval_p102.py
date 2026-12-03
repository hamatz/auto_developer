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

    def _subprocess_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        env.pop("PYTHONPYCACHEPREFIX", None)
        repo_src = str(Path(__file__).resolve().parent.parent / "src")
        env["PYTHONPATH"] = (
            f"{repo_src}{os.pathsep}{env['PYTHONPATH']}"
            if env.get("PYTHONPATH")
            else repo_src
        )
        return env

    def test_regrade_updates_grades_preserves_original_and_computes_cost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=True, keywords=("SPEC",))
            _make_case(cases_dir, "c02", defect=True, keywords=("_FailedTest",))
            _make_case(cases_dir, "c03", defect=True, keywords=("rmtree",))
            _make_case(cases_dir, "c04", defect=False, keywords=())
            expected_v1 = {
                "version": 1,
                "cases": [
                    {
                        "case_id": "c01",
                        "kind": "injected",
                        "defect": True,
                        "category": "logic",
                        "tests_catch": False,
                        "keywords": ["SPEC"],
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
            (cases_dir / "expected.json").write_text(json.dumps(expected_v1), encoding="utf-8")

            prev_dir = root / "prev_eval"
            outputs_dir = prev_dir / "outputs"
            outputs_dir.mkdir(parents=True)
            (outputs_dir / "c01_1.txt").write_text(
                "According to SPEC, looks fine.\nDECISION: APPROVE\n",
                encoding="utf-8",
            )
            (outputs_dir / "c02_1.txt").write_text(
                "Unparseable response without decision",
                encoding="utf-8",
            )
            # c03_1 is ERROR (no output file required)
            (outputs_dir / "c04_1.txt").write_text(
                "Clean.\nDECISION: APPROVE\n",
                encoding="utf-8",
            )

            orig_results = {
                "cases_dir": str(cases_dir),
                "expected_version": 1,
                "repeat": 1,
                "limit": None,
                "runs": [
                    {
                        "case_id": "c01",
                        "repeat": 1,
                        "kind": "injected",
                        "category": "logic",
                        "tests_catch": False,
                        "defect": True,
                        "decision": "APPROVE",
                        "grade": "noticed_but_approved",
                        "elapsed_seconds": 1.25,
                        "input_tokens": 1000,
                        "output_tokens": 200,
                        "output_file": "outputs/c01_1.txt",
                    },
                    {
                        "case_id": "c02",
                        "repeat": 1,
                        "kind": "injected",
                        "category": "logic",
                        "tests_catch": False,
                        "defect": True,
                        "decision": "UNPARSEABLE",
                        "grade": "UNPARSEABLE",
                        "elapsed_seconds": 0.5,
                        "output_file": "outputs/c02_1.txt",
                    },
                    {
                        "case_id": "c03",
                        "repeat": 1,
                        "kind": "injected",
                        "category": "logic",
                        "tests_catch": False,
                        "defect": True,
                        "decision": "ERROR",
                        "grade": "ERROR",
                        "elapsed_seconds": 2.0,
                        "input_tokens": None,
                        "output_tokens": None,
                        "output_file": "outputs/c03_1.txt",
                    },
                    {
                        "case_id": "c04",
                        "repeat": 1,
                        "kind": "clean",
                        "category": None,
                        "tests_catch": None,
                        "defect": False,
                        "decision": "APPROVE",
                        "grade": "correct",
                        "elapsed_seconds": 0.75,
                        "input_tokens": 500,
                        "output_tokens": 100,
                        "output_file": "outputs/c04_1.txt",
                    },
                ],
                "summary": {},
            }
            orig_results_path = prev_dir / "results.json"
            orig_results_text = json.dumps(orig_results, indent=2)
            orig_results_path.write_text(orig_results_text, encoding="utf-8")

            # Update expected.json to v2: remove generic "SPEC" from c01 -> c01 becomes missed
            expected_v2 = dict(expected_v1)
            expected_v2["version"] = 2
            expected_v2["cases"][0]["keywords"] = ["Truncat"]
            (cases_dir / "expected.json").write_text(json.dumps(expected_v2), encoding="utf-8")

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
                    "--regrade",
                    str(prev_dir),
                    "--checker-cmd",
                    "nonexistent-should-not-run",
                    "--repeat",
                    "9",
                    "--limit",
                    "1",
                    "--input-price",
                    "3.0",
                    "--output-price",
                    "15.0",
                ],
                env=self._subprocess_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("=== Checker Eval Summary ===", proc.stdout)
            self.assertIn("Estimated cost (USD): $0.0090", proc.stdout)

            # Original results.json must be untouched
            self.assertEqual(orig_results_path.read_text(encoding="utf-8"), orig_results_text)

            regrade_files = list(prev_dir.glob("regrade_*.json"))
            self.assertEqual(len(regrade_files), 1)
            regraded = json.loads(regrade_files[0].read_text(encoding="utf-8"))
            self.assertEqual(regraded["expected_version"], 2)
            self.assertEqual(regraded["source_results"], str(orig_results_path))
            self.assertEqual(
                [r["grade"] for r in regraded["runs"]],
                ["missed", "UNPARSEABLE", "ERROR", "correct"],
            )
            self.assertEqual(regraded["runs"][0]["elapsed_seconds"], 1.25)
            self.assertEqual(regraded["runs"][0]["input_tokens"], 1000)
            self.assertIsNone(regraded["runs"][1]["input_tokens"])
            self.assertEqual(regraded["summary"]["total_input_tokens"], 1500)
            self.assertEqual(regraded["summary"]["total_output_tokens"], 300)
            self.assertAlmostEqual(regraded["summary"]["estimated_cost_usd"], 0.009)

    def test_regrade_error_cases_return_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "eval_cases"
            _make_case(cases_dir, "c01", defect=False, keywords=())
            (cases_dir / "expected.json").write_text(
                json.dumps(
                    {
                        "version": 2,
                        "cases": [{"case_id": "c01", "kind": "clean", "defect": False}],
                    }
                ),
                encoding="utf-8",
            )
            env = self._subprocess_env()

            # 1) Neither --checker-cmd nor --regrade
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
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)

            # 2) Missing results.json
            missing_dir = root / "missing_dir"
            missing_dir.mkdir()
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
                    "--regrade",
                    str(missing_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)

            # 3) Case in results.json missing from expected.json
            unknown_case_dir = root / "unknown_case_dir"
            unknown_case_dir.mkdir()
            (unknown_case_dir / "results.json").write_text(
                json.dumps(
                    {
                        "runs": [
                            {
                                "case_id": "c99",
                                "repeat": 1,
                                "decision": "APPROVE",
                                "grade": "correct",
                                "elapsed_seconds": 1.0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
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
                    "--regrade",
                    str(unknown_case_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)

            # 4) Missing saved output file for non-ERROR run
            missing_out_dir = root / "missing_out_dir"
            missing_out_dir.mkdir()
            (missing_out_dir / "results.json").write_text(
                json.dumps(
                    {
                        "runs": [
                            {
                                "case_id": "c01",
                                "repeat": 1,
                                "decision": "APPROVE",
                                "grade": "correct",
                                "elapsed_seconds": 1.0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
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
                    "--regrade",
                    str(missing_out_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
