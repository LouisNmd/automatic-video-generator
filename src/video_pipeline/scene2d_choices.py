"""What Louis chose for a scene of the 2D engine (#181): its mode, its plan type, its trigger word.

Stored **outside the script**, like the per-scene settings of #161, in ``visuals/layers/choices.json``. A scene
without an entry follows the engine: the recipe of the fixed table (``staging.plan_recipes``), the trigger word of
the script, the 2D engine when the script has a description. Pure data: no NumPy, no network, nothing is paid here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, ValidationError, model_serializer

__all__ = ["CHOICES", "Choices", "SceneChoice", "choice_of", "load_choices", "resolved_mode", "save_choices"]

CHOICES = "choices.json"
Mode = Literal["2d", "clip", "still"]


class SceneChoice(BaseModel):
    """One scene's choices; ``None`` = « follow the engine »."""

    #: ``2d`` the engine draws it, ``clip`` a paid AI clip (chosen, never started by itself), ``still`` a fixed image.
    mode: Mode | None = None
    #: A plan type of ``staging.Recipe``; ``None`` = the choice of the table.
    recipe: str | None = None
    #: A word of the scene's text; ``None`` = the trigger word of the script.
    trigger: str | None = None
    #: « Taille du personnage » (#278); ``None`` = normal.
    size: Literal["small", "large"] | None = None
    #: The effects ticked by hand (#381); ``None`` = the engine's own, an empty list = none at all.
    effects: list[str] | None = None
    #: « Intensité » in percent; ``None`` = 100.
    intensity: int | None = None

    @model_serializer(mode="wrap")
    def _without_unchosen(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Effects and intensity appear only when chosen, so that the fingerprints of other scenes never move."""
        data: dict[str, Any] = handler(self)
        return {k: v for k, v in data.items() if v is not None or k not in ("effects", "intensity")}

    @property
    def empty(self) -> bool:
        values = (self.mode, self.recipe, self.trigger, self.size, self.effects, self.intensity)
        return all(value is None for value in values)


class Choices(BaseModel):
    scenes: dict[str, SceneChoice] = Field(default_factory=dict)


def _path(visuals_dir: Path) -> Path:
    return visuals_dir / "layers" / CHOICES


def load_choices(visuals_dir: Path) -> Choices:
    """The choices of a run; a missing or broken file means « no choice » (the engine's own rules)."""
    path = _path(visuals_dir)
    try:
        return Choices.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError):
        return Choices()


def save_choices(visuals_dir: Path, choices: Choices) -> None:
    """Write atomically; empty entries are dropped so that « follow the engine » leaves no trace."""
    kept = Choices(scenes={k: v for k, v in sorted(choices.scenes.items(), key=lambda kv: int(kv[0])) if not v.empty})
    path = _path(visuals_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(kept.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)


def choice_of(visuals_dir: Path, index: int) -> SceneChoice:
    return load_choices(visuals_dir).scenes.get(str(index), SceneChoice())


def resolved_mode(scene: Any, choice: SceneChoice | None = None) -> Mode:
    """The mode a scene really has: the user's choice, else « 2d » when the script describes it, else « still » (#271).

    An object shown large is drawn by the engine (« Objet éclairé ») in the scripts written since #310
    (``staging.lit_default``); in an older one it stays a still image until the person picks a plan (#289).

    The single place that decides it, shared by the scene view, the 2D render and the key-frame generator, so that
    they cannot disagree about whether a key frame is needed. A 2D scene has none: its drawings are made apart.
    """
    if choice is not None and choice.mode is not None:
        return choice.mode
    staging = scene.get("staging") if isinstance(scene, dict) else getattr(scene, "staging", None)
    if staging is None:
        return "still"
    subject = staging.get("subject") if isinstance(staging, dict) else getattr(staging, "subject", None)
    lit = staging.get("lit_default") if isinstance(staging, dict) else getattr(staging, "lit_default", None)
    if subject != "object" or lit:
        return "2d"
    from .staging import RECIPE_LABELS, RETIRED  # lazy: staging → effects → motion_writer

    recipe = choice.recipe if choice is not None else None
    return "2d" if recipe is not None and RETIRED.get(recipe, recipe) in RECIPE_LABELS else "still"
