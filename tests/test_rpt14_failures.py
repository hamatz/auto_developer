"""RPT-14: auto-dev failures 台帳への監査指摘・判定統合の受入・単体テスト。"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from auto_developer.cli import main
from auto_developer.learning import collect_failures, format_failures_summary


def _make_git_repo_dir(root: Path) -> Path:
    """git コマンドを呼ばずに .git/nightly_evidence 構造を作る。"""
    ev_dir = root / ".git" / "nightly_evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    return ev_dir


def _write_finding(
    root: Path,
    finding_id: str,
    *,
    severity: str = "P2",
    status: str = "REPORTED",
    location: str = "src/mod.py:1",
    spec_reference: str = "RPT-14",
    description: str = "desc",
    target_commit: str | None = None,
) -> None:
    findings_dir = root / ".dev" / "audit" / "findings"
    findings_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "finding_id": finding_id,
        "severity": severity,
        "spec_reference": spec_reference,
        "location": location,
        "description": description,
        "reproduction_test_code": "assert False",
        "status": status,
        "target_commit": target_commit,
    }
    (findings_dir / f"{finding_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )


class TestRPT14AuditInFailuresLedger(unittest.TestCase):
    """RPT-14: audit_stages, audit_findings, counts, recency, summary の仕様テスト。"""

    def test_audit_stages_and_findings_with_verdicts_and_recency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 99: RPT-14\n",
                encoding="utf-8",
            )
            events = [
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "audit_stage",
                        "phase": "Phase 96",
                        "head": "sha96",
                        "status": "SUCCESS",
                        "findings_by_severity": {"P1": 1, "P2": 1},
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 200,
                        "event": "audit_stage",
                        "phase": "Phase 98",
                        "head": "sha98",
                        "status": "SUCCESS",
                        "findings_by_severity": {},
                    }
                ),
            ]
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

            long_desc = "X" * 600
            _write_finding(
                root,
                "AUD-101",
                severity="P1",
                status="RESOLVED",
                location="src/a.py:10",
                spec_reference="RPT-1",
                description=long_desc,
                target_commit="sha96",
            )
            _write_finding(
                root,
                "AUD-102",
                severity="P2",
                status="BACKLOGGED",
                location="src/b.py:20",
                spec_reference="RPT-2",
                description="short desc",
                target_commit="sha96",
            )
            _write_finding(
                root,
                "AUD-103",
                severity="P2",
                status="REPORTED",
                location="src/c.py:30",
                spec_reference="RPT-3",
                description="unmatched commit",
                target_commit="sha-missing",
            )

            verdicts_path = root / ".dev" / "audit" / "verdicts.jsonl"
            verdicts = [
                {
                    "finding_id": "AUD-101",
                    "verdict": "false_positive",
                    "fixed_in": None,
                    "note": "initial guess",
                },
                {
                    "finding_id": "AUD-101",
                    "verdict": "real",
                    "fixed_in": "Phase 97",
                    "note": "confirmed",
                },
                {
                    "finding_id": "AUD-102",
                    "verdict": "false_positive",
                    "fixed_in": None,
                    "note": "noise",
                },
            ]
            verdicts_path.write_text(
                "\n".join(json.dumps(v) for v in verdicts) + "\n",
                encoding="utf-8",
            )

            stdout = io.StringIO()
            with (
                mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")),
                redirect_stdout(stdout),
            ):
                rc = main(["--work-dir", str(root), "failures", "--json"])

            self.assertEqual(rc, 0)
            ledger = json.loads(stdout.getvalue())

            self.assertEqual(
                ledger["audit_stages"],
                [
                    {
                        "phase": "Phase 96",
                        "head": "sha96",
                        "status": "SUCCESS",
                        "findings_by_severity": {"P1": 1, "P2": 1},
                    },
                    {
                        "phase": "Phase 98",
                        "head": "sha98",
                        "status": "SUCCESS",
                        "findings_by_severity": {},
                    },
                ],
            )

            by_id = {item["finding_id"]: item for item in ledger["audit_findings"]}
            self.assertEqual(set(by_id.keys()), {"AUD-101", "AUD-102", "AUD-103"})
            self.assertEqual(
                by_id["AUD-101"],
                {
                    "finding_id": "AUD-101",
                    "severity": "P1",
                    "status": "RESOLVED",
                    "location": "src/a.py:10",
                    "spec_reference": "RPT-1",
                    "description": "X" * 500,
                    "phase": "Phase 96",
                    "verdict": "real",
                    "fixed_in": "Phase 97",
                    "note": "confirmed",
                },
            )
            self.assertEqual(
                by_id["AUD-102"],
                {
                    "finding_id": "AUD-102",
                    "severity": "P2",
                    "status": "BACKLOGGED",
                    "location": "src/b.py:20",
                    "spec_reference": "RPT-2",
                    "description": "short desc",
                    "phase": "Phase 96",
                    "verdict": "false_positive",
                    "fixed_in": None,
                    "note": "noise",
                },
            )
            self.assertEqual(
                by_id["AUD-103"],
                {
                    "finding_id": "AUD-103",
                    "severity": "P2",
                    "status": "REPORTED",
                    "location": "src/c.py:30",
                    "spec_reference": "RPT-3",
                    "description": "unmatched commit",
                    "phase": "unknown",
                    "verdict": None,
                    "fixed_in": None,
                    "note": None,
                },
            )

            self.assertEqual(ledger["counts"]["audit_findings"], 3)
            self.assertEqual(ledger["counts"]["audit_real"], 1)
            self.assertEqual(ledger["counts"]["audit_false_positive"], 1)
            self.assertEqual(ledger["counts"]["audit_unjudged"], 1)
            self.assertEqual(
                ledger["recency"]["audit_finding"],
                {"last_phase": "Phase 96", "phases_since_last": 3},
            )

    def test_phase_filter_scopes_audit_stages_and_findings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (root / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 99: RPT-14\n",
                encoding="utf-8",
            )
            events = [
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "audit_stage",
                        "phase": "Phase 96",
                        "head": "sha96",
                        "status": "SUCCESS",
                        "findings_by_severity": {"P1": 1},
                    }
                ),
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 200,
                        "event": "audit_stage",
                        "phase": "Phase 98",
                        "head": "sha98",
                        "status": "SUCCESS",
                        "findings_by_severity": {},
                    }
                ),
            ]
            (ev_dir / "events.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")
            _write_finding(root, "AUD-101", target_commit="sha96")
            _write_finding(root, "AUD-102", target_commit="sha-other")

            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                p96 = collect_failures(root, phase="96")
                p98 = collect_failures(root, phase="98")

            self.assertEqual(len(p96["audit_stages"]), 1)
            self.assertEqual(p96["audit_stages"][0]["phase"], "Phase 96")
            self.assertEqual([f["finding_id"] for f in p96["audit_findings"]], ["AUD-101"])
            self.assertEqual(p96["counts"]["audit_findings"], 1)
            self.assertEqual(p96["counts"]["audit_unjudged"], 1)
            self.assertEqual(
                p96["recency"]["audit_finding"],
                {"last_phase": "Phase 96", "phases_since_last": 3},
            )

            self.assertEqual(len(p98["audit_stages"]), 1)
            self.assertEqual(p98["audit_stages"][0]["phase"], "Phase 98")
            self.assertEqual(p98["audit_findings"], [])
            self.assertEqual(p98["counts"]["audit_findings"], 0)
            self.assertEqual(
                p98["recency"]["audit_finding"],
                {"last_phase": None, "phases_since_last": None},
            )

    def test_format_failures_summary_includes_audit_section_and_caps_unjudged_at_10(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = _make_git_repo_dir(root)
            (ev_dir / "events.jsonl").write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "ts": 100,
                        "event": "audit_stage",
                        "phase": "Phase 97",
                        "head": "sha97",
                        "status": "SUCCESS",
                        "findings_by_severity": {"P2": 1},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            for i in range(1, 13):
                _write_finding(root, f"AUD-{i:02d}", target_commit="sha97")
            _write_finding(root, "AUD-REAL", target_commit="sha97")
            _write_finding(root, "AUD-FP", target_commit="sha97")
            (root / ".dev" / "audit" / "verdicts.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"finding_id": "AUD-REAL", "verdict": "real", "fixed_in": None, "note": None}),
                        json.dumps({"finding_id": "AUD-FP", "verdict": "false_positive", "fixed_in": None, "note": None}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            ledger = collect_failures(root)
            summary = format_failures_summary(ledger)

            self.assertIn("Audit Findings:", summary)
            self.assertIn("real=1", summary)
            self.assertIn("false_positive=1", summary)
            self.assertIn("unjudged=12", summary)
            self.assertIn("AUD-01 (Phase 97)", summary)
            self.assertIn("AUD-10 (Phase 97)", summary)
            self.assertNotIn("AUD-11", summary)
            self.assertNotIn("AUD-12", summary)

    def test_empty_repo_has_empty_audit_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch("subprocess.run", side_effect=AssertionError("git must not be called")):
                ledger = collect_failures(root)
            self.assertEqual(ledger["audit_stages"], [])
            self.assertEqual(ledger["audit_findings"], [])
            self.assertEqual(ledger["counts"]["audit_findings"], 0)
            self.assertEqual(ledger["counts"]["audit_real"], 0)
            self.assertEqual(ledger["counts"]["audit_false_positive"], 0)
            self.assertEqual(ledger["counts"]["audit_unjudged"], 0)
            self.assertEqual(
                ledger["recency"]["audit_finding"],
                {"last_phase": None, "phases_since_last": None},
            )


if __name__ == "__main__":
    unittest.main()
