"""TEAM-48: Dashboard team lane profile (maker/checker models and verification settings) tests."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from auto_developer.dashboard import _build_replay_payload, render_dashboard_html
from auto_developer.status import collect_status_snapshot

_SNAPSHOT_RE = re.compile(
    r'<script[^>]*id="snapshot"[^>]*>(.*?)</script>',
    re.DOTALL,
)
_MAIN_SCRIPT_RE = re.compile(
    r'<script>\s*(\(\(\)\s*=>\s*\{.*?\}\)\(\);)\s*</script>',
    re.DOTALL,
)


def _run_git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _extract_embedded_snapshot(html_text: str) -> dict[str, Any]:
    m = _SNAPSHOT_RE.search(html_text)
    if m is None:
        raise AssertionError("Embedded <script id='snapshot'> not found")
    parsed = json.loads(m.group(1))
    assert isinstance(parsed, dict)
    return parsed


def _run_dashboard_js_in_node(html_text: str, harness_js: str) -> dict[str, Any]:
    node_bin = shutil.which("node")
    if not node_bin:
        raise unittest.SkipTest("node is not available")
    snap_m = _SNAPSHOT_RE.search(html_text)
    script_m = _MAIN_SCRIPT_RE.search(html_text)
    if snap_m is None or script_m is None:
        raise AssertionError("Embedded snapshot or main script not found")

    runner = f"""
