"""Which scenes the 2D engine draws, decided from the run alone: no NumPy, no OpenCV (read at every page load)."""

from __future__ import annotations

from pathlib import Path
from typing import get_args

from ...core.scene2d_choices import choice_of
from ...core.staging import Recipe
from ..images.layers.models import LayersIndex

__all__ = ["playable"]


def playable(index: LayersIndex, number: int, layers_dir: Path) -> list[str] | None:
    """The drawing ids of scene ``number`` when it can be drawn by the engine, else None (a clip is not looked at)."""
    scene = index.scenes.get(str(number))
    if scene is None or not scene.layers:
        return None
    recipe, layers = scene.recipe, list(scene.layers)
    if recipe not in get_args(Recipe):
        return None  # a removed plan: the scene waits for « Lancer l'animation 2D » (still image meanwhile)
    if choice_of(layers_dir.parent, number).mode in ("still", "clip"):
        return None  # the user took this scene away from the engine: the classic path draws it
    for layer_id in layers:
        entry = index.layers.get(layer_id)
        if entry is None or not (layers_dir / entry.file).exists():
            return None
    return layers
