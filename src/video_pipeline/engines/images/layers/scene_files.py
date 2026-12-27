"""The files of a scene's one image (#475): where its drawing is described, and the videos made before the rule."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ....core.beam_place import load_placement, save_placement
from ....core.drawings import (
    IN_PLACE,
    LAYERS_DIR,
    LayerEntry,
    LayersIndex,
    SceneLayers,
    load_index,
    marks_path,
    save_index,
    swap_marks,
)
from ....core.hashing import sha256_file, sha256_text
from ....core.run_files import scene_image
from ....core.scene2d_choices import choice_of
from ....core.scene_picture import drawing_apart, shown_image, two_images
from ....core.staging import Recipe
from ..visuals import KeyframeGenerator, history
from ..visuals.models import COMPOSED, GENERATED, MANUAL, ImageEntry
from .specs import LayerSpec

__all__ = ["IMAGE_SUFFIXES", "layer_key", "merge_scene", "register", "scene_versions"]

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
#: Ids of the versions that come from before #475: they are listed under these names before the files are put
#: together, and keep them after.
IN_PLACE_ID, DRAWING_ID, DRAWING_PREFIX = "still", "drawing", "d-"


def layer_key(*parts: str) -> str:
    return sha256_text("\n".join(parts))[:16]


def register(
    recipes: list[Recipe | None], used: list[int], specs: list[LayerSpec], visuals_dir: Path, index: LayersIndex
) -> None:
    """Note which drawing each scene plays: a scene is playable as soon as its file is there (#218)."""
    layers_dir = visuals_dir / LAYERS_DIR
    for i in used:
        mine = [s for s in specs if i in s.scenes]
        entries = [index.layers.get(s.id) for s in mine]
        recipe = recipes[i]
        if recipe is None or any(e is None or not (layers_dir / e.file).is_file() for e in entries):
            continue
        index.scenes[str(i)] = SceneLayers(recipe=recipe, layers=[s.id for s in mine])


def scene_versions(visuals_dir: Path, scene: int) -> list[history.Version]:
    """The one « Versions » list of a scene (#475). In a video made before, it also shows the drawing kept apart:
    the picture the video does not use and the older drawings, under the names they keep once put together.
    """
    found = history.versions(visuals_dir, visuals_dir / f"scene_{scene:02d}")
    entry = drawing_apart(visuals_dir, scene)
    if entry is None:
        return found
    pair = two_images(visuals_dir, scene)
    if pair is not None:
        image, drawing = pair
        in_2d = shown_image(visuals_dir, scene) == drawing
        other = image if in_2d else drawing
        found.insert(
            0,
            history.Version(
                id=IN_PLACE_ID if in_2d else DRAWING_ID,
                file=other.relative_to(visuals_dir).as_posix(),
                date=datetime.fromtimestamp(other.stat().st_mtime).isoformat(timespec="seconds"),
            ),
        )
    older = history.versions(visuals_dir, visuals_dir / LAYERS_DIR / Path(entry.file).stem)
    return found + [v.model_copy(update={"id": DRAWING_PREFIX + v.id}) for v in older]


def _entry_of(drawing: LayerEntry, name: str, digest: str, frame_key: Callable[[], str | None] | None) -> ImageEntry:
    """What the index says of a drawing moved in place: still the person's when it was, else still generated."""
    if drawing.origin != "generated":
        return ImageEntry(key="", file=name, kind=MANUAL, sha256=digest, prompt=drawing.prompt)
    key = None if frame_key is None else frame_key()
    kind = GENERATED if key else COMPOSED  # as a drawing made today: without a key it is left to the drawings
    return ImageEntry(key=key or "", file=name, kind=kind, sha256=digest, prompt=drawing.prompt)


def merge_scene(visuals_dir: Path, scene: int, frame_key: Callable[[], str | None] | None = None) -> bool:
    """Put together the two pictures of a scene of a video made before #475. Nothing is deleted.

    The image of the scene is the one the video plays: the drawing when the scene is played in 2D, else the image in
    place. The other one joins the « Versions » of the scene, with the older drawings. Returns True when the file in
    place changed. To call under the run lock, before the person's action on the scene.

    A generated drawing stays generated (#507); ``frame_key`` gives the key of the key frame of the scene as it is
    now, so that it is drawn again only once a text changes.
    """
    layers = load_index(visuals_dir)
    entry = drawing_apart(visuals_dir, scene, layers)
    if entry is None:
        return False
    layers_dir = visuals_dir / LAYERS_DIR
    drawing = layers_dir / entry.file
    target = visuals_dir / f"scene_{scene:02d}.png"
    stem = target.with_suffix("")
    shown = KeyframeGenerator.load_index(visuals_dir)
    previous = shown.scenes.get(str(scene))
    apart = two_images(visuals_dir, scene, layers) is not None
    in_place = scene_image(visuals_dir, scene)
    played_2d = choice_of(visuals_dir, scene).mode not in ("still", "clip")
    moves = in_place is None or (apart and played_2d)
    history.move(visuals_dir, layers_dir / Path(entry.file).with_suffix(""), stem, DRAWING_PREFIX)
    old_marks = marks_path(layers_dir, entry)
    placed = load_placement(layers_dir, entry.file)
    drawn = sha256_file(drawing)
    if moves:
        if in_place is not None:
            history.archive(visuals_dir, stem, previous, version_id=IN_PLACE_ID)
        os.replace(drawing, target)
        shown.scenes[str(scene)] = _entry_of(entry, target.name, drawn, frame_key)
        KeyframeGenerator.save_index(visuals_dir, shown)
        entry.file, digest = IN_PLACE + target.name, drawn
    else:
        assert in_place is not None
        if apart:
            history.keep_as(visuals_dir, stem, drawing, DRAWING_ID, entry.prompt)
        entry.file, digest = IN_PLACE + in_place.name, sha256_file(in_place)
    # The marks and the beam of the drawing follow it under the name of the scene.
    if old_marks.is_file() and old_marks != marks_path(layers_dir, entry):
        shutil.copyfile(old_marks, marks_path(layers_dir, entry))
    if apart and not moves:  # another picture: what was placed on the drawing says nothing about it
        swap_marks(layers_dir, entry, drawn, digest)
        entry.origin, entry.key, entry.refusals = "manual", "", []
    else:
        if placed is not None:
            save_placement(layers_dir, entry.file, placed)
    entry.sha256 = digest
    save_index(visuals_dir, layers)
    return moves and apart
