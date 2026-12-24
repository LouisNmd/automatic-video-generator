"""The style pass on a script Claude has just written (#369): one call, on the spoken texts only.

The pass may only change how things are said. Offline guards put the draft back, scene by scene, when a number or
a name moves, and entirely when a writing rule breaks.
"""

from __future__ import annotations

import re
from typing import Any

from ...core.numbers_fr import Atom, Parser, split_words
from ...core.script_models import hook_sentence
from .script_rewrite import Rewrite, SceneRewrite

_SENTENCE_START = re.compile(r"(^|[.!?…:«]\s*)$")
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def numbers_in(text: str) -> set[int]:
    """The numbers said by ``text``, written in words or in digits (« un » alone is an article)."""
    found = {int(n) for n in re.findall(r"\d+", text)}
    words = [part.lower() for word in text.split() for part in split_words(word)[1].split("-") if part]
    parser = Parser([Atom(word, 0) for word in words])
    i = 0
    while i < len(words):
        number = parser.number(i)
        if number is None:
            i += 1
            continue
        if number[0] != 1:
            found.add(number[0])
        i = number[1]
    return found


def capitalised(text: str) -> list[tuple[str, bool]]:
    """The capitalised words of ``text``, each with « it opens a sentence »."""
    return [
        (match.group(), bool(_SENTENCE_START.search(text[: match.start()])))
        for match in _WORD.finditer(text)
        if match.group()[0].isupper()
    ]


def names_of(script: dict[str, Any]) -> set[str]:
    """The proper nouns of a script: the words written with a capital in the middle of a sentence."""
    texts: list[str] = []
    for scene in script.get("scenes") or []:
        texts += [str(scene.get("text", "")), *map(str, scene.get("claims") or [])]
    texts += [str(essential.get("fact", "")) for essential in script.get("essentials") or []]
    return {word for text in texts for word, opening in capitalised(text) if not opening}


def fact_problem(before: str, after: str, names: set[str]) -> str | None:
    """Why ``after`` does not say the same facts as ``before`` (French), or None."""
    old, new = numbers_in(before), numbers_in(after)
    if old != new:
        changed = ", ".join(str(n) for n in sorted(old ^ new))
        return f"nombre changé ({changed})"
    kept = {word for word, _ in capitalised(after)}
    lost = sorted({word for word, _ in capitalised(before) if word in names} - kept)
    if lost:
        return f"nom disparu ({', '.join(lost)})"
    invented = sorted({word for word, opening in capitalised(after) if not opening} - names)
    if invented:
        return f"nom ajouté ({', '.join(invented)})"
    return None


def _asks(text: str) -> bool:
    return hook_sentence(text).sentence.endswith("?")


def guard_facts(draft: dict[str, Any], proposal: Rewrite) -> tuple[list[SceneRewrite], list[str]]:
    """The scenes of the proposal that keep their facts, and why the others are refused (with those linked to them).

    The claims of the draft are kept: the facts are the same, so they are still what must be checked.
    """
    names = names_of(draft)
    refused: dict[int, str] = {}
    for scene in proposal.scenes:
        problem = fact_problem(scene.before, scene.after, names)
        if scene.index == 0 and not problem and _asks(scene.before) and not _asks(scene.after):
            problem = "l'accroche n'est plus une question"
        if problem:
            refused.setdefault(scene.group, f"scène {scene.index + 1} : {problem}")
    kept = [s for s in proposal.scenes if s.group not in refused]
    for scene in kept:
        scene.claims = list(draft["scenes"][scene.index].get("claims") or [])
    return kept, list(refused.values())
