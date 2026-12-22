"""The drawings each scene needs, from its recipe (#179). One spec per drawing, shared between scenes.

Two scenes that name the same ``decor_id`` share one decor; the same character in the same pose shares one drawing.
Reuse is what keeps the average under 2 drawings per scene.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..script_models import Character, Scene, Script
from ..staging import Recipe
from ..visuals.prompts import scene_cast
from . import prompts
from .models import LayerKind

__all__ = ["LayerError", "LayerSpec", "scene_specs"]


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
    #: The character is an animal (ears, tail), for the marks.
    animal: bool = False
    scenes: set[int] = field(default_factory=set)

    @property
    def file(self) -> str:
        return re.sub(r"[^a-z0-9]+", "_", self.id.lower()).strip("_") + ".png"


def _characters(script: Script, scene: Scene) -> list[Character]:
    by_id = {c.id: c for c in script.cast}
    return [by_id[i] for i in scene.shot.characters if i in by_id]


def _first(script: Script, scene: Scene, index: int, recipe: str) -> Character:
    characters = _characters(script, scene)
    if not characters:
        raise LayerError(
            f"scène {index + 1} : le plan « {recipe} » demande un personnage de la distribution dans shot.characters"
        )
    return characters[0]


def scene_specs(style: str, script: Script, index: int, recipe: Recipe) -> list[LayerSpec]:
    """The drawings scene ``index`` needs for ``recipe``, in the order they must be made.

    LayerError: when the scene cannot be drawn this way (no staging, a plan that needs a character and none is named).
    """
    scene = script.scenes[index]
    staging = scene.staging
    if staging is None:
        raise LayerError(
            f"scène {index + 1} : pas de mise en scène (staging) : elle ne peut pas être dessinée en calques"
        )
    specs: list[LayerSpec] = []

    def add(spec: LayerSpec) -> LayerSpec:
        spec.scenes.add(index)
        specs.append(spec)
        return spec

    def place() -> LayerSpec:
        return add(LayerSpec(f"decor:{staging.decor_id}", "decor", prompts.decor(style, script, staging)))

    if recipe == "entrance":
        character = _first(script, scene, index, recipe)
        add(
            LayerSpec(
                f"profile:{character.id}:arrives",
                "profile",
                prompts.profile(style, script, character, arriving=True),
                cast=[character.id],
                animal=character.size == "animal",
            )
        )
        place()
    elif recipe == "living_set":
        place()
    elif recipe == "lit_object":
        if not staging.object.strip():
            raise LayerError(f"scène {index + 1} : le plan « Objet éclairé » demande un objet (staging.object)")
        add(LayerSpec(f"object:{index}", "lit_object", prompts.lit_object(style, script, staging)))
    elif recipe == "living_scene":
        add(_whole_picture(style, script, index))
    elif recipe == "presence":
        character = _first(script, scene, index, recipe)
        add(
            LayerSpec(
                f"standing:{character.id}",
                "standing",
                prompts.standing(style, script, character),
                cast=[character.id],
                animal=character.size == "animal",
            )
        )
        place()
    else:  # pragma: no cover - the recipes are a closed list
        raise LayerError(f"scène {index + 1} : plan inconnu « {recipe} »")
    return _unique(specs)


def _whole_picture(style: str, script: Script, index: int) -> LayerSpec:
    """The one drawing of « Décor vivant avec personnage »: ``scene:<first scene asking for the same picture>``.

    Two scenes share it only when they would send exactly the same request; the id then does not depend on which
    scenes are being drawn, so it is made (and paid) once.
    """

    def request(number: int) -> tuple[str, list[str]] | None:
        scene = script.scenes[number]
        if scene.staging is None:
            return None
        ids = [c.id for c in scene_cast(script, scene)]
        return prompts.living_scene(style, script, scene, scene.staging), ids

    mine = request(index)
    assert mine is not None
    first = next(i for i in range(index + 1) if request(i) == mine)
    return LayerSpec(f"scene:{first}", "scene", mine[0], cast=mine[1])


def _unique(specs: list[LayerSpec]) -> list[LayerSpec]:
    """Drop a drawing named twice by the same scene (characters never share an id, but a decor can come twice)."""
    seen: dict[str, LayerSpec] = {}
    for spec in specs:
        seen.setdefault(spec.id, spec)
    return list(seen.values())
