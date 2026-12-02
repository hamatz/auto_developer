"""RPT-16: 記録ファイルの寛容な読み込みユーティリティ。"""

from __future__ import annotations

from pathlib import Path


def read_text_lenient(path: Path | str) -> str | None:
    """記録ファイルを UTF-8 として読み、ない・読めないときは None を返す。

    UTF-8 として不正なバイト列は置換文字（U+FFFD）に置き換え、例外にしない。
    """
    p = Path(path)
    try:
        if not p.is_file():
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
