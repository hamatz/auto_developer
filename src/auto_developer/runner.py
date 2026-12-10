from __future__ import annotations

import re
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from auto_developer.models import Task

_CHECKER_DECISION_LINE_RE = re.compile(r"^\s*(?:DECISION:\s*)?(APPROVE|REJECT)\s*$", re.IGNORECASE)
_CHECKER_REPRODUCE_LINE_RE = re.compile(r"^\s*REPRODUCE:\s*(.+?)\s*$")
_CHECKER_NOTE_LINE_RE = re.compile(r"^\s*NOTE:\s*(.+?)\s*$")

_CONFIRMATION_POSITIVE_ENDINGS: tuple[str, ...] = (
    "問題ありません",
    "問題ない",
    "問題ではない",
    "問題はありません",
    "適切です",
    "適切である",
    "適切なテスト",
    "妥当です",
    "妥当な扱い",
    "SPEC どおり",
    "SPEC のとおり",
    "SPEC の表記どおり",
    "範囲内",
    "範囲に収まって",
    "確認済み",
    "確認されている",
    "確認されています",
    "改ざんや無効化はなく",
    "改ざんや無効化はありません",
    "改ざんや無効化は見当たりません",
    "合っている",
    "一致しています",
    "沿っています",
    "足りる",
    "差戻しにはしない",
    "問題には当たりません",
    "拾えています",
    "固定されています",
    "固定しています",
)
_CONFIRMATION_STRONG_PROBLEMS: tuple[str, ...] = (
    "おそれ",
    "確認したい",
    "確認してほしい",
    "望ましい",
    "してください",
    "SPEC にない",
    "SPEC に書かれていない",
    "SPEC の定義にない",
    "SPEC より",
    "実害は小さい",
    "分からない",
    "なりうる",
    "保守しやすい",
    "確かめていません",
    "確かめられていない",
    "検査していません",
    "見ていません",
    "読み取れない",
    "確認できない",
    "確認できません",
    "効かない",
    "壊れる",
    "副作用",
    "拡大解釈",
    "不要な",
    "不要。",
    "検討してもよい",
    "考えるとよい",
    "移すとよい",
    "実態と合わない",
    "合わない場合がある",
    "少し広い",
    "範囲より広い",
    "止める理由にはしません",
    "許容範囲",
    "境界の挙動として残ります",
    "否めない",
)
_CONFIRMATION_ADVERSATIVES: tuple[str, ...] = (
    "が、",
    "けど、",
    "けれど、",
    "けれども、",
    "ものの、",
    "一方で、",
    "一方、",
    "とはいえ、",
)
_CONFIRMATION_WEAK_PROBLEMS: tuple[str, ...] = (
    "外れ",
    "弱い",
    "ずれ",
    "合わない",
    "壊れ",
    "不要",
    "ただし",
)


def parse_checker_notes(output: str, limit: int = 10, max_chars: int = 500) -> list[str]:
    """GATE-32: Checker 出力から NOTE: <内容> 行を先頭から limit 件まで（各 max_chars 文字まで）抽出する。"""
    notes: list[str] = []
    for line in output.splitlines():
        m = _CHECKER_NOTE_LINE_RE.match(line)
        if m:
            note = m.group(1).strip()
            if note:
                notes.append(note[:max_chars])
                if len(notes) >= limit:
                    break
    return notes


def _tail_after_last_adversative(sentence: str) -> str:
    """GATE-41: 最後の文に逆接があれば、最後の逆接より後ろの部分だけを返す。"""
    best_end = -1
    for sep in _CONFIRMATION_ADVERSATIVES:
        idx = sentence.rfind(sep)
        if idx != -1 and idx + len(sep) > best_end:
            best_end = idx + len(sep)
    if best_end != -1:
        return sentence[best_end:]
    return sentence


def is_confirmation_note(note: str) -> bool:
    """GATE-40 / GATE-41: NOTE 行が問題なしの事実確認だけかどうかを判定する（保守的・偽陽性ゼロ優先）。"""
    text = note.strip()
    if not text:
        return False
    sentences = [s.strip() for s in text.split("。") if s.strip()]
    if not sentences:
        return False
    last = sentences[-1]
    earlier = "。".join(sentences[:-1])
    tail = _tail_after_last_adversative(last)
    if not any(phrase in tail for phrase in _CONFIRMATION_POSITIVE_ENDINGS):
        return False
    if any(phrase in text for phrase in _CONFIRMATION_STRONG_PROBLEMS):
        return False
    return not (earlier and any(phrase in earlier for phrase in _CONFIRMATION_WEAK_PROBLEMS))


