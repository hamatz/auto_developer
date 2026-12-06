from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ORCH = Path(__file__).resolve().parent.parent / "scripts" / "nightly_orchestrator.py"

SPEC_JP_INVARIANTS = (
    "# SPEC\n\n"
    "## 3. 不変条件\n"
    "- INV-1: 破壊的操作をしない。\n"
    "### 3.1 補足不変条件\n"
    "- INV-2: 小見出しで切れない。\n\n"
    "## 4. 既定\n"
    "- [x] OLD-1: done\n\n"
    "### 5.1 Phase 107 — 対象節\n"
    "- [ ] **GATE-38**: 要件1\n\n"
    "## 6. スコープ外\n"
    "- その他\n"
)

EXPECTED_JP_INVARIANTS = (
    "## 3. 不変条件\n"
    "- INV-1: 破壊的操作をしない。\n"
    "### 3.1 補足不変条件\n"
    "- INV-2: 小見出しで切れない。\n\n"
)

SPEC_EN_INVARIANTS_TO_EOF = (
    "# SPEC\n\n"
    "## 2. Requirements\n"
    "- [ ] **APP-1**: ok\n\n"
    "## 3. System INVARIANTS\n"
    "- INV-1: keep pure\n"
    "### Details\n"
    "- detail line\n"
)

EXPECTED_EN_INVARIANTS_TO_EOF = (
    "## 3. System INVARIANTS\n"
    "- INV-1: keep pure\n"
    "### Details\n"
    "- detail line\n"
)

SPEC_WITHOUT_INVARIANTS = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "### 不変条件の補足\n"
    "- H3見出しは対象外\n\n"
    "### 5.1 Phase 107 — 対象節\n"
    "- [ ] **GATE-38**: 要件1\n\n"
    "## 6. スコープ外\n"
    "- なし\n"
)

SPEC_NO_5_1_WITH_INVARIANTS = (
    "# SPEC\n\n"
    "## 2. 要件\n"
    "- [ ] **APP-1**: `ok()` は True を返す。\n\n"
    "## 3. 厳格な不変条件 (System Invariants)\n"
    "- INV-1: 常に安全\n\n"
    "## 4. その他\n"
    "- note\n"
)

EXPECTED_MIXED_INVARIANTS = (
    "## 3. 厳格な不変条件 (System Invariants)\n"
    "- INV-1: 常に安全\n\n"
)


class TestGate38InvariantsExcerpt(unittest.TestCase):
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
        (self.repo / "SPEC.md").write_text(SPEC_JP_INVARIANTS, encoding="utf-8")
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

    def _orch(
        self, *args: str, cwd: Path | None = None, plan_path: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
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

    def _verify_ok(
        self, cwd: Path | None = None, checkpoint: str | None = None, plan_path: Path | None = None
    ) -> None:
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

    def _commit_spec(self, content: str, msg: str) -> None:
        (self.repo / "SPEC.md").write_text(content, encoding="utf-8")
        subprocess.run(["git", "add", "SPEC.md"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=self.repo, check=True, capture_output=True)
        self.checkpoint = self._head(self.repo)

    def test_review_input_writes_jp_invariants_and_keeps_h3(self) -> None:
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        inv_file = self.io / "invariants.md"
        self.assertTrue(inv_file.is_file(), "review-input must write invariants.md")
        self.assertEqual(inv_file.read_text(encoding="utf-8"), EXPECTED_JP_INVARIANTS)

    def test_review_input_writes_en_invariants_case_insensitive_to_eof(self) -> None:
        self._commit_spec(SPEC_EN_INVARIANTS_TO_EOF, "en invariants to eof")
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        inv_file = self.io / "invariants.md"
        self.assertTrue(inv_file.is_file())
        self.assertEqual(inv_file.read_text(encoding="utf-8"), EXPECTED_EN_INVARIANTS_TO_EOF)

    def test_review_input_omits_and_removes_stale_invariants_when_missing(self) -> None:
        stale = self.io / "invariants.md"
        stale.write_text("stale content\n", encoding="utf-8")
        self._commit_spec(SPEC_WITHOUT_INVARIANTS, "spec without invariants")
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(stale.exists(), "invariants.md must not exist when SPEC has no invariants section")

    def test_review_input_writes_invariants_even_when_5_1_missing(self) -> None:
        self._commit_spec(SPEC_NO_5_1_WITH_INVARIANTS, "no 5.1 with invariants")
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((self.io / "spec_excerpt.md").read_text(encoding="utf-8"), SPEC_NO_5_1_WITH_INVARIANTS)
        inv_file = self.io / "invariants.md"
        self.assertTrue(inv_file.is_file())
        self.assertEqual(inv_file.read_text(encoding="utf-8"), EXPECTED_MIXED_INVARIANTS)

    def test_review_input_in_team_worktree_uses_worktree_spec_for_invariants(self) -> None:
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
            ],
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
        inv_file = wt_io / "invariants.md"
        self.assertTrue(inv_file.is_file())
        self.assertEqual(inv_file.read_text(encoding="utf-8"), EXPECTED_JP_INVARIANTS)

    def test_record_review_with_spec_excerpt_still_works_when_invariants_present(self) -> None:
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        self._verify_ok()
        res = self._orch("review-input", "--task-id", "1", "--out-dir", str(self.io))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.io / "invariants.md").is_file())
        out = self.io / "approve.txt"
        out.write_text("Looks good.\nDECISION: APPROVE\n", encoding="utf-8")
        rec = self._orch(
            "record-review",
            "--task-id",
            "1",
            "--checker-output",
            str(out),
            "--diff-file",
            str(self.io / "diff.patch"),
            "--spec-file",
            str(self.io / "spec_excerpt.md"),
            "--maker-model",
            "gemini-3.8-flash",
            "--checker-model",
            "claude-opus-5-5-medium",
        )
        self.assertEqual(rec.returncode, 0, rec.stderr)


if __name__ == "__main__":
    unittest.main()
