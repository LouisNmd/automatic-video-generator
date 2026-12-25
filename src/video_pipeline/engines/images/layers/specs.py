"""The drawing each scene needs, from its recipe (#179). One scene, one drawing (#382).

Nothing is shared between two scenes, so that every picture shows what the voice says at that moment. A drawing
already made for a scene is never asked again as long as its request is the same.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from ....core.drawings import LayerKind
from ....core.scene2d_choices import load_choices
from ....core.script_models import Script
from ....core.staging import RECIPE_LABELS, Recipe, plan_recipes
from ..visuals.prompts import scene_cast
from . import prompts

__all__ = ["LayerError", "LayerSpec", "light_side", "scene_specs"]

#: The recipes whose picture is lit from one side.
_LIT = ("lit_character", "lit_object")
_SOURCE = r"(?:sun|moon)?light|\blit\b|\blamp\b|\bcandle\b|\bglow\b|\bwindow\b|\bfire\b"


class LayerError(ValueError):
    """A scene the 2D engine cannot draw (message in French, shown to the user)."""


@dataclass
class LayerSpec:
    """One drawing to make."""

    id: str
    kind: LayerKind
    prompt: str
    #: Characters whose reference image is sent with the prompt (``visuals/cast/<id>.png``).
    cast: list[str] = field(default_factory=list)
    #: The scene of the drawing (a set of one, as stored in the index).
    scenes: set[int] = field(default_factory=set)
    #: The requests as written before (#434, #470): a drawing made with one is still up to date. Never sent.
    former: list[str] = field(default_factory=list)
    #: ``left`` or ``right``: where the light of a lit picture comes from, and where its mark starts.
    side: str = "left"

    @property
    def file(self) -> str:
        return re.sub(r"[^a-z0-9]+", "_", self.id.lower()).strip("_") + ".png"


def _written_side(light: str, frame: str) -> str | None:
    """The side the shot itself gives to the light, if it gives one."""
    found = re.search(r"\b(left|right)\b", light, re.I)
    if found is None:
        near = rf"(?:{_SOURCE})[^.,;]*?\b(left|right)\b|\b(left|right)\b[^.,;]{{0,20}}?(?:{_SOURCE})"
        found = re.search(near, frame, re.I)
    return None if found is None else next(g for g in found.groups() if g).lower()


def light_side(script: Script, index: int) -> str:
    """The side of the light of a lit scene: the one the shot writes, else left and right in turn.

    The turn is counted on the plans of the table, not on the hand-made choices: changing one scene must not change
    the request (and so the price) of another.
    """
    shot = script.scenes[index].shot
    written = _written_side(shot.light, shot.frame)
    if written:
        return written
    before = plan_recipes([s.staging for s in script.scenes])[:index]
    return "left" if sum(r in _LIT for r in before) % 2 == 0 else "right"


def planned_recipes(
    script: Script, visuals_dir: Path | None, override: dict[int, str] | None = None
) -> list[Recipe | None]:
    """The plan type of every scene: the table's choice, then the user's (``choices.json``), then ``override``."""
    chosen = plan_recipes([scene.staging for scene in script.scenes])
    asked: dict[int, str] = {}
    if visuals_dir is not None:
        for key, choice in load_choices(visuals_dir).scenes.items():
            if choice.recipe:
                asked[int(key)] = choice.recipe
    asked.update(override or {})
    for i, recipe in asked.items():
        # A plan that no longer exists is ignored: the scene follows the table again.
        if 0 <= i < len(chosen) and script.scenes[i].staging is not None and recipe in RECIPE_LABELS:
            chosen[i] = cast(Recipe, recipe)
    return chosen


def scene_specs(style: str, script: Script, index: int, recipe: Recipe) -> list[LayerSpec]:
    """The drawing scene ``index`` needs for ``recipe``.

    LayerError: when the scene cannot be drawn this way (no staging, a lit object and no object).
    """
    scene = script.scenes[index]
    staging = scene.staging
    if staging is None:
        raise LayerError(
            f"scène {index + 1} : pas de mise en scène (staging) : elle ne peut pas être dessinée par le moteur"
        )
    cast = [c.id for c in scene_cast(script, scene)]
    side = light_side(script, index)
    if recipe == "living_set":
        spec = LayerSpec(f"decor:{index}", "decor", prompts.decor(style, script, scene, staging))
    elif recipe == "living_scene":
        spec = LayerSpec(f"scene:{index}", "scene", prompts.living_scene(style, script, scene, staging), cast)
        spec.former = [prompts.living_scene(style, script, scene, staging, former=True)]
    elif recipe == "lit_character":
        prompt = prompts.lit_character(style, script, scene, staging, side)
        spec = LayerSpec(f"lit:{index}", "lit_character", prompt, cast)
        spec.former = [prompts.lit_character(style, script, scene, staging, side, before=b) for b in (470, 434)]
    elif recipe == "lit_object":
        if not staging.object.strip():
            raise LayerError(f"scène {index + 1} : le plan « Objet éclairé » demande un objet (staging.object)")
        spec = LayerSpec(f"object:{index}", "lit_object", prompts.lit_object(style, script, scene, staging, side))
        spec.former = [prompts.lit_object(style, script, scene, staging, side, before=470)]
    else:  # pragma: no cover - the recipes are a closed list
        raise LayerError(f"scène {index + 1} : plan inconnu « {recipe} »")
    spec.scenes, spec.side = {index}, side
    return [spec]
