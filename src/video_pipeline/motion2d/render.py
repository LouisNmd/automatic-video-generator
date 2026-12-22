"""Render a 2D scene into its segment (#180): ``segments/scene_NN.mp4``, video only, like any other scene.

A scene is *2D* when ``visuals/layers/index.json`` holds its drawings, all accepted, and no clip was chosen for it
(a clip wins: it is what the user paid for). The segment has the same encoding and the exact frame count of the
others; captions, voice, music and sounds stay in the final pass. A 2D scene gets **no** Ken Burns, no punch-in and
no camera move (validated by Louis): the movement is the engine's. The flash of the first frames stays.

Cache key: the drawings (hash of the files), the marks, the recipe, the layout table, the trigger instant, the frame
count, the engine version and the encoding. Never the hash of a render. The version (``ENGINE_VERSION``) is raised
by any change of the code that alters an image.
"""

from __future__ import annotations

import hashlib
import json
import signal
import threading
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Any

from .. import events
from .. import run_state as rs
from ..layers.analysis import load_bgr
from ..layers.generator import LayerGenerator, load_marks
from ..layers.models import LayersIndex
from ..scene2d_choices import choice_of
from ..scene2d_effects import normalize, write_seen
from ..script_models import Scene
from ..staging import RETIRED, trigger_instant
from ..visuals import load_script
from . import ENGINE_VERSION, require
from .recipes import RECIPES, RenderRefused, SceneInputs, renderer
from .table import CANVAS, FRAMINGS
from .writer import FrameWriter

if TYPE_CHECKING:
    from ..config import Settings
    from ..scene_render import RenderInputs

__all__ = ["SceneSetup", "is_2d", "render_2d", "scene_setup", "two_d_scenes"]

#: A progress message every this many frames.
PROGRESS_EVERY = 15


class SceneSetup:
    """What a 2D scene is made of: its recipe, drawings, marks and the cache key of the segment."""

    def __init__(self, inputs: SceneInputs, key_parts: list[Any], to_check: list[str] | None = None) -> None:
        self.inputs = inputs
        self.key_parts = key_parts
        #: The drawings of the scene that the check refused and that are kept all the same (#275).
        self.to_check = to_check or []
        #: ``(visuals folder, scene)``: where to keep what the render finds about the effects (#381).
        self.seen_at: tuple[Path, int] | None = None


