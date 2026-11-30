"""DX-17: verify-step が検証の出力を試行ごとに残し、作業ツリーを変えないことを検証する。"""

from __future__ import annotations

import io
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from auto_developer.cli import main as cli_main


def _run_git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout


class TestDx17VerifyLogs(unittest.TestCase):
    """DX-17: 試行ごとの検証ログ保存と作業ツリー非変更。"""

    def _init_repo(self, repo: Path, verify_body: str = "#!/usr/bin/env bash\nexit 0\n") -> str:
        _run_git(repo, "init", "-b", "main")
        _run_git(repo, "config", "user.name", "Test")
        _run_git(repo, "config", "user.email", "test@example.com")
        (repo / "SPEC.md").write_text("# Spec\n", encoding="utf-8")
        (repo / "PLAN.md").write_text("- [ ] 1. dummy task\n", encoding="utf-8")
        (repo / "scripts").mkdir(parents=True, exist_ok=True)
        verify_sh = repo / "scripts" / "verify_local.sh"
        verify_sh.write_text(verify_body, encoding="utf-8")
        verify_sh.chmod(0o755)
        _run_git(repo, "add", "-A")
        _run_git(repo, "commit", "-m", "init")
        return _run_git(repo, "rev-parse", "HEAD").strip()

    def _run_verify_step(
        self,
        repo: Path,
        checkpoint: str,
        task_id: str = "1",
        extra_args: list[str] | None = None,
    ) -> tuple[int, str, str]:
        argv = ["--work-dir", str(repo), "verify-step", "--checkpoint", checkpoint, "--task-id", task_id]
        if extra_args:
            argv.extend(extra_args)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            rc = cli_main(argv)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_two_attempts_preserved_and_git_status_unchanged_without_dev_gitignore(self) -> None:
        """`.dev/` を無視していないリポジトリで2回実行しても1回目が残り、git status が変わらない。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = self._init_repo(
                repo,
                verify_body=(
                    "#!/usr/bin/env bash\n"
                    "if [ -f flag.txt ]; then\n"
                    "  echo 'attempt two stdout'\n"
                    "  echo 'attempt two stderr' >&2\n"
                    "  exit 0\n"
                    "fi\n"
                    "echo 'attempt one stdout'\n"
                    "echo 'attempt one stderr' >&2\n"
                    "exit 1\n"
                ),
            )
            # .gitignore は作らない（.dev/ は無視されていない）
            status_before = _run_git(repo, "status", "--porcelain")

            rc1, stdout1, stderr1 = self._run_verify_step(repo, checkpoint, "1")
            self.assertEqual(rc1, 1)
            self.assertEqual(stdout1, "")
            self.assertIn("VERIFY_LOG:", stderr1)
            log1_match = re.search(r"^VERIFY_LOG:\s*(.+)$", stderr1, re.MULTILINE)
            self.assertIsNotNone(log1_match, stderr1)
            assert log1_match is not None
            log1_path = Path(log1_match.group(1).strip())
            self.assertTrue(log1_path.is_file(), f"Log file missing: {log1_path}")
            self.assertEqual(
                log1_path.resolve(),
                (repo / ".git" / "nightly_evidence" / "verify_logs" / "task_1" / "attempt_1.txt").resolve(),
            )
            status_after_1 = _run_git(repo, "status", "--porcelain")
            self.assertEqual(status_after_1, status_before)

            # 2回目（成功）
            (repo / "flag.txt").write_text("ok\n", encoding="utf-8")
            status_before_2 = _run_git(repo, "status", "--porcelain")
            rc2, stdout2, stderr2 = self._run_verify_step(repo, checkpoint, "1")
            self.assertEqual(rc2, 0)
            self.assertIn("VERIFICATION PASSED (Evidence Token:", stdout2)
            self.assertIn("VERIFY_LOG:", stderr2)
            log2_match = re.search(r"^VERIFY_LOG:\s*(.+)$", stderr2, re.MULTILINE)
            self.assertIsNotNone(log2_match, stderr2)
            assert log2_match is not None
            log2_path = Path(log2_match.group(1).strip())
            self.assertEqual(
                log2_path.resolve(),
                (repo / ".git" / "nightly_evidence" / "verify_logs" / "task_1" / "attempt_2.txt").resolve(),
            )

            # 1回目のログが上書きされず残っている
            log1_text = log1_path.read_text(encoding="utf-8")
            log2_text = log2_path.read_text(encoding="utf-8")
            self.assertIn("attempt one stdout", log1_text)
            self.assertIn("attempt one stderr", log1_text)
            self.assertIn(checkpoint, log1_text)
            self.assertIn("scripts/verify_local.sh", log1_text)
            self.assertIn("attempt two stdout", log2_text)
            self.assertIn("attempt two stderr", log2_text)

            # 作業ツリーに verify_logs 等が増えていない
            status_after_2 = _run_git(repo, "status", "--porcelain")
            non_plan_before = [line for line in status_before_2.splitlines() if not line.endswith(" PLAN.md")]
            non_plan_after = [line for line in status_after_2.splitlines() if not line.endswith(" PLAN.md")]
            self.assertEqual(non_plan_after, non_plan_before)
            self.assertFalse((repo / ".dev" / "verify_logs").exists())

    def test_timeout_writes_verify_log_with_timeout_marker(self) -> None:
        """打ち切り（DX-13）でもログを書き、終了コードと打ち切りの旨を記録する。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = self._init_repo(
                repo,
                verify_body="#!/usr/bin/env bash\nsleep 3\n",
            )
            rc, _stdout, stderr = self._run_verify_step(repo, checkpoint, "1", extra_args=["--timeout", "1"])
            self.assertEqual(rc, 124)
            log_path = repo / ".git" / "nightly_evidence" / "verify_logs" / "task_1" / "attempt_1.txt"
            self.assertTrue(log_path.is_file(), stderr)
            self.assertIn("VERIFY_LOG:", stderr)
            content = log_path.read_text(encoding="utf-8")
            self.assertIn("124", content)
            self.assertIn("timed out", content.lower())

    def test_output_over_1mib_truncates_head_and_keeps_tail(self) -> None:
        """1 MiB を超える出力は先頭を捨てて末尾 1 MiB を残し、先頭にその旨を書く。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = self._init_repo(
                repo,
                verify_body=(
                    "#!/usr/bin/env bash\n"
                    "echo 'HEAD_MARKER_SHOULD_BE_DROPPED'\n"
                    "python3 -c \"print('A' * (1024 * 1024 + 4096))\"\n"
                    "echo 'TAIL_MARKER_MUST_REMAIN'\n"
                ),
            )
            rc, _stdout, stderr = self._run_verify_step(repo, checkpoint, "1")
            self.assertEqual(rc, 0)
            self.assertIn("VERIFY_LOG:", stderr)
            log_path = repo / ".git" / "nightly_evidence" / "verify_logs" / "task_1" / "attempt_1.txt"
            content = log_path.read_text(encoding="utf-8")
            self.assertNotIn("HEAD_MARKER_SHOULD_BE_DROPPED", content)
            self.assertIn("TAIL_MARKER_MUST_REMAIN", content)
            self.assertIn("1 MiB", content)
            # 本文部分は 1 MiB 程度以下に抑えられている
            self.assertLessEqual(len(content.encode("utf-8")), 1024 * 1024 + 4096)

    def test_log_write_failure_warns_without_changing_exit_code(self) -> None:
        """ログの書き込みに失敗しても VERIFY_LOG_WARNING: を出し、終了コードと Evidence は変えない。"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            checkpoint = self._init_repo(repo)
            with mock.patch("auto_developer.commands.verify_step._write_verify_attempt_log", side_effect=OSError("disk full")):
                rc, stdout, stderr = self._run_verify_step(repo, checkpoint, "1")
            self.assertEqual(rc, 0)
            self.assertIn("VERIFICATION PASSED (Evidence Token:", stdout)
            self.assertIn("VERIFY_LOG_WARNING:", stderr)
            self.assertTrue((repo / ".git" / "nightly_evidence" / "task_1.json").is_file())

    def test_worktree_writes_log_under_dev_evidence_verify_logs(self) -> None:
        """worktree（.git がファイル）では .dev/evidence/verify_logs/ に書く。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            main_repo = base / "main"
            main_repo.mkdir()
            checkpoint = self._init_repo(main_repo)
            wt_dir = base / "wt"
            _run_git(main_repo, "worktree", "add", "-b", "wt-branch", str(wt_dir), checkpoint)
            try:
                self.assertTrue((wt_dir / ".git").is_file())
                rc, _stdout, stderr = self._run_verify_step(wt_dir, checkpoint, "1")
                self.assertEqual(rc, 0)
                expected_log = wt_dir / ".dev" / "evidence" / "verify_logs" / "task_1" / "attempt_1.txt"
                self.assertTrue(expected_log.is_file(), stderr)
                self.assertIn(str(expected_log), stderr)
            finally:
                _run_git(main_repo, "worktree", "remove", "--force", str(wt_dir))


if __name__ == "__main__":
    unittest.main()
