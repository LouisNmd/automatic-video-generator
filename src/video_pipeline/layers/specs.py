"""The drawings each scene needs, from its recipe (#179). One spec per drawing, shared between scenes.

Two scenes that name the same ``decor_id`` share one decor; the same character in the same pose shares one
walker, one standing drawing, one face. What is specific to a scene (a crowd, a hand holding this object) is
drawn for that scene only. Reuse is what keeps the average at about 3 drawings per scene.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..script_models import Character, Scene, Script
from ..staging import Recipe
from . import prompts
from .models import LayerKind

__all__ = ["CROWD_FAR", "CROWD_NEAR", "LayerError", "LayerSpec", "scene_specs", "slug"]

#: People in each row of a crowd (the prompt asks for exactly this many; the render spreads them evenly).
CROWD_FAR = 7
CROWD_NEAR = 4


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
    #: Other drawings sent as references, in order, before the prompt (the first of a pair, the decor…).
    refs: list[str] = field(default_factory=list)
    #: The first drawing of a pair (the second is checked against it).
    base: str | None = None
    #: The character is an animal (ears, tail), for the marks.
    animal: bool = False
    scenes: set[int] = field(default_factory=set)

    @property
    def file(self) -> str:
        return re.sub(r"[^a-z0-9]+", "_", self.id.lower()).strip("_") + ".png"


def slug(text: str) -> str:
    """A short file-safe name from an English phrase (``a folded paper ballot`` → ``folded-paper-ballot``)."""
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in {"a", "an", "the", "of", "on", "in"}]
    return "-".join(words[:4]) or "object"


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

    LayerError: when the scene cannot be drawn this way (no staging, or a character is needed and none is named).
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

    def place(with_object: bool = False) -> LayerSpec:
        base = add(LayerSpec(f"decor:{staging.decor_id}", "decor", prompts.decor(style, script, staging)))
        if not with_object:
            return base
        return add(
            LayerSpec(
                f"decor:{staging.decor_id}+{slug(staging.object)}@{slug(staging.target)}",
                "decor_object",
                prompts.decor(style, script, staging, with_object=True),
                refs=[base.id],
                base=base.id,
            )
        )

    if recipe == "crossing":
        carrying = staging.object if staging.subject == "character" else ""
        for character in _characters(script, scene) or [_first(script, scene, index, recipe)]:
            suffix = f"+{slug(carrying)}" if carrying else ""
            add(
                LayerSpec(
                    f"walker:{character.id}{suffix}",
                    "walker",
                    prompts.walker(style, script, character, carrying),
                    cast=[character.id],
                    animal=character.size == "animal",
                )
            )
        place()
    elif recipe == "crowd":
        characters = _characters(script, scene)
        for rank, count in (("far", CROWD_FAR), ("near", CROWD_NEAR)):
            add(
                LayerSpec(
                    f"crowd:{index}:{rank}",
                    "crowd",
                    prompts.crowd(style, script, characters, rank, count, staging),
                    cast=[c.id for c in characters],
                )
            )
        if characters:
            add(
                LayerSpec(
                    f"standing:{characters[0].id}",
                    "standing",
                    prompts.standing(style, script, characters[0]),
                    cast=[characters[0].id],
                )
            )
        place()
    elif recipe == "entrance":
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
    elif recipe == "closeup":
        character = _first(script, scene, index, recipe)
        face = add(
            LayerSpec(
                f"face:{character.id}",
                "face",
                prompts.face(style, script, character),
                cast=[character.id],
                animal=character.size == "animal",
            )
        )
        add(
            LayerSpec(
                f"face:{character.id}:closed",
                "face_closed",
                prompts.closed_eyes(),
                cast=[character.id],
                refs=[face.id],
                base=face.id,
                animal=character.size == "animal",
            )
        )
        place()
    elif recipe == "gesture":
        if not staging.object or not staging.target:
            raise LayerError(f"scène {index + 1} : un geste demande staging.object et staging.target")
        empty = place()
        placed = place(with_object=True)
        held = add(
            LayerSpec(
                f"hand:{slug(staging.object)}",
                "hand_held",
                prompts.hand(
                    style, script, staging.object, held=True, angle="from the same angle as in reference image 1"
                ),
                refs=[placed.id],
            )
        )
        add(
            LayerSpec(
                f"hand:{slug(staging.object)}:open",
                "hand_open",
                prompts.hand_open(),
                refs=[held.id],
                base=held.id,
            )
        )
        del empty
    elif recipe == "living_set":
        place()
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


def _unique(specs: list[LayerSpec]) -> list[LayerSpec]:
    """Drop a drawing named twice by the same scene (two walkers never share an id, but a decor can come twice)."""
    seen: dict[str, LayerSpec] = {}
    for spec in specs:
        seen.setdefault(spec.id, spec)
    return list(seen.values())
