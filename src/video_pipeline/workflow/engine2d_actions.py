"""What the 2D panel writes: the choice of a scene, its marks, its beam and its drawings, under the run lock."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

from ..core import run_files
from ..core import run_state as rs
from ..core.beam_place import BeamPlacement, save_placement
from ..core.config import Settings
from ..core.drawings import (
    MARKED_KINDS,
    LayerEntry,
    LayersIndex,
    Mark,
    Marks,
    load_marks,
    marks_path,
)
from ..core.files import write_text_atomic
from ..core.run_files import load_script
from ..core.run_lock import run_lock
from ..core.scene2d_choices import SceneChoice, load_choices, save_choices
from ..core.staging import RECIPE_LABELS, plan_recipes
from ..engines.clips.generator import ClipGenerator
from ..engines.images.archive import records
from ..engines.images.layers.generator import LAYERS_DIR, LayerGenerator
from ..engines.images.layers.marks import light_marks
from ..engines.images.layers.refusals import RecheckResult
from ..engines.images.layers.stills import REPLACED_DIR
from ..engines.motion2d.scene2d_effects import INTENSITIES, normalize
from . import editing
from .refused import Refused

#: What a zone placed on a whole picture is called, one per character (#290).
ZONE_NAMES = tuple(f"person_{n}" for n in range(1, 5))
#: Radius of a zone, relative to the height of the drawing: the default, the smallest and the largest.
ZONE_RADIUS, ZONE_MIN, ZONE_MAX = 0.15, 0.03, 0.5
#: The marks a person can place.
MARK_NAMES = ("light", *ZONE_NAMES)


def drawing_of_scene(visuals: Path, index: int, layers_index: LayersIndex) -> tuple[str, LayerEntry] | None:
    """The first drawing of the scene that has its file."""
    mine = layers_index.scenes.get(str(index))
    for layer_id in mine.layers if mine else []:
        entry = layers_index.layers.get(layer_id)
        if entry is not None and (visuals / LAYERS_DIR / entry.file).is_file():
            return layer_id, entry
    return None


def _atomic_marks(layers_dir: Path, entry: LayerEntry, marks: Marks) -> None:
    write_text_atomic(marks_path(layers_dir, entry), marks.model_dump_json(indent=2), make_parents=True)


def move_mark(run_dir: Path, layer: str, name: str, x: float, y: float, radius: float | None) -> None:
    """Store a mark placed by the user: marked « à la main », never recomputed over.

    Raises:
        ValueError: coordinates outside 0 to 1 or an unknown drawing.
        RunLockedError: the run is busy.
    """
    for value in (x, y):
        if not (0.0 <= value <= 1.0) or value != value:
            raise ValueError("Les coordonnées d'un repère sont comprises entre 0 et 1 (relatives au dessin).")
    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    entry = index.layers.get(layer)
    if entry is None:
        raise ValueError(f"Dessin inconnu : {layer}")
    zone = name in ZONE_NAMES
    if name not in MARK_NAMES or zone != (entry.kind == "scene"):
        raise ValueError(f"Repère inconnu : {name}")
    if radius is not None and not ZONE_MIN <= radius <= ZONE_MAX:
        raise ValueError(f"La taille d'une zone est comprise entre {ZONE_MIN} et {ZONE_MAX} (hauteur = 1).")
    layers_dir = visuals / LAYERS_DIR
    with run_lock(run_dir, "marks"):
        marks = load_marks(layers_dir, entry) or Marks()
        marks.points[name] = Mark(x=round(x, 5), y=round(y, 5), confidence=1.0, source="click")
        if zone:
            key = f"{name}_radius"
            marks.values[key] = round(radius or marks.values.get(key, ZONE_RADIUS), 5)
        marks.confidence = round(min(m.confidence if m.source == "computed" else 1.0 for m in marks.points.values()), 3)
        _atomic_marks(layers_dir, entry, marks)


def place_beam(run_dir: Path, index: int, placement: BeamPlacement | None) -> None:
    """Keep the beam placed by hand on the drawing of scene ``index``, or go back to detection with None.

    Raises:
        ValueError: no drawing, or two points on top of each other.
        RunLockedError: the run is busy.
    """
    visuals = run_dir / rs.VISUALS_DIR
    layers_index = LayerGenerator.load_index(visuals)
    found = drawing_of_scene(visuals, index, layers_index)
    if found is None:
        raise ValueError("Dessinez d'abord les calques de cette scène.")
    if placement is not None and math.hypot(placement.x2 - placement.x1, placement.y2 - placement.y1) < 0.05:
        raise ValueError("Les deux points du faisceau sont trop proches : cliquez la source puis l'arrivée.")
    with run_lock(run_dir, "marks"):
        save_placement(visuals / LAYERS_DIR, found[1].file, placement)
        choices = load_choices(visuals)
        choice = choices.scenes.get(str(index))
        # Placing a beam asks for it: it joins a hand-made list of effects.
        if placement is not None and choice is not None and choice.effects is not None:
            choice.effects = normalize([*choice.effects, "beam"])
            save_choices(visuals, choices)


def recalculate_marks(run_dir: Path, settings: Settings, layer: str) -> None:
    """Throw the clicked marks of a drawing away and compute them again (the only way a click is lost)."""
    raw = run_files.read_script(run_dir)
    load_script(raw)
    visuals = run_dir / rs.VISUALS_DIR
    generator = LayerGenerator(settings)
    specs, _used, _bad = generator.specs(raw, None, visuals)
    by_id = {s.id: s for s in specs}
    index = LayerGenerator.load_index(visuals)
    entry = index.layers.get(layer)
    if entry is None or layer not in by_id:
        raise ValueError(f"Dessin inconnu : {layer}")
    if by_id[layer].kind == "scene":
        # Nothing is computed on a whole picture: « recalculer » removes the zones the person placed.
        with run_lock(run_dir, "marks"):
            marks_path(visuals / LAYERS_DIR, entry).unlink(missing_ok=True)
        return
    if by_id[layer].kind not in MARKED_KINDS:
        raise ValueError("Ce dessin n'a pas de repères.")
    layers_dir = visuals / LAYERS_DIR
    with run_lock(run_dir, "marks"):
        try:
            fresh = light_marks(by_id[layer].side)
        except Exception as e:  # an unreadable drawing: a French message, nothing is lost
            raise ValueError(f"Repères non calculés : {e}") from e
        _atomic_marks(layers_dir, entry, fresh)


def _set_selection(run_dir: Path, index: int, count: int, clip: bool) -> None:
    """A scene joins or leaves the scenes chosen for a paid clip. Free: nothing starts, no clip is deleted."""
    clips = run_dir / rs.CLIPS_DIR
    selected = ClipGenerator.selection(clips) if clips.is_dir() else None
    chosen = set(range(count)) if selected is None else set(selected)
    if clip == (index in chosen) and (selected is not None or clip):
        return
    chosen = chosen | {index} if clip else chosen - {index}
    clips.mkdir(exist_ok=True)
    ClipGenerator.set_selection(clips, sorted(chosen), count)


def choose_engine(
    run_dir: Path,
    settings: Settings,
    index: int,
    given: set[str],
    mode: Literal["2d", "clip", "still"] | None,
    recipe: str | None,
    effects: list[str] | None,
    intensity: int | None,
) -> None:
    """Change the mode, the plan type or the effects of a scene: only what ``given`` names. Always free.

    Raises:
        ValueError: an unknown scene or plan type, a scene without staging or showing an archive image.
        RunLockedError: the run is busy.
    """
    raw = run_files.read_script(run_dir)
    script = load_script(raw)
    if not 0 <= index < len(script.scenes):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(script.scenes)}).")
    if script.scenes[index].staging is None:
        raise ValueError("Cette scène n'a pas de mise en scène (script d'avant le moteur 2D).")
    visuals = run_dir / rs.VISUALS_DIR
    asked: str | None = None
    if "recipe" in given and recipe is not None:
        if recipe not in RECIPE_LABELS:
            raise ValueError(f"Plan type inconnu : {recipe}")
        found = LayerGenerator(settings).plan(raw, visuals, {index}, None, {index: recipe})
        if index in found.unplayable:
            raise ValueError(found.unplayable[index])
        asked = recipe
    if "intensity" in given and intensity is not None and intensity not in INTENSITIES:
        raise ValueError("L'intensité va de 25 à 175 %, par pas de 25.")
    if given & {"mode", "recipe"} and index in records.active(run_dir):
        raise ValueError("Cette scène montre une image d'archive : retirez-la d'abord.")
    with run_lock(run_dir, "engine2d"):
        choices = load_choices(visuals)
        choice = choices.scenes.get(str(index), SceneChoice())
        if "mode" in given:
            choice.mode = mode
        if "recipe" in given:
            automatic = plan_recipes([s.staging for s in script.scenes])[index]
            choice.recipe = None if asked in (None, automatic) else asked
        if "effects" in given:
            choice.effects = None if effects is None else normalize(effects)
        if "intensity" in given:
            choice.intensity = None if intensity in (None, 100) else intensity
        choices.scenes[str(index)] = choice
        save_choices(visuals, choices)
        if "mode" in given:
            _set_selection(run_dir, index, len(script.scenes), mode == "clip")


def use_composed(run_dir: Path, settings: Settings, index: int, confirmed: bool) -> None:
    """Replace the image kept by hand with the composed one. The user's file is moved: it needs ``confirmed``.

    Raises:
        Refused: not confirmed, with what will move.
    """
    raw = run_files.read_script(run_dir)
    script = load_script(raw)
    if not 0 <= index < len(script.scenes):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(script.scenes)}).")
    if not confirmed:
        raise Refused(
            f"Confirmation nécessaire : l'image de la scène {index + 1} sera déplacée dans "
            f"visuals/{REPLACED_DIR}/ (rien n'est supprimé)."
        )
    with run_lock(run_dir, "engine2d"):
        LayerGenerator(settings).use_composed(raw, run_dir / rs.VISUALS_DIR, index)


def keep_layer(run_dir: Path, settings: Settings, layer: str) -> list[str]:
    """Keep a refused drawing as it is (#257); the warnings to read before trusting it."""
    raw = run_files.read_script(run_dir)
    load_script(raw)
    with run_lock(run_dir, "layer-keep"):
        return LayerGenerator(settings).keep(raw, run_dir / rs.VISUALS_DIR, layer).warnings


def recheck_layers(run_dir: Path, settings: Settings) -> RecheckResult:
    """Check the refused drawings again with the current rules (free, no call)."""
    raw = run_files.read_script(run_dir)
    load_script(raw)
    with run_lock(run_dir, "layers-recheck"):
        return LayerGenerator(settings).recheck(raw, run_dir / rs.VISUALS_DIR)


def drop_layer(run_dir: Path, settings: Settings, layer: str, data: bytes) -> None:
    """Keep an image of the user in place of a drawing: its marks are computed again (free).

    Raises:
        ValueError: an unreadable image or an unknown drawing.
    """
    editing.image_suffix(data)
    # Late: they load NumPy and OpenCV, only for a drawing that is uploaded.
    import cv2
    import numpy as np

    from ..engines.images.layers.analysis import save_png  # late too, same reason

    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if decoded is None:
        raise ValueError("Cette image n'est pas lisible.")
    raw = run_files.read_script(run_dir)
    load_script(raw)
    visuals = run_dir / rs.VISUALS_DIR
    generator = LayerGenerator(settings)
    specs, _used, _bad = generator.specs(raw, None, visuals)
    by_id = {s.id: s for s in specs}
    if layer not in by_id:
        raise ValueError(f"Dessin inconnu : {layer}")
    layers_dir = visuals / LAYERS_DIR
    with run_lock(run_dir, "layer-drop"):
        layers_dir.mkdir(parents=True, exist_ok=True)
        save_png(layers_dir / by_id[layer].file, np.asarray(decoded, dtype=np.uint8))
        found = LayerGenerator.load_index(visuals)
        generator.adopt_dropped(by_id[layer], layers_dir, found, by_id)
        LayerGenerator.save_index(visuals, found)
