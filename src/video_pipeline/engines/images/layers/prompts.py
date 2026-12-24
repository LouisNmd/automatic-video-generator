"""Prompts of the drawings of the 2D engine (#179, #382). In English, built from the shot of the scene.

Every drawing is a whole picture: it starts from the key frame prompt (style, palette, era, the shot, the references
of the characters, or the text written by hand in the app), then says what its plan needs.
"""

from __future__ import annotations

import re

from ....core.script_models import Scene, Script, Staging
from ..visuals.prompts import keyframe_prompt

NO_CHARACTER = (
    "No character, no person, no animal anywhere in the picture. Compose the whole height of the picture: the place "
    "fills it from top to bottom."
)

#: What a whole picture must hold for the engine to have something to move (#290).
MOVABLE_RULE = (
    "The characters are fully visible, whole in the frame and clearly apart from the moving elements. "
    "Around them, clearly apart from them, the place holds large "
    "elements that could move, as it allows: an open sky with clouds, water, green foliage, smoke, falling snow, "
    "dust in a ray of light or lit windows."
)

#: The rule of the drawings made before #434, which contradicted any action. Kept only so that those drawings stay
#: up to date: it is never sent.
FORMER_MOVABLE_RULE = (
    "The characters stand calm and still, fully visible. Around them, clearly apart from them, the place holds large "
    "elements that could move, as it allows: an open sky with clouds, water, green foliage, smoke, falling snow, "
    "dust in a ray of light or lit windows."
)

#: A frame that describes light of its own: the one-sided lighting must not move it.
_BEAM = re.compile(r"\b(rays?|beams?|shafts?)\b", re.I)

FRAMING = {
    "close_up": "Close-up: the subject fills most of the picture.",
    "medium": "Medium shot: the subject is large and clearly visible in its place.",
    "wide": "Wide shot: the whole place, the subject still clearly visible.",
}


def _join(*parts: str) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def _empty(scene: Scene) -> Scene:
    """The scene without its characters: no reference image, no rule about their faces."""
    return scene.model_copy(update={"shot": scene.shot.model_copy(update={"characters": []})})


def _lighting(side: str) -> str:
    return (
        f"Lit by a single source just outside the picture, on the {side} side only: deep soft shadows, the light "
        "falling off towards the other side."
    )


def lit_character(style: str, script: Script, scene: Scene, staging: Staging, side: str, former: bool = False) -> str:
    """The characters in their place, lit from one side (#382). ``former``: as sent before #434."""
    beam = "" if former or not _BEAM.search(scene.shot.frame) else "A beam of light described above keeps its path."
    return _join(
        keyframe_prompt(style, script, scene),
        f"The place: {staging.decor}.",
        FRAMING[staging.framing],
        _lighting(side),
        beam,
        "The light falls on the faces, which stay clearly readable: never a black silhouette.",
    )


def lit_object(style: str, script: Script, scene: Scene, staging: Staging, side: str) -> str:
    """One object, lit from one side (#310)."""
    return _join(
        keyframe_prompt(style, script, _empty(scene)),
        f"{staging.object}, the only subject, in this place: {staging.decor}, with calm space around it.",
        FRAMING[staging.framing],
        _lighting(side),
        "Only the object is shown: no character, no person, no hands.",
    )


def living_scene(style: str, script: Script, scene: Scene, staging: Staging, former: bool = False) -> str:
    """The place and its characters in one picture: the key frame prompt, plus what must be able to move.

    ``former``: as sent before #434.
    """
    rule = FORMER_MOVABLE_RULE if former else MOVABLE_RULE
    return _join(keyframe_prompt(style, script, scene), f"The place: {staging.decor}.", rule)


def decor(style: str, script: Script, scene: Scene, staging: Staging) -> str:
    """A place with no character."""
    return _join(
        keyframe_prompt(style, script, _empty(scene)),
        f"The place: {staging.decor}.",
        FRAMING[staging.framing],
        NO_CHARACTER,
    )
