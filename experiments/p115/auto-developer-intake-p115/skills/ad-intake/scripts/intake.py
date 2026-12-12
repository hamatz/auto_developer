#!/usr/bin/env python3
"""Phase 115 trial: the intake (受付) of Auto Developer.

  intake.py start   --name N     create .dev/intake/N/ (and `git init` if needed)
  intake.py approve --name N     record the user's approval of brief.md (sha256). Guarded by force_ask.
  intake.py check   --name N     deterministic checks of brief.md / draft/SPEC.md / draft/PLAN.md
  intake.py review  --name N     a different-family reviewer (Claude) reads brief + drafts once
  intake.py adopt   --name N     only if approval, check and review all hold: init + write SPEC/PLAN + commit
  intake.py goal    --name N     print the /goal instruction

Uses the auto-dev bundled in the plugin `auto-developer-next` (env AD_PLUGIN_NAME to change).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

AD_PLUGIN = Path.home() / ".gemini" / "config" / "plugins" / os.environ.get("AD_PLUGIN_NAME", "auto-developer-next")
AD_CLI = AD_PLUGIN / "skills" / "ad-land" / "scripts" / "auto_dev.py"
REVIEW_MODEL = "claude-sonnet-5-5"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
SCEN_RE = re.compile(r"^\|\s*(S-\d+)\s*\|", re.MULTILINE)
REQ_RE = re.compile(r"^- \[ \] \*\*([A-Z]+-\d+) [^*]+\*\*", re.MULTILINE)
REQ_SCEN_RE = re.compile(r"（シナリオ: (S-\d+(?:, ?S-\d+)*)）")
STEP_RE = re.compile(r"^- \[ \] (\d+)\. (.+)$", re.MULTILINE)
STEP_REQS_RE = re.compile(r"（([A-Z]+-\d+(?:, ?[A-Z]+-\d+)*)）\s*$")
UNDECIDED_RE = re.compile(r"(TBD|TODO|未定|要確認|\?\?|？？)")

REVIEW_PROMPT = """\
あなたは受付の査読者です。利用者が承認した要約（brief.md）と、それから作った SPEC.md・PLAN.md の下書きを読みます。
作業の会話は読みません。次を確かめてください。
- brief のシナリオの例が、SPEC の要件と受け入れ基準に、意味を変えずに入っているか（抜け・付け足し・食い違い）。
- SPEC の要件の中に、実装する人（Maker）が迷いそうなあいまいさ（境界、空のとき、同じ値のとき、並び順、誤りのときの振る舞い）がないか。
- PLAN のステップが要件をすべて覆い、1 ステップが小さく、テストを先に書いて失敗を確かめられる（Red）形か。
- brief の「作らないもの」を SPEC・PLAN が作ろうとしていないか。
利用者に聞かないと決められないことは `QUESTION: <利用者への質問>` の行で 5 つまで書いてください（平易な言葉で）。
止めるほどではない指摘は `NOTE: <内容>` の行で 10 行まで書いてください（問題でないことは書きません）。
抜け・食い違い・決められないことがあれば REJECT、なければ APPROVE です。
出力の最後の行には、判定行として「DECISION: APPROVE」または「DECISION: REJECT」だけを書いてください。"""


def out(obj: dict[str, Any], code: int = 0) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return code


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def workspace() -> Path:
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    return Path(p.stdout.strip()) if p.returncode == 0 else Path.cwd()


def idir(name: str) -> Path:
    if not NAME_RE.match(name):
        raise SystemExit(out({"status": "ERROR", "error": f"invalid name: {name} (a-z, 0-9, -)"}, 2))
    return workspace() / ".dev" / "intake" / name


def load(p: Path) -> dict[str, Any] | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cmd_start(a: argparse.Namespace) -> int:
    if subprocess.run(["git", "rev-parse", "--git-dir"], capture_output=True, check=False).returncode != 0:
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
    d = idir(a.name)
    (d / "draft").mkdir(parents=True, exist_ok=True)
    gi = workspace() / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if ".dev/" not in lines:
        gi.write_text("\n".join([*lines, ".dev/"]) + "\n", encoding="utf-8")
    return out({"status": "STARTED", "dir": str(d), "brief": str(d / "brief.md"),
                "draft_spec": str(d / "draft" / "SPEC.md"), "draft_plan": str(d / "draft" / "PLAN.md")})


def cmd_approve(a: argparse.Namespace) -> int:
    d = idir(a.name)
    brief = d / "brief.md"
    if not brief.is_file():
        return out({"status": "ERROR", "error": "brief.md not found"}, 2)
    rec = {"brief_sha256": sha(brief), "approved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "by": "user (App confirmation)"}
    (d / "approval.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out({"status": "APPROVED", **rec})


def run_checks(d: Path) -> list[str]:
    errs: list[str] = []
    brief, spec, plan = d / "brief.md", d / "draft" / "SPEC.md", d / "draft" / "PLAN.md"
    for p in (brief, spec, plan):
        if not p.is_file():
            errs.append(f"missing: {p.relative_to(d)}")
    if errs:
        return errs
    appr = load(d / "approval.json")
    if not appr:
        errs.append("brief is not approved (approval.json missing)")
    elif appr.get("brief_sha256") != sha(brief):
        errs.append("brief.md changed after approval (approve again)")
    b, s, pl = (p.read_text(encoding="utf-8") for p in (brief, spec, plan))
    scen = SCEN_RE.findall(b)
    if not scen:
        errs.append("brief.md has no scenarios (| S-1 | ... | ... |)")
    if len(set(scen)) != len(scen):
        errs.append("duplicate scenario IDs in brief.md")
    reqs = REQ_RE.findall(s)
    if not reqs:
        errs.append("SPEC.md has no requirements (- [ ] **ID 名前**: ...)")
    if len(set(reqs)) != len(reqs):
        errs.append("duplicate requirement IDs in SPEC.md")
    covered: set[str] = set()
    for line in s.splitlines():
        m = REQ_RE.match(line)
        if m:
            sm = REQ_SCEN_RE.search(line)
            if not sm:
                errs.append(f"{m.group(1)} has no （シナリオ: S-…）")
            else:
                ids = [x.strip() for x in sm.group(1).split(",")]
                covered.update(ids)
                errs += [f"{m.group(1)} refers to unknown scenario {x}" for x in ids if x not in scen]
    errs += [f"scenario {x} is not covered by any requirement" for x in scen if x not in covered]
    if not re.search(r"^## .*不変条件", s, re.MULTILINE):
        errs.append("SPEC.md has no invariants section (## 3. 不変条件)")
    steps = STEP_RE.findall(pl)
    if not steps:
        errs.append("PLAN.md has no steps (- [ ] 1. ...)")
    if "## 現在の目標" not in pl or "## ステップ" not in pl:
        errs.append("PLAN.md needs ## 現在の目標 and ## ステップ")
    step_reqs: set[str] = set()
    for num, title in steps:
        if "Red:" not in title:
            errs.append(f"step {num} has no （Red: …）")
        m = STEP_REQS_RE.search(title)
        if not m:
            errs.append(f"step {num} does not end with （REQ-ID）")
        else:
            ids = [x.strip() for x in m.group(1).split(",")]
            step_reqs.update(ids)
            errs += [f"step {num} refers to unknown requirement {x}" for x in ids if x not in reqs]
    errs += [f"requirement {x} is not covered by any step" for x in reqs if x not in step_reqs]
    for name, text in (("brief.md", b), ("SPEC.md", s), ("PLAN.md", pl)):
        m = UNDECIDED_RE.search(text)
        if m:
            errs.append(f"{name} has an undecided mark: {m.group(0)}")
    return errs


def cmd_check(a: argparse.Namespace) -> int:
    d = idir(a.name)
    errs = run_checks(d)
    return out({"status": "OK" if not errs else "NG", "errors": errs}, 0 if not errs else 3)


def _bundled() -> None:
    lib = AD_PLUGIN / "lib"
    if not (lib / "auto_developer").is_dir():
        raise SystemExit(out({"status": "ERROR", "error": f"plugin not installed: {AD_PLUGIN}"}, 2))
    sys.path.insert(0, str(lib))


def call_reviewer(prompt: str, key: str) -> tuple[str, dict[str, Any]]:
    _bundled()
    from auto_developer.checker_client import call_anthropic_messages  # type: ignore[import-not-found]

    return call_anthropic_messages(api_key=key, prompt_text=prompt, model=REVIEW_MODEL, max_tokens=8192)


def cmd_review(a: argparse.Namespace) -> int:
    d = idir(a.name)
    errs = run_checks(d)
    if errs:
        return out({"status": "NG", "error": "run check first", "errors": errs}, 3)
    _bundled()
    from auto_developer.land import resolve_land_api_key  # type: ignore[import-not-found]

    key = resolve_land_api_key(workspace())
    if not key:
        return out({"status": "NO_API_KEY", "hint": "put ANTHROPIC_API_KEY=... in ~/.config/auto-developer/.env"}, 2)
    files = {"brief.md": d / "brief.md", "SPEC.md": d / "draft" / "SPEC.md", "PLAN.md": d / "draft" / "PLAN.md"}
    prompt = REVIEW_PROMPT + "".join(f"\n\n--- {k} ---\n{v.read_text(encoding='utf-8')}" for k, v in files.items())
    text, usage = call_reviewer(prompt, key)
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    decision = lines[-1].split(": ", 1)[1] if lines and lines[-1] in ("DECISION: APPROVE", "DECISION: REJECT") else "UNDECIDED"
    (d / "review.txt").write_text(text, encoding="utf-8")
    rec = {
        "decision": decision,
        "request_model": REVIEW_MODEL,
        "response_model": usage.get("response_model"),
        "response_id": usage.get("response_id"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "sha256": {k: sha(v) for k, v in files.items()},
        "output_sha256": sha(d / "review.txt"),
        "reviewed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (d / "review.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out({**rec,
                "questions": [ln[9:].strip() for ln in lines if ln.startswith("QUESTION:")],
                "notes": [ln[5:].strip() for ln in lines if ln.startswith("NOTE:")]},
               0 if decision == "APPROVE" else 4)


def cmd_adopt(a: argparse.Namespace) -> int:
    d = idir(a.name)
    errs = run_checks(d)
    rev = load(d / "review.json")
    files = {"brief.md": d / "brief.md", "SPEC.md": d / "draft" / "SPEC.md", "PLAN.md": d / "draft" / "PLAN.md"}
    if not rev:
        errs.append("not reviewed (run review)")
    else:
        if rev.get("decision") != "APPROVE":
            errs.append(f"review decision is {rev.get('decision')}")
        if rev.get("sha256") != {k: sha(v) for k, v in files.items() if v.is_file()}:
            errs.append("brief/SPEC/PLAN changed after the review (review again)")
        if not str(rev.get("response_model") or "").startswith("claude"):
            errs.append("reviewer is not a different-family model (claude)")
        if (d / "review.txt").is_file() and rev.get("output_sha256") != sha(d / "review.txt"):
            errs.append("review.txt changed after the review")
    if errs:
        return out({"status": "NOT_ADOPTED", "errors": errs}, 3)
    ws = workspace()
    if not AD_CLI.is_file():
        return out({"status": "ERROR", "error": f"plugin not installed: {AD_PLUGIN}"}, 2)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run([sys.executable, str(AD_CLI), "--work-dir", str(ws), "init"], capture_output=True, text=True, env=env, check=False)
    if p.returncode != 0:
        return out({"status": "ERROR", "error": "auto-dev init failed", "detail": p.stdout + p.stderr}, 1)
    vs = ws / "scripts" / "verify_local.sh"
    vs.write_text(vs.read_text(encoding="utf-8").replace("red-first=warn", "red-first=enforce"), encoding="utf-8")
    shutil.copyfile(d / "draft" / "SPEC.md", ws / "SPEC.md")
    shutil.copyfile(d / "draft" / "PLAN.md", ws / "PLAN.md")
    rec_dir = ws / "docs" / "intake" / a.name
    rec_dir.mkdir(parents=True, exist_ok=True)
    for f in ("brief.md", "approval.json", "review.json", "review.txt"):
        shutil.copyfile(d / f, rec_dir / f)
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
    appr = load(d / "approval.json") or {}
    msg = f"受付: {a.name}（承認 {str(appr.get('brief_sha256'))[:12]}、査読 {rev['response_id'] if rev else ''}）"
    c = subprocess.run(["git", "commit", "-q", "-m", msg], cwd=ws, capture_output=True, text=True, check=False)
    if c.returncode != 0:
        return out({"status": "ERROR", "error": "git commit failed", "detail": c.stdout + c.stderr}, 1)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws, capture_output=True, text=True, check=False).stdout.strip()
    return out({"status": "ADOPTED", "commit": head, "files": ["SPEC.md", "PLAN.md", "scripts/verify_local.sh", f"docs/intake/{a.name}/"]})


def cmd_goal(a: argparse.Namespace) -> int:
    idir(a.name)
    text = ("PLAN.md のすべてのステップを、ad-land スキルの手順に従って1つずつ実装する。"
            "完了条件は land begin が ALL_DONE を返すこと。HALTED が出たら、そこで止めて報告する。")
    return out({"status": "OK", "goal": text})


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("start", "approve", "check", "review", "adopt", "goal"):
        sub.add_parser(c).add_argument("--name", required=True)
    a = ap.parse_args()
    return {"start": cmd_start, "approve": cmd_approve, "check": cmd_check, "review": cmd_review,
            "adopt": cmd_adopt, "goal": cmd_goal}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
