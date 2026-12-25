"""« What is the image of this scene? »: the one answer of every screen, the cover and the video (#475).

One scene has one image, ``visuals/scene_NN.*``, and the mode of the scene only says how it is played. A video made
before this rule may hold two different pictures for a scene the 2D engine draws: the drawing in
``visuals/layers/`` (what the video plays) and another image in place (a drop the thumbnail showed). Until the person
does something with that scene, both stay where they are, and the answer is the one the video uses.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

from .drawings import IN_PLACE, LAYERS_DIR, LayerEntry, LayersIndex, load_index
from .hashing import sha256_file
from .run_files import scene_image
from .scene2d_choices import choice_of
from .staging import Recipe

__all__ = ["drawing_apart", "shown_image", "two_images"]


def drawing_apart(visuals_dir: Path, index: int, layers: LayersIndex | None = None) -> LayerEntry | None:
    """The drawing of a scene still kept beside its image (a video made before #475), when its file exists."""
    layers = load_index(visuals_dir) if layers is None else layers
    mine = layers.scenes.get(str(index))
    if mine is None or len(mine.layers) != 1 or mine.recipe not in get_args(Recipe):
        return None
    entry = layers.layers.get(mine.layers[0])
    if entry is None or entry.file.startswith(IN_PLACE) or not (visuals_dir / LAYERS_DIR / entry.file).is_file():
        return None
    return entry


def _composed_from_it(visuals_dir: Path, index: int, image: Path) -> bool:
    """Whether the image in place is the copy that was composed from the drawing: then they are one picture."""
    path = visuals_dir / "index.json"
    try:
        entry = json.loads(path.read_text(encoding="utf-8")).get("scenes", {}).get(str(index))
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(entry, dict) and entry.get("kind") == "composed" and entry.get("sha256") == sha256_file(image)


def two_images(visuals_dir: Path, index: int, layers: LayersIndex | None = None) -> tuple[Path, Path] | None:
    """``(image in place, drawing)`` of a scene that holds two different pictures, else None."""
    entry = drawing_apart(visuals_dir, index, layers)
    image = scene_image(visuals_dir, index)
    if entry is None or image is None or _composed_from_it(visuals_dir, index, image):
        return None
    drawing = visuals_dir / LAYERS_DIR / entry.file
    return None if sha256_file(drawing) == sha256_file(image) else (image, drawing)


def shown_image(visuals_dir: Path, index: int) -> Path | None:
    """The image of scene ``index``: the one shown everywhere and played by the video. Writes nothing."""
    image = scene_image(visuals_dir, index)
    layers = load_index(visuals_dir)
    entry = drawing_apart(visuals_dir, index, layers)
    if entry is None:
        return image
    if image is not None:
        played_2d = choice_of(visuals_dir, index).mode not in ("still", "clip")
        if two_images(visuals_dir, index, layers) is None or not played_2d:
            return image
    return visuals_dir / LAYERS_DIR / entry.file
