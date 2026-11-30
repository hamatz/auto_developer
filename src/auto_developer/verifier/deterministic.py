"""検証スクリプトの実行。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from auto_developer.verifier.config import (
    DEFAULT_VERIFY_TIMEOUT_SEC,
    VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES,
)


class DeterministicVerifier:
    """ローカル検証スクリプトの実行と判定を担当。"""

    def run_verification(
        self,
        script_path: Path,
        timeout_sec: int = DEFAULT_VERIFY_TIMEOUT_SEC,
        cwd: Path | None = None,
        timeout_source: str | None = None,
    ) -> tuple[int, str]:
        """検証スクリプトを実行し、(exit_code, output) を返す。"""
        if not script_path.exists():
            return 1, f"Verification script not found: {script_path}"

        working_dir = cwd or script_path.parent
        try:
            proc = subprocess.run(
                ["bash", str(script_path)],
                cwd=working_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_sec,
            )
            output = proc.stdout + "\n" + proc.stderr
            return proc.returncode, output.strip()
        except subprocess.TimeoutExpired as e:
            source_label = timeout_source or f"configured ({timeout_sec}s)"
            return 124, (
                f"Verification timed out after {timeout_sec}s: {e}\n"
                f"Timeout source: {source_label}\n"
                f"To increase the timeout, pass --timeout <SEC> (e.g. `auto-dev verify-step --timeout <SEC> ...`) "
                f"or set `# auto-dev: verify-timeout=<SEC>` in the first {VERIFY_TIMEOUT_DIRECTIVE_SCAN_LINES} lines "
                f"of {script_path.name}."
            )
        except Exception as e:  # noqa: BLE001
            return 1, f"Failed to execute verification script: {e}"