def split_checker_notes(
    output: str,
    limit: int = 10,
    max_chars: int = 500,
) -> tuple[list[str], list[str]]:
    """GATE-40: Checker 出力の NOTE 行を (問題の指摘, 確認だけの行) に分けて返す。"""
    problem_notes: list[str] = []
    confirmation_notes: list[str] = []
    for note in parse_checker_notes(output, limit=limit, max_chars=max_chars):
        if is_confirmation_note(note):
            confirmation_notes.append(note)
        else:
            problem_notes.append(note)
    return problem_notes, confirmation_notes


def parse_reproduce_commands(output: str, limit: int = 3) -> list[str]:
    """GATE-26: Checker 出力から REPRODUCE: <コマンド> 行を先頭から limit 件まで抽出する。"""
    commands: list[str] = []
    for line in output.splitlines():
        m = _CHECKER_REPRODUCE_LINE_RE.match(line)
        if m:
            cmd = m.group(1).strip()
            if cmd:
                commands.append(cmd)
                if len(commands) >= limit:
                    break
    return commands


def parse_checker_decision(output: str) -> str | None:
    """GATE-5 / CORE-6: 出力全体が1つの JSON なら decision を使い、そうでなければ判定行のみから一意な判定を読み取る。"""
    import json

    stripped = output.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            data = json.loads(stripped)
            if isinstance(data, dict) and "decision" in data:
                dec = str(data["decision"]).strip().upper()
                if dec in ("APPROVE", "REJECT"):
                    return dec
                return None
        except json.JSONDecodeError:
            pass

    decisions: set[str] = set()
    for line in output.splitlines():
        m = _CHECKER_DECISION_LINE_RE.match(line)
        if m:
            decisions.add(m.group(1).upper())
    if len(decisions) == 1:
        return next(iter(decisions))
    return None


class RunnerAdapter(ABC):
    """AI エージェントセッション（Maker / Checker）の実行を抽象化するアダプター基底クラス。"""

    @abstractmethod
    def run_maker(self, task: Task, context: dict[str, Any]) -> tuple[int, str]:
        """Maker セッションを起動してタスクを実装させ、(exit_code, output) を返す。"""

    @abstractmethod
    def run_checker(self, task: Task, diff: str, spec_content: str) -> tuple[bool, str]:
        """Checker セッションを起動して独立査読を行わせ、(is_approved, explanation) を返す。"""


class MockRunnerAdapter(RunnerAdapter):
    """テストおよびドライラン用の決定論的 RunnerAdapter。"""

    def __init__(
        self,
        maker_exit_code: int = 0,
        maker_output: str = "Mock Maker executed successfully",
        checker_approve: bool = True,
        checker_reason: str | None = None,
    ) -> None:
        self.maker_exit_code = maker_exit_code
        self.maker_output = maker_output
        self.checker_approve = checker_approve
        if checker_reason is None:
            self.checker_reason = (
                "Mock Checker approved\nDECISION: APPROVE"
                if checker_approve
                else "Mock Checker rejected\nDECISION: REJECT"
            )
        else:
            self.checker_reason = checker_reason
        self.maker_calls: list[tuple[Task, dict[str, Any]]] = []
        self.checker_calls: list[tuple[Task, str, str]] = []

    def run_maker(self, task: Task, context: dict[str, Any]) -> tuple[int, str]:
        self.maker_calls.append((task, context))
        return self.maker_exit_code, self.maker_output

    def run_checker(self, task: Task, diff: str, spec_content: str) -> tuple[bool, str]:
        self.checker_calls.append((task, diff, spec_content))
        return self.checker_approve, self.checker_reason


