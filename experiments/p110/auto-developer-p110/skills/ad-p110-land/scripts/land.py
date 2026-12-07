#!/usr/bin/env python3
"""Phase 110: the "landing" gate as one command, built from the existing auto-dev commands.

  land.py begin                      -> auto-dev pre-flight; remembers task and checkpoint
  land.py finish --maker-model M     -> verify-step -> review-input -> Checker (Claude, once)
                                        -> record-review -> commit-step (on APPROVE)
  land.py status                     -> shows the remembered state

Exit codes of finish:
  0  COMMITTED              the step landed; run `begin` for the next task
  10 VERIFY_FAILED          fix the code and run `finish` again (1st failure)
  11 REJECTED               fix per the Checker's reasons and run `finish` again (1st failure)
  5  HALTED                 2nd failure (work quarantined by rollback-step) or a policy violation: stop, report to the user
  2  NO_API_KEY / usage error
  1  unexpected error
State is kept in .git/auto_developer_land.json (never part of a diff).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
USER_ENV = Path.home() / ".config" / "auto-developer" / ".env"
DEFAULT_CHECKER = "claude-sonnet-5-5"
MAX_FAILURES = 2  # INV-4
PLUGIN_ROOT = HERE.parents[2]


def plugin_hash() -> str:
    """SHA-256 over the plugin's files: recorded with each landing (the gate's own fingerprint)."""
    h = hashlib.sha256()
    for f in sorted(p for p in PLUGIN_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(f.relative_to(PLUGIN_ROOT).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def sh(cmd: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=timeout)


def auto_dev() -> str:
    exe = shutil.which("auto-dev")
    if not exe:
        out({"status": "ERROR", "error": "auto-dev not found on PATH"})
        sys.exit(2)
    return exe


def out(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def workspace() -> Path:
    p = sh(["git", "rev-parse", "--show-toplevel"], Path.cwd())
    if p.returncode != 0:
        out({"status": "ERROR", "error": "not inside a git repository"})
        sys.exit(2)
    return Path(p.stdout.strip())


def state_path(ws: Path) -> Path:
    gitdir = sh(["git", "rev-parse", "--git-dir"], ws).stdout.strip()
    return (ws / gitdir / "auto_developer_land.json").resolve()


def load_state(ws: Path) -> dict | None:
    p = state_path(ws)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save_state(ws: Path, st: dict | None) -> None:
    p = state_path(ws)
    if st is None:
        if p.exists():
            p.write_text("{}", encoding="utf-8")
        return
    p.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def read_key_file(path: Path) -> str | None:
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("ANTHROPIC_API_KEY="):
                v = line.split("=", 1)[1].strip().strip("'\"")
                if v:
                    return v
    except OSError:
        pass
    return None


def resolve_key(ws: Path) -> str | None:
    return os.environ.get("ANTHROPIC_API_KEY") or read_key_file(USER_ENV) or read_key_file(ws / ".env")


def parse_decision(text: str) -> str | None:
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    decisions = [l for l in lines if l in ("DECISION: APPROVE", "DECISION: REJECT")]
    if len(decisions) == 1 and lines and lines[-1] == decisions[0]:
        return decisions[0].split(": ", 1)[1]
    return None


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


def cmd_begin(args: argparse.Namespace) -> int:
    ws = workspace()
    st = load_state(ws)
    if st and st.get("halted"):
        if not args.after_human_decision:
            out({"status": "HALTED", "reason": st["halted"], "task_id": st.get("task_id"),
                 "hint": "stopped by INV-4. Only the human can decide to continue; do not pass --after-human-decision yourself"})
            return 5
        st = None
    if st and st.get("task_id"):
        out({"status": "IN_PROGRESS", "task": st, "hint": "finish the current task first (land.py finish)"})
        return 0
    p = sh([auto_dev(), "pre-flight"], ws)
    if p.returncode != 0:
        out({"status": "NOT_READY", "detail": tail(p.stdout + p.stderr),
             "hint": "pre-flight needs a clean working tree (commit or stash first)"})
        return 5
    info = json.loads(p.stdout)
    task = info.get("next_task")
    if not task:
        save_state(ws, None)
        out({"status": "ALL_DONE", "checkpoint": info.get("checkpoint")})
        return 0
    st = {"task_id": task["id"], "title": task["title"], "checkpoint": info["checkpoint"],
          "failures": 0, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "gate_sha256": plugin_hash()}
    save_state(ws, st)
    out({"status": "BEGUN", "task_id": task["id"], "title": task["title"], "checkpoint": info["checkpoint"],
         "red_first": ("Red:" in task["title"] or "Red-First" in task["title"])})
    return 0


def halt(ws: Path, st: dict, reason: str, rollback: bool, extra: dict) -> int:
    rb = None
    if rollback:
        p = sh([auto_dev(), "rollback-step", "--checkpoint", st["checkpoint"], "--task-id", st["task_id"],
                "--reason", reason], ws)
        rb = {"exit": p.returncode, "output": tail(p.stdout + p.stderr, 15)}
    st["halted"] = reason
    save_state(ws, st)
    out({"status": "HALTED", "task_id": st["task_id"], "reason": reason, "rollback": rb, **extra,
         "hint": "stop and report to the user (INV-4). Do not continue to the next task."})
    return 5


def run_checker(ws: Path, st: dict, args: argparse.Namespace, key: str) -> tuple[Path, str, subprocess.CompletedProcess[str]]:
    base = Path(os.environ.get("TMPDIR", "/tmp")) / "auto_developer_land"
    rdir = base / f"task{st['task_id']}_{time.strftime('%Y%m%d-%H%M%S')}"
    p = sh([auto_dev(), "review-input", "--task-id", st["task_id"], "--out-dir", str(rdir)], ws)
    if p.returncode != 0:
        raise RuntimeError("review-input failed: " + tail(p.stdout + p.stderr, 15))
    extras = ["--extra-file", str(rdir / "red_first.json")]
    if (rdir / "invariants.md").exists():
        extras += ["--extra-file", str(rdir / "invariants.md")]
    if st["title"].startswith("Refactor:") and (rdir / "refactor.json").exists():
        extras += ["--extra-file", str(rdir / "refactor.json")]
    out_file = rdir / "checker_output.txt"
    checker = args.checker_script or str(HERE / "checker_client.py")
    env = dict(os.environ, ANTHROPIC_API_KEY=key)
    cp = sh([sys.executable, checker, "--model", args.checker_model, "--spec-file", str(rdir / "spec_excerpt.md"),
             "--diff-file", str(rdir / "diff.patch"), *extras, "--out", str(out_file)], ws, env=env, timeout=900)
    return rdir, out_file.read_text(encoding="utf-8") if out_file.exists() else "", cp


def cmd_finish(args: argparse.Namespace) -> int:
    ws = workspace()
    st = load_state(ws)
    if not st or not st.get("task_id"):
        out({"status": "ERROR", "error": "no task in progress; run `land.py begin` first"})
        return 2
    if st.get("halted"):
        out({"status": "HALTED", "reason": st["halted"], "hint": "the human must decide how to continue"})
        return 5
    key = resolve_key(ws)
    if not key:
        out({"status": "NO_API_KEY", "hint": f"put one line ANTHROPIC_API_KEY=... in {USER_ENV}"})
        return 2
    t0 = time.time()

    # 1. verify (protected files, tests, Red-First) -> Evidence
    v = sh([auto_dev(), "verify-step", "--checkpoint", st["checkpoint"], "--task-id", st["task_id"]], ws, timeout=1800)
    vtext = v.stdout + v.stderr
    if v.returncode != 0:
        st["failures"] += 1
        save_state(ws, st)
        if "INV4_FAIL_FAST" in vtext or st["failures"] >= MAX_FAILURES:
            return halt(ws, st, "verification failed twice", True, {"verify_output": tail(vtext)})
        out({"status": "VERIFY_FAILED", "task_id": st["task_id"], "failures": st["failures"],
             "verify_output": tail(vtext), "hint": "fix the cause and run finish again (one more attempt)"})
        return 10

    # 2-4. review input -> Checker once -> record (one automatic retry only for an undecided output)
    for attempt in (1, 2):
        try:
            rdir, ctext, cp = run_checker(ws, st, args, key)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            out({"status": "ERROR", "error": str(exc)})
            return 1
        if cp.returncode != 0:
            out({"status": "ERROR", "error": "checker client failed", "detail": tail(cp.stderr, 10)})
            return 1
        rr = sh([auto_dev(), "record-review", "--task-id", st["task_id"],
                 "--checker-output", str(rdir / "checker_output.txt"),
                 "--diff-file", str(rdir / "diff.patch"), "--spec-file", str(rdir / "spec_excerpt.md"),
                 "--maker-model", args.maker_model, "--checker-model", args.checker_model,
                 "--reason", "ad-p110-land"], ws)
        rtext = rr.stdout + rr.stderr
        decision = parse_decision(ctext)
        if rr.returncode == 0 and decision:
            break
        if rr.returncode == 4 and decision is None and attempt == 1:
            continue  # undecided output: review once more (not counted as a Maker failure)
        return halt(ws, st, "checker review could not be recorded", False,
                    {"record_review_output": tail(rtext, 15), "checker_output_dir": str(rdir)})

    usage = {}
    up = rdir / "checker_output.txt.usage.json"
    if up.exists():
        usage = json.loads(up.read_text(encoding="utf-8"))
    price = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}.get(args.checker_model, (0.0, 0.0))
    cost = ((usage.get("input_tokens") or 0) * price[0] + (usage.get("output_tokens") or 0) * price[1]) / 1_000_000
    review_info = {"decision": decision, "checker_model": usage.get("response_model"),
                   "provenance": "VERIFIED" if usage else "ABSENT",  # record-review exits 4 on any mismatch
                   "cost_usd_estimate": round(cost, 4),
                   "tokens": {"input": usage.get("input_tokens"), "output": usage.get("output_tokens")},
                   "notes": [l.strip()[5:].strip() for l in ctext.splitlines() if l.strip().startswith("NOTE:")],
                   "checker_output_dir": str(rdir)}

    if decision == "REJECT":
        st["failures"] += 1
        save_state(ws, st)
        if st["failures"] >= MAX_FAILURES:
            return halt(ws, st, "rejected after a failed attempt", True, {"review": review_info, "checker_output": ctext})
        out({"status": "REJECTED", "task_id": st["task_id"], "failures": st["failures"], "review": review_info,
             "checker_output": ctext, "reproduction": [l for l in rtext.splitlines() if l.startswith("REPRODUCTION:")],
             "hint": "fix per the Checker's reasons and run finish again (one more attempt)"})
        return 11

    # 5. commit (Evidence-gated)
    c = sh([auto_dev(), "commit-step", "--task-id", st["task_id"], "--checkpoint", st["checkpoint"],
            "--maker-model", args.maker_model, "--checker-model", args.checker_model,
            "--checker-decision", "APPROVE", "--checker-reason", "ad-p110-land"], ws)
    ctext2 = c.stdout + c.stderr
    if c.returncode != 0:
        return halt(ws, st, "commit-step refused", False, {"commit_output": tail(ctext2, 15), "review": review_info})
    commit = next((l.split(": ", 1)[1] for l in ctext2.splitlines() if l.startswith("COMMITTED: ")), None)
    save_state(ws, None)
    out({"status": "COMMITTED", "task_id": st["task_id"], "title": st["title"], "commit": commit,
         "gate_sha256": plugin_hash(), "gate_sha256_at_begin": st.get("gate_sha256"),
         "review": review_info, "elapsed_sec": round(time.time() - t0, 1),
         "hint": "run `land.py begin` for the next task"})
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    out({"state": load_state(workspace())})
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("begin")
    b.add_argument("--after-human-decision", action="store_true", help="the human decided to continue after a halt")
    f = sub.add_parser("finish")
    f.add_argument("--maker-model", required=True)
    f.add_argument("--checker-model", default=DEFAULT_CHECKER)
    f.add_argument("--checker-script", help=argparse.SUPPRESS)  # tests only
    sub.add_parser("status")
    args = ap.parse_args()
    return {"begin": cmd_begin, "finish": cmd_finish, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
