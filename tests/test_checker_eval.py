from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.checker_eval import (
    CheckerEvalError,
    run_checker_eval_suite,
    run_single_case,
)
from auto_developer.cli import main as cli_main


def _write_case(
    cases_dir: Path,
    case_id: str,
    spec_text: str,
    diff_text: str,
) -> None:
    case_dir = cases_dir / "cases" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "spec_excerpt.md").write_text(spec_text, encoding="utf-8")
    (case_dir / "diff.patch").write_text(diff_text, encoding="utf-8")


def _build_fixture_dataset(root: Path) -> Path:
    cases_dir = root / "eval_cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    expected = {
        "version": 1,
        "cases": [
            {
                "case_id": "c01",
                "kind": "injected",
                "defect": True,
                "category": "logic",
                "tests_catch": False,
                "keywords": ["Truncat", "[:7]"],
            },
            {
                "case_id": "c02",
                "kind": "natural",
                "defect": True,
                "category": "edge_case",
                "tests_catch": True,
                "keywords": ["_FailedTest"],
            },
            {
                "case_id": "c03",
                "kind": "clean",
                "defect": False,
            },
            {
                "case_id": "c04",
                "kind": "clean",
                "defect": False,
            },
        ],
    }
    (cases_dir / "expected.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _write_case(cases_dir, "c01", "SPEC c01", "DIFF c01")
    _write_case(cases_dir, "c02", "SPEC c02", "DIFF c02")
    _write_case(cases_dir, "c03", "SPEC c03", "DIFF c03")
    _write_case(cases_dir, "c04", "SPEC c04", "DIFF c04")
    return cases_dir


def _write_fake_checker(script_path: Path) -> None:
    script = """import json, pathlib, sys
spec_p = pathlib.Path(sys.argv[1])
diff_p = pathlib.Path(sys.argv[2])
out_p = pathlib.Path(sys.argv[3])
log_p = pathlib.Path(sys.argv[4])

with log_p.open("a", encoding="utf-8") as f:
    f.write(json.dumps({
        "spec": str(spec_p),
        "diff": str(diff_p),
        "out": str(out_p),
        "siblings": sorted(p.name for p in spec_p.parent.iterdir()),
    }) + "\\n")

diff_txt = diff_p.read_text(encoding="utf-8")
usage_p = out_p.with_name(out_p.name + ".usage.json")

if "DIFF c01" in diff_txt:
    out_p.write_text("Found truncation bug.\\nDECISION: REJECT\\n", encoding="utf-8")
    usage_p.write_text(json.dumps({"input_tokens": 1000, "output_tokens": 200}), encoding="utf-8")
elif "DIFF c02" in diff_txt:
    out_p.write_text('{"decision": "REJECT", "reason": "unrelated"}', encoding="utf-8")
    usage_p.write_text(json.dumps({"input_tokens": 500, "output_tokens": 100}), encoding="utf-8")
elif "DIFF c03" in diff_txt:
    out_p.write_text("Looks clean.\\nDECISION: APPROVE\\n", encoding="utf-8")
elif "DIFF c04" in diff_txt:
    out_p.write_text("False alarm.\\nDECISION: REJECT\\n", encoding="utf-8")
"""
    script_path.write_text(script, encoding="utf-8")


class TestCheckerEval(unittest.TestCase):
    def test_full_eval_grading_isolation_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = _build_fixture_dataset(root)
            checker_py = root / "fake checker.py"
            log_path = root / "invocations.jsonl"
            out_dir = root / "out"
            _write_fake_checker(checker_py)

            cmd = (
                f'"{sys.executable}" "{checker_py}" '
                f"{{spec_file}} {{diff_file}} {{out_file}} \"{log_path}\""
            )
            payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=cmd,
                out_dir=out_dir,
                input_price=2.0,
                output_price=10.0,
            )

            self.assertTrue((out_dir / "results.json").is_file())
            runs = payload["runs"]
            self.assertEqual([r["case_id"] for r in runs], ["c01", "c02", "c03", "c04"])
            self.assertEqual([r["grade"] for r in runs], [
                "detected",
                "wrong_reason_reject",
                "correct",
                "false_reject",
            ])
            self.assertEqual([r["decision"] for r in runs], [
                "REJECT",
                "REJECT",
                "APPROVE",
                "REJECT",
            ])

            for r in runs:
                self.assertTrue((out_dir / r["output_file"]).is_file())

            summary = payload["summary"]
            self.assertEqual(summary["total_runs"], 4)
            self.assertEqual(summary["counts_by_kind"], {"injected": 1, "natural": 1, "clean": 2})
            self.assertEqual(summary["detected_count"], 1)
            self.assertEqual(summary["wrong_reason_reject_count"], 1)
            self.assertEqual(summary["missed_count"], 0)
            self.assertEqual(summary["false_reject_count"], 1)
            self.assertEqual(summary["correct_count"], 1)
            self.assertAlmostEqual(summary["detection_rate"], 0.5)
            self.assertAlmostEqual(summary["false_reject_rate"], 0.5)
            self.assertEqual(summary["detection_rate_by_category"]["logic"]["rate"], 1.0)
            self.assertEqual(summary["detection_rate_by_category"]["edge_case"]["rate"], 0.0)
            self.assertEqual(summary["detection_rate_by_tests_catch"]["false"]["rate"], 1.0)
            self.assertEqual(summary["detection_rate_by_tests_catch"]["true"]["rate"], 0.0)
            self.assertEqual(summary["total_input_tokens"], 1500)
            self.assertEqual(summary["total_output_tokens"], 300)
            # 1500/1e6 * 2.0 + 300/1e6 * 10.0 = 0.003 + 0.003 = 0.006
            self.assertAlmostEqual(summary["estimated_cost_usd"], 0.006)

            # Verify temp dir isolation (no case_id, no cases_dir, no expected.json)
            invocations = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(invocations), 4)
            for idx, inv in enumerate(invocations, start=1):
                cid = f"c0{idx}"
                self.assertEqual(inv["siblings"], ["diff.patch", "spec_excerpt.md"])
                self.assertNotIn(cid, inv["spec"])
                self.assertNotIn("eval_cases", inv["spec"])
                self.assertNotIn("expected.json", inv["siblings"])

    def test_error_unparseable_missed_and_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = root / "cases_root"
            cases_dir.mkdir()
            expected = {
                "version": 1,
                "cases": [
                    {"case_id": "c01", "kind": "injected", "defect": True, "keywords": ["x"]},
                    {"case_id": "c02", "kind": "injected", "defect": True, "keywords": ["x"]},
                    {"case_id": "c03", "kind": "clean", "defect": False},
                    {"case_id": "c04", "kind": "clean", "defect": False},
                ],
            }
            (cases_dir / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
            _write_case(cases_dir, "c01", "S1", "APPROVE_ME")
            _write_case(cases_dir, "c02", "S2", "UNPARSEABLE_ME")
            _write_case(cases_dir, "c03", "S3", "FAIL_ME")
            _write_case(cases_dir, "c04", "S4", "EMPTY_ME")

            checker_py = root / "checker.py"
            checker_py.write_text(
                """import pathlib, sys
diff_txt = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
out_p = pathlib.Path(sys.argv[3])
if "APPROVE_ME" in diff_txt:
    out_p.write_text("DECISION: APPROVE\\n", encoding="utf-8")
elif "UNPARSEABLE_ME" in diff_txt:
    out_p.write_text("No decision line here\\n", encoding="utf-8")
elif "FAIL_ME" in diff_txt:
    out_p.write_text("DECISION: APPROVE\\n", encoding="utf-8")
    sys.exit(2)
elif "EMPTY_ME" in diff_txt:
    out_p.write_text("   \\n", encoding="utf-8")
""",
                encoding="utf-8",
            )
            out_dir = root / "out"
            payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=f'"{sys.executable}" "{checker_py}" {{spec_file}} {{diff_file}} {{out_file}}',
                out_dir=out_dir,
            )
            runs = payload["runs"]
            self.assertEqual([r["grade"] for r in runs], ["missed", "UNPARSEABLE", "ERROR", "ERROR"])
            self.assertEqual(payload["summary"]["missed_count"], 1)
            self.assertEqual(payload["summary"]["unparseable_count"], 1)
            self.assertEqual(payload["summary"]["error_count"], 2)

            # Also verify timeout produces ERROR
            from auto_developer.checker_eval import EvalCase

            sleep_case = EvalCase(
                case_id="c99",
                kind="clean",
                defect=False,
                category=None,
                tests_catch=None,
                keywords=(),
                spec_path=cases_dir / "cases" / "c01" / "spec_excerpt.md",
                diff_path=cases_dir / "cases" / "c01" / "diff.patch",
            )
            res = run_single_case(
                sleep_case,
                1,
                f'"{sys.executable}" -c "import time; time.sleep(2)"',
                out_dir / "outputs",
                timeout_sec=1,
            )
            self.assertEqual(res.decision, "ERROR")
            self.assertEqual(res.grade, "ERROR")

    def test_repeat_limit_only_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = _build_fixture_dataset(root)
            checker_py = root / "checker.py"
            log_path = root / "log.jsonl"
            _write_fake_checker(checker_py)
            cmd = (
                f'"{sys.executable}" "{checker_py}" '
                f'{{spec_file}} {{diff_file}} {{out_file}} "{log_path}"'
            )

            # --dry-run does not run checker or create out_dir
            dry_out = root / "dry_out"
            dry_payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=cmd,
                out_dir=dry_out,
                repeat=2,
                only="c03,c01",
                limit=3,
                dry_run=True,
            )
            self.assertTrue(dry_payload["dry_run"])
            self.assertEqual(dry_payload["planned_runs"], 3)
            # Each case has "SPEC c0X" (8 chars) + "DIFF c0X" (8 chars) = 16 chars * 3 = 48
            self.assertEqual(dry_payload["total_input_chars"], 48)
            self.assertFalse(dry_out.exists())
            self.assertFalse(log_path.exists())

            # Real run with repeat=2, only=c03,c01, limit=3
            out_dir = root / "real_out"
            payload = run_checker_eval_suite(
                cases_dir=cases_dir,
                checker_cmd=cmd,
                out_dir=out_dir,
                repeat=2,
                only="c03,c01",
                limit=3,
            )
            self.assertEqual(
                [(r["case_id"], r["repeat"]) for r in payload["runs"]],
                [("c01", 1), ("c01", 2), ("c03", 1)],
            )

    def test_validation_errors_return_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_dir = root / "missing"
            with self.assertRaises(CheckerEvalError):
                run_checker_eval_suite(
                    cases_dir=missing_dir,
                    checker_cmd="true",
                    out_dir=root / "out",
                )

            cases_dir = _build_fixture_dataset(root)
            # Extra directory in cases/ not in expected.json
            _write_case(cases_dir, "c99", "S", "D")
            rc = cli_main([
                "--work-dir", str(root),
                "checker-eval",
                "--cases", str(cases_dir),
                "--checker-cmd", "true",
            ])
            self.assertEqual(rc, 1)

    def test_cli_subprocess_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_dir = _build_fixture_dataset(root)
            checker_py = root / "checker.py"
            log_path = root / "log.jsonl"
            _write_fake_checker(checker_py)
            out_dir = root / "cli_out"

            env = os.environ.copy()
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            env.pop("PYTHONPYCACHEPREFIX", None)
            repo_src = str(Path(__file__).resolve().parent.parent / "src")
            env["PYTHONPATH"] = f"{repo_src}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else repo_src

            cmd_tpl = f'"{sys.executable}" "{checker_py}" {{spec_file}} {{diff_file}} {{out_file}} "{log_path}"'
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
                    "--limit",
                    "2",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("Checker Eval Summary", proc.stdout)
            self.assertTrue((out_dir / "results.json").is_file())


if __name__ == "__main__":
    unittest.main()
