"""Whole-word tests on the English decor description, shared by every effect of the living decor (#274)."""

from __future__ import annotations

import re

__all__ = ["has_word"]


def has_word(text: str, words: tuple[str, ...]) -> bool:
    """True when one of ``words`` is in ``text`` as a whole word, any case (``seabed`` is not ``sea``)."""
    lowered = text.lower()
    return any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in words)
