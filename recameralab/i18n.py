"""Tiny runtime translation layer for the reCameraLab UI and CLI.

Source strings are written in Simplified Chinese.  ``zh`` uses them verbatim;
``en`` and ``ko`` are looked up in :mod:`recameralab.translations`.  A missing
key falls back to English, then to the Chinese source, so a partial table can
never produce an empty label.
"""
from __future__ import annotations

from typing import Any

LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "zh": "简体中文",
    "ko": "한국어",
}
DEFAULT_LANGUAGE = "en"

_current = DEFAULT_LANGUAGE


def normalize(language: str | None) -> str:
    lang = str(language or "").strip().lower()
    if lang.startswith("zh"):
        return "zh"
    if lang.startswith("ko"):
        return "ko"
    if lang.startswith("en"):
        return "en"
    return DEFAULT_LANGUAGE


def set_language(language: str | None) -> str:
    global _current
    _current = normalize(language)
    return _current


def get_language() -> str:
    return _current


def tr(text: str, **kwargs: Any) -> str:
    """Translate *text* for the current language.

    Keyword arguments are applied with ``str.format`` after translation, so
    placeholders such as ``{ip}`` must survive translation unchanged.
    """
    if not text:
        return text
    if _current == "zh":
        out = text
    else:
        from .translations import TRANSLATIONS

        table = TRANSLATIONS.get(_current, {})
        out = table.get(text)
        if out is None and _current != "en":
            out = TRANSLATIONS.get("en", {}).get(text)
        if out is None:
            out = text
    if kwargs:
        try:
            out = out.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass
    return out

def list_sep() -> str:
    """Separator for joined lists (Chinese ideographic comma vs. ASCII)."""
    return "、" if _current == "zh" else ", "
