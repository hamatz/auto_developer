"""候補テストのサンドボックス（起動の確認、制限、macOS の規則）。"""

from __future__ import annotations

import contextlib
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

_ProbeCacheKey = tuple[str, int, tuple[int, int] | None]


_SANDBOX_PROBE_CACHE: dict[_ProbeCacheKey, tuple[str | None, str]] = {}


_LINUX_PROC_DIR = Path("/proc")


def _reset_sandbox_backend_cache() -> None:
    """プロセス内のサンドボックス実働確認キャッシュを初期化する。"""
    _SANDBOX_PROBE_CACHE.clear()


def _count_linux_user_threads(uid: int, proc_dir: Path | None = None) -> int | None:
    """Linux の /proc から指定 UID（実 UID）が持つスレッド（タスク）総数を数える (SBX-6)。"""
    target_proc = proc_dir if proc_dir is not None else _LINUX_PROC_DIR
    if not target_proc.is_dir():
        return None
    total_threads = 0
    matched_any = False
    try:
        with os.scandir(target_proc) as entries:
            for entry in entries:
                if not entry.name.isdigit():
                    continue
                pid_dir = Path(entry.path)
                try:
                    status_text = (pid_dir / "status").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                real_uid: int | None = None
                threads_from_status: int | None = None
                for line in status_text.splitlines():
                    if line.startswith("Uid:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            with contextlib.suppress(ValueError):
                                real_uid = int(parts[1])
                    elif line.startswith("Threads:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            with contextlib.suppress(ValueError):
                                threads_from_status = int(parts[1])
                if real_uid != uid:
                    continue
                matched_any = True
                task_count = 0
                task_dir = pid_dir / "task"
                try:
                    with os.scandir(task_dir) as task_entries:
                        task_count = sum(1 for t in task_entries if t.name.isdigit())
                except OSError:
                    task_count = 0
                if task_count > 0:
                    total_threads += task_count
                elif threads_from_status is not None and threads_from_status > 0:
                    total_threads += threads_from_status
                else:
                    total_threads += 1
    except OSError:
        return None
    return total_threads if matched_any else None


def _run_sandbox_probe(
    cmd: list[str],
    timeout_sec: int = 10,
    preexec_fn: Callable[[], None] | None = None,
) -> tuple[bool, str]:
    """最小コマンドをサンドボックス内で 1 回実行し、(起動成功, 失敗詳細) を返す。"""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=max(1, timeout_sec),
            preexec_fn=preexec_fn,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
    return False, detail


def _format_sandbox_unavailable_message(
    platform: str,
    *,
    binary_missing: bool = False,
    probe_error: str = "",
) -> str:
    """OS ごとの対処を含む SANDBOX_UNAVAILABLE メッセージを生成する。"""
    if platform == "darwin":
        if binary_missing:
            return (
                "SANDBOX_UNAVAILABLE: macOS 'sandbox-exec' was not found on PATH; "
                "cannot initialize OS sandbox isolation (Fail-Closed)."
            )
        reason_part = f" ({probe_error})" if probe_error else ""
        return (
            f"SANDBOX_UNAVAILABLE: macOS 'sandbox-exec' cannot be used or failed to launch{reason_part}; "
            "cannot run candidate tests without OS sandbox isolation (Fail-Closed)."
        )
    if platform.startswith("linux"):
        if binary_missing:
            return (
                "SANDBOX_UNAVAILABLE: 'bwrap' (bubblewrap) was not found on Linux. "
                "Install bubblewrap (e.g. 'sudo apt-get install -y bubblewrap') and retry."
            )
        reason_part = f" ({probe_error})" if probe_error else ""
        return (
            f"SANDBOX_UNAVAILABLE: 'bwrap' is installed on Linux but failed to launch a sandbox{reason_part}. "
            "On Ubuntu 23.10+, AppArmor restricts unprivileged user namespaces; "
            "install 'apparmor-profiles' and load the 'bwrap-userns-restrict' profile "
            "(e.g. 'sudo install -m 0644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict "
            "/etc/apparmor.d/bwrap-userns-restrict && sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict')."
        )
    return (
        f"SANDBOX_UNAVAILABLE: OS sandbox is not supported on platform '{platform}' "
        "(requires sandbox-exec on macOS or bwrap on Linux)."
    )


def _macos_symlink_traversal_rules(target_path: Path) -> list[str]:
    """Build minimal literal Seatbelt rules to traverse symlinks and parent dirs (SBX-7)."""
    rules: list[str] = []
    seen_paths: set[str] = set()
    queue: list[Path] = [Path(os.path.abspath(str(target_path)))]
    hops = 0

    while queue and hops < 40:
        hops += 1
        current_target = queue.pop(0)
        norm_str = os.path.normpath(str(current_target))
        if norm_str in seen_paths:
            continue
        seen_paths.add(norm_str)

        parts = Path(norm_str).parts
        if not parts or parts[0] != "/":
            continue

        curr = Path("/")
        for idx, part in enumerate(parts[1:], start=1):
            curr = curr / part
            curr_str = str(curr)
            try:
                is_link = curr.is_symlink()
            except OSError:
                is_link = False

            if is_link:
                rules.append(f'(allow file-read* (literal "{curr_str}"))')
                try:
                    raw_link = Path(os.readlink(curr))
                except OSError:
                    break
                next_base = raw_link if raw_link.is_absolute() else (curr.parent / raw_link)
                remaining = parts[idx + 1 :]
                next_path = next_base.joinpath(*remaining) if remaining else next_base
                queue.append(Path(os.path.normpath(str(next_path))))
                break
            elif idx == len(parts) - 1:
                rules.append(f'(allow file-read* (literal "{curr_str}"))')
            else:
                rules.append(f'(allow file-read-metadata (literal "{curr_str}"))')

    return list(dict.fromkeys(rules))