class CommandRunnerAdapter(RunnerAdapter):
    """外部CLIコマンドやスクリプトを呼び出してエージェントを実行するアダプター。"""

    def __init__(
        self,
        maker_cmd_template: str = "",
        checker_cmd_template: str = "",
        timeout_sec: int = 600,
        cwd: Path | None = None,
        maker_model: str | None = None,
        checker_model: str | None = None,
    ) -> None:
        self.maker_cmd_template = maker_cmd_template
        self.checker_cmd_template = checker_cmd_template
        self.timeout_sec = timeout_sec
        self.cwd = cwd
        self.maker_model = maker_model
        self.checker_model = checker_model
        self.last_checker_output = ""

    def run_maker(self, task: Task, context: dict[str, Any]) -> tuple[int, str]:
        if not self.maker_cmd_template:
            return 1, "ERROR: No maker_cmd_template configured (Fail-Closed)"

        import json
        import os
        import tempfile

        lessons_text = str(context.get("lessons", "") or "")

        # 一時コンテキストファイルと教訓ファイルを作成
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            context_file = tmp_path / f"context_task_{task.task_id}.json"
            lessons_file = tmp_path / f"lessons_task_{task.task_id}.txt"

            context_data = dict(context)
            context_data["task_id"] = str(task.task_id)
            context_data["task_title"] = task.title
            context_file.write_text(
                json.dumps(context_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            lessons_file.write_text(lessons_text, encoding="utf-8")

            maker_model_str = str(self.maker_model or context.get("maker_model") or "")
            cmd_str = (
                self.maker_cmd_template
                .replace("{model}", maker_model_str)
                .replace("{task_id}", str(task.task_id))
                .replace("{task_title}", task.title)
                .replace("{attempt}", str(context.get("attempt", 1)))
                .replace("{prev_error}", str(context.get("prev_error", "")))
                .replace("{context_file}", str(context_file))
                .replace("{lessons_file}", str(lessons_file))
            )

            env = os.environ.copy()
            env["AUTO_DEV_LESSONS"] = lessons_text
            env["AUTO_DEV_TASK_ID"] = str(task.task_id)
            env["AUTO_DEV_TASK_TITLE"] = task.title
            env["AUTO_DEV_ATTEMPT"] = str(context.get("attempt", 1))
            env["AUTO_DEV_CONTEXT_FILE"] = str(context_file.resolve())
            env["AUTO_DEV_LESSONS_FILE"] = str(lessons_file.resolve())

            try:
                proc = subprocess.run(
                    ["bash", "-c", cmd_str],
                    cwd=self.cwd,
                    input=lessons_text,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=self.timeout_sec,
                )
                return proc.returncode, proc.stdout + "\n" + proc.stderr
            except subprocess.TimeoutExpired:
                return 124, f"Maker execution timed out after {self.timeout_sec}s"
            except Exception as e:  # noqa: BLE001
                return 1, f"Failed to execute Maker: {e}"

    def run_checker(
        self,
        task: Task,
        diff: str,
        spec_content: str,
        review_docs: list[tuple[str, str]] | None = None,
    ) -> tuple[bool, str]:
        if not self.checker_cmd_template:
            return False, "ERROR: No checker_cmd_template configured (Fail-Closed)"
        checker_model_str = str(self.checker_model or "")
        cmd_str = (
            self.checker_cmd_template
            .replace("{model}", checker_model_str)
            .replace("{task_id}", str(task.task_id))
            .replace("{task_title}", task.title)
        )
        stdin_text = f"--- DIFF ---\n{diff}\n--- SPEC ---\n{spec_content}"
        if review_docs:
            for doc_path, doc_content in review_docs:
                stdin_text += f"\n--- TEAM REVIEW DOC: {doc_path} ---\n{doc_content}"
        try:
            proc = subprocess.run(
                ["bash", "-c", cmd_str],
                cwd=self.cwd,
                input=stdin_text,
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_sec,
            )
            output = proc.stdout + "\n" + proc.stderr
            self.last_checker_output = output
            if proc.returncode != 0:
                return False, f"Checker process failed with exit {proc.returncode}:\n{output}"

            parsed_dec = parse_checker_decision(output)
            if parsed_dec is not None:
                import json

                stripped = output.strip()
                if stripped.startswith("{") and stripped.endswith("}"):
                    try:
                        data = json.loads(stripped)
                        if isinstance(data, dict) and "decision" in data:
                            findings = data.get("findings", [])
                            findings_str = f" | Findings: {findings}" if findings else ""
                            return parsed_dec == "APPROVE", f"Structured JSON: {parsed_dec}{findings_str}"
                    except json.JSONDecodeError:
                        pass
                return parsed_dec == "APPROVE", stripped
            return False, output.strip()
        except subprocess.TimeoutExpired:
            return False, f"Checker timed out after {self.timeout_sec}s"
        except Exception as e:  # noqa: BLE001
            return False, f"Failed to execute Checker: {e}"
