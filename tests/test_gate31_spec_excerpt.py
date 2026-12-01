from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ORCH = Path(__file__).resolve().parent.parent / "scripts" / "nightly_orchestrator.py"

SPEC_WITH_5_1_AND_6 = (
    "# SPEC\n\n"
    "## 4. 既定\n"
    "- [x] OLD-1: done\n\n"
    "## 5. 対象\n"
    "### 5.0 準備\n"
    "- [x] PREP-1: prep\n\n"
    "### 5.1 Phase 95 — 対象節\n"
    "- [ ] **GATE-31**: 要件1\n"
    "- [ ] **GATE-32**: 要件2\n\n"
    "## 6. スコープ外\n"
    "- その他\n\n"
    "## 7. 付録\n"
    "- 末尾\n"
)

EXPECTED_EXCERPT_5_1_TO_6 = (
    "### 5.1 Phase 95 — 対象節\n"
    "- [ ] **GATE-31**: 要件1\n"
    "- [ ] **GATE-32**: 要件2\n\n"
    "## 6. スコープ外\n"
)

SPEC_WITHOUT_5_1 = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "- [ ] **APP-1**: `ok()` は True を返す。\n"
    "## 6. スコープ外\n"
    "- なし\n"
)

SPEC_WITHOUT_6 = (
    "# SPEC\n\n"
    "## 4. 既定\n"
    "- [x] OLD-1: done\n\n"
    "### 5.1 Phase 95 — 対象節\n"
    "- [ ] **GATE-31**: 要件1\n"
    "- 末尾まで\n"
)

EXPECTED_EXCERPT_5_1_TO_EOF = (
    "### 5.1 Phase 95 — 対象節\n"
    "- [ ] **GATE-31**: 要件1\n"
    "- 末尾まで\n"
)


