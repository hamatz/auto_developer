"""STAT-14: ガントチャートの検証区間・間引き対象・灰色帯・時間内訳を検証する。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from auto_developer.dashboard import _build_replay_payload, render_dashboard_html
from auto_developer.status import STATUS_SCHEMA, collect_status_snapshot

_SNAPSHOT_RE = re.compile(
    r'<script[^>]*id="snapshot"[^>]*>(.*?)</script>',
    re.DOTALL,
)
_MAIN_SCRIPT_RE = re.compile(
    r'<script>\s*(\(\(\)\s*=>\s*\{.*?\}\)\(\);)\s*</script>',
    re.DOTALL,
)


def _extract_embedded_snapshot(html_text: str) -> dict[str, object]:
    m = _SNAPSHOT_RE.search(html_text)
    if m is None:
        raise AssertionError("Embedded <script id='snapshot'> not found")
    return json.loads(m.group(1))


def _run_dashboard_js_in_node(html_text: str, harness_js: str) -> dict[str, object]:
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
        check=True,
        timeout=15,
    )
    return json.loads(proc.stdout)


class TestStat14GanttDuration(unittest.TestCase):
    def test_status_snapshot_preserves_verify_duration_sec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
            (repo / "SPEC.md").write_text("# Spec\n", encoding="utf-8")
            (repo / "PLAN.md").write_text(
                "# PLAN.md\n\n## 現在の目標\n- Phase 86\n\n## ステップ\n- [ ] 1. Step one\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "SPEC.md", "PLAN.md"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

            ev_dir = repo / ".git" / "nightly_evidence"
            ev_dir.mkdir(parents=True, exist_ok=True)
            events = [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                {"ts": 1960.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "PASSED", "duration_sec": 900.0},
                {"ts": 2020.0, "event": "checker_review", "task_id": "1", "attempt": 1, "decision": "APPROVE"},
            ]
            (ev_dir / "events.jsonl").write_text(
                "\n".join(json.dumps(e) for e in events) + "\n",
                encoding="utf-8",
            )

            snap = collect_status_snapshot(repo)
            verify_events = [e for e in snap["timeline"] if e.get("event") == "verify_step"]
            self.assertEqual(len(verify_events), 1)
            self.assertEqual(verify_events[0].get("duration_sec"), 900.0)

    def test_15m_verify_not_compressed_and_proportional_segments_with_breakdown(self) -> None:
        snapshot = {
            "schema": STATUS_SCHEMA,
            "repo": {"head": "abc1234", "branch": "main"},
            "plan": {"path": "PLAN.md", "tasks": []},
            "teams": None,
            "attention": [],
            "backlog": {
                "plan": [
                    {"task_id": "1", "title": "Task One", "status": "completed"},
                    {"task_id": "2", "title": "Task Two", "status": "completed"},
                ]
            },
            "timeline": [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                # 60s Maker + 900s (15m) Verify = 960s (> 600s, MUST NOT be compressed)
                {"ts": 1960.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "PASSED", "duration_sec": 900.0},
                # 60s Checker
                {"ts": 2020.0, "event": "checker_review", "task_id": "1", "attempt": 1, "decision": "APPROVE"},
                {"ts": 2021.0, "event": "commit_step", "task_id": "1", "commit": "1111111", "additions": 10, "deletions": 2},
                # 1200s (20m) idle gap between tasks -> SHOULD be compressed to 3s in gray
                {"ts": 3221.0, "event": "task_start", "task_id": "2", "attempt": 1},
                {"ts": 3251.0, "event": "commit_step", "task_id": "2", "commit": "2222222", "additions": 5, "deletions": 0},
            ],
        }
        payload = _build_replay_payload(snapshot)

        # 1. verify event carries duration_sec
        verify_ev = [e for e in payload["events"] if e["kind"] == "verify"]
        self.assertEqual(len(verify_ev), 1)
        self.assertEqual(verify_ev[0].get("duration_sec"), 900.0)

        # 2. Only the 1200s idle gap between tasks is compressed; Maker+Verify (960s) is NOT compressed
        self.assertEqual(len(payload["gaps"]), 1)
        self.assertEqual(payload["gaps"][0]["label"], "+20m gap")
        # Total replay duration: 960 + 60 + 1 + 3 (compressed 20m gap) + 30 = 1054s
        self.assertEqual(payload["duration"], 1054.0)

        # 3. Time breakdown in payload: Maker = 60 + 30 = 90s, Verify = 900s, Checker = 60s (total 1050s)
        bd = payload.get("time_breakdown")
        self.assertIsInstance(bd, dict)
        assert isinstance(bd, dict)
        self.assertEqual(bd["maker_sec"], 90.0)
        self.assertEqual(bd["verify_sec"], 900.0)
        self.assertEqual(bd["checker_sec"], 60.0)

        # 4. Rendered HTML has breakdown near Gantt and gray gap styling
        html_text = render_dashboard_html(snapshot)
        self.assertIn('id="g-breakdown"', html_text)
        self.assertIn("15m", html_text)
        self.assertIn("85.7%", html_text)

        # 5. JS Gantt rendering: Verify bar is 15x width of Maker/Checker task1 bars, gap is gray
        res = _run_dashboard_js_in_node(
            html_text,
            """
