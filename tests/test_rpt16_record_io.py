"""RPT-16: record_io.read_text_lenient と台帳・判定読み込みの寛容性・静的検査テスト。"""

from __future__ import annotations

import ast
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from auto_developer.cli import main


def _write_finding(root: Path, finding_id: str, *, severity: str = "P1") -> None:
    findings_dir = root / ".dev" / "audit" / "findings"
    findings_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "finding_id": finding_id,
        "severity": severity,
        "spec_reference": "RPT-16",
        "location": "src/mod.py:1",
        "description": f"desc for {finding_id}",
        "reproduction_test_code": "assert False",
        "status": "REPORTED",
        "target_commit": None,
    }
    (findings_dir / f"{finding_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )


class TestRPT16ReadTextLenient(unittest.TestCase):
    """record_io.read_text_lenient の単体テスト。"""

    def test_missing_and_directory_return_none(self) -> None:
        from auto_developer.record_io import read_text_lenient

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(read_text_lenient(root / "missing.txt"))
            subdir = root / "subdir"
            subdir.mkdir()
            self.assertIsNone(read_text_lenient(subdir))

    def test_invalid_utf8_bytes_are_replaced(self) -> None:
        from auto_developer.record_io import read_text_lenient

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.txt"
            p.write_bytes(b"ok-\xff\xfe-end\n")
            result = read_text_lenient(p)
            self.assertIsNotNone(result)
            assert result is not None
            self.assertIn("ok-", result)
            self.assertIn("-end", result)
            self.assertIn("\ufffd", result)


class TestRPT16FailuresWithBadVerdicts(unittest.TestCase):
    """verdicts.jsonl に不正バイトや不正 JSON があっても auto-dev failures が落ちない。"""

    def test_auto_dev_failures_tolerates_non_utf8_and_invalid_json_in_verdicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git" / "nightly_evidence").mkdir(parents=True, exist_ok=True)
            _write_finding(root, "AUD-201")
            _write_finding(root, "AUD-202")

            verdicts_path = root / ".dev" / "audit" / "verdicts.jsonl"
            verdicts_path.parent.mkdir(parents=True, exist_ok=True)
            valid_line = json.dumps(
                {
                    "finding_id": "AUD-201",
                    "verdict": "real",
                    "fixed_in": "abc1234",
                    "note": "confirmed",
                    "recorded_at": "2026-12-02T00:00:00+00:00",
                }
            ).encode("utf-8")
            verdicts_path.write_bytes(
                b"\xff\xfe{not-utf8-and-not-json\n"
                + b"{broken json\n"
                + valid_line
                + b"\n"
            )

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["--work-dir", str(root), "failures", "--json"])

            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["counts"]["audit_findings"], 2)
            self.assertEqual(data["counts"]["audit_real"], 1)
            self.assertEqual(data["counts"]["audit_unjudged"], 1)

            by_id = {f["finding_id"]: f for f in data["audit_findings"]}
            self.assertEqual(by_id["AUD-201"]["verdict"], "real")
            self.assertEqual(by_id["AUD-201"]["fixed_in"], "abc1234")
            self.assertIsNone(by_id["AUD-202"]["verdict"])

    def test_verdicts_as_directory_returns_empty_and_exit_zero(self) -> None:
        from auto_developer.audit.verdicts import load_latest_verdicts

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git" / "nightly_evidence").mkdir(parents=True, exist_ok=True)
            _write_finding(root, "AUD-301")
            (root / ".dev" / "audit" / "verdicts.jsonl").mkdir(parents=True, exist_ok=True)

            self.assertEqual(load_latest_verdicts(root), {})
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["--work-dir", str(root), "failures", "--json"])
            self.assertEqual(rc, 0)


class TestRPT16StaticAstReadPolicy(unittest.TestCase):
    """learning.py と audit/verdicts.py が read_text_lenient 以外でファイルを読まないことを AST で検証。"""

    def _find_forbidden_reads(
        self,
        path: Path,
        *,
        allow_append_open_in_func: str | None = None,
    ) -> list[str]:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        violations: list[str] = []

        # Track parent function name for each node
        parent_func: dict[int, str | None] = {}

        def _visit(node: ast.AST, current_func: str | None) -> None:
            parent_func[id(node)] = current_func
            next_func = node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else current_func
            for child in ast.iter_child_nodes(node):
                _visit(child, next_func)

        _visit(tree, None)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "open":
                violations.append(f"line {node.lineno}: builtin open()")
            elif isinstance(func, ast.Attribute) and func.attr in {"read_text", "read_bytes", "open"}:
                if (
                    func.attr == "open"
                    and allow_append_open_in_func is not None
                    and parent_func.get(id(node)) == allow_append_open_in_func
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == "a"
                ):
                    continue
                violations.append(f"line {node.lineno}: .{func.attr}()")

        return violations

    def test_learning_uses_only_read_text_lenient(self) -> None:
        learning_path = _SRC_DIR / "auto_developer" / "learning.py"
        violations = self._find_forbidden_reads(learning_path)
        self.assertEqual(violations, [], f"Forbidden file reads in learning.py: {violations}")
        self.assertIn("read_text_lenient", learning_path.read_text(encoding="utf-8"))

    def test_verdicts_uses_only_read_text_lenient_for_reading(self) -> None:
        verdicts_path = _SRC_DIR / "auto_developer" / "audit" / "verdicts.py"
        violations = self._find_forbidden_reads(
            verdicts_path,
            allow_append_open_in_func="record_audit_verdict",
        )
        self.assertEqual(violations, [], f"Forbidden file reads in verdicts.py: {violations}")
        self.assertIn("read_text_lenient", verdicts_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
