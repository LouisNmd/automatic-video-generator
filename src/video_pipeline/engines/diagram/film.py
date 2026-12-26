"""The diagram of a run: its files read, its drawings brought to 9:16, its world built. No API, no network."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ...core import run_state as rs
from ...core.diagram_check import usable
from ...core.diagram_plan import Box, SceneSighting, Sightings, Thing, load_plan, load_sightings, read_on
from ...core.hashing import sha256_file
from ...core.run_files import cast_image, read_script, scene_image
from ...core.timeline import Timeline
from ..motion2d.layer import load_bgr
from .arrays import Image
from .block import CastMember
from .camera import HEIGHT, WIDTH
from .route import caption_tops
from .world import World, WorldInputs, cuts_of


@dataclass(frozen=True)
class Film:
    world: World
    #: By scene, why it is shown as a plain picture (French).
    reasons: dict[int, str]
    #: By scene, the file of its drawing.
    drawings: list[Path]
    #: By character id, its reference image, for those the diagram may show.
    cast_files: dict[str, Path]


#: The part of a drawing kept by :func:`cover`: left and top, width and height, as shares of the drawing.
Kept = tuple[float, float, float, float]


def cover(image: Image) -> tuple[Image, Kept]:
    """``image`` at 1080 × 1920, filled: what does not fit in 9:16 is cut evenly on both sides."""
    height, width = image.shape[:2]
    if (width, height) == (WIDTH, HEIGHT):
        return image, (0, 0, 1, 1)
    ratio = max(WIDTH / width, HEIGHT / height)
    size = (max(WIDTH, round(width * ratio)), max(HEIGHT, round(height * ratio)))
    how = cv2.INTER_AREA if ratio < 1 else cv2.INTER_CUBIC
    resized = cv2.resize(image, size, interpolation=how)
    left, top = (size[0] - WIDTH) // 2, (size[1] - HEIGHT) // 2
    kept = (left / size[0], top / size[1], WIDTH / size[0], HEIGHT / size[1])
    return np.asarray(resized[top : top + HEIGHT, left : left + WIDTH], dtype=np.uint8), kept


def _moved(box: Box, kept: Kept) -> Box | None:
    """A box read on the whole drawing, in the part kept; None when it was cut away."""
    left, top, width, height = kept
    across = [min(max(round((v / 1000 - left) / width * 1000), 0), 1000) for v in (box[0], box[2])]
    down = [min(max(round((v / 1000 - top) / height * 1000), 0), 1000) for v in (box[1], box[3])]
    if across[0] >= across[1] or down[0] >= down[1]:
        return None
    return across[0], down[0], across[1], down[1]


def recentred(seen: SceneSighting, kept: Kept) -> SceneSighting:
    """The boxes of a scene followed through the crop of its drawing."""
    if kept == (0, 0, 1, 1):
        return seen
    objects = [Thing(name=o.name, box=box, by=o.by) for o in seen.objects if (box := _moved(o.box, kept))]
    heads = [box for head in seen.heads if (box := _moved(head, kept))]
    return SceneSighting(drawing=seen.drawing, objects=objects, heads=heads)


def _cast(run_dir: Path, sightings: Sightings) -> tuple[dict[str, CastMember], dict[str, Path]]:
    visuals = run_dir / rs.VISUALS_DIR
    names = {str(c.get("id")): str(c.get("name") or "") for c in read_script(run_dir).get("cast") or []}
    members, files = {}, {}
    for key, seen in sightings.characters.items():
        path = cast_image(visuals, key)
        if key not in names or path is None:
            continue
        words = names[key].split()
        members[key] = CastMember(load_bgr(path), seen.head, words[-1].upper() if words else key.upper())
        files[key] = path
    return members, files


def _drawings(run_dir: Path, count: int) -> list[Path]:
    found = [scene_image(run_dir / rs.VISUALS_DIR, i) for i in range(count)]
    missing = [str(i + 1) for i, path in enumerate(found) if path is None]
    if missing:
        raise ValueError(f"Schéma animé : il manque l'image de la scène {', '.join(missing)} : dessinez-la d'abord.")
    return [path for path in found if path is not None]


def load_film(run_dir: Path, moving: frozenset[int] = frozenset()) -> Film:
    """Build the diagram of a run from what it holds.

    Args:
        moving: the scenes that play a clip.

    Raises:
        ValueError: with a French message when the voice or a drawing is missing.
    """
    try:
        timeline = Timeline.load(run_dir / rs.TIMELINE)
    except (OSError, ValueError) as e:
        raise ValueError("Pas encore de voix (timeline.json) : faites d'abord la voix.") from e
    script = read_script(run_dir)
    paths = _drawings(run_dir, len(timeline.scenes))
    covered = [cover(load_bgr(path)) for path in paths]
    sightings = load_sightings(run_dir)
    current = {i: read_on(sightings.scene(i), sha256_file(path)) for i, path in enumerate(paths)}
    sightings = sightings.model_copy(
        update={"scenes": {str(i): recentred(current[i], kept) for i, (_, kept) in enumerate(covered)}}
    )
    ids = [str(c.get("id")) for c in script.get("cast") or []]
    plan, reasons = usable(load_plan(run_dir), script.get("scenes") or [], timeline, sightings, ids)
    cast, cast_files = _cast(run_dir, sightings)
    captions = run_dir / rs.CAPTIONS
    text = captions.read_text(encoding="utf-8") if captions.is_file() else ""
    world = World(
        WorldInputs(
            plan=plan,
            sightings=sightings,
            drawings=[image for image, _ in covered],
            timings=timeline.scenes,
            captions_top=caption_tops(text, cuts_of(timeline.scenes)),
            cast=cast,
            moving=moving,
        )
    )
    return Film(world, reasons, paths, cast_files)
