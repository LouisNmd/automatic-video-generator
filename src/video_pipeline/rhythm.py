"""Attention relances and key words of a script written by Claude (ticket #83).

A *relance* is a short connector that re-hooks the viewer (« Et là, tout bascule. », « Sauf que… »). They are
spoken, so they are found by their opening words, never by a model. The rules here only flag what a script written
by Claude must fix; a script edited by hand is never blocked by them (``validate_script(require_motion=False)``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .effects import emphasis_problem, normalize

if TYPE_CHECKING:
    from .script_models import Script

#: Openings of a sentence that re-hook the viewer, normalised (no case, accent or punctuation). Longest first so
#: « et pourtant » is not read as « et ». Extend this list rather than the prompt when a good connector is missing.
CONNECTORS: tuple[str, ...] = (
    "et la",
    "et pourtant",
    "mais voila",
    "sauf que",
    "du coup",
    "probleme",
    "resultat",
    "pourtant",
    "soudain",
    "alors",
    "mais",
    "or",
)

#: At most this share of the scenes may carry a key word: a word picked out in every scene picks out nothing.
EMPHASIS_MAX_SHARE = 0.8

_SENTENCE_START = re.compile(r"(?:^|(?<=[.!?…])\s+)")


def sentence_openings(text: str) -> list[list[str]]:
    """The normalised words of each sentence of ``text`` (punctuation and accents dropped)."""
    sentences = [part for part in _SENTENCE_START.split(text.strip()) if part.strip()]
    return [[normalize(word) for word in sentence.split() if normalize(word)] for sentence in sentences]


def connectors_in(text: str) -> list[str]:
    """The connectors that open a sentence of ``text``, in order (the entries of :data:`CONNECTORS`)."""
    found: list[str] = []
    for words in sentence_openings(text):
        for connector in CONNECTORS:
            size = len(connector.split())
            if words[:size] == connector.split():
                found.append(connector)
                break
    return found


def rhythm_problems(script: Script) -> list[str]:
    """The rhythm problems of a script just written by Claude (French messages, empty when it is fine)."""
    problems: list[str] = []
    seen: dict[str, int] = {}
    relances_in_story = 0
    for index, scene in enumerate(script.scenes):
        found = connectors_in(scene.text)
        if scene.beat in ("stakes", "turn"):
            relances_in_story += len(found)
        for connector in dict.fromkeys(found):
            if connector in seen:
                problems.append(
                    f"scène {index} : le mot de relance « {connector} » est déjà utilisé en scène {seen[connector]} "
                    "(varie les mots de liaison)"
                )
            else:
                seen[connector] = index
    if script.scenes and relances_in_story == 0:
        problems.append(
            "aucune relance d'attention dans les scènes stakes et turn : ajoute un mot de liaison "
            "(« Et là… », « Sauf que… », « Problème : ») toutes les 3 ou 4 scènes"
        )
    problems += emphasis_problems(script)
    return problems


def emphasis_problems(script: Script) -> list[str]:
    """A key word must be written in its scene, at most 3 words, and not picked out in nearly every scene."""
    problems: list[str] = []
    chosen = 0
    for index, scene in enumerate(script.scenes):
        if not (scene.emphasis or "").strip():
            continue
        chosen += 1
        problem = emphasis_problem(scene.text, scene.emphasis or "")
        if problem:
            problems.append(f"scène {index} : {problem}")
    if script.scenes and chosen > EMPHASIS_MAX_SHARE * len(script.scenes):
        problems.append(
            f"{chosen} scènes sur {len(script.scenes)} ont un mot clé : laisse `emphasis` vide pour une scène sur trois"
        )
    return problems


#: In ``varied`` pacing, the scene before the payoff must have at least this many more words than the average
#: scene of the stakes (a plain « longer » that a script can really show).
VARIED_MIN_GAP_WORDS = 2


def pacing_problems(script: Script, pacing: str) -> list[str]:
    """What a ``varied`` script must fix (nothing for ``regular``): short stakes, a longer scene before the payoff."""
    from .script_models import spoken_words  # lazy: this module is imported by script_models' callers

    if pacing != "varied":
        return []
    lengths = [len(spoken_words(scene.text)) for scene in script.scenes]
    stakes = [n for scene, n in zip(script.scenes, lengths, strict=True) if scene.beat == "stakes"]
    payoff = next((i for i, scene in enumerate(script.scenes) if scene.beat == "payoff"), None)
    if not stakes or payoff is None or payoff < 1:
        return []
    mean = sum(stakes) / len(stakes)
    if lengths[payoff - 1] < mean + VARIED_MIN_GAP_WORDS:
        return [
            f"rythme varié : la scène {payoff - 1} (juste avant la chute) fait {lengths[payoff - 1]} mots ; "
            f"elle doit être plus longue que la moyenne de la montée de stakes ({mean:.0f} mots) d'au moins "
            f"{VARIED_MIN_GAP_WORDS} mots"
        ]
    return []