const SNAPSHOT_TEXT = {json.dumps(snap_m.group(1))};
const elements = new Map();
function makeEl(id) {{
  return {{
    id,
    innerHTML: '',
    textContent: '',
    className: '',
    value: 0,
    style: {{}},
    children: [],
    attrs: {{}},
    classList: {{ toggle() {{}} }},
    setAttribute(k, v) {{ this.attrs[k] = v; }},
    appendChild(c) {{ this.children.push(c); }},
    querySelectorAll() {{ return []; }},
    getBoundingClientRect() {{ return {{ left: 0, width: 972 }}; }},
    onclick: null,
    oninput: null,
  }};
}}
function getEl(id) {{
  if (!elements.has(id)) elements.set(id, makeEl(id));
  if (id === 'snapshot') elements.get(id).textContent = SNAPSHOT_TEXT;
  return elements.get(id);
}}
global.document = {{
  getElementById: getEl,
  createElement: () => makeEl('dyn'),
  querySelectorAll: () => [],
}};
global.location = {{ search: '' }};
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.URLSearchParams = class {{ has() {{ return false; }} get() {{ return null; }} }};
{script_m.group(1)}
{harness_js}
"""
    proc = subprocess.run(
        [node_bin, "-e", runner],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node JS execution failed ({proc.returncode}):\n{proc.stderr}\n{proc.stdout}")
    parsed = json.loads(proc.stdout.strip())
    assert isinstance(parsed, dict)
    return parsed


def _init_two_team_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test User")

    (repo / "scripts").mkdir()
    (repo / "scripts" / "verify_local.sh").write_text(
        "#!/usr/bin/env bash\n# auto-dev: red-first=warn\nexit 0\n",
        encoding="utf-8",
    )
    (repo / "scripts" / "verify_core.sh").write_text(
        "#!/usr/bin/env bash\n# auto-dev: red-first=enforce\nexit 0\n",
        encoding="utf-8",
    )
    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(
        "# PLAN.md\n\n## 現在の目標\n- test\n\n## ステップ\n- [ ] 1. Main task\n",
        encoding="utf-8",
    )
    (repo / "plans").mkdir()
    (repo / "plans" / "core.md").write_text(
        "# Core Plan\n\n## ステップ\n- [ ] 1. Core task\n",
        encoding="utf-8",
    )
    (repo / "plans" / "cli.md").write_text(
        "# CLI Plan\n\n## ステップ\n- [ ] 1. CLI task\n",
        encoding="utf-8",
    )
    (repo / "teams.json").write_text(
        json.dumps(
            {
                "version": 1,
                "project": "demo",
                "teams": [
                    {
                        "id": "core",
                        "owns": ["src/core/**"],
                        "plan": "plans/core.md",
                        "maker": {"model": "gemini-4-hydrogen-medium", "family": "gemini"},
                        "checker": {"model": "claude-sonnet-5-5", "family": "claude"},
                        "verify_script": "scripts/verify_core.sh",
                    },
                    {
                        "id": "cli",
                        "owns": ["src/cli/**"],
                        "plan": "plans/cli.md",
                    },
                ]
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-m", "init")
    from auto_developer.cli import main as cli_main

    rc = cli_main(["--work-dir", str(repo), "teams", "prepare"])
    if rc != 0:
        raise AssertionError(f"teams prepare failed with rc={rc}")
    return repo


def _init_single_repo(root: Path) -> Path:
    repo = root / "single"
    repo.mkdir()
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test User")
    (repo / "SPEC.md").write_text("# SPEC\n", encoding="utf-8")
    (repo / "PLAN.md").write_text(
        "# PLAN.md\n\n## 現在の目標\n- test\n\n## ステップ\n- [ ] 1. Single task\n",
        encoding="utf-8",
    )
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-m", "init")
    return repo


class TestPhase88Step5Team48(unittest.TestCase):
    def test_teams_replay_payload_includes_profile_and_single_sets_null(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            teams_repo = _init_two_team_repo(tmp_path)
            teams_snapshot = collect_status_snapshot(teams_repo)
            teams_payload = _build_replay_payload(teams_snapshot)

            self.assertEqual(teams_payload["mode"], "teams")
            by_id = {t["id"]: t for t in teams_payload["teams"]}
            self.assertIn("core", by_id)
            self.assertIn("cli", by_id)

            core_profile = by_id["core"].get("profile")
            self.assertIsInstance(core_profile, dict, "core team must have profile in replay payload")
            assert isinstance(core_profile, dict)
            self.assertEqual(core_profile["maker"]["model"], "gemini-4-hydrogen-medium")
            self.assertEqual(core_profile["checker"]["model"], "claude-sonnet-5-5")
            self.assertEqual(core_profile["verification"]["verify_script"], "scripts/verify_core.sh")
            self.assertEqual(core_profile["verification"]["source"], "team")
            self.assertEqual(core_profile["verification"]["red_first"], "enforce")

            cli_profile = by_id["cli"].get("profile")
            self.assertIsInstance(cli_profile, dict, "cli team must have profile in replay payload")
            assert isinstance(cli_profile, dict)
            self.assertIsNone(cli_profile["maker"])
            self.assertIsNone(cli_profile["checker"])
            self.assertEqual(cli_profile["verification"]["verify_script"], "scripts/verify_local.sh")
            self.assertEqual(cli_profile["verification"]["source"], "repo")
            self.assertEqual(cli_profile["verification"]["red_first"], "warn")

            single_repo = _init_single_repo(tmp_path)
            single_snapshot = collect_status_snapshot(single_repo)
            single_payload = _build_replay_payload(single_snapshot)
            self.assertEqual(single_payload["mode"], "single")
            self.assertIn("profile", single_payload["teams"][0])
            self.assertIsNone(single_payload["teams"][0]["profile"])

            single_html = render_dashboard_html(single_snapshot)
            embedded_single = _extract_embedded_snapshot(single_html)
            self.assertIn("profile", embedded_single["teams"][0])
            self.assertIsNone(embedded_single["teams"][0]["profile"])

    def test_dashboard_renders_team_models_and_verification_on_lanes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_two_team_repo(Path(tmp))
            snapshot = collect_status_snapshot(repo)
            html_text = render_dashboard_html(snapshot)

            dom = _run_dashboard_js_in_node(
                html_text,
                "console.log(JSON.stringify({ nodes: getEl('nodes').innerHTML }));",
            )
            nodes_html = str(dom["nodes"])
            self.assertIn("gemini-4-hydrogen-medium", nodes_html)
            self.assertIn("claude-sonnet-5-5", nodes_html)
            self.assertIn("scripts/verify_core.sh", nodes_html)
            self.assertIn("enforce", nodes_html)

            # Undeclared team still shows default models and repo verification settings.
            self.assertIn("default", nodes_html)
            self.assertIn("scripts/verify_local.sh", nodes_html)
            self.assertIn("repo", nodes_html)
            self.assertIn("warn", nodes_html)

    def test_dashboard_escapes_team_profile_fields(self) -> None:
        snapshot = {
            "schema": "auto-dev-status/2",
            "repo": {"head": "abc1234", "branch": "main", "name": "demo"},
            "plan": {"path": "PLAN.md", "tasks": []},
            "teams": {
                "job_id": "job-1",
                "teams": [
                    {
                        "team_id": "sec",
                        "branch": "team/sec",
                        "owns": ["src/**"],
                        "profile": {
                            "maker": {"model": 'm<script>"x', "family": "other"},
                            "checker": None,
                            "verification": {
                                "verify_script": 'scripts/<bad>.sh',
                                "source": "team",
                                "red_first": "enforce",
                                "verify_timeout": 60,
                            },
                        },
                    }
                ],
            },
            "attention": [],
            "backlog": {"sec": []},
            "timeline": [],
        }
        html_text = render_dashboard_html(snapshot)
        dom = _run_dashboard_js_in_node(
            html_text,
            "console.log(JSON.stringify({ nodes: getEl('nodes').innerHTML }));",
        )
        nodes_html = str(dom["nodes"])
        self.assertNotIn("<script>", nodes_html)
        self.assertNotIn("<bad>", nodes_html)
        self.assertIn("&lt;script&gt;", nodes_html)
        self.assertIn("&lt;bad&gt;", nodes_html)


if __name__ == "__main__":
    unittest.main()