def _roles(index: LayersIndex, ids: list[str], layers_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """The drawings of a scene by role, and the hashes of the files and of their marks."""
    images: dict[str, Any] = {}
    hashes: list[str] = []
    for layer_id in ids:
        entry = index.layers[layer_id]
        path = layers_dir / entry.file
        hashes.append(f"{layer_id}:{hashlib.sha256(path.read_bytes()).hexdigest()}")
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


def _light(index: LayersIndex, ids: list[str], layers_dir: Path) -> tuple[float, float] | None:
    """The source of a lit object, from the mark of its drawing (part of the cache key through the marks file)."""
    for layer_id in ids:
        entry = index.layers[layer_id]
        found = load_marks(layers_dir, entry) if entry.kind == "lit_object" else None
        if found is not None and "light" in found.points:
            return found.points["light"].x, found.points["light"].y
    return None


def _playable(index: LayersIndex, number: int, layers_dir: Path) -> list[str] | None:
    """The drawing ids of scene ``number`` when it can be drawn by the engine, else None."""
    scene = index.scenes.get(str(number))
    if scene is None or not scene.layers:
        return None
    recipe, layers = scene.recipe, list(scene.layers)
    if recipe in RETIRED:
        # A scene drawn for a removed plan (#296) plays at once only when its drawings are enough for the new one:
        # the decor alone for a living set. The others wait for « Lancer l'animation 2D » (still image meanwhile).
        recipe = RETIRED[recipe]
        layers = [i for i in layers if (entry := index.layers.get(i)) is not None and entry.kind == "decor"]
        if recipe != "living_set" or not layers:
            return None
    if recipe not in RECIPES:
        return None
    if choice_of(layers_dir.parent, number).mode in ("still", "clip"):
        return None  # the user took this scene away from the engine: the classic path draws it
    for layer_id in layers:
        entry = index.layers.get(layer_id)
        if entry is None or not (layers_dir / entry.file).exists():
            return None
    return layers


def two_d_scenes(run_dir: Path, count: int, chosen_clips: set[int] | None = None) -> list[int]:
    """The scenes of a run that the 2D engine draws (those with accepted drawings and no clip)."""
    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    layers_dir = visuals / "layers"
    return [i for i in range(count) if i not in (chosen_clips or set()) and _playable(index, i, layers_dir) is not None]


def is_2d(run_dir: Path, number: int, has_clip: bool) -> bool:
    """Whether scene ``number`` is drawn by the 2D engine."""
    if has_clip:
        return False
    visuals = run_dir / rs.VISUALS_DIR
    return _playable(LayerGenerator.load_index(visuals), number, visuals / "layers") is not None


def scene_setup(settings: Settings, run_dir: Path, number: int, inputs: RenderInputs) -> SceneSetup:
    """Read the drawings, the marks and the timing of a 2D scene, and compute the key of its segment."""
    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    ids = _playable(index, number, visuals / "layers")
    if ids is None:
        raise ValueError(f"La scène {number} n'a pas de calques utilisables : refaites-les (video-gen layers).")
    script = load_script(json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8")))
    scene: Scene = script.scenes[number]
    staging = scene.staging
    if staging is None:
        raise ValueError(f"La scène {number} n'a pas de mise en scène (staging) : refaites le script.")
    images, hashes = _roles(index, ids, visuals / "layers")
    timing = inputs.timeline.scenes[number]
    chosen = choice_of(visuals, number)
    instant = trigger_instant(timing, chosen.trigger or staging.trigger)
    cast = {c.id: c for c in script.cast}
    first = next((cast[c] for c in scene.shot.characters if c in cast), None)
    setup = SceneInputs(
        recipe=RETIRED.get(index.scenes[str(number)].recipe, index.scenes[str(number)].recipe),
        framing=staging.framing,
        frames=inputs.frames[number],
        fps=inputs.fps,
        trigger=instant,
        images=images,
        decor_text=staging.decor,
        child=first is not None and first.size == "child",
        direction=-1 if number % 2 == 0 else 1,
        opening=number == 0,
        protect=_protected_zones(index, ids, visuals / "layers"),
        size=chosen.size,
        light=_light(index, ids, visuals / "layers"),
        ambience=staging.ambience,
        chosen=None if chosen.effects is None else tuple(normalize(chosen.effects)),
        strength=(chosen.intensity or 100) / 100,
    )
    table = {k: vars(v) if hasattr(v, "__dict__") else str(v) for k, v in FRAMINGS.items()}
    parts: list[Any] = [
        sorted(hashes),
        setup.recipe,
        setup.framing,
        table,
        None if instant is None else round(instant, 3),
        setup.frames,
        setup.fps,
        ENGINE_VERSION,
        setup.decor_text,
        setup.child,
        setup.direction,
        (CANVAS.width, CANVAS.height),
        tuple(settings.assembler.size),
    ]
    if setup.opening:
        # Only the first scene: the other segments keep the key they had (nothing is drawn again for them).
        parts.append("opening")
    if setup.size:
        parts.append(["size", setup.size])
    if setup.ambience != "none":
        parts.append(["ambience", setup.ambience])
    if setup.chosen is not None:
        parts.append(["effects", setup.chosen])
    if setup.strength != 1.0:
        parts.append(["intensity", setup.strength])
    found = SceneSetup(setup, parts, [i for i in ids if index.layers[i].refused])
    found.seen_at = (visuals, number)
    setup.survey = True
    return found


def segment_key_2d(setup: SceneSetup, flash: str) -> str:
    """Hash of everything that changes a pixel of a 2D segment (the encoding is added by the caller)."""
    from ..scene_render import SEGMENT_CRF, SEGMENT_PRESET

    parts = [*setup.key_parts, flash, SEGMENT_CRF, SEGMENT_PRESET]
    return hashlib.sha256(json.dumps(parts, default=str, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def render_2d(setup: SceneSetup, target: Path, number: int, flash: str = "") -> None:
    """Draw every frame of a 2D scene and encode them into ``target`` (the frames are never all in memory).

    Stopping the process (SIGTERM) in the main thread ends the encoder cleanly and leaves no half-written file.

    Raises:
        RenderRefused: when the drawings cannot be animated without damage (French message).
        MotionUnavailableError: when NumPy or OpenCV are missing.
    """
    require()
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
        write_seen(*setup.seen_at, *setup.inputs.seen)
    inputs = setup.inputs
    previous: Any = None

    def stop(_signal: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, stop)
    try:
        # One thread for a pulsing light: with several, x264 did not give the same file twice (#280).
        threads = 1 if inputs.recipe == "lit_object" else 0
        with FrameWriter(target, CANVAS, inputs.fps, inputs.frames, flash, threads) as out:
            for i in range(inputs.frames):
                out.write(frame(i))
                if i % PROGRESS_EVERY == 0:
                    events.progress("segments", f"scène {number + 1} : image {i + 1}/{inputs.frames}")
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
