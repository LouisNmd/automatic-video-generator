"""Corrections that do not change what is heard (#302): the voice already paid for is kept.

``why_not`` is deliberately strict: it only authorises. The person still has to tick « ne change pas la
prononciation », because no code can listen to the take.

The take keeps its key on the texts it was read from (``scene_texts`` in ``voice/take.json``); ``accepted`` holds
the corrected text of each scene the person approved. Any other later edit no longer matches ``accepted``, so the
key changes and the voice is redone as before.
"""

from __future__ import annotations

import re
from typing import Any

from ...core.timeline import WordTiming

_TAG = re.compile(r"\[[^\]]*\]")
_EDGES = " .,;:!?…«»\"“”()—–-'"
#: Words that differ only by an accent nobody hears.
_SAME_SOUND = [{"a", "à"}, {"ou", "où"}, {"la", "là"}, {"u", "ù"}]
#: Bases whose final « s » is heard once written (fils, os, plus, sens, mars, ours, vis, tous, œufs, bœufs).
_HEARD_S = set(
    ["a", "o", "os", "fil", "fils", "plu", "plus", "sen", "mar", "our", "vi", "tou", "oeuf", "œuf", "boeuf", "bœuf"]
)
#: Capitalised words that are not proper names, so an agreement on them may be accepted.
_COMMON = {"il", "elle", "le", "la", "un", "une", "tout", "ce", "cette", "son", "mon", "leur", "petit", "grand"}
_NUMBERS = set(
    [
        "zéro",
        "un",
        "deux",
        "trois",
        "quatre",
        "cinq",
        "six",
        "sept",
        "huit",
        "neuf",
        "dix",
        "onze",
        "douze",
        "treize",
        "quatorze",
        "quinze",
        "seize",
        "vingt",
        "trente",
        "quarante",
        "cinquante",
        "soixante",
        "cent",
        "mille",
        "million",
        "milliard",
        "premier",
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ]
)
_VOWELS = tuple("aàâeéèêëiîïoôuûùyh")


def _words(text: str) -> list[str]:
    """The spoken words, punctuation around them removed, apostrophes unified."""
    cleaned = (token.replace("’", "'").strip(_EDGES) for token in _TAG.sub(" ", text).split())
    return [word for word in cleaned if word]


def _suffix_problem(short: str, long: str, previous: str, following: str) -> str | None:
    """Why adding (or removing) the end of ``long`` could be heard (None: it cannot)."""
    if not long.startswith(short) or len(short) < 1:
        return "ce n'est pas une simple terminaison muette"
    suffix = long[len(short) :]
    if suffix in ("e", "es"):
        return None if short[-1] in "éiu" else "le « e » ajouté peut faire entendre la consonne"
    if suffix == "s" or (suffix == "x" and short.endswith("u")):
        if short in _HEARD_S:
            return "la lettre finale se prononce dans ce mot"
    elif suffix in ("nt", "ent"):
        plural = previous in ("ils", "elles", "qui") or previous.endswith("s")
        if not (
            plural and ((suffix == "nt" and short.endswith("e")) or (suffix == "ent" and short[-1] not in "aeiouéy"))
        ):
            return "cette terminaison peut se prononcer"
    else:
        return "ce n'est pas une terminaison muette connue"
    if following.startswith(_VOWELS):
        return "elle change la liaison avec le mot suivant"
    return None


def why_not(voiced: str, current: str) -> str | None:
    """Why ``current`` may be read differently from ``voiced`` (None: same sound). In French, for the screen."""
    if _TAG.findall(voiced) != _TAG.findall(current):
        return "une étiquette audio a changé"
    before, after = _words(voiced), _words(current)
    if len(before) != len(after):
        return "un mot a été ajouté ou retiré"
    for i, (old, new) in enumerate(zip(before, after, strict=True)):
        a, b = old.lower(), new.lower()
        if a == b or {a, b} in _SAME_SOUND:
            continue
        change = f"« {old} » → « {new} » : "
        short, long = sorted((a, b), key=len)
        if any(c.isdigit() for c in a + b) or short in _NUMBERS or long in _NUMBERS:
            return change + "un nombre ou une date se relit toujours"
        if (old[0].isupper() or new[0].isupper()) and short not in _COMMON:
            return change + "un nom propre se relit toujours"
        previous = after[i - 1].lower() if i else ""
        following = after[i + 1].lower() if i + 1 < len(after) else ""
        problem = _suffix_problem(short, long, previous, following)
        if problem:
            return change + problem
    return None


def silent_equivalent(voiced: str, current: str) -> bool:
    """Whether ``current`` is heard exactly like ``voiced``."""
    return why_not(voiced, current) is None


def heard_texts(cached: Any, texts: list[str]) -> list[str]:
    """The texts the take was read from, for the scenes whose current text was accepted as a silent correction."""
    if not isinstance(cached, dict):
        return texts
    scenes, accepted = cached.get("scene_texts"), cached.get("accepted")
    if not isinstance(scenes, list) or not isinstance(accepted, dict) or len(scenes) != len(texts):
        return texts
    return [str(scenes[i]) if accepted.get(str(i)) == text else text for i, text in enumerate(texts)]


def retext(words: list[WordTiming], text: str) -> list[WordTiming]:
    """``words`` showing ``text``, with their timings unchanged (``text`` has the same spoken words)."""
    tokens = _TAG.sub(" ", text).split()
    if len(tokens) == len(words):
        return [w.model_copy(update={"text": t}) for w, t in zip(words, tokens, strict=True)]
    # Spacing of the punctuation changed: only the words proper are paired, the lone marks stay.
    spoken = iter(t for t in tokens if t.replace("’", "'").strip(_EDGES))
    return [
        w.model_copy(update={"text": next(spoken, w.text)}) if w.text.replace("’", "'").strip(_EDGES) else w
        for w in words
    ]
