"""DX-24: /nightly-learn スキルテストの強度検証と GATE-29 の as なし import テスト。"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_PATH = REPO_ROOT / "skills" / "nightly-learn" / "SKILL.md"


def _load_test_module(filename: str) -> ModuleType:
    path = REPO_ROOT / "tests" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load test module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_skill_test(module: ModuleType, class_name: str, method_name: str, skill_text: str) -> None:
    test_cls = getattr(module, class_name)
    case = test_cls(method_name)
    with tempfile.TemporaryDirectory() as tmp:
        temp_skill = Path(tmp) / "SKILL.md"
        temp_skill.write_text(skill_text, encoding="utf-8")
        with patch.object(module, "NIGHTLY_LEARN_SKILL", temp_skill):
            getattr(case, method_name)()


def _clean_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    src_path = str(REPO_ROOT / "src")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}{os.pathsep}{existing_pp}" if existing_pp else src_path
    return env


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_gate29_repo(repo: Path, *, plan_text: str) -> str:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")

    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(plan_text, encoding="utf-8")
    (repo / "LESSONS.md").write_text("# LESSONS\n", encoding="utf-8")
    (repo / "README.md").write_text("# App\n", encoding="utf-8")
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    verify_script = repo / "scripts" / "verify_local.sh"
    verify_script.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    verify_script.chmod(0o755)

    (repo / "src" / "pkg_a").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "pkg_a" / "__init__.py").write_text(
        "def func_a() -> int:\n    return 1\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    (repo / "tests" / "test_pkg.py").write_text(
        "import unittest\n"
        "from unittest.mock import patch\n"
        "import pkg_a\n\n"
        "class TestPkg(unittest.TestCase):\n"
        "    def test_call(self):\n"
        "        self.assertEqual(pkg_a.func_a(), 1)\n\n"
        "    def test_patch_obj(self):\n"
        '        with patch.object(pkg_a, "func_a", return_value=10):\n'
        "            self.assertEqual(pkg_a.func_a(), 10)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "chore: initial commit")
    return _git(repo, "rev-parse", "HEAD")


def _run_cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "auto_developer.cli", "--work-dir", str(repo), *args],
        cwd=repo,
        env=_clean_subprocess_env(),
        capture_output=True,
        text=True,
        check=False,
    )


class TestDx24SkillKeyPointMutations(unittest.TestCase):
    """要点ごとに SKILL.md 本文では通り、要点の文を消した写しでは落ちることを検証する。"""

    def test_key_points_pass_on_body_and_fail_when_removed(self) -> None:
        original = SKILL_PATH.read_text(encoding="utf-8")
        mod10 = _load_test_module("test_rpt10_nightly_learn_skill.py")
        mod12 = _load_test_module("test_rpt12_nightly_learn_skill.py")
        mod15 = _load_test_module("test_rpt15_nightly_learn_skill.py")
        mod17 = _load_test_module("test_rpt17_nightly_learn_skill.py")

        cases: list[tuple[str, ModuleType, str, str, str]] = [
            (
                "rpt10: failure ledger command",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_frontmatter_and_inputs",
                "auto-dev failures --json --out .dev/learn/failures.json",
            ),
            (
                "rpt10: LESSONS.md input",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_frontmatter_and_inputs",
                "- `LESSONS.md`",
            ),
            (
                "rpt10: PLAN.md / 【手順】 input",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_frontmatter_and_inputs",
                "   - The plan file's workflow procedure section (`PLAN.md` or `plans/*.md` `## 作業手順`, especially `【手順】` lines)",
            ),
            (
                "rpt10: BACKLOG.md input",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_frontmatter_and_inputs",
                "   - `BACKLOG.md` (including items marked `見送り` in leading parentheses `（）`, i.e., human-deferred proposals)",
            ),
            (
                "rpt10: 2 or more distinct tasks/phases",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_grouping_priority_and_outputs",
                "   - Identify failure patterns of the same kind occurring across **two or more (2つ以上)** distinct tasks or phases.",
            ),
            (
                "rpt10: priority order in body (frontmatter still has order)",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_grouping_priority_and_outputs",
                (
                    "   1. **Structure** (構造): Eliminate the failure mode by design.\n"
                    "   2. **Types** (型): Prevent invalid states through types or schemas.\n"
                    "   3. **Mechanical checks** (機械の検査): Enforce via linters, static tests, verification scripts (`scripts/verify_local.sh`), or `auto-dev` checks.\n"
                    "   4. **Tests** (テスト): Propose an immunity test (`tests/immunity/`).\n"
                    "   5. **Documentation** (文書): Update `LESSONS.md` or plan `【手順】` lines — **only** when human/agent judgment is required and the rule cannot be mechanized."
                ),
            ),
            (
                "rpt10: promote 【手順】 to 【機械】 verification",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_grouping_priority_and_outputs",
                "   - When proposing to promote a `【手順】` line to `【機械】`, explicitly quote the `【手順】` line and describe how to verify that the proposed mechanical check fails on an actual recorded deviation.",
            ),
            (
                "rpt10: proposals.md output in body",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_grouping_priority_and_outputs",
                "   - Write the resulting proposals to `.dev/learn/proposals.md`, ordered **newest-first** by each group's latest phase.",
            ),
            (
                "rpt10: Never modify in body (frontmatter still has untouched list)",
                mod10,
                "TestRpt10NightlyLearnSkill",
                "test_skill_grouping_priority_and_outputs",
                "   - **Never modify** `SPEC.md`, plan files (`PLAN.md`, `plans/*.md`), `LESSONS.md`, `BACKLOG.md`, `docs/history/`, protected files (`.github/**`, `scripts/verify_local.sh`, `tests/immunity/**`, `teams.json`, `docs/designs/*.ir.json`), or any tests.",
            ),
            (
                "rpt12: LESSONS-mechanized.md skip if missing",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_reads_history_files_if_present",
                "   - `docs/history/LESSONS-mechanized.md` (lessons now enforced mechanically; skip if missing)",
            ),
            (
                "rpt12: BACKLOG-done.md skip if missing",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_reads_history_files_if_present",
                "   - `docs/history/BACKLOG-done.md` (completed backlog items; skip if missing)",
            ),
            (
                "rpt12: latest phase evidence",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_records_latest_phase_and_existing_countermeasures",
                "     - Phase(s), including the **latest phase** (`phase` of the most recent record in the ledger for this group)",
            ),
            (
                "rpt12: existing countermeasures",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_records_latest_phase_and_existing_countermeasures",
                "     - **Existing countermeasures** already in place (completed `[x]` requirements in `SPEC.md`, `【機械】` lines in plan files, or items in `docs/history/LESSONS-mechanized.md` / `docs/history/BACKLOG-done.md`)",
            ),
            (
                "rpt12: 10 or more phases older",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_resolved_section_and_10_phase_threshold",
                "   - If a group already has an existing countermeasure **and** its latest phase is **10 or more phases older** than the current phase, **do not emit a proposal** for it; instead list it as one line per group (group name, latest phase, existing countermeasure) under the `解決済みと見られるもの` section in `.dev/learn/proposals.md`.",
            ),
            (
                "rpt12: newest-first ordering",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_orders_proposals_newest_first",
                "   - Write the resulting proposals to `.dev/learn/proposals.md`, ordered **newest-first** by each group's latest phase.",
            ),
            (
                "rpt12: never modify docs/history/",
                mod12,
                "TestRpt12NightlyLearnSkill",
                "test_skill_never_modifies_docs_history",
                "`docs/history/`, ",
            ),
            (
                "rpt15: real audit_findings",
                mod15,
                "TestRpt15NightlyLearnSkill",
                "test_skill_treats_real_audit_findings_as_failure_material",
                "     - **`real`**: Treat as failure material alongside other failures (use the finding's `phase` as its latest phase). If `fixed_in` (or `note`) indicates an omission in preparation (`SPEC.md`, plan, or contract / 準備: SPEC・計画・契約書), group it as a preparation-side failure (準備の側の失敗).",
            ),
            (
                "rpt15: false_positive auditor instructions/scope",
                mod15,
                "TestRpt15NightlyLearnSkill",
                "test_skill_proposes_auditor_request_for_repeated_false_positives",
                "     - **`false_positive`**: If findings of the same kind occur across **two or more (2つ以上)** distinct phases, group them and propose countermeasures for the auditor instructions/scope (監査役への依頼: 監査の範囲・依頼の文) using the same priority order in Step 3.",
            ),
            (
                "rpt15: unjudged findings and audit-verdict",
                mod15,
                "TestRpt15NightlyLearnSkill",
                "test_skill_lists_unjudged_findings_and_requests_audit_verdict",
                "     - **Unjudged (`verdict` is `null` / 判定のない指摘)**: Do **not** use as proposal material. Instead, list them one line per finding (`finding_id`, `phase`, `location`) under the `判定のない監査の指摘` section in `.dev/learn/proposals.md`, and prompt the human to record verdicts with `auto-dev audit-verdict`.",
            ),
            (
                "rpt17: BACKLOG.md 見送り input",
                mod17,
                "TestRpt17NightlyLearnSkill",
                "test_skill_reads_deferred_backlog_items_marked_miokuri",
                "   - `BACKLOG.md` (including items marked `見送り` in leading parentheses `（）`, i.e., human-deferred proposals)",
            ),
            (
                "rpt17: 人間が見送ったもの section",
                mod17,
                "TestRpt17NightlyLearnSkill",
                "test_skill_lists_deferred_matches_under_human_deferred_section",
                "   - If a group's countermeasure matches a `BACKLOG.md` item marked `見送り` in leading parentheses `（）`, **do not emit a proposal** for it; instead list it as one line per item (group name / まとめの名前, BACKLOG ID, latest phase / 最後に起きたフェーズ) under the `人間が見送ったもの` section in `.dev/learn/proposals.md`.",
            ),
            (
                "rpt17: new record after deferral without proposing",
                mod17,
                "TestRpt17NightlyLearnSkill",
                "test_skill_notes_new_records_after_deferral_without_proposing",
                "If there is a new record after the deferral reason (`見送り` reason), note that on the same line without turning it into a proposal (the human decides).",
            ),
        ]

        for label, module, cls_name, method_name, snippet in cases:
            with self.subTest(label=label):
                self.assertIn(snippet, original, f"Snippet not found in SKILL.md: {label}")
                _run_skill_test(module, cls_name, method_name, original)
                mutated = original.replace(snippet, "", 1)
                with self.assertRaises(AssertionError, msg=f"Expected failure when removing: {label}"):
                    _run_skill_test(module, cls_name, method_name, mutated)

    def test_multiline_wrapped_key_points_still_pass(self) -> None:
        original = SKILL_PATH.read_text(encoding="utf-8")
        wrapped = (
            original.replace("10 or more phases older", "10 or more\n     phases older")
            .replace("distinct tasks or phases", "distinct\n     tasks or phases")
            .replace("preparation-side failure (準備の側の失敗)", "preparation-side\n       failure (準備の側の失敗)")
            .replace("without turning it into a proposal", "without turning it into\n     a proposal")
        )
        mod10 = _load_test_module("test_rpt10_nightly_learn_skill.py")
        mod12 = _load_test_module("test_rpt12_nightly_learn_skill.py")
        mod15 = _load_test_module("test_rpt15_nightly_learn_skill.py")
        mod17 = _load_test_module("test_rpt17_nightly_learn_skill.py")

        _run_skill_test(mod10, "TestRpt10NightlyLearnSkill", "test_skill_grouping_priority_and_outputs", wrapped)
        _run_skill_test(mod12, "TestRpt12NightlyLearnSkill", "test_skill_resolved_section_and_10_phase_threshold", wrapped)
        _run_skill_test(mod15, "TestRpt15NightlyLearnSkill", "test_skill_treats_real_audit_findings_as_failure_material", wrapped)
        _run_skill_test(mod17, "TestRpt17NightlyLearnSkill", "test_skill_notes_new_records_after_deferral_without_proposing", wrapped)


class TestGate29ImportWithoutAs(unittest.TestCase):
    """GATE-29: `import <製品のモジュール>`（`as` なし）の比較規則を検証する。"""

    def test_import_product_module_without_as_redirect_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_gate29_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: move func_a to pkg_b\n")
            (repo / "src" / "pkg_b").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "pkg_b" / "__init__.py").write_text(
                "def func_a() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_pkg.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import pkg_b\n\n"
                "class TestPkg(unittest.TestCase):\n"
                "    def test_call(self):\n"
                "        self.assertEqual(pkg_b.func_a(), 1)\n\n"
                "    def test_patch_obj(self):\n"
                '        with patch.object(pkg_b, "func_a", return_value=10):\n'
                "            self.assertEqual(pkg_b.func_a(), 10)\n",
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ev_data = json.loads(
                (repo / ".git" / "nightly_evidence" / "task_1.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ev_data["refactor"]["result"], "PRESERVED")

    def test_import_product_module_without_as_attr_change_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            chk = _init_gate29_repo(repo, plan_text="# PLAN\n- [ ] 1. Refactor: move func_a to pkg_b\n")
            (repo / "src" / "pkg_b").mkdir(parents=True, exist_ok=True)
            (repo / "src" / "pkg_b" / "__init__.py").write_text(
                "def func_b() -> int:\n    return 1\n",
                encoding="utf-8",
            )
            (repo / "tests" / "test_pkg.py").write_text(
                "import unittest\n"
                "from unittest.mock import patch\n"
                "import pkg_b\n\n"
                "class TestPkg(unittest.TestCase):\n"
                "    def test_call(self):\n"
                "        self.assertEqual(pkg_b.func_b(), 1)\n\n"
                "    def test_patch_obj(self):\n"
                '        with patch.object(pkg_b, "func_a", return_value=10):\n'
                "            self.assertEqual(pkg_b.func_a(), 10)\n",
                encoding="utf-8",
            )
            proc = _run_cli(repo, "verify-step", "--task-id", "1", "--checkpoint", chk)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("REFACTOR_CHECK_FAILED:", proc.stderr)
            self.assertIn("TEST_SEMANTICS_CHANGED", proc.stderr)


if __name__ == "__main__":
    unittest.main()
