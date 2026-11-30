"""モデルの系統の判定と、Maker と監査役の独立性の確認。"""

from __future__ import annotations


def detect_model_family(model_name: str) -> str:
    """モデル識別子から大分類ファミリ（gemini, claude, openai, mistral, llama, qwen, deepseek, mock等）を推定する。"""
    if not model_name:
        return "unknown"
    name = model_name.strip().lower()
    if "mock" in name:
        return "mock"
    if "gemini" in name:
        return "gemini"
    if any(k in name for k in ("claude", "opus", "sonnet", "haiku", "anthropic")):
        return "claude"
    if any(k in name for k in ("gpt", "o1", "o3", "o4", "openai")):
        return "openai"
    if "mistral" in name:
        return "mistral"
    if "llama" in name:
        return "llama"
    if "qwen" in name:
        return "qwen"
    if "deepseek" in name:
        return "deepseek"
    return "unknown"


def resolve_model_family(
    model_name: str,
    explicit_family: str | None = None,
) -> tuple[str, str]:
    """モデル識別子と明示系統から (family, family_source) を解決・検証する (DX-7)。"""
    inferred = detect_model_family(model_name)
    if explicit_family is None:
        return inferred, "inferred"
    if not isinstance(explicit_family, str):
        raise TypeError("explicit model family must be a string")
    norm = explicit_family.strip().lower()
    if not norm:
        raise ValueError("explicit model family cannot be empty or whitespace")
    if norm == "unknown":
        raise ValueError("explicit model family cannot be 'unknown'")
    if inferred != "unknown" and norm != inferred:
        model_label = model_name.strip() if isinstance(model_name, str) else ""
        raise ValueError(
            f"explicit family '{norm}' conflicts with built-in detected family '{inferred}' "
            f"for model '{model_label}'"
        )
    return norm, "explicit"


def resolve_model_family_safe(
    model_name: str,
    explicit_family: str | None = None,
) -> tuple[str, str, str | None]:
    """resolve_model_family の非送出ラッパー。(family, family_source, error_msg) を返す。"""
    try:
        fam, src = resolve_model_family(model_name, explicit_family)
        return fam, src, None
    except (ValueError, TypeError) as err:
        fallback_fam = detect_model_family(model_name)
        fallback_src = "explicit" if explicit_family is not None else "inferred"
        return fallback_fam, fallback_src, str(err)


def verify_model_independence(
    maker_model: str,
    auditor_model: str,
    allow_same_model_override: bool = False,
    strict: bool = True,
    maker_family: str | None = None,
    auditor_family: str | None = None,
) -> tuple[bool, str]:
    """MakerモデルとAuditor/Checkerモデルの独立性を検証する (AGENTS.md Rule 6 / EEE.1 / FFF.3 / DX-7)。"""
    if not maker_model or not maker_model.strip():
        return False, "INDEPENDENT_AUDIT_VIOLATION: maker_model cannot be empty or whitespace"
    if not auditor_model or not auditor_model.strip():
        return False, "INDEPENDENT_AUDIT_VIOLATION: auditor_model cannot be empty or whitespace"

    m_norm = maker_model.strip()
    a_norm = auditor_model.strip()

    try:
        m_fam, _ = resolve_model_family(m_norm, maker_family)
        a_fam, _ = resolve_model_family(a_norm, auditor_family)
    except (ValueError, TypeError) as err:
        return False, f"INDEPENDENT_AUDIT_VIOLATION: {err}"

    if allow_same_model_override:
        return True, f"Override enabled: Maker='{m_norm}', Auditor='{a_norm}'"

    if m_norm.lower() == a_norm.lower():
        msg = (
            f"INDEPENDENT_AUDIT_VIOLATION: maker_model '{m_norm}' and auditor_model '{a_norm}' are identical. "
            "AGENTS.md Rule 6 forbids self-audit by the identical model."
        )
        return False, msg

    if strict and (m_fam == "unknown" or a_fam == "unknown"):
        msg = (
            f"INDEPENDENT_AUDIT_VIOLATION: Unrecognized model family (Maker='{m_norm}' -> '{m_fam}', "
            f"Auditor='{a_norm}' -> '{a_fam}'). Cannot guarantee cross-model independence."
        )
        return False, msg

    if m_fam != "mock" and m_fam != "unknown" and m_fam == a_fam:
        msg = (
            f"INDEPENDENT_AUDIT_VIOLATION: maker_model '{m_norm}' and auditor_model '{a_norm}' "
            f"belong to the same family '{m_fam}'. AGENTS.md Rule 6 requires cross-model audit "
            "from distinct families (e.g., Gemini Maker vs Claude Opus Auditor)."
        )
        return False, msg

    return (
        True,
        f"Independent audit policy satisfied: Maker family '{m_fam}' ({m_norm}) vs Auditor family '{a_fam}' ({a_norm}).",
    )