document.getElementById('scrub').value = 1000;
document.getElementById('scrub').oninput();
console.log(JSON.stringify({
  gantt: elements.get('gantt-svg').innerHTML,
}));
""",
        )
        gantt_svg = str(res["gantt"])
        # Gap rect uses gray (--gap-bg), NOT --review-bg
        self.assertEqual(gantt_svg.count('fill="var(--gap-bg)"'), 1)
        self.assertEqual(gantt_svg.count('fill="var(--review-bg)"'), 0)

        # Extract rect widths for maker, verify, review
        maker_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--maker\)"', gantt_svg)]
        verify_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="#7C3AED"', gantt_svg)]
        review_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--review\)"', gantt_svg)]
        self.assertEqual(len(maker_widths), 2)
        self.assertEqual(len(verify_widths), 1)
        self.assertEqual(len(review_widths), 1)
        # Task 1 Maker (60s) and Checker (60s) should be equal; Verify (900s) should be 15x wider
        self.assertAlmostEqual(verify_widths[0] / maker_widths[0], 15.0, places=2)
        self.assertAlmostEqual(verify_widths[0] / review_widths[0], 15.0, places=2)

    def test_checker_active_gap_not_compressed_and_idle_before_verify_without_task_start(self) -> None:
        snapshot = {
            "schema": STATUS_SCHEMA,
            "repo": {"head": "abc1234", "branch": "main"},
            "plan": {"path": "PLAN.md", "tasks": []},
            "teams": None,
            "attention": [],
            "backlog": {"plan": []},
            "timeline": [
                {"ts": 1000.0, "event": "task_start", "task_id": "1"},
                {"ts": 1100.0, "event": "verify_step", "task_id": "1", "result": "PASSED", "duration_sec": 60.0},
                # 700s (> 600s) inside Checker review -> MUST NOT be compressed
                {"ts": 1800.0, "event": "checker_review", "task_id": "1", "decision": "APPROVE"},
                {"ts": 1801.0, "event": "commit_step", "task_id": "1", "commit": "1111111"},
                # No task_start for task 2: 1200s idle + 900s verify -> only 1200s idle is compressed
                {"ts": 3901.0, "event": "verify_step", "task_id": "2", "result": "PASSED", "duration_sec": 900.0},
            ],
        }
        payload = _build_replay_payload(snapshot)
        self.assertEqual([g["label"] for g in payload["gaps"]], ["+20m gap"])
        # 100 + 700 + 1 + 3 (compressed 1200s idle) + 900 (verify) = 1704s
        self.assertEqual(payload["duration"], 1704.0)


if __name__ == "__main__":
    unittest.main()
