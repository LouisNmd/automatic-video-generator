"""The key word of a scene: where the voice says it, and why a word cannot be one."""

from __future__ import annotations

from .text import normalize
from .timeline import WordTiming

#: A key word is a word or a short group.
EMPHASIS_MAX_WORDS = 3


def emphasis_words(emphasis: str) -> list[str]:
    return [token for token in (normalize(part) for part in emphasis.split()) if token]


def find_emphasis(words: list[WordTiming], emphasis: str) -> int | None:
    """Index (in ``words``) of the first word where the key word, or group of words, is spoken."""
    wanted = emphasis_words(emphasis)
    if not wanted:
        return None
    heard = [normalize(word.text) for word in words]
    for start in range(len(heard) - len(wanted) + 1):
        if heard[start : start + len(wanted)] == wanted:
            return start
    return None


def emphasis_problem(text: str, emphasis: str) -> str | None:
    """Why ``emphasis`` cannot be the key word of a scene reading ``text`` (French), or None when it can."""
    wanted = emphasis_words(emphasis)
    if not wanted:
        return None
    if len(wanted) > EMPHASIS_MAX_WORDS:
        return f"le mot clé fait {len(wanted)} mots, {EMPHASIS_MAX_WORDS} au plus"
    spoken = [normalize(word) for word in text.split()]
    if not any(spoken[i : i + len(wanted)] == wanted for i in range(len(spoken))):
        return f"le mot clé « {emphasis.strip()} » n'est pas dans le texte de la scène"
    return None
