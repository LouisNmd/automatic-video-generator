"""Render a 2D scene into its segment (#180): ``segments/scene_NN.mp4``, video only, like any other scene.

A scene is *2D* when ``visuals/layers/index.json`` holds its drawings, all accepted, and no clip was chosen for it
(a clip wins: it is what the user paid for). The segment has the same encoding and the exact frame count of the
others; captions, voice, music and sounds stay in the final pass. It plays inside its frame in the « schéma animé »
(``montage/diagram_sources.py``): it has no camera of its own, the camera of the montage films it.

Cache key: the drawings (hash of the files), the marks, the recipe, the layout table, the frame count, whether the
depth lights a flame, the engine version and the encoding. Never the hash of a render. The version
(``ENGINE_VERSION``) is raised by any change of the code that alters an image.
"""

from __future__ import annotations

import json
import signal
import threading
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Any

from loguru import logger

from ...core import drawings, events
from ...core import run_state as rs
from ...core.beam_place import load_placement
from ...core.drawings import LAYERS_DIR, LayersIndex, load_marks
from ...core.hashing import sha256_file, sha256_json
from ...core.local_models import METHOD_VERSION, models_available
from ...core.run_files import load_script
from ...core.scene2d_choices import choice_of
from ...core.script_models import Scene
from ...core.segments import SEGMENT_CRF, SEGMENT_PRESET
from . import ENGINE_VERSION, require
from .layer import load_bgr
from .parallax import depth_map
from .playable import playable
from .recipes import RenderRefused, SceneInputs, renderer
from .scene2d_effects import normalize, write_seen
from .table import CANVAS
from .writer import FrameWriter

if TYPE_CHECKING:
    from ...core.config import Settings
    from ...core.segments import RenderInputs

__all__ = ["SceneSetup", "is_2d", "render_2d", "scene_setup", "two_d_scenes"]

#: A progress message every this many frames.
PROGRESS_EVERY = 15
#: Depth maps, one per drawing, beside the drawings.
DEPTH_DIR = "depth"


class SceneSetup:
    """What a 2D scene is made of: its recipe, drawings, marks and the cache key of the segment."""

    def __init__(self, inputs: SceneInputs, key_parts: list[Any], to_check: list[str] | None = None) -> None:
        self.inputs = inputs
        self.key_parts = key_parts
        #: The drawings of the scene that the check refused and that are kept all the same (#275).
        self.to_check = to_check or []
        #: Whether the depth may be computed for the light of a flame (#474), else only read from its cache.
        self.compute_depth = False
        #: True when the depth asked for could not be computed: the segment will be tried again.
        self.degraded = False
        #: ``(visuals folder, scene)``: where to keep what the render finds about the effects (#381).
        self.seen_at: tuple[Path, int] | None = None


