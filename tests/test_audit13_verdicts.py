"""AUDIT-13: auto-dev audit-verdict CLI と audit/verdicts.py の受入・単体テスト。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from auto_developer.audit import AuditFinding
from auto_developer.audit.verdicts import load_latest_verdicts, record_audit_verdict
from auto_developer.audit_store import AuditStore
from auto_developer.cli import main


def _seed_finding(repo_dir: Path, finding_id: str = "AUD-1001") -> tuple[Path, Path]:
    store = AuditStore(repo_dir=repo_dir)
    finding = AuditFinding(
        finding_id=finding_id,
        severity="P1",
        spec_reference="AUDIT-13",
        location="src/auto_developer/cli.py:1",
        description="Sample finding for verdict test",
        reproduction_test_code="def test_repro():\n    assert False\n",
    )
    return store.save_finding(finding)


class TestAudit13Verdicts(unittest.TestCase):
    """AUDIT-13: 監査指摘への人間判定の記録と読み込みを検証する。"""

    def test_cli_records_verdict_and_does_not_touch_audit_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            finding_json_path, repro_py_path = _seed_finding(repo_dir, "AUD-1001")
            before_json = finding_json_path.read_text(encoding="utf-8")
            before_py = repro_py_path.read_text(encoding="utf-8")

            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "audit-verdict",
                        "AUD-1001",
                        "--verdict",
                        "real",
                        "--fixed-in",
                        "Phase 98 RPT-13",
                        "--note",
                        "Confirmed issue",
                    ]
                )

            self.assertEqual(rc, 0, f"stderr={stderr.getvalue()}")
            self.assertEqual(stderr.getvalue(), "")

            out_line = stdout.getvalue().strip()
            record = json.loads(out_line)
            self.assertEqual(record["finding_id"], "AUD-1001")
            self.assertEqual(record["verdict"], "real")
            self.assertEqual(record["fixed_in"], "Phase 98 RPT-13")
            self.assertEqual(record["note"], "Confirmed issue")

            parsed_dt = datetime.fromisoformat(record["recorded_at"])
            self.assertEqual(parsed_dt.utcoffset(), timezone.utc.utcoffset(parsed_dt))

            verdicts_path = repo_dir / ".dev" / "audit" / "verdicts.jsonl"
            self.assertTrue(verdicts_path.is_file())
            lines = verdicts_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0]), record)

            # AuditStore の不変ファイルは一切変更されないこと
            self.assertEqual(finding_json_path.read_text(encoding="utf-8"), before_json)
            self.assertEqual(repro_py_path.read_text(encoding="utf-8"), before_py)

    def test_cli_optional_fields_default_to_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            _seed_finding(repo_dir, "AUD-1002")

            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "audit-verdict",
                        "AUD-1002",
                        "--verdict",
                        "false_positive",
                    ]
                )

            self.assertEqual(rc, 0, f"stderr={stderr.getvalue()}")
            record = json.loads(stdout.getvalue().strip())
            self.assertEqual(record["finding_id"], "AUD-1002")
            self.assertEqual(record["verdict"], "false_positive")
            self.assertIsNone(record["fixed_in"])
            self.assertIsNone(record["note"])

    def test_cli_missing_finding_returns_1_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "audit-verdict",
                        "AUD-9999",
                        "--verdict",
                        "real",
                    ]
                )

            self.assertEqual(rc, 1)
            self.assertEqual(stdout.getvalue(), "")
            self.assertTrue(stderr.getvalue().strip())
            self.assertFalse((repo_dir / ".dev" / "audit" / "verdicts.jsonl").exists())

    def test_cli_invalid_verdict_is_rejected_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            _seed_finding(repo_dir, "AUD-1003")

            stderr = io.StringIO()
            with redirect_stderr(stderr), self.assertRaises(SystemExit) as ctx:
                main(
                    [
                        "--work-dir",
                        str(repo_dir),
                        "audit-verdict",
                        "AUD-1003",
                        "--verdict",
                        "wontfix",
                    ]
                )

            self.assertNotEqual(ctx.exception.code, 0)
            self.assertFalse((repo_dir / ".dev" / "audit" / "verdicts.jsonl").exists())

    def test_multiple_verdicts_append_and_load_latest_returns_last(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            _seed_finding(repo_dir, "AUD-1004")
            _seed_finding(repo_dir, "AUD-1005")

            self.assertEqual(load_latest_verdicts(repo_dir), {})

            record_audit_verdict(repo_dir, "AUD-1004", "false_positive", note="initial")
            record_audit_verdict(
                repo_dir,
                "AUD-1004",
                "real",
                fixed_in="Phase 99",
                note="reclassified",
            )
            record_audit_verdict(repo_dir, "AUD-1005", "false_positive")

            verdicts_path = repo_dir / ".dev" / "audit" / "verdicts.jsonl"
            lines = verdicts_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)

            latest = load_latest_verdicts(repo_dir)
            self.assertEqual(set(latest.keys()), {"AUD-1004", "AUD-1005"})
            self.assertEqual(latest["AUD-1004"]["verdict"], "real")
            self.assertEqual(latest["AUD-1004"]["fixed_in"], "Phase 99")
            self.assertEqual(latest["AUD-1004"]["note"], "reclassified")
            self.assertEqual(latest["AUD-1005"]["verdict"], "false_positive")

    def test_invalid_finding_id_and_verdict_rejected_by_library(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            _seed_finding(repo_dir, "AUD-1006")

            with self.assertRaises(ValueError):
                record_audit_verdict(repo_dir, "../AUD-1006", "real")

            with self.assertRaises(ValueError):
                record_audit_verdict(repo_dir, "AUD-1006", "unknown")

            self.assertFalse((repo_dir / ".dev" / "audit" / "verdicts.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
