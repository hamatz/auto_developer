from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = str(REPO_ROOT / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}:{existing_pp}" if existing_pp else SRC_DIR
    return env


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )


def _run_cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(repo), *args],
        cwd=repo,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _init_repo(repo: Path) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "TestUser")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / ".gitignore").write_text(
        ".dev/\nlogs/\nNIGHTLY_REPORT.md\n__pycache__/\n*.py[cod]\n",
        encoding="utf-8",
    )
    (repo / "SPEC.md").write_text("# SPEC\n\n## Requirement\nImplement feature X.\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(
        "# PLAN\n\n## 現在の目標\nPhase 84\n\n## ステップ\n- [ ] 1. Implement feature X\n",
        encoding="utf-8",
    )
    scripts_dir = repo / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    verify_sh = scripts_dir / "verify_local.sh"
    verify_sh.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_sh.chmod(0o755)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _prepare_verified_review_inputs(repo: Path, checkpoint: str, task_id: str = "1") -> tuple[Path, Path, Path]:
    (repo / "feature.py").write_text("VALUE = 42\n", encoding="utf-8")
    v_res = _run_cli(repo, "verify-step", "--checkpoint", checkpoint, "--task-id", task_id)
    assert v_res.returncode == 0, f"verify-step failed: {v_res.stderr}"

    review_dir = repo / ".dev" / "review_tmp"
    ri_res = _run_cli(repo, "review-input", "--task-id", task_id, "--out-dir", str(review_dir))
    assert ri_res.returncode == 0, f"review-input failed: {ri_res.stderr}"

    spec_file = review_dir / "spec_excerpt.md"
    spec_file.write_text("Implement feature X.\n", encoding="utf-8")

    out_file = review_dir / "checker_output.txt"
    out_file.write_text("All requirements satisfied.\nDECISION: APPROVE\n", encoding="utf-8")
    return out_file, review_dir / "diff.patch", spec_file


