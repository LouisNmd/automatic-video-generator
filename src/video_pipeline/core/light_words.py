"""What a description of a scene says of its light: day, night, darkness, and the thing that shines (#470).

Pure functions on English text, whole words only (``moonlight``, ``firefly`` or ``lamplighter`` name no source),
shared by the drawings (``engines/images``) and the 2D engine, so that neither loads the libraries of the other.
"""

from __future__ import annotations

import re

__all__ = ["DAY_WORDS", "LAMP_WORDS", "LIGHT_WORDS", "has_word", "is_daytime", "light_source", "night_wanting_light"]

DAY_WORDS = (
    "day",
    "daytime",
    "sunny",
    "sunlit",
    "sunshine",
    "morning",
    "noon",
    "midday",
    "afternoon",
    "blue sky",
    "clear sky",
)
LIGHT_WORDS = (
    "night", "dusk", "evening", "candle", "lantern", "lamp", "torch", "fire", "fireplace", "lit window", "lit windows"
)  # fmt: skip
#: The words of ``LIGHT_WORDS`` that name a thing that shines and is not a candle (played by the candles).
LAMP_WORDS = tuple(w for w in LIGHT_WORDS if w not in ("night", "dusk", "evening", "candle"))
_NIGHT_WORDS = ("night", "nighttime", "nightfall", "midnight", "dusk", "evening", "moonlit", "moonlight")
#: The story asks for the dark: no source is added.
_DARKNESS = re.compile(
    r"\b(darkness|pitch[- ](?:black|dark)|unlit|lightless|in the dark|no light|lights? (?:out|off)|blackout|"
    r"hides|hiding|hidden|blown[- ]out|extinguished|snuffed)\b",
    re.I,
)
#: A thing that shines, with the word that says which kind.
_SOURCE = re.compile(
    r"(?<!\bno )(?<!\bunlit )(?<!\bextinguished )(?<![\w-])"
    r"((?:(?:oil|gas|kerosene|paraffin|street|desk|table) )?lamps?|(?:wax )?candles?|lanterns?|torch(?:es)?|"
    r"street ?lights?|light ?bulbs?|camp ?fires?|fireplaces?|hearth|fire|lit windows?|moon)(?![\w-])",
    re.I,
)


def has_word(text: str, words: tuple[str, ...]) -> bool:
    """True when one of ``words`` is in ``text`` as a whole word, any case (``seabed`` is not ``sea``)."""
    lowered = text.lower()
    return any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in words)


def is_daytime(text: str) -> bool:
    """True when the description says daylight and names no artificial light (whole words, any case).

    ``birthday``, ``holiday`` or ``today`` do not count as ``day``. Nothing said means False.
    """
    words = text.lower()
    return has_word(words, DAY_WORDS) and not has_word(words, LIGHT_WORDS)


def _broad_day(text: str) -> bool:
    """Daylight and no word of the night: a lamp on a desk at noon does not make it a night scene."""
    words = text.lower()
    return has_word(words, DAY_WORDS) and not has_word(words, _NIGHT_WORDS)


def light_source(*texts: str) -> str | None:
    """The first visible source the texts name, or None: by day, in the dark that was asked for, or none named."""
    whole = " . ".join(texts)
    if _broad_day(whole) or _DARKNESS.search(whole):
        return None
    for text in texts:
        found = _SOURCE.search(text)
        if found:
            return found.group(1).lower()
    return None


def night_wanting_light(*texts: str) -> bool:
    """A night scene that names no source and does not ask for the dark."""
    whole = " . ".join(texts)
    return (
        has_word(whole.lower(), _NIGHT_WORDS)
        and not has_word(whole.lower(), DAY_WORDS)
        and not _DARKNESS.search(whole)
        and not _SOURCE.search(whole)
    )
