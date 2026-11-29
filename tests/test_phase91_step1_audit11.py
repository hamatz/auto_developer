from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from auto_developer.audit import AuditConfig, IndependentAuditRunner
from auto_developer.orchestrator import NightlyOrchestrator


class TestPhase91Step1Audit11(unittest.TestCase):
    """AUDIT-11: 独立監査の依頼に範囲外のファイルパス一覧を渡し、記録に数を残す。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo_dir = Path(self.tmp.name)
        subprocess.run(["git", "init", "-b", "main"], cwd=self.repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test Runner"], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.repo_dir, check=True)

        (self.repo_dir / "SPEC.md").write_text("# Spec\nInitial spec\n", encoding="utf-8")
        (self.repo_dir / "PLAN.md").write_text("# Plan\n- [x] 1. Done\n", encoding="utf-8")
        (self.repo_dir / "src").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "src" / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "baseline"], cwd=self.repo_dir, check=True, capture_output=True)
        self.baseline_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo_dir, capture_output=True, text=True, check=True
        ).stdout.strip()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _commit_all(self, msg: str) -> str:
        subprocess.run(["git", "add", "."], cwd=self.repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", msg], cwd=self.repo_dir, check=True, capture_output=True)
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo_dir, capture_output=True, text=True, check=True
        ).stdout.strip()

    def _make_auditor_script(self, script_path: Path, prompts_dir: Path) -> str:
        prompts_dir.mkdir(parents=True, exist_ok=True)
        script_path.write_text(
            "import json, pathlib, sys\n"
            "prompt = sys.stdin.read()\n"
            f"pdir = pathlib.Path({str(prompts_dir)!r})\n"
            "idx = len(list(pdir.glob('prompt_*.txt'))) + 1\n"
            "(pdir / f'prompt_{idx}.txt').write_text(prompt, encoding='utf-8')\n"
            "print(json.dumps({'mode': 'LIVE', 'status': 'COMPLETED', 'stop_reason': 'end_turn', "
            "'provider_request_id': f'msg_{idx}', 'usage': {'input_tokens': 100, 'output_tokens': 20}, 'findings': []}))\n",
            encoding="utf-8",
        )
        return f"{sys.executable} {script_path}"

    def _read_audit_stage(self) -> dict[str, object]:
        audit_stage_file = self.repo_dir / ".git" / "nightly_evidence" / "records" / "audit_stage.json"
        if not audit_stage_file.exists():
            audit_stage_file = self.repo_dir / ".dev" / "evidence" / "records" / "audit_stage.json"
        self.assertTrue(audit_stage_file.exists(), "audit_stage.json should exist")
        return json.loads(audit_stage_file.read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def test_out_of_scope_changes_included_in_prompt_and_count_recorded(self) -> None:
        """範囲外のファイル変更がある場合、見出しとパス一覧が --- GIT DIFF --- の前に置かれ、数が記録されること。"""
        (self.repo_dir / "src" / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
        (self.repo_dir / "tests").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "tests" / "test_app.py").write_text("def test_sub():\n    assert True\n", encoding="utf-8")
        (self.repo_dir / "docs").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
        target_sha = self._commit_all("change src and out-of-scope files")

        prompts_dir = self.repo_dir / "prompts_single"
        cmd = self._make_auditor_script(self.repo_dir / "auditor_single.py", prompts_dir)
        config = AuditConfig(
            maker_model="gemini-4-hydrogen-medium",
            auditor_model="claude-opus-5-5",
            baseline_commit=self.baseline_sha,
        )
        runner = IndependentAuditRunner(
            auditor_cmd_template=cmd,
            model_name="claude-opus-5-5",
            maker_model="gemini-4-hydrogen-medium",
            config=config,
            baseline_commit=self.baseline_sha,
        )
        orch = NightlyOrchestrator(
            repo_dir=self.repo_dir,
            enable_audit_stage=True,
            auditor_runner=runner,
            maker_model="gemini-4-hydrogen-medium",
        )
        res = orch.run_audit_stage(baseline_commit=self.baseline_sha, target_commit=target_sha)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertEqual(res["out_of_scope_files_count"], 2)

        prompts = [p.read_text(encoding="utf-8") for p in sorted(prompts_dir.glob("prompt_*.txt"))]
        self.assertEqual(len(prompts), 1)
        prompt_text = prompts[0]

        self.assertIn("--- OUT-OF-SCOPE CHANGES ---", prompt_text)
        self.assertIn("--- GIT DIFF ---", prompt_text)
        self.assertLess(
            prompt_text.index("--- OUT-OF-SCOPE CHANGES ---"),
            prompt_text.index("--- GIT DIFF ---"),
        )
        oos_section = prompt_text[
            prompt_text.index("--- OUT-OF-SCOPE CHANGES ---") : prompt_text.index("--- GIT DIFF ---")
        ]
        self.assertIn("tests/test_app.py", oos_section)
        self.assertIn("docs/guide.md", oos_section)
        self.assertNotIn("diff --git a/tests/test_app.py", prompt_text)
        self.assertNotIn("diff --git a/docs/guide.md", prompt_text)

        meta = runner.last_run_metadata or {}
        self.assertEqual(meta.get("out_of_scope_files_count"), 2)
        saved = self._read_audit_stage()
        self.assertEqual(saved.get("out_of_scope_files_count"), 2)

    def test_no_out_of_scope_changes_omits_heading_and_records_zero(self) -> None:
        """範囲外の変更がない場合、見出しを置かず、out_of_scope_files_count は 0 になること。"""
        (self.repo_dir / "src" / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a * b\n", encoding="utf-8")
        target_sha = self._commit_all("change src only")

        prompts_dir = self.repo_dir / "prompts_none"
        cmd = self._make_auditor_script(self.repo_dir / "auditor_none.py", prompts_dir)
        config = AuditConfig(
            maker_model="gemini-4-hydrogen-medium",
            auditor_model="claude-opus-5-5",
            baseline_commit=self.baseline_sha,
        )
        runner = IndependentAuditRunner(
            auditor_cmd_template=cmd,
            model_name="claude-opus-5-5",
            maker_model="gemini-4-hydrogen-medium",
            config=config,
            baseline_commit=self.baseline_sha,
        )
        orch = NightlyOrchestrator(
            repo_dir=self.repo_dir,
            enable_audit_stage=True,
            auditor_runner=runner,
            maker_model="gemini-4-hydrogen-medium",
        )
        res = orch.run_audit_stage(baseline_commit=self.baseline_sha, target_commit=target_sha)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertEqual(res["out_of_scope_files_count"], 0)

        prompts = [p.read_text(encoding="utf-8") for p in sorted(prompts_dir.glob("prompt_*.txt"))]
        self.assertEqual(len(prompts), 1)
        self.assertNotIn("--- OUT-OF-SCOPE CHANGES ---", prompts[0])

        meta = runner.last_run_metadata or {}
        self.assertEqual(meta.get("out_of_scope_files_count"), 0)
        saved = self._read_audit_stage()
        self.assertEqual(saved.get("out_of_scope_files_count"), 0)

    def test_chunked_audit_includes_out_of_scope_changes_in_every_chunk(self) -> None:
        """分割監査（AUDIT-7）のとき、どの組の依頼にも同じ範囲外一覧が置かれること。"""
        (self.repo_dir / "src" / "a.py").write_text("A = '" + ("x" * 180) + "'\n", encoding="utf-8")
        (self.repo_dir / "src" / "b.py").write_text("B = '" + ("y" * 180) + "'\n", encoding="utf-8")
        (self.repo_dir / "tests").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "tests" / "test_extra.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
        (self.repo_dir / "README.md").write_text("# Updated\n", encoding="utf-8")
        target_sha = self._commit_all("change two src files and two out-of-scope files")

        diff_a = subprocess.run(
            ["git", "diff", self.baseline_sha, target_sha, "--", ":(literal)src/a.py"],
            cwd=self.repo_dir,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        max_bytes = len(diff_a.encode("utf-8")) + 10

        prompts_dir = self.repo_dir / "prompts_chunked"
        cmd = self._make_auditor_script(self.repo_dir / "auditor_chunked.py", prompts_dir)
        config = AuditConfig(
            maker_model="gemini-4-hydrogen-medium",
            auditor_model="claude-opus-5-5",
            baseline_commit=self.baseline_sha,
        )
        runner = IndependentAuditRunner(
            auditor_cmd_template=cmd,
            model_name="claude-opus-5-5",
            maker_model="gemini-4-hydrogen-medium",
            config=config,
            baseline_commit=self.baseline_sha,
            audit_max_diff_bytes=max_bytes,
        )
        findings = runner.audit_repository(
            repo_dir=self.repo_dir,
            target_commit=target_sha,
            baseline_commit=self.baseline_sha,
            spec_path=self.repo_dir / "SPEC.md",
        )
        self.assertEqual(findings, [])
        meta = runner.last_run_metadata or {}
        self.assertEqual(meta.get("total_chunks"), 2)
        self.assertEqual(meta.get("out_of_scope_files_count"), 2)

        prompts = [p.read_text(encoding="utf-8") for p in sorted(prompts_dir.glob("prompt_*.txt"))]
        self.assertEqual(len(prompts), 2)
        for prompt_text in prompts:
            self.assertIn("--- OUT-OF-SCOPE CHANGES ---", prompt_text)
            self.assertLess(
                prompt_text.index("--- OUT-OF-SCOPE CHANGES ---"),
                prompt_text.index("--- GIT DIFF ---"),
            )
            oos_section = prompt_text[
                prompt_text.index("--- OUT-OF-SCOPE CHANGES ---") : prompt_text.index("--- GIT DIFF ---")
            ]
            self.assertIn("README.md", oos_section)
            self.assertIn("tests/test_extra.py", oos_section)
            self.assertNotIn("diff --git a/README.md", prompt_text)
            self.assertNotIn("diff --git a/tests/test_extra.py", prompt_text)

    def test_skipped_empty_diff_still_records_out_of_scope_files_count(self) -> None:
        """範囲内が空差分でスキップされた場合も、範囲外の変更数が記録されること。"""
        (self.repo_dir / "tests").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "tests" / "test_only.py").write_text("x = 1\n", encoding="utf-8")
        (self.repo_dir / "docs").mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "docs" / "only.md").write_text("# Doc\n", encoding="utf-8")
        target_sha = self._commit_all("out-of-scope only")

        runner = IndependentAuditRunner(
            auditor_cmd_template="echo 'SHOULD_NOT_RUN' && exit 1",
            model_name="claude-opus-5-5",
            maker_model="gemini-4-hydrogen-medium",
            baseline_commit=self.baseline_sha,
        )
        orch = NightlyOrchestrator(
            repo_dir=self.repo_dir,
            enable_audit_stage=True,
            auditor_runner=runner,
            maker_model="gemini-4-hydrogen-medium",
        )
        res = orch.run_audit_stage(baseline_commit=self.baseline_sha, target_commit=target_sha)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["empty_diff"])
        self.assertEqual(res["out_of_scope_files_count"], 2)

        saved = self._read_audit_stage()
        self.assertEqual(saved.get("out_of_scope_files_count"), 2)

    def test_spec_containing_git_diff_marker_preserves_spec_and_places_oos_before_real_diff(self) -> None:
        """SPEC.md 自体に `--- GIT DIFF ---` が含まれていても、SPEC は壊れず本物の `--- GIT DIFF ---` の直前に置かれること。"""
        spec_with_marker = "# Spec\nRequirement mentions --- GIT DIFF --- literally.\n"
        runner = IndependentAuditRunner(
            auditor_cmd_template="echo '[]'",
            model_name="claude-opus-5-5",
            maker_model="gemini-4-hydrogen-medium",
            baseline_commit=self.baseline_sha,
        )
        prompt = runner.build_audit_prompt(
            spec_content=spec_with_marker,
            git_diff="diff --git a/src/app.py b/src/app.py\n+x = 1\n",
            out_of_scope_files=["tests/test_app.py"],
        )
        self.assertIn(spec_with_marker, prompt)
        spec_end = prompt.index(spec_with_marker) + len(spec_with_marker)
        oos_pos = prompt.index("--- OUT-OF-SCOPE CHANGES ---")
        real_diff_pos = prompt.index("--- GIT DIFF ---", spec_end)
        self.assertGreater(oos_pos, spec_end)
        self.assertLess(oos_pos, real_diff_pos)
        self.assertIn("tests/test_app.py", prompt[oos_pos:real_diff_pos])


if __name__ == "__main__":
    unittest.main()
