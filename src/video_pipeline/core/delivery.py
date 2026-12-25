"""How a scene is said (#499): a closed list of intonations, each with the audio tag heard and accepted by the user.

The tag never enters ``Scene.text``: captions, fact-check, word counts and reviews do not see it. Do not add one
without the user listening to it, and never a laugh, a sigh, a noise or an accent: they add sound to the text.
"""

from __future__ import annotations

from typing import Any, Literal

Delivery = Literal["intrigued", "astonished", "tense", "somber", "awed"]

#: Id → (label on screen, tag sent to the voice). « neutral » is the absence of a delivery.
DELIVERIES: dict[str, tuple[str, str]] = {
    "intrigued": ("Intrigué", "[curious, intrigued]"),
    "astonished": ("Stupéfait", "[astonished]"),
    "tense": ("Tension", "[quietly confident, building tension]"),
    "somber": ("Grave", "[somber, slower]"),
    "awed": ("Émerveillé", "[awed, soft voice]"),
}
NEUTRAL = "neutral"
NEUTRAL_LABEL = "Neutre"
#: A video has a few played scenes only: if everything is played, nothing stands out.
MAX_PLAYED = 6
MAX_IN_A_ROW = 2


def known(value: object) -> str | None:
    """``value`` when it is a delivery of the list, else None (neutral): a hand-written script never fails."""
    return value if isinstance(value, str) and value in DELIVERIES else None


def scene_deliveries(scenes: list[Any]) -> list[str | None]:
    """The delivery of each scene of a ``script.json``."""
    return [known(s.get("delivery")) if isinstance(s, dict) else None for s in scenes]


def limit_deliveries(values: list[str | None], beats: list[str]) -> list[str | None]:
    """A proposal brought back to the rules: never three played scenes in a row, ``MAX_PLAYED`` at most.

    The hook and the payoff are dropped last.
    """
    kept = list(values)
    run = 0
    for i, value in enumerate(kept):
        run = run + 1 if value else 0
        if run > MAX_IN_A_ROW:
            kept[i], run = None, 0
    played = [i for i, value in enumerate(kept) if value]
    spare = sorted(played, key=lambda i: (beats[i] in ("hook", "payoff"), -i))
    for i in spare[: max(0, len(played) - MAX_PLAYED)]:
        kept[i] = None
    return kept