def _roles(index: LayersIndex, ids: list[str], layers_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """The drawings of a scene by role, and the hashes of the files and of their marks."""
    images: dict[str, Any] = {}
    hashes: list[str] = []
    for layer_id in ids:
        entry = index.layers[layer_id]
        path = layers_dir / entry.file
        hashes.append(f"{layer_id}:{sha256_file(path)}")
        images.setdefault(entry.kind, load_bgr(path))
        found = load_marks(layers_dir, entry)
        if found is not None:
            hashes.append(f"{layer_id}.marks:{found.model_dump_json()}")
    return images, hashes


def _protected_zones(index: LayersIndex, ids: list[str], layers_dir: Path) -> list[tuple[float, float, float]]:
    """The zones placed by the person on a whole picture (#290). Part of the cache key through the marks file."""
    zones: list[tuple[float, float, float]] = []
    for layer_id in ids:
        entry = index.layers[layer_id]
        found = load_marks(layers_dir, entry) if entry.kind == "scene" else None
        for name, mark in sorted((found.points if found else {}).items()):
            radius = found.values.get(f"{name}_radius") if found else None
            if radius is not None:
                zones.append((mark.x, mark.y, radius))
    return zones


def two_d_scenes(run_dir: Path, count: int, chosen_clips: set[int] | None = None) -> list[int]:
    """The scenes of a run that the 2D engine draws (those with accepted drawings and no clip)."""
    visuals = run_dir / rs.VISUALS_DIR
    index = drawings.load_index(visuals)
    layers_dir = visuals / "layers"
    return [i for i in range(count) if i not in (chosen_clips or set()) and playable(index, i, layers_dir) is not None]


def is_2d(run_dir: Path, number: int, has_clip: bool) -> bool:
    """Whether scene ``number`` is drawn by the 2D engine."""
    if has_clip:
        return False
    visuals = run_dir / rs.VISUALS_DIR
    return playable(drawings.load_index(visuals), number, visuals / "layers") is not None


def scene_setup(settings: Settings, run_dir: Path, number: int, inputs: RenderInputs) -> SceneSetup:
    """Read the drawings, the marks and the timing of a 2D scene, and compute the key of its segment."""
    visuals = run_dir / rs.VISUALS_DIR
    index = drawings.load_index(visuals)
    ids = playable(index, number, visuals / "layers")
    if ids is None:
        raise ValueError(f"La scène {number} n'a pas d'image utilisable : dessinez-la (video-gen layers).")
    script = load_script(json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")))
    scene: Scene = script.scenes[number]
    staging = scene.staging
    if staging is None:
        raise ValueError(f"La scène {number} n'a pas de mise en scène (staging) : refaites le script.")
    images, hashes = _roles(index, ids, visuals / "layers")
    chosen = choice_of(visuals, number)
    placed = next((p for i in ids if (p := load_placement(visuals / "layers", index.layers[i].file)) is not None), None)
    setup = SceneInputs(
        recipe=index.scenes[str(number)].recipe,
        frames=inputs.frames[number],
        fps=inputs.fps,
        images=images,
        decor_text=staging.decor,
        protect=_protected_zones(index, ids, visuals / "layers"),
        ambience=staging.ambience,
        chosen=None if chosen.effects is None else tuple(normalize(chosen.effects)),
        strength=(chosen.intensity or 100) / 100,
        beam=None if placed is None else (placed.x1, placed.y1, placed.x2, placed.y2, placed.half),
    )
    parts: list[Any] = [
        sorted(hashes),
        setup.recipe,
        setup.frames,
        setup.fps,
        ENGINE_VERSION,
        setup.decor_text,
        (CANVAS.width, CANVAS.height),
        tuple(settings.assembler.size),
    ]
    if setup.ambience != "none":
        parts.append(["ambience", setup.ambience])
    if setup.chosen is not None:
        parts.append(["effects", setup.chosen])
    if setup.strength != 1.0:
        parts.append(["intensity", setup.strength])
    if setup.beam is not None:
        parts.append(["beam", setup.beam])
    # « Lueur de la flamme » (#474) reads the depth: with or without it, the picture differs.
    lit_by_flame = setup.chosen is None or "flame_glow" in setup.chosen
    compute_depth = lit_by_flame and models_available()
    if compute_depth:
        parts.append(["glow_depth", METHOD_VERSION])
    found = SceneSetup(setup, parts, [i for i in ids if index.layers[i].refused])
    found.compute_depth = compute_depth
    found.seen_at = (visuals, number)
    setup.survey = True
    return found


def segment_key_2d(setup: SceneSetup) -> str:
    """Hash of everything that changes a pixel of a 2D segment (the encoding is added by the caller)."""

    # The empty string stood for the flash of the removed montage: kept, so that no drawn segment is redone.
    parts = [*setup.key_parts, "", SEGMENT_CRF, SEGMENT_PRESET]
    return sha256_json(parts, ensure_ascii=True, sort_keys=True, default=str)[:16]


def render_2d(
    setup: SceneSetup, target: Path, number: int, vf: str = "", on_frame: Callable[[int], None] | None = None
) -> None:
    """Draw every frame of a 2D scene and encode them into ``target`` (the frames are never all in memory).

    Stopping the process (SIGTERM) in the main thread ends the encoder cleanly and leaves no half-written file.

    Raises:
        RenderRefused: when the drawings cannot be animated without damage (French message).
        MotionUnavailableError: when NumPy or OpenCV are missing.
    """
    require()
    setup.inputs.depth_of = _depth_of(setup)
    try:
        frame = renderer(setup.inputs)
    except RenderRefused as e:
        if not setup.to_check:
            raise
        # A drawing kept although the check refused it may be the cause: say which one and what to do (#275).
        raise RenderRefused(
            f"{e} Un dessin de cette scène est « à vérifier » ({', '.join(setup.to_check)}) : « Garder ce dessin "
            "quand même » ne règle pas ce problème ; redessinez-le, ou déposez votre propre image à sa place."
        ) from e
    if setup.seen_at is not None and setup.inputs.seen is not None:
        write_seen(*setup.seen_at, *setup.inputs.seen, beams=setup.inputs.beam_shapes)
    inputs = setup.inputs
    previous: Any = None

    def stop(_signal: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, stop)
    try:
        # One thread for a pulsing light: with several, x264 did not give the same file twice (#280).
        played = inputs.chosen if inputs.chosen is not None else (inputs.seen or ([], {}))[0]
        pulsing = inputs.recipe == "lit_object" or "flame_glow" in played
        threads = 1 if pulsing else 0
        with FrameWriter(target, CANVAS, inputs.fps, inputs.frames, vf, threads) as out:
            for i in range(inputs.frames):
                out.write(frame(i))
                if on_frame is not None:  # part of a larger task, which says where it is
                    on_frame(1)
                elif i % PROGRESS_EVERY == 0:
                    events.progress("segments", f"scène {number + 1} : image {i + 1}/{inputs.frames}")
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _depth_of(setup: SceneSetup) -> Callable[[Any], Any] | None:
    """The depth map of the picture of a scene, for the light of a flame (cached)."""
    if setup.seen_at is None:
        return None
    cache = setup.seen_at[0] / LAYERS_DIR / DEPTH_DIR

    def of(picture: Any) -> Any:
        try:
            return depth_map(picture, cache, setup.compute_depth)
        except Exception as e:  # without the depth, the light still fades with the distance and the paint
            logger.warning(f"Profondeur indisponible pour la lueur de la flamme : {e}")
            setup.degraded = True
            return None

    return of
