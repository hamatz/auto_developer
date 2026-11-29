"""STAT-15: 検証失敗・査読不承認後の直し時間を Maker 区間として扱うことを検証する。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest

from auto_developer.dashboard import _build_replay_payload, render_dashboard_html
from auto_developer.status import STATUS_SCHEMA

_SNAPSHOT_RE = re.compile(
    r'<script[^>]*id="snapshot"[^>]*>(.*?)</script>',
    re.DOTALL,
)
_MAIN_SCRIPT_RE = re.compile(
    r'<script>\s*(\(\(\)\s*=>\s*\{.*?\}\)\(\);)\s*</script>',
    re.DOTALL,
)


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


def _make_snapshot(timeline: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema": STATUS_SCHEMA,
        "repo": {"head": "abc1234", "branch": "main"},
        "plan": {"path": "PLAN.md", "tasks": []},
        "teams": None,
        "attention": [],
        "backlog": {"plan": [{"task_id": "1", "title": "Task One", "status": "completed"}]},
        "timeline": timeline,
    }


class TestStat15RetryMakerInterval(unittest.TestCase):
    def test_verify_failure_over_10m_fix_not_compressed_and_counted_as_maker(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                # 60s Maker + 60s Verify (FAILED)
                {"ts": 1120.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "FAILED", "duration_sec": 60.0},
                # No task_start: 700s (> 600s) Maker fix + 60s Verify (PASSED) -> 760s
                {"ts": 1880.0, "event": "verify_step", "task_id": "1", "attempt": 2, "result": "PASSED", "duration_sec": 60.0},
                {"ts": 1940.0, "event": "checker_review", "task_id": "1", "attempt": 2, "decision": "APPROVE"},
                {"ts": 1941.0, "event": "commit_step", "task_id": "1", "commit": "1111111"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        # Fix interval (700s > 600s) MUST NOT be compressed into a gray gap
        self.assertEqual(payload["gaps"], [])
        self.assertEqual(payload["duration"], 941.0)

        bd = payload["time_breakdown"]
        # Maker = 60s (initial) + 700s (fix after FAILED) = 760s
        self.assertEqual(bd["maker_sec"], 760.0)
        self.assertEqual(bd["verify_sec"], 120.0)
        self.assertEqual(bd["checker_sec"], 60.0)

        html_text = render_dashboard_html(snapshot)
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
        self.assertEqual(gantt_svg.count('fill="var(--gap-bg)"'), 0)
        maker_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--maker\)"', gantt_svg)]
        # Initial Maker (60s) + Fix Maker (700s)
        self.assertEqual(len(maker_widths), 2)
        self.assertAlmostEqual(maker_widths[1] / maker_widths[0], 700.0 / 60.0, places=2)

    def test_checker_reject_over_10m_fix_not_compressed_and_counted_as_maker(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                # 60s Maker + 60s Verify (PASSED)
                {"ts": 1120.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "PASSED", "duration_sec": 60.0},
                # 60s Checker (REJECT)
                {"ts": 1180.0, "event": "checker_review", "task_id": "1", "attempt": 1, "decision": "REJECT"},
                # No task_start: 700s (> 600s) Maker fix + 60s Verify (PASSED) -> 760s
                {"ts": 1940.0, "event": "verify_step", "task_id": "1", "attempt": 2, "result": "PASSED", "duration_sec": 60.0},
                {"ts": 2000.0, "event": "checker_review", "task_id": "1", "attempt": 2, "decision": "APPROVE"},
                {"ts": 2001.0, "event": "commit_step", "task_id": "1", "commit": "1111111"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        self.assertEqual(payload["gaps"], [])
        self.assertEqual(payload["duration"], 1001.0)

        bd = payload["time_breakdown"]
        # Maker = 60s (initial) + 700s (fix after REJECT) = 760s
        self.assertEqual(bd["maker_sec"], 760.0)
        self.assertEqual(bd["verify_sec"], 120.0)
        self.assertEqual(bd["checker_sec"], 120.0)

        html_text = render_dashboard_html(snapshot)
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
        self.assertEqual(gantt_svg.count('fill="var(--gap-bg)"'), 0)
        maker_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--maker\)"', gantt_svg)]
        self.assertEqual(len(maker_widths), 2)
        self.assertAlmostEqual(maker_widths[1] / maker_widths[0], 700.0 / 60.0, places=2)

    def test_passed_verify_without_review_and_approve_still_compress_idle_gaps(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1"},
                {"ts": 1100.0, "event": "verify_step", "task_id": "1", "result": "PASSED", "duration_sec": 60.0},
                # 1200s idle after PASSED verify (no review) -> SHOULD compress
                {"ts": 2360.0, "event": "verify_step", "task_id": "1", "result": "PASSED", "duration_sec": 60.0},
                {"ts": 2400.0, "event": "checker_review", "task_id": "1", "decision": "APPROVE"},
                # 1200s idle after APPROVE -> SHOULD compress
                {"ts": 3600.0, "event": "task_start", "task_id": "2"},
                {"ts": 3660.0, "event": "commit_step", "task_id": "2", "commit": "2222222"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        self.assertEqual(len(payload["gaps"]), 2)
        bd = payload["time_breakdown"]
        # Maker = 40s (task 1) + 60s (task 2) = 100s (idle gaps NOT counted as Maker)
        self.assertEqual(bd["maker_sec"], 100.0)

    def test_verify_failure_followed_by_task_start_compresses_gap_and_starts_maker_at_task_start(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                # 60s Maker + 60s Verify (FAILED)
                {"ts": 1120.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "FAILED", "duration_sec": 60.0},
                # run path: 700s (> 600s) idle before next task_start -> SHOULD compress as gap
                {"ts": 1820.0, "event": "task_start", "task_id": "1", "attempt": 2},
                # 60s Maker + 60s Verify (PASSED)
                {"ts": 1940.0, "event": "verify_step", "task_id": "1", "attempt": 2, "result": "PASSED", "duration_sec": 60.0},
                {"ts": 2000.0, "event": "checker_review", "task_id": "1", "attempt": 2, "decision": "APPROVE"},
                {"ts": 2001.0, "event": "commit_step", "task_id": "1", "commit": "1111111"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        self.assertEqual(len(payload["gaps"]), 1)
        self.assertEqual(payload["gaps"][0]["label"], "+12m gap")
        # 120 + 3 (compressed 700s gap) + 120 + 60 + 1 = 304s
        self.assertEqual(payload["duration"], 304.0)

        bd = payload["time_breakdown"]
        # Maker = 60s (attempt 1) + 60s (attempt 2 from task_start) = 120s
        self.assertEqual(bd["maker_sec"], 120.0)
        self.assertEqual(bd["verify_sec"], 120.0)
        self.assertEqual(bd["checker_sec"], 60.0)

        html_text = render_dashboard_html(snapshot)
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
        self.assertEqual(gantt_svg.count('fill="var(--gap-bg)"'), 1)
        maker_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--maker\)"', gantt_svg)]
        self.assertEqual(len(maker_widths), 2)
        self.assertAlmostEqual(maker_widths[1] / maker_widths[0], 1.0, places=2)

    def test_checker_reject_followed_by_task_start_compresses_gap_and_starts_maker_at_task_start(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                # 60s Maker + 60s Verify (PASSED)
                {"ts": 1120.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "PASSED", "duration_sec": 60.0},
                # 60s Checker (REJECT)
                {"ts": 1180.0, "event": "checker_review", "task_id": "1", "attempt": 1, "decision": "REJECT"},
                # run path: 700s (> 600s) idle before next task_start -> SHOULD compress as gap
                {"ts": 1880.0, "event": "task_start", "task_id": "1", "attempt": 2},
                # 60s Maker + 60s Verify (PASSED)
                {"ts": 2000.0, "event": "verify_step", "task_id": "1", "attempt": 2, "result": "PASSED", "duration_sec": 60.0},
                {"ts": 2060.0, "event": "checker_review", "task_id": "1", "attempt": 2, "decision": "APPROVE"},
                {"ts": 2061.0, "event": "commit_step", "task_id": "1", "commit": "1111111"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        self.assertEqual(len(payload["gaps"]), 1)
        self.assertEqual(payload["gaps"][0]["label"], "+12m gap")
        # 120 + 60 + 3 (compressed 700s gap) + 120 + 60 + 1 = 364s
        self.assertEqual(payload["duration"], 364.0)

        bd = payload["time_breakdown"]
        self.assertEqual(bd["maker_sec"], 120.0)
        self.assertEqual(bd["verify_sec"], 120.0)
        self.assertEqual(bd["checker_sec"], 120.0)

        html_text = render_dashboard_html(snapshot)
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
        self.assertEqual(gantt_svg.count('fill="var(--gap-bg)"'), 1)
        maker_widths = [float(m) for m in re.findall(r'width="([^"]+)"[^>]*fill="var\(--maker\)"', gantt_svg)]
        self.assertEqual(len(maker_widths), 2)
        self.assertAlmostEqual(maker_widths[1] / maker_widths[0], 1.0, places=2)

    def test_verify_failure_followed_by_review_counts_checker_not_maker(self) -> None:
        snapshot = _make_snapshot(
            [
                {"ts": 1000.0, "event": "task_start", "task_id": "1", "attempt": 1},
                {"ts": 1120.0, "event": "verify_step", "task_id": "1", "attempt": 1, "result": "FAILED", "duration_sec": 60.0},
                # Hypothetical review right after failed verify -> Checker interval, not Maker
                {"ts": 1820.0, "event": "checker_review", "task_id": "1", "attempt": 1, "decision": "REJECT"},
                {"ts": 1880.0, "event": "verify_step", "task_id": "1", "attempt": 2, "result": "PASSED", "duration_sec": 30.0},
                {"ts": 1910.0, "event": "checker_review", "task_id": "1", "attempt": 2, "decision": "APPROVE"},
            ]
        )
        payload = _build_replay_payload(snapshot)
        self.assertEqual(payload["gaps"], [])
        bd = payload["time_breakdown"]
        # Maker = 60s (initial) + 30s (after REJECT, 1820..1850) = 90s
        self.assertEqual(bd["maker_sec"], 90.0)
        self.assertEqual(bd["verify_sec"], 90.0)
        # Checker = 700s (1120..1820) + 30s (1880..1910) = 730s
        self.assertEqual(bd["checker_sec"], 730.0)


if __name__ == "__main__":
    unittest.main()
