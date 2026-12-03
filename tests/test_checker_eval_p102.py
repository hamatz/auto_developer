from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.checker_eval import EvalCase, run_single_case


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


if __name__ == "__main__":
    unittest.main()