class TestGate31SpecExcerpt(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.io = self.base / "checker_io"
        self.io.mkdir()
        for cmd in (
            ["git", "init", "-b", "main"],
            ["git", "config", "user.name", "Tester"],
            ["git", "config", "user.email", "tester@example.com"],
        ):
            subprocess.run(cmd, cwd=self.repo, check=True, capture_output=True)
        self.plan = self.repo / "PLAN.md"
        self.plan.write_text("# PLAN\n\n## ステップ\n- [ ] 1. テストタスク\n", encoding="utf-8")
        (self.repo / "SPEC.md").write_text(SPEC_WITH_5_1_AND_6, encoding="utf-8")
        self.verify = self.repo / "verify.sh"
        self.verify.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        self.verify.chmod(0o755)
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=self.repo, check=True, capture_output=True)
        self.checkpoint = self._head(self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _head(self, cwd: Path) -> str:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True
        ).stdout.strip()

    def _orch(self, *args: str, cwd: Path | None = None, plan_path: Path | None = None) -> subprocess.CompletedProcess[str]:
        target_cwd = cwd or self.repo
        target_plan = plan_path or (target_cwd / "PLAN.md")
        return subprocess.run(
            [sys.executable, str(ORCH), "--plan", str(target_plan), *args],
            cwd=target_cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def _verify_ok(self, cwd: Path | None = None, checkpoint: str | None = None, plan_path: Path | None = None) -> None:
        target_cwd = cwd or self.repo
        res = self._orch(
            "--verify-script",
            str(target_cwd / "verify.sh"),
            "verify-step",
            "--checkpoint",
            checkpoint or self.checkpoint,
            "--task-id",
            "1",
            cwd=target_cwd,
            plan_path=plan_path,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_review_input_writes_spec_excerpt_5_1_to_6(self) -> None:
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        excerpt_file = self.io / "spec_excerpt.md"
        self.assertTrue(excerpt_file.is_file(), "review-input must write spec_excerpt.md")
        self.assertEqual(excerpt_file.read_text(encoding="utf-8"), EXPECTED_EXCERPT_5_1_TO_6)

    def test_review_input_writes_full_spec_when_5_1_missing(self) -> None:
        (self.repo / "SPEC.md").write_text(SPEC_WITHOUT_5_1, encoding="utf-8")
        subprocess.run(["git", "add", "SPEC.md"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "spec without 5.1"], cwd=self.repo, check=True, capture_output=True)
        self.checkpoint = self._head(self.repo)
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()

        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        excerpt_file = self.io / "spec_excerpt.md"
        self.assertTrue(excerpt_file.is_file())
        self.assertEqual(excerpt_file.read_text(encoding="utf-8"), SPEC_WITHOUT_5_1)

    def test_review_input_writes_5_1_to_eof_when_6_missing(self) -> None:
        (self.repo / "SPEC.md").write_text(SPEC_WITHOUT_6, encoding="utf-8")
        subprocess.run(["git", "add", "SPEC.md"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "spec without 6"], cwd=self.repo, check=True, capture_output=True)
        self.checkpoint = self._head(self.repo)
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()

        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        excerpt_file = self.io / "spec_excerpt.md"
        self.assertTrue(excerpt_file.is_file())
        self.assertEqual(excerpt_file.read_text(encoding="utf-8"), EXPECTED_EXCERPT_5_1_TO_EOF)

    def test_review_input_in_team_worktree_uses_worktree_spec(self) -> None:
        plans_dir = self.repo / "plans"
        plans_dir.mkdir()
        team_plan = plans_dir / "alpha.md"
        team_plan.write_text("# Team Alpha\n- [ ] 1. alpha task\n", encoding="utf-8")
        teams_cfg = {
            "version": 1,
            "project": "test",
            "teams": [
                {
                    "id": "alpha",
                    "plan": "plans/alpha.md",
                    "owns": ["src/alpha/**"],
                }
            ]
        }
        (self.repo / "teams.json").write_text(json.dumps(teams_cfg, indent=2), encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", "add teams"], cwd=self.repo, check=True, capture_output=True)

        prep = self._orch("teams", "prepare", "--json")
        self.assertEqual(prep.returncode, 0, prep.stderr)
        prep_data = json.loads(prep.stdout)
        wt_path = Path(prep_data["teams"][0]["worktree_path"])
        wt_plan = wt_path / "plans" / "alpha.md"
        wt_ckpt = self._head(wt_path)

        (wt_path / "src" / "alpha").mkdir(parents=True, exist_ok=True)
        (wt_path / "src" / "alpha" / "mod.py").write_text("val = 1\n", encoding="utf-8")
        self._verify_ok(cwd=wt_path, checkpoint=wt_ckpt, plan_path=wt_plan)

        wt_io = self.base / "wt_io"
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(wt_io), cwd=wt_path, plan_path=wt_plan)
        self.assertEqual(res.returncode, 0, res.stderr)
        excerpt_file = wt_io / "spec_excerpt.md"
        self.assertTrue(excerpt_file.is_file())
        self.assertEqual(excerpt_file.read_text(encoding="utf-8"), EXPECTED_EXCERPT_5_1_TO_6)

    def test_record_review_rejects_partial_5_1_and_accepts_excerpt_or_full_ignoring_whitespace(self) -> None:
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        self.assertEqual(self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io)).returncode, 0)
        diff_file = self.io / "diff.patch"
        out = self.io / "approve.txt"
        out.write_text("Looks good.\nDECISION: APPROVE\n", encoding="utf-8")

        # Partial subset of ### 5.1 (1 line) must be rejected with exit 4 and mention spec_excerpt.md
        partial_spec = self.io / "partial_spec.md"
        partial_spec.write_text("- [ ] **GATE-31**: 要件1\n", encoding="utf-8")
        res_partial = self._orch(
            "record-review",
            "--task-id",
            "1",
            "--checker-output",
            str(out),
            "--diff-file",
            str(diff_file),
            "--spec-file",
            str(partial_spec),
            "--maker-model",
            "gemini-3.8-flash",
            "--checker-model",
            "claude-opus-5-5-medium",
        )
        self.assertEqual(res_partial.returncode, 4, res_partial.stderr)
        self.assertTrue(
            res_partial.stderr.startswith("CHECKER_POLICY_VIOLATION:"),
            f"Unexpected stderr: {res_partial.stderr!r}",
        )
        self.assertIn("spec_excerpt.md", res_partial.stderr)

        # Stripped excerpt is accepted
        stripped_excerpt = self.io / "stripped_excerpt.md"
        stripped_excerpt.write_text("\n  " + EXPECTED_EXCERPT_5_1_TO_6.strip() + "  \n", encoding="utf-8")
        res_excerpt = self._orch(
            "record-review",
            "--task-id",
            "1",
            "--checker-output",
            str(out),
            "--diff-file",
            str(diff_file),
            "--spec-file",
            str(stripped_excerpt),
            "--maker-model",
            "gemini-3.8-flash",
            "--checker-model",
            "claude-opus-5-5-medium",
        )
        self.assertEqual(res_excerpt.returncode, 0, res_excerpt.stderr)

        # Re-verify so we can test full SPEC.md (stripped)
        self._verify_ok()
        self.assertEqual(self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io)).returncode, 0)
        stripped_full = self.io / "stripped_full.md"
        stripped_full.write_text(SPEC_WITH_5_1_AND_6.strip(), encoding="utf-8")
        res_full = self._orch(
            "record-review",
            "--task-id",
            "1",
            "--checker-output",
            str(out),
            "--diff-file",
            str(diff_file),
            "--spec-file",
            str(stripped_full),
            "--maker-model",
            "gemini-3.8-flash",
            "--checker-model",
            "claude-opus-5-5-medium",
        )
        self.assertEqual(res_full.returncode, 0, res_full.stderr)


if __name__ == "__main__":
    unittest.main()
