"""Korean and English texts. The engine only knows keys; wording lives here."""

from __future__ import annotations

import locale
import logging

from .strings import STRINGS
from .ui import UI

STRINGS.update(UI)

LANGUAGES = {"ko": "한국어", "en": "English"}
_log = logging.getLogger(__name__)
_lang = "ko"


def detect() -> str:
    try:
        code = (locale.getlocale()[0] or "").lower()
    except ValueError:
        code = ""
    return "en" if code.startswith("en") else "ko"


def set_language(code: str) -> None:
    global _lang
    _lang = code if code in LANGUAGES else "ko"


def language() -> str:
    return _lang


def tr(key: str, /, **values) -> str:
    """Text for ``key`` in the active language, with ``values`` filled in."""
    pair = STRINGS.get(key)
    if pair is None:
        _log.warning("missing translation: %s", key)
        return key
    text = pair[0 if _lang == "ko" else 1]
    if not values:
        return text
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        _log.warning("bad values for %s: %s", key, sorted(values))
        return text


def reason(item: tuple[str, dict] | None) -> str:
    """Text of a planner decision ``(key, values)``."""
    if item is None:
        return ""
    key, values = item
    if key == "guard.disabled":
        what = values.get("what")
        return tr(key, what=tr(f"guard.{what}"), value=values.get("value", 0.0), limit=values.get("limit", 0.0))
    if key == "why.artifacts":
        key = "why.artifacts_rate" if values.get("rate") else "why.artifacts_cutoff"
    return tr(key, **values)
