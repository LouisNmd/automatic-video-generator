"""Prompts of the layer drawings (#179). In English, with the video's style and the characters' references.

The text of the green background and of the walker are fixed by the project (the 22 drawings of rounds 3 to 5
were made with them): do not reword them without drawing again.
"""

from __future__ import annotations

from ..script_models import Character, Script, Staging

#: Added at the end of the prompt of every cut-out drawing (flat green background for the matte).
GREEN_RULE = (
    "Everything around the elements described above is a perfectly flat, uniform pure green background "
    "(#00FF00): nothing else is drawn, no extra decor, no cast shadow, no gradient. Nothing in the drawn "
    "elements is green. Every outline is closed and clean."
)

#: A walker: open hands. ``WALKER_CARRYING`` replaces the sentence on the hands when the character carries something.
WALKER_RULE = (
    "Strict side profile, full body, caught mid-stride. One leg clearly forward, one leg clearly back, with "
    "empty green visible between the legs from the crotch to the ground. The arm nearest to the viewer swings "
    "back, the other arm swings forward; both hands are open, empty and fully visible, away from the body. "
    "The lower edge of every garment is closed by a clear ink line. Nothing hides the legs."
)
_HANDS_OPEN = (
    "The arm nearest to the viewer swings back, the other arm swings forward; both hands are open, empty and "
    "fully visible, away from the body."
)
_HANDS_CARRYING = (
    "The character carries {thing} in one hand, held still against the body; the other hand is open and free."
)

#: Second drawing of a pair.
REDRAW = (
    "Redraw this exact image with one single change: {change}. Same position, same size, same outlines, "
    "same colours, same background."
)

NO_CHARACTER = (
    "No character, no person, no animal anywhere in the picture. The ground in the lower third is empty and "
    "open, so that characters can be placed on it later."
)


def _cast_text(characters: list[Character]) -> str:
    return " ".join(f"Reference image {i + 1}: {c.name}, {c.look}." for i, c in enumerate(characters))


def _head(style: str, script: Script, characters: list[Character]) -> str:
    parts = [style.strip()]
    if characters:
        parts.append(_cast_text(characters))
        parts.append("Keep the face, clothes and proportions of each character exactly as in its reference image.")
    return " ".join(parts)


def _setting(script: Script) -> str:
    return f"Setting of the whole video: {script.setting}. Colour palette: {script.palette}." if script.setting else ""


def _join(*parts: str) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def walker(style: str, script: Script, character: Character, carrying: str = "") -> str:
    """One character walking, seen in strict profile, facing left."""
    rule = WALKER_RULE
    if carrying:
        rule = rule.replace(_HANDS_OPEN, _HANDS_CARRYING.format(thing=carrying))
    scale = {"child": "A child, drawn smaller than an adult.", "animal": "", "adult": ""}[character.size]
    return _join(
        _head(style, script, [character]),
        _setting(script),
        f"Draw {character.name} alone, walking to the left of the picture, facing left, centred, "
        "with margin on all sides.",
        scale,
        rule,
        GREEN_RULE,
    )


def profile(style: str, script: Script, character: Character, arriving: bool) -> str:
    """One character (or animal) in profile, on green: arriving in the picture, or simply there."""
    pose = "just arriving, one step taken, facing left" if arriving else "standing, facing left"
    return _join(
        _head(style, script, [character]),
        _setting(script),
        f"Draw {character.name} alone, in strict side profile, {pose}, full body, centred, with margin on all sides.",
        "The whole silhouette is clear, with its ears, head and tail visible if it has any.",
        GREEN_RULE,
    )


def standing(style: str, script: Script, character: Character) -> str:
    return _join(
        _head(style, script, [character]),
        _setting(script),
        f"Draw {character.name} alone, standing, three-quarter view, full body, calm pose, centred, "
        "with margin on all sides.",
        GREEN_RULE,
    )


def face(style: str, script: Script, character: Character, eyes_open: bool = True) -> str:
    """A bust seen from the front: eyes open, or the same drawing with the eyes closed."""
    return _join(
        _head(style, script, [character]),
        _setting(script),
        f"Draw {character.name} alone, from the chest up, seen from the front, looking at the viewer, centred.",
        "Both ears and both eyes fully visible, a calm expression.",
        GREEN_RULE,
    )


def crowd(style: str, script: Script, characters: list[Character], rank: str, count: int, staging: Staging) -> str:
    """A row of anonymous people, side by side, cut by the bottom of the picture."""
    place = {"far": "the far row, a little smaller", "near": "the near row, bigger"}[rank]
    return _join(
        _head(style, script, characters),
        _setting(script),
        f"Draw {place} of a crowd: exactly {count} different people side by side, seen from the front, "
        "from the head to the waist, reacting to the same event, with a small space between them.",
        f"The scene: {staging.decor}.",
        GREEN_RULE,
    )


def hand(style: str, script: Script, thing: str, held: bool, angle: str) -> str:
    """A hand coming from the top of the picture: holding the object, then (pair) open."""
    what = (
        f"Draw a single hand and the start of its sleeve coming from the top of the picture, holding {thing} "
        f"between thumb and fingers, seen {angle}."
    )
    return _join(style.strip(), _setting(script), what, GREEN_RULE)


def hand_open(change_target: str = "") -> str:
    return REDRAW.format(change="the hand opens and lets go of what it held: the thumb does not move")


def decor(style: str, script: Script, staging: Staging, with_object: bool = False) -> str:
    """A place with no character; the second drawing of the pair has the object where it ends up."""
    text = _join(style.strip(), _setting(script), f"A place: {staging.decor}.", NO_CHARACTER)
    if with_object:
        return _join(
            REDRAW.format(change=f"{staging.object} is now on {staging.target}"),
            f"{staging.object} is seen from the same angle as the one held by the hand.",
        )
    return text


def closed_eyes() -> str:
    return REDRAW.format(change="both eyes are closed")


def with_reason(prompt: str, reasons: list[str]) -> str:
    """The second try: the same prompt, with what was wrong the first time."""
    return _join(prompt, "The previous drawing was refused for this reason: " + " ; ".join(reasons) + ". Fix it.")