class TestTeam34MakerDelegates(unittest.TestCase):
    """TEAM-34: --maker-delegate-model の申告・独立性検査・照合・記録。"""

    def test_same_family_delegate_rejected_at_commit_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)
            out_file, diff_file, spec_file = _prepare_verified_review_inputs(repo, checkpoint)

            rr = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(diff_file),
                "--spec-file",
                str(spec_file),
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "claude-sonnet-5-5",
                "--reason",
                "ok",
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)

            review_json = json.loads(
                (repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                review_json.get("maker_delegates"),
                [{"model": "claude-sonnet-5-5", "family": "claude", "family_source": "inferred"}],
            )

            plan_before = (repo / "PLAN.md").read_text(encoding="utf-8")
            cs = _run_cli(
                repo,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                checkpoint,
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "claude-sonnet-5-5",
                "--checker-reason",
                "ok",
            )
            self.assertEqual(cs.returncode, 4, f"stdout={cs.stdout}\nstderr={cs.stderr}")
            self.assertIn("CHECKER_POLICY_VIOLATION:", cs.stderr)
            self.assertIn("claude-sonnet-5-5", cs.stderr)
            self.assertTrue((repo / ".git" / "nightly_evidence" / "task_1.json").exists())
            self.assertEqual(_git(repo, "rev-parse", "HEAD").stdout.strip(), checkpoint)
            self.assertEqual((repo / "PLAN.md").read_text(encoding="utf-8"), plan_before)

    def test_unknown_family_delegate_rejected_at_commit_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)
            out_file, diff_file, spec_file = _prepare_verified_review_inputs(repo, checkpoint)

            rr = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(diff_file),
                "--spec-file",
                str(spec_file),
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "my-unknown-delegate",
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)

            cs = _run_cli(
                repo,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                checkpoint,
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "my-unknown-delegate",
            )
            self.assertEqual(cs.returncode, 4, cs.stderr)
            self.assertIn("CHECKER_POLICY_VIOLATION:", cs.stderr)
            self.assertIn("my-unknown-delegate", cs.stderr)
            self.assertTrue((repo / ".git" / "nightly_evidence" / "task_1.json").exists())

    def test_invalid_explicit_delegate_family_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)
            out_file, diff_file, spec_file = _prepare_verified_review_inputs(repo, checkpoint)

            for bad_spec in ("my-local=", "my-local=  ", "my-local=unknown", "gemini-3.8-flash=claude", "=llama"):
                with self.subTest(bad_spec=bad_spec):
                    rr = _run_cli(
                        repo,
                        "record-review",
                        "--task-id",
                        "1",
                        "--checker-output",
                        str(out_file),
                        "--diff-file",
                        str(diff_file),
                        "--spec-file",
                        str(spec_file),
                        "--maker-model",
                        "gemini-3.8-flash",
                        "--checker-model",
                        "claude-opus-5.5",
                        "--maker-delegate-model",
                        bad_spec,
                    )
                    self.assertEqual(rr.returncode, 2, f"record-review bad_spec={bad_spec}: {rr.stderr}")

                    cs = _run_cli(
                        repo,
                        "commit-step",
                        "--task-id",
                        "1",
                        "--checkpoint",
                        checkpoint,
                        "--maker-model",
                        "gemini-3.8-flash",
                        "--checker-model",
                        "claude-opus-5.5",
                        "--maker-delegate-model",
                        bad_spec,
                    )
                    self.assertEqual(cs.returncode, 2, f"commit-step bad_spec={bad_spec}: {cs.stderr}")

    def test_order_independent_match_explicit_family_and_evidence_recording(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)
            out_file, diff_file, spec_file = _prepare_verified_review_inputs(repo, checkpoint)

            rr = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(diff_file),
                "--spec-file",
                str(spec_file),
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "gpt-4o",
                "--maker-delegate-model",
                "my-local-helper=llama",
                "--reason",
                "verified",
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)

            # 委任先が一致しない場合は exit 4
            cs_mismatch = _run_cli(
                repo,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                checkpoint,
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "gpt-4o",
            )
            self.assertEqual(cs_mismatch.returncode, 4, cs_mismatch.stderr)
            self.assertIn("CHECKER_POLICY_VIOLATION:", cs_mismatch.stderr)
            self.assertTrue((repo / ".git" / "nightly_evidence" / "task_1.json").exists())

            # 順序が逆でも一致すればコミット成功
            cs_ok = _run_cli(
                repo,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                checkpoint,
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
                "--maker-delegate-model",
                "my-local-helper=llama",
                "--maker-delegate-model",
                "gpt-4o",
                "--checker-reason",
                "verified",
            )
            self.assertEqual(cs_ok.returncode, 0, cs_ok.stderr)

            rec = json.loads(
                (repo / ".git" / "nightly_evidence" / "records" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                rec["checker"].get("maker_delegates"),
                [
                    {"model": "my-local-helper", "family": "llama", "family_source": "explicit"},
                    {"model": "gpt-4o", "family": "openai", "family_source": "inferred"},
                ],
            )

    def test_no_delegates_omits_maker_delegates_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = _init_repo(repo)
            out_file, diff_file, spec_file = _prepare_verified_review_inputs(repo, checkpoint)

            rr = _run_cli(
                repo,
                "record-review",
                "--task-id",
                "1",
                "--checker-output",
                str(out_file),
                "--diff-file",
                str(diff_file),
                "--spec-file",
                str(spec_file),
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
            )
            self.assertEqual(rr.returncode, 0, rr.stderr)
            review_json = json.loads(
                (repo / ".git" / "nightly_evidence" / "reviews" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("maker_delegates", review_json)

            cs = _run_cli(
                repo,
                "commit-step",
                "--task-id",
                "1",
                "--checkpoint",
                checkpoint,
                "--maker-model",
                "gemini-3.8-flash",
                "--checker-model",
                "claude-opus-5.5",
            )
            self.assertEqual(cs.returncode, 0, cs.stderr)
            rec = json.loads(
                (repo / ".git" / "nightly_evidence" / "records" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertNotIn("maker_delegates", rec["checker"])

    def test_nightly_run_skill_documents_delegate_model_rule(self) -> None:
        skill_text = (REPO_ROOT / "skills" / "nightly-run" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("--maker-delegate-model", skill_text)


if __name__ == "__main__":
    unittest.main()
