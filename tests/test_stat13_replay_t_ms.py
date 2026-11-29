"""STAT-13: Tests for integer millisecond replay timestamps (t_ms)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from typing import Any

from auto_developer.dashboard import _build_replay_payload, render_dashboard_html
from auto_developer.status import STATUS_SCHEMA


def _make_snapshot(timeline: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": STATUS_SCHEMA,
        "repo": {"name": "demo", "branch": "main", "head": "abcdef1234567"},
        "plan": {
            "path": "PLAN.md",
            "tasks": [
                {"task_id": "1", "title": "First task", "status": "done"},
            ],
        },
        "backlog": {},
        "timeline": timeline,
        "attention": [],
    }


def _run_dashboard_js(html_text: str, harness_js: str) -> dict[str, Any]:
    node_bin = shutil.which("node")
    if not node_bin:
        raise unittest.SkipTest("node is not installed")
    snap_m = re.search(r'<script[^>]*id="snapshot"[^>]*>(.*?)</script>', html_text, re.DOTALL)
    assert snap_m is not None
    script_m = re.search(
        r'<script[^>]*id="snapshot"[^>]*>.*?</script>\s*<script>(.*?)</script>',
        html_text,
        re.DOTALL,
    )
    assert script_m is not None
    snapshot_text = snap_m.group(1)
    runner = f"""
const SNAPSHOT_TEXT = {json.dumps(snapshot_text)};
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
    return json.loads(proc.stdout.strip())


class TestStat13ReplayTMs(unittest.TestCase):
    """STAT-13: 再生の時刻をミリ秒の整数 (t_ms) で計算・出力し、JS も t_ms を優先すること。"""

    def test_events_and_gaps_emit_integer_t_ms_with_min_1000ms_spacing(self) -> None:
        # 6.4 - 5.4 in IEEE 754 float is 0.9999999999999991 < 1.0,
        # which previously caused float subtraction assertions to fail.
        timeline = [
            {"event": "task_start", "task_id": "1", "attempt": 1, "ts_ms": 1764380000000},
            {"event": "verify_step", "task_id": "1", "attempt": 1, "result": "PASSED", "ts_ms": 1764380005400},
            {"event": "checker_review", "task_id": "1", "attempt": 1, "decision": "APPROVE", "ts_ms": 1764380006400},
            {"event": "commit_step", "task_id": "1", "attempt": 1, "commit": "1234567", "ts_ms": 1764380006500},
            # > 10 minutes gap -> compressed to 3000 ms
            {"event": "task_start", "task_id": "1", "attempt": 2, "ts_ms": 1764380607500},
        ]
        payload = _build_replay_payload(_make_snapshot(timeline))
        events = payload["events"]
        gaps = payload["gaps"]

        self.assertEqual(len(events), 5)
        for ev in events:
            self.assertIn("t_ms", ev)
            self.assertIsInstance(ev["t_ms"], int)
            self.assertNotIsInstance(ev["t_ms"], bool)
            self.assertIn("t", ev)

        t_ms_list = [ev["t_ms"] for ev in events]
        self.assertEqual(t_ms_list, [0, 5400, 6400, 7400, 10400])
        for idx in range(1, len(events)):
            self.assertGreaterEqual(events[idx]["t_ms"] - events[idx - 1]["t_ms"], 1000)

        self.assertIn("duration_ms", payload)
        self.assertIsInstance(payload["duration_ms"], int)
        self.assertNotIsInstance(payload["duration_ms"], bool)
        self.assertEqual(payload["duration_ms"], 10400)
        self.assertEqual(payload["duration"], 10.4)

        self.assertEqual(len(gaps), 1)
        gap = gaps[0]
        self.assertIn("t0_ms", gap)
        self.assertIn("t1_ms", gap)
        self.assertIsInstance(gap["t0_ms"], int)
        self.assertIsInstance(gap["t1_ms"], int)
        self.assertEqual(gap["t0_ms"], 7400)
        self.assertEqual(gap["t1_ms"], 10400)
        self.assertEqual(gap["t0"], 7.4)
        self.assertEqual(gap["t1"], 10.4)

    def test_sub_millisecond_or_float_delta_never_drops_below_1000ms(self) -> None:
        # Sub-1000ms intervals must always advance by at least 1000ms in integer ms.
        timeline = [
            {"event": "task_start", "task_id": "1", "ts": 1764380000.0},
            {"event": "verify_step", "task_id": "1", "result": "PASSED", "ts": 1764380000.0004},
            {"event": "checker_review", "task_id": "1", "decision": "APPROVE", "ts": 1764380001.0008},
            {"event": "commit_step", "task_id": "1", "commit": "1234567", "ts": 1764380002.0012},
        ]
        payload = _build_replay_payload(_make_snapshot(timeline))
        events = payload["events"]
        for idx in range(1, len(events)):
            self.assertGreaterEqual(events[idx]["t_ms"] - events[idx - 1]["t_ms"], 1000)

    def test_empty_timeline_has_zero_duration_ms(self) -> None:
        payload = _build_replay_payload(_make_snapshot([]))
        self.assertEqual(payload["events"], [])
        self.assertEqual(payload["gaps"], [])
        self.assertEqual(payload["duration_ms"], 0)
        self.assertEqual(payload["duration"], 0.0)

    def test_js_prefers_t_ms_when_present(self) -> None:
        timeline = [
            {"event": "task_start", "task_id": "1", "attempt": 1, "ts_ms": 1764380000000},
            {"event": "commit_step", "task_id": "1", "attempt": 1, "commit": "1234567", "ts_ms": 1764380002000},
        ]
        html_text = render_dashboard_html(_make_snapshot(timeline))
        self.assertIn("t_ms", html_text)

        # Replace embedded snapshot with mismatched `t` vs `t_ms` to verify JS uses `t_ms`.
        snap_m = re.search(r'<script[^>]*id="snapshot"[^>]*>(.*?)</script>', html_text, re.DOTALL)
        assert snap_m is not None
        embedded = json.loads(snap_m.group(1))
        embedded["duration"] = 100.0
        embedded["duration_ms"] = 2000
        embedded["events"][0]["t"] = 90.0
        embedded["events"][0]["t_ms"] = 0
        embedded["events"][1]["t"] = 99.0
        embedded["events"][1]["t_ms"] = 2000
        modified_html = (
            html_text[: snap_m.start(1)]
            + json.dumps(embedded, ensure_ascii=False)
            + html_text[snap_m.end(1) :]
        )

        out = _run_dashboard_js(
            modified_html,
            """
            const scrubEl = getEl('scrub');
            scrubEl.value = 1000;
            scrubEl.oninput();
            const logText = getEl('log').innerHTML;
            const clockText = getEl('clock').textContent;
            console.log(JSON.stringify({ logText, clockText }));
            """,
        )
        self.assertEqual(out["clockText"], "00:02 / 00:02")
        self.assertIn("00:02", out["logText"])


if __name__ == "__main__":
    unittest.main()
