"""Prompts of the layer drawings (#179). In English, with the video's style and the characters' references.

The text of the green background is fixed by the project (the drawings of rounds 3 to 5 were made with it): do not
reword it without drawing again.
"""

from __future__ import annotations

from ..script_models import Character, Scene, Script, Staging
from ..visuals.prompts import keyframe_prompt

#: Added at the end of the prompt of every cut-out drawing (flat green background for the matte).
GREEN_RULE = (
    "Everything around the elements described above is a perfectly flat, uniform pure green background "
    "(#00FF00): nothing else is drawn, no extra decor, no cast shadow, no gradient. Nothing in the drawn "
    "elements is green. Every outline is closed and clean."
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


#: What a whole picture must hold for the engine to have something to move (#290).
MOVABLE_RULE = (
    "The characters stand calm and still, fully visible. Around them, clearly apart from them, the place holds large "
    "elements that could move, as it allows: an open sky with clouds, water, green foliage, smoke, falling snow, "
    "dust in a ray of light or lit windows."
)


def lit_object(style: str, script: Script, staging: Staging) -> str:
    """One object, lit from one side (#310): the wording tried with the prototype of #280."""
    return _join(
        style.strip(),
        _setting(script),
        f"{staging.object}, alone in the centre of the picture, in this place: {staging.decor}.",
        "Lit by a single source just outside the picture, on one side only: deep soft shadows, the light falling "
        "off towards the other side. The object is the only subject, with calm space around it.",
        "No character, no person, no hands.",
        "Vertical 9:16 portrait picture, upright and never rotated, ground at the bottom. The drawing fills the whole "
        "picture edge to edge: no border, no frame, no black bars, no rounded corners, no phone screen.",
        "No text, no letters, no logos, no watermark.",
    )


def living_scene(style: str, script: Script, scene: Scene, staging: Staging) -> str:
    """The place and its characters in one picture: the key frame prompt, plus what must be able to move."""
    return _join(keyframe_prompt(style, script, scene), f"The place: {staging.decor}.", MOVABLE_RULE)


def decor(style: str, script: Script, staging: Staging) -> str:
    """A place with no character."""
    return _join(style.strip(), _setting(script), f"A place: {staging.decor}.", NO_CHARACTER)
