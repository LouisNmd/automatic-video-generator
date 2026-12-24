"""The 2D engine in the app (#181): per-scene mode, plan type, effects, marks, drawings.

The front shows, the server computes. Nothing here draws or pays by itself: what costs money answers 409 with its
plan until the request says ``confirmed``. Every write takes ``run.lock`` and is atomic; a mark placed by the user
(``source: click``) is never overwritten by a calculation, only by « Recalculer »; coordinates are relative to the
drawing and checked (0 to 1). Nothing is served outside the run folder.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from ...core import run_files
from ...core import run_state as rs
from ...core.beam_place import BeamPlacement, load_placement, save_placement
from ...core.config import Settings
from ...core.drawings import (
    CONFIDENCE_THRESHOLD,
    MARKED_KINDS,
    LayerEntry,
    LayersIndex,
    Mark,
    Marks,
    layer_name,
    load_marks,
    marks_path,
)
from ...core.files import write_text_atomic
from ...core.hashing import sha256_file
from ...core.run_files import load_script
from ...core.run_lock import RunLockedError, run_lock
from ...core.scene2d_choices import SceneChoice, load_choices, resolved_mode, save_choices
from ...core.script_models import Script
from ...core.staging import RECIPE_LABELS, plan_recipes, reason
from ...engines.clips.generator import ClipGenerator
from ...engines.images.archive import records
from ...engines.images.layers.generator import LAYERS_DIR, LayerGenerator, find_cast
from ...engines.images.layers.marks import light_marks
from ...engines.images.layers.refusals import RecheckResult, RefusalReport
from ...engines.images.layers.refusals import report as refusal_report
from ...engines.images.layers.stills import REPLACED_DIR
from ...engines.montage.preview_state import PreviewState
from ...engines.motion2d.scene2d_effects import EFFECTS, INTENSITIES, BeamShape, normalize, read_seen
from ...workflow import editing
from ...workflow.planning import Plan, plan_layers
from ...workflow.scene_validation import scene_states
from ..jobs import JobView
from ..layers_review import ReviewItem, layers_review

__all__ = ["register"]

#: What the user is asked to click, in French, by mark name (« Clique sur … »).
#: Names of the zones placed on a whole picture, one per character (#290).
ZONE_NAMES = tuple(f"person_{n}" for n in range(1, 5))
#: Radius of a zone, relative to the height of the drawing: the default, the smallest and the largest.
ZONE_RADIUS, ZONE_MIN, ZONE_MAX = 0.15, 0.03, 0.5
NO_ZONE_NOTICE = (
    "Aucune zone protégée : pour ne déformer aucun personnage, l'eau, le feuillage, les oiseaux et la fumée restent "
    "immobiles. Cliquez sur chaque personnage dans le dessin pour le protéger."
)

MARK_LABELS: dict[str, str] = {
    "light": "la source de lumière",
    **{name: f"le personnage {n}" for n, name in enumerate(ZONE_NAMES, 1)},
}
MODES = ("2d", "clip", "still")


class MarkView(BaseModel):
    name: str
    label: str
    x: float
    y: float
    confidence: float
    #: ``computed`` or ``click`` (« à la main »).
    source: str
    trusted: bool
    #: Size of a protected zone (relative to the height); None for a point mark.
    radius: float | None = None


class LayerView(BaseModel):
    id: str
    #: French name shown on screen; ``id`` is only for the calls.
    name: str = ""
    kind: str
    #: ``accepted``, ``refused``, ``kept`` (refused by the check, kept by the user: ``reasons`` is then an opinion),
    #: ``manual`` (dropped by the user) or ``missing``.
    status: str
    reasons: list[str] = Field(default_factory=list)
    #: Path under the run folder, with a version for the cache (``files/<path>?v=<version>``).
    file: str | None = None
    version: str | None = None
    #: The scene of the drawing (from 0).
    scenes: list[int] = Field(default_factory=list)
    marks: list[MarkView] = Field(default_factory=list)
    #: Marks under the confidence threshold: the app asks to click them, one at a time.
    to_check: list[str] = Field(default_factory=list)


class RecipeOption(BaseModel):
    recipe: str
    label: str
    current: bool = False
    #: The choice of the fixed table (the « automatic » one).
    automatic: bool = False
    playable: bool = True
    why_not: str | None = None
    #: Drawings this plan type still needs (to draw, paid) and what they would cost at most.
    new_drawings: int = 0
    usd_high: float = 0.0


class EffectView(BaseModel):
    """One box of the « Effets » block (#381)."""

    id: str
    label: str
    group: str
    checked: bool = False
    #: The engine plays it by itself on this drawing (False while nothing is known of the drawing).
    automatic: bool = False
    available: bool = True
    #: Why it cannot be played on this drawing, in French.
    reason: str | None = None


class BeamView(BaseModel):
    """The beam of light of the scene, to be drawn over its picture (#401)."""

    #: The drawing the shapes are on.
    layer: str
    #: ``placed`` by hand, ``detected`` by the last render, ``none`` found, or ``unknown`` before a render.
    source: Literal["placed", "detected", "none", "unknown"]
    shapes: list[BeamShape] = Field(default_factory=list)


class Engine2DView(BaseModel):
    #: False for a run whose script has no description of the scene (nothing to show: the old screen is kept).
    available: bool
    mode: str = "still"
    mode_automatic: str = "still"
    recipe: str | None = None
    recipe_automatic: str | None = None
    recipe_manual: bool = False
    reason: str | None = None
    options: list[RecipeOption] = Field(default_factory=list)
    layers: list[LayerView] = Field(default_factory=list)
    #: ``[layer id, mark name, French label]`` of every mark that needs a click.
    to_check: list[tuple[str, str, str]] = Field(default_factory=list)
    threshold: float = CONFIDENCE_THRESHOLD
    #: True when every drawing of the current plan type is made and accepted: the engine can draw the scene. False
    #: means the preview and the video would show the still image instead (#2D, 16 Dec 2026).
    drawn: bool = False
    #: Drawings of the current plan type still to make (paid) and what they would cost at most.
    missing_drawings: int = 0
    draw_usd: float = 0.0
    #: Set when the scene animates from its layers but the still image is another one (dropped by hand, #218):
    #: the reason, in French. The button « Utiliser l'image composée » is offered then.
    still_kept: str | None = None
    #: A French sentence when the scene's old plan type no longer exists (#279), else None.
    notice: str | None = None
    #: True when the preview of the scene exists (« Relancer l'animation 2D » instead of « Lancer », #272).
    preview_made: bool = False
    #: That preview is older than the last change of the scene (#288).
    preview_stale: bool = False
    #: What the last 2D render of the scene had to say (« rien à animer »), in French (#380).
    render_notes: list[str] = Field(default_factory=list)
    #: The effects of the scene (#381), their strength in percent and what the screen says about them.
    effects: list[EffectView] = Field(default_factory=list)
    effects_manual: bool = False
    #: False until a preview has looked at the drawing: the automatic boxes are not known yet.
    effects_known: bool = False
    intensity: int = 100
    effects_warning: str | None = None
    #: None while the scene has no drawing.
    beam: BeamView | None = None


class UseComposed(BaseModel):
    confirmed: bool = False


class EngineChoice(BaseModel):
    """What to change. A key left out is unchanged; ``null`` goes back to the engine's own choice."""

    mode: Literal["2d", "clip", "still"] | None = None
    recipe: str | None = None
    #: The ticked effects (#381): ``null`` = the engine's own, an empty list = none. Unknown ids are ignored.
    effects: list[str] | None = None
    #: 25 to 175 percent by steps of 25; ``null`` or 100 = the engine's own.
    intensity: int | None = None
    confirmed: bool = False


class EngineResult(BaseModel):
    view: Engine2DView
    #: Kept for older callers: no task starts from this route any more (#272).
    job: JobView | None = None


class MarkMove(BaseModel):
    layer: str
    name: str
    x: float
    y: float
    #: Only for the zones of a whole picture (#290); None keeps the size it had.
    radius: float | None = None


class LayerRef(BaseModel):
    layer: str


class RedrawRequest(BaseModel):
    layers: list[str] = Field(min_length=1)
    confirmed: bool = False


class DrawRequest(BaseModel):
    #: ``None`` (the « tout dessiner » button): the scenes that are in 2D engine mode (#216), found by the server.
    scenes: list[int] | None = None
    confirmed: bool = False
    #: « Lancer l'animation 2D » (#272): draw what is missing, compose, then render the preview of each scene, in one
    #: task. Nothing to draw: the preview only (free, no confirmation).
    then_preview: bool = False


class KeepResponse(BaseModel):
    layer: LayerView
    #: What to know before trusting the drawing: marks not computed, legs not separable.
    warnings: list[str] = Field(default_factory=list)


class UnplayableScene(BaseModel):
    scene: int
    why: str


class LayersSummary(BaseModel):
    """What « Dessiner tous les calques manquants » would do (#216): free, computed without network."""

    #: Scenes in 2D engine mode (mode chosen « 2d », or none chosen and a staging), displayed numbers (1-based).
    scenes_2d: list[int] = Field(default_factory=list)
    #: Of those, the scenes that have drawings to make.
    scenes_to_draw: list[int] = Field(default_factory=list)
    #: Drawings to make (one per scene).
    drawings: int = 0
    usd_low: float = 0.0
    #: The exact cost: one call per drawing (#275), so the same as ``usd_low`` unless the sizes differ.
    usd_high: float = 0.0
    unplayable: list[UnplayableScene] = Field(default_factory=list)
    #: Scenes where a drawing is « to check »: it is kept, not drawn again by this button.
    refused_scenes: list[int] = Field(default_factory=list)
    #: Scenes blocked because a character has no reference image yet.
    blocked_scenes: list[int] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    #: The « Dessins à vérifier » of the run (#275): refused by the check, kept all the same.
    review: list[ReviewItem] = Field(default_factory=list)


def _script(run_dir: Path) -> tuple[dict[str, Any], Script]:
    raw = run_files.read_script(run_dir)
    try:
        return raw, load_script(raw)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _urls(run_dir: Path, entry: LayerEntry) -> tuple[str | None, str | None]:
    path = run_dir / rs.VISUALS_DIR / LAYERS_DIR / entry.file
    if not path.is_file():
        return None, None
    return f"{rs.VISUALS_DIR}/{LAYERS_DIR}/{entry.file}", sha256_file(path)[:12]


def _cast_names(run_dir: Path) -> dict[str, str]:
    """Names of the characters, for the drawings of an older run; empty without a readable script."""
    try:
        return {member.id: member.name for member in _script(run_dir)[1].cast}
    except HTTPException:
        return {}


def _missing_view(layer_id: str, kind: str, scene: int) -> LayerView:
    """A drawing not made yet: « à dessiner »."""
    return LayerView(
        id=layer_id, name=layer_name(layer_id, kind, [scene], {}), kind=kind, status="missing", scenes=[scene]
    )


def _layer_view(run_dir: Path, layer_id: str, entries: dict[str, LayerEntry]) -> LayerView:
    entry = entries[layer_id]
    file, version = _urls(run_dir, entry)
    status = (
        "missing"
        if file is None
        else "refused"
        if entry.refused
        else "kept"
        if entry.origin == "kept"
        else "manual"
        if entry.origin == "manual"
        else "accepted"
    )
    found = load_marks(run_dir / rs.VISUALS_DIR / LAYERS_DIR, entry) if file else None
    marks = [
        MarkView(
            name=name,
            label=MARK_LABELS.get(name, name),
            radius=found.values.get(f"{name}_radius") if found else None,
            x=m.x,
            y=m.y,
            confidence=m.confidence,
            source=m.source,
            trusted=m.trusted,
        )
        for name, m in sorted((found.points if found else {}).items())
    ]
    return LayerView(
        id=layer_id,
        name=layer_name(layer_id, entry.kind, list(entry.scenes), _cast_names(run_dir)),
        kind=entry.kind,
        status=status,
        reasons=list(entry.refusals),
        file=file,
        version=version,
        scenes=list(entry.scenes),
        marks=marks,
        to_check=[m.name for m in marks if not m.trusted],
    )


#: Beyond this number of effects the screen warns, without forbidding anything.
MANY_EFFECTS = 3


def _effects(visuals: Path, index: int, choice: SceneChoice, placed: bool = False) -> dict[str, Any]:
    """The « Effets » block: read from the choice and from what the last render found, computed by no one here."""
    seen = read_seen(visuals, index)
    automatic = set(seen.automatic) if seen else set()
    if placed:
        automatic.add("beam")
    ticked = automatic if choice.effects is None else set(choice.effects)
    views = []
    for effect in EFFECTS:
        reason = seen.unavailable.get(effect.id) if seen else None
        if placed and effect.id == "beam":
            reason = None  # placed by hand: nothing has to be found
        views.append(
            EffectView(
                id=effect.id,
                label=effect.label,
                group=effect.group,
                checked=effect.id in ticked,
                automatic=effect.id in automatic,
                available=reason is None,
                reason=reason,
            )
        )
    played = sum(1 for v in views if v.checked and v.available)
    warning = f"{played} effets : l'image peut devenir confuse et le rendu plus long."
    return {
        "effects": views,
        "effects_manual": choice.effects is not None or choice.intensity is not None,
        "effects_known": seen is not None,
        "intensity": choice.intensity or 100,
        "effects_warning": warning if played > MANY_EFFECTS else None,
    }


def _beam_view(visuals: Path, index: int, layers_index: LayersIndex) -> BeamView | None:
    """What the screen draws over the picture: read from the placement or from the last render, never computed."""
    mine = layers_index.scenes.get(str(index))
    for layer_id in mine.layers if mine else []:
        entry = layers_index.layers.get(layer_id)
        if entry is None or not (visuals / LAYERS_DIR / entry.file).is_file():
            continue
        placed = load_placement(visuals / LAYERS_DIR, entry.file)
        if placed is not None:
            return BeamView(layer=layer_id, source="placed", shapes=[BeamShape(**placed.model_dump())])
        seen = read_seen(visuals, index)
        if seen is None or seen.beams is None:
            return BeamView(layer=layer_id, source="unknown")
        return BeamView(layer=layer_id, source="detected" if seen.beams else "none", shapes=seen.beams)
    return None


def build_view(run_dir: Path, settings: Settings, index: int) -> Engine2DView:
    """Everything the 2D panel of a scene shows, computed without any network."""
    raw, script = _script(run_dir)
    if not 0 <= index < len(script.scenes):
        raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {len(script.scenes)}).")
    scene = script.scenes[index]
    staging = scene.staging
    if staging is None:
        return Engine2DView(available=False)
    visuals = run_dir / rs.VISUALS_DIR
    choice = load_choices(visuals).scenes.get(str(index), SceneChoice())
    automatic = plan_recipes([s.staging for s in script.scenes])[index]
    generator = LayerGenerator(settings)
    current = LayerGenerator.recipes(script, visuals)[index]
    layers_index = LayerGenerator.load_index(visuals)
    scene_layers = layers_index.scenes.get(str(index))
    entries = layers_index.layers
    if scene_layers is not None and scene_layers.recipe == current:
        ids = scene_layers.layers
        missing: dict[str, str] = {}
    else:
        # A scene is registered only once all its drawings are accepted (#218): until then, its drawings come from
        # the specs of its plan type, so that a refused one can be seen, kept or redrawn from this panel.
        specs, _, _ = generator.specs(raw, {index}, visuals, {index: current} if current else None)
        ids = [spec.id for spec in specs]
        missing = {spec.id: str(spec.kind) for spec in specs if spec.id not in entries}
    views = [
        _layer_view(run_dir, i, entries) if i in entries else _missing_view(i, missing.get(i, i.split(":")[0]), index)
        for i in ids
    ]
    options: list[RecipeOption] = []
    for recipe, label in RECIPE_LABELS.items():
        if recipe == "lit_object" and not staging.object.strip():
            continue  # nothing to light: the plan is not offered
        option = RecipeOption(recipe=recipe, label=label, current=recipe == current, automatic=recipe == automatic)
        found = generator.plan(raw, visuals, {index}, None, {index: recipe})
        if index in found.unplayable:
            option.playable, option.why_not = False, found.unplayable[index]
        else:
            option.new_drawings = len(found.new)
            option.usd_high = plan_layers(run_dir, settings, [index], None, {index: recipe}).usd_high
        options.append(option)
    default_mode = resolved_mode(scene)
    mode = resolved_mode(scene, choice)
    notice: str | None = None
    if (
        notice is None
        and current == "living_scene"
        and any(v.kind == "scene" and v.file and not v.marks for v in views)
    ):
        notice = NO_ZONE_NOTICE
    stored = choice.recipe or (scene_layers.recipe if scene_layers is not None else None)
    if current and stored is not None and stored not in RECIPE_LABELS:
        notice = f"Ce plan n'existe plus : la scène utilise « {RECIPE_LABELS[current]} »."
    mine = next((o for o in options if o.current), None)
    drawn = (
        scene_layers is not None
        and scene_layers.recipe == current
        and bool(ids)
        and all(i in entries and (visuals / LAYERS_DIR / entries[i].file).exists() for i in ids)
    )
    previews = PreviewState(settings, run_dir)
    beam = _beam_view(visuals, index, layers_index) if drawn else None
    return Engine2DView(
        **_effects(visuals, index, choice, beam is not None and beam.source == "placed"),
        beam=beam,
        available=True,
        mode=mode,
        mode_automatic=default_mode,
        notice=notice,
        recipe=current,
        recipe_automatic=automatic,
        recipe_manual=bool(choice.recipe),
        reason=reason(staging, current) if current else None,
        options=options,
        layers=views,
        to_check=[(v.id, name, MARK_LABELS.get(name, name)) for v in views for name in v.to_check],
        drawn=drawn,
        missing_drawings=mine.new_drawings if mine else 0,
        draw_usd=mine.usd_high if mine else 0.0,
        preview_made=(run_dir / "segments" / f"preview_{index:02d}.mp4").is_file(),
        preview_stale=previews.stale(index),
        render_notes=previews.notes(index) if mode == "2d" else [],
        still_kept=generator.still_kept(visuals, index) if scene_layers is not None and drawn else None,
    )


def _atomic_marks(layers_dir: Path, entry: LayerEntry, marks: Marks) -> None:
    write_text_atomic(marks_path(layers_dir, entry), marks.model_dump_json(indent=2), make_parents=True)


def move_mark(run_dir: Path, body: MarkMove) -> None:
    """Store a mark placed by the user: marked « à la main », never recomputed over.

    Raises:
        HTTPException: 422 for coordinates outside 0 to 1 or an unknown drawing, 409 when the run is busy.
    """
    for value in (body.x, body.y):
        if not (0.0 <= value <= 1.0) or value != value:
            raise HTTPException(422, "Les coordonnées d'un repère sont comprises entre 0 et 1 (relatives au dessin).")
    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    entry = index.layers.get(body.layer)
    if entry is None:
        raise HTTPException(422, f"Dessin inconnu : {body.layer}")
    zone = body.name in ZONE_NAMES
    if body.name not in MARK_LABELS or zone != (entry.kind == "scene"):
        raise HTTPException(422, f"Repère inconnu : {body.name}")
    if body.radius is not None and not ZONE_MIN <= body.radius <= ZONE_MAX:
        raise HTTPException(422, f"La taille d'une zone est comprise entre {ZONE_MIN} et {ZONE_MAX} (hauteur = 1).")
    layers_dir = visuals / LAYERS_DIR
    try:
        with run_lock(run_dir, "marks"):
            marks = load_marks(layers_dir, entry) or Marks()
            marks.points[body.name] = Mark(x=round(body.x, 5), y=round(body.y, 5), confidence=1.0, source="click")
            if zone:
                key = f"{body.name}_radius"
                marks.values[key] = round(body.radius or marks.values.get(key, ZONE_RADIUS), 5)
            marks.confidence = round(
                min(m.confidence if m.source == "computed" else 1.0 for m in marks.points.values()), 3
            )
            _atomic_marks(layers_dir, entry, marks)
    except RunLockedError as e:
        raise HTTPException(409, str(e)) from e


def place_beam(run_dir: Path, index: int, placement: BeamPlacement | None) -> None:
    """Keep the beam placed by hand on the drawing of scene ``index``, or go back to detection with None.

    Raises:
        HTTPException: 422 without a drawing or for two points on top of each other, 409 when the run is busy.
    """
    visuals = run_dir / rs.VISUALS_DIR
    layers_index = LayerGenerator.load_index(visuals)
    found = _beam_view(visuals, index, layers_index)
    if found is None:
        raise HTTPException(422, "Dessinez d'abord les calques de cette scène.")
    if placement is not None and math.hypot(placement.x2 - placement.x1, placement.y2 - placement.y1) < 0.05:
        raise HTTPException(422, "Les deux points du faisceau sont trop proches : cliquez la source puis l'arrivée.")
    try:
        with run_lock(run_dir, "marks"):
            save_placement(visuals / LAYERS_DIR, layers_index.layers[found.layer].file, placement)
            choices = load_choices(visuals)
            choice = choices.scenes.get(str(index))
            # Placing a beam asks for it: it joins a hand-made list of effects.
            if placement is not None and choice is not None and choice.effects is not None:
                choice.effects = normalize([*choice.effects, "beam"])
                save_choices(visuals, choices)
    except RunLockedError as e:
        raise HTTPException(409, str(e)) from e


def recalculate_marks(run_dir: Path, settings: Settings, layer: str) -> None:
    """Throw the clicked marks of a drawing away and compute them again (the only way a click is lost)."""
    raw, _ = _script(run_dir)
    visuals = run_dir / rs.VISUALS_DIR
    generator = LayerGenerator(settings)
    specs, _used, _bad = generator.specs(raw, None, visuals)
    by_id = {s.id: s for s in specs}
    index = LayerGenerator.load_index(visuals)
    entry = index.layers.get(layer)
    if entry is None or layer not in by_id:
        raise HTTPException(422, f"Dessin inconnu : {layer}")
    if by_id[layer].kind == "scene":
        # Nothing is computed on a whole picture: « recalculer » removes the zones the person placed.
        try:
            with run_lock(run_dir, "marks"):
                marks_path(visuals / LAYERS_DIR, entry).unlink(missing_ok=True)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return
    if by_id[layer].kind not in MARKED_KINDS:
        raise HTTPException(422, "Ce dessin n'a pas de repères.")
    layers_dir = visuals / LAYERS_DIR
    try:
        with run_lock(run_dir, "marks"):
            try:
                fresh = light_marks(by_id[layer].side)
            except Exception as e:  # an unreadable drawing: a French message, nothing is lost
                raise HTTPException(422, f"Repères non calculés : {e}") from e
            _atomic_marks(layers_dir, entry, fresh)
    except RunLockedError as e:
        raise HTTPException(409, str(e)) from e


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


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    """Add the 2D engine routes (``run_path`` reads, ``editable`` also refuses a busy run)."""

    def _settings_of(run_dir: Path) -> Settings:
        return rs.settings_of_run(run_dir, settings())

    def _draw_all(run_dir: Path, cfg: Settings, scenes: list[int] | None) -> tuple[list[int], Plan, LayersSummary]:
        """The scenes of the « tout dessiner » button, its plan and its summary. One function for the summary, the
        confirmation and the command line, so that what is shown is exactly what is launched."""
        raw, script = _script(run_dir)
        visuals = run_dir / rs.VISUALS_DIR
        choices = load_choices(visuals).scenes
        in_2d = [
            i
            for i, scene in enumerate(script.scenes)
            if scene.staging is not None and resolved_mode(scene, choices.get(str(i))) == "2d"
        ]
        chosen = in_2d if scenes is None else scenes
        summary = LayersSummary(scenes_2d=[i + 1 for i in in_2d], review=layers_review(run_dir, cfg))
        if not chosen:
            return [], Plan(action="layers"), summary
        plan = plan_layers(run_dir, cfg, chosen)
        generator = LayerGenerator(cfg)
        specs, _, unplayable = generator.specs(raw, set(chosen), visuals)
        found = generator.plan(raw, visuals, set(chosen))
        missing = {c for sp in specs for c in sp.cast if find_cast(visuals, c) is None}
        by_id = {sp.id: sp for sp in specs}

        def numbers(ids: list[str]) -> list[int]:
            return sorted({i + 1 for each in ids for i in by_id[each].scenes})

        blocked = sorted({i + 1 for sp in specs if set(sp.cast) & missing for i in sp.scenes})
        summary.scenes_to_draw = numbers(found.new)
        summary.drawings = len(found.new)
        summary.usd_low, summary.usd_high = plan.usd_low, plan.usd_high
        summary.unplayable = [UnplayableScene(scene=i + 1, why=why) for i, why in sorted(unplayable.items())]
        index_now = LayerGenerator.load_index(visuals)
        summary.refused_scenes = sorted(
            {i + 1 for sp in specs if (e := index_now.layers.get(sp.id)) is not None and e.refused for i in sp.scenes}
        )
        summary.blocked_scenes = blocked
        notes = list(plan.notes)
        if missing:
            names = ", ".join(sorted(missing))
            notes.append(
                f"Scènes {', '.join(str(n) for n in blocked)} : le personnage {names} n'a pas encore son image de "
                "référence, ses dessins ne partiront pas (dessinez d'abord les personnages)."
            )
        if summary.refused_scenes:
            notes.append(
                f"Scènes {', '.join(str(n) for n in summary.refused_scenes)} : un dessin à vérifier vous attend "
                "(« Garder ce dessin quand même », gratuit, ou « Redessiner ») ; ce bouton ne le redemande pas."
            )

        for state, number in zip(scene_states(run_dir, cfg), range(1, len(script.scenes) + 1), strict=False):
            if number in summary.scenes_to_draw and state["image"].status == "validated":
                notes.append(f"Scène {number} : image déjà validée, elle sera à revalider.")
        plan.notes = notes
        summary.notes = notes
        return chosen, plan, summary

    @app.get("/api/runs/{run}/scenes/{index}/engine2d", response_model=Engine2DView)
    def engine_view(run: str, index: int) -> Engine2DView:
        run_dir = run_path(run)
        return build_view(run_dir, _settings_of(run_dir), index)

    @app.post("/api/runs/{run}/scenes/{index}/engine2d/use-composed", response_model=EngineResult)
    def use_composed(run: str, index: int, body: UseComposed) -> Any:
        """Replace the image kept by hand with the composed one. Free, but the user's file is moved: it needs
        ``confirmed``. The old file goes to ``visuals/_remplacées/``, never deleted."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        raw, script = _script(run_dir)
        if not 0 <= index < len(script.scenes):
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {len(script.scenes)}).")
        if not body.confirmed:
            raise HTTPException(
                409,
                f"Confirmation nécessaire : l'image de la scène {index + 1} sera déplacée dans "
                f"visuals/{REPLACED_DIR}/ (rien n'est supprimé).",
            )
        try:
            with run_lock(run_dir, "engine2d"):
                LayerGenerator(cfg).use_composed(raw, run_dir / rs.VISUALS_DIR, index)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return EngineResult(view=build_view(run_dir, cfg, index), job=None)

    @app.put("/api/runs/{run}/scenes/{index}/engine2d", response_model=EngineResult)
    def engine_set(run: str, index: int, body: EngineChoice) -> Any:
        """Change the mode, the plan type or the effects of a scene. Always free (#272): a new plan type only
        saves the choice, the drawings it needs are drawn (paid, confirmed) by « Lancer l'animation 2D »."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        raw, script = _script(run_dir)
        if not 0 <= index < len(script.scenes):
            raise HTTPException(422, f"Scène inconnue : {index + 1} (la vidéo en a {len(script.scenes)}).")
        scene = script.scenes[index]
        if scene.staging is None:
            raise HTTPException(422, "Cette scène n'a pas de mise en scène (script d'avant le moteur 2D).")
        fields = body.model_fields_set
        visuals = run_dir / rs.VISUALS_DIR
        asked: str | None = None
        if "recipe" in fields and body.recipe is not None:
            if body.recipe not in RECIPE_LABELS:
                raise HTTPException(422, f"Plan type inconnu : {body.recipe}")
            found = LayerGenerator(cfg).plan(raw, visuals, {index}, None, {index: body.recipe})
            if index in found.unplayable:
                raise HTTPException(422, found.unplayable[index])
            asked = body.recipe
        if "intensity" in fields and body.intensity is not None and body.intensity not in INTENSITIES:
            raise HTTPException(422, "L'intensité va de 25 à 175 %, par pas de 25.")
        if fields & {"mode", "recipe"} and index in records.active(run_dir):
            raise HTTPException(422, "Cette scène montre une image d'archive : retirez-la d'abord.")
        try:
            with run_lock(run_dir, "engine2d"):
                choices = load_choices(visuals)
                choice = choices.scenes.get(str(index), SceneChoice())
                if "mode" in fields:
                    choice.mode = body.mode
                if "recipe" in fields:
                    automatic = plan_recipes([s.staging for s in script.scenes])[index]
                    choice.recipe = None if asked in (None, automatic) else asked
                if "effects" in fields:
                    choice.effects = None if body.effects is None else normalize(body.effects)
                if "intensity" in fields:
                    choice.intensity = None if body.intensity in (None, 100) else body.intensity
                choices.scenes[str(index)] = choice
                save_choices(visuals, choices)
                if "mode" in fields:
                    _set_selection(run_dir, index, len(script.scenes), body.mode == "clip")
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return EngineResult(view=build_view(run_dir, cfg, index))

    def _scene_drawn(run: str, index: int, placement: BeamPlacement | None) -> EngineResult:
        run_dir = editable(run)
        place_beam(run_dir, index, placement)
        return EngineResult(view=build_view(run_dir, _settings_of(run_dir), index))

    @app.put("/api/runs/{run}/scenes/{index}/engine2d/beam", response_model=EngineResult)
    def beam_set(run: str, index: int, body: BeamPlacement) -> Any:
        """Place the beam of light by hand (#401). Free."""
        return _scene_drawn(run, index, body)

    @app.delete("/api/runs/{run}/scenes/{index}/engine2d/beam", response_model=EngineResult)
    def beam_reset(run: str, index: int) -> Any:
        """Go back to the detection."""
        return _scene_drawn(run, index, None)

    @app.put("/api/runs/{run}/layers/marks", response_model=None)
    def mark_set(run: str, body: MarkMove) -> None:
        move_mark(editable(run), body)

    @app.post("/api/runs/{run}/layers/marks/recalculate", response_model=None)
    def marks_recalculate(run: str, body: LayerRef) -> None:
        run_dir = editable(run)
        recalculate_marks(run_dir, _settings_of(run_dir), body.layer)

    @app.put("/api/runs/{run}/layers/keep", response_model=KeepResponse)
    def layer_keep(run: str, body: LayerRef) -> KeepResponse:
        """Keep a refused drawing as it is (free, no ``confirmed``): the check is an opinion, not a lock (#257)."""
        run_dir = editable(run)
        raw, _ = _script(run_dir)
        visuals = run_dir / rs.VISUALS_DIR
        try:
            with run_lock(run_dir, "layer-keep"):
                done = LayerGenerator(_settings_of(run_dir)).keep(raw, visuals, body.layer)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        view = _layer_view(run_dir, body.layer, LayerGenerator.load_index(visuals).layers)
        return KeepResponse(layer=view, warnings=done.warnings)

    @app.post("/api/runs/{run}/layers/recheck", response_model=RecheckResult)
    def layers_recheck(run: str) -> RecheckResult:
        """Check the refused drawings again with the current rules, on the files already there (free, no call)."""
        run_dir = editable(run)
        raw, _ = _script(run_dir)
        try:
            with run_lock(run_dir, "layers-recheck"):
                return LayerGenerator(_settings_of(run_dir)).recheck(raw, run_dir / rs.VISUALS_DIR)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/runs/{run}/layers/refusals", response_model=RefusalReport)
    def layers_refusals(run: str) -> RefusalReport:
        """The refusals of the run by kind of drawing and by code, with the measured values (free)."""
        return refusal_report(run_path(run) / rs.VISUALS_DIR / LAYERS_DIR)

    @app.get("/api/runs/{run}/layers", response_model=list[LayerView])
    def layers_list(run: str) -> list[LayerView]:
        run_dir = run_path(run)
        visuals = run_dir / rs.VISUALS_DIR
        found = LayerGenerator.load_index(visuals)
        return [_layer_view(run_dir, i, found.layers) for i in sorted(found.layers)]

    @app.post("/api/runs/{run}/layers/draw", response_model=JobView)
    def layers_draw(run: str, body: DrawRequest) -> Any:
        """Draw the missing drawings (paid, 409 with the plan until confirmed), then compose the stills."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        try:
            if body.scenes is None:
                scenes, plan, _ = _draw_all(run_dir, cfg, None)
                if not scenes:
                    raise HTTPException(
                        422,
                        "Aucune scène n'est en moteur 2D : choisissez le mode « Moteur 2D » d'au moins une scène "
                        "(fiche de la scène) avant de dessiner les calques.",
                    )
            else:
                scenes = body.scenes
                plan = plan_layers(run_dir, cfg, scenes)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if plan.paid and not body.confirmed:
            return needs_confirmation(plan)
        args = ["layers", str(run_dir)]
        for i in scenes:
            args += ["--scene", str(i)]
        if body.then_preview:
            args.append("--then-preview")
            return start(args, "Animation 2D", run, run_dir)
        return start(args, "Dessins en calques", run, run_dir)

    @app.get("/api/runs/{run}/layers/summary", response_model=LayersSummary)
    def layers_summary(run: str) -> LayersSummary:
        """What the « Dessiner tous les calques manquants » button would do and cost. Free, no network."""
        run_dir = run_path(run)
        try:
            return _draw_all(run_dir, _settings_of(run_dir), None)[2]
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/runs/{run}/layers/redraw", response_model=JobView)
    def layers_redraw(run: str, body: RedrawRequest) -> Any:
        """Draw again one or more drawings. A drawing used by other scenes
        says so in the plan. Paid: 409 with the plan until confirmed."""
        run_dir = editable(run)
        cfg = _settings_of(run_dir)
        found = LayerGenerator.load_index(run_dir / rs.VISUALS_DIR)
        ids: list[str] = []
        for layer in body.layers:
            if layer not in found.layers:
                raise HTTPException(422, f"Dessin inconnu : {layer}")
            if layer not in ids:
                ids.append(layer)
        scenes = sorted({s for each in ids for s in found.layers[each].scenes})
        try:
            plan = plan_layers(run_dir, cfg, scenes, ids)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        for each in ids:
            others = [s + 1 for s in found.layers[each].scenes]
            if len(others) > 1:
                plan.notes.append(f"{each} est utilisé par les scènes {', '.join(str(n) for n in others)}.")
        if plan.paid and not body.confirmed:
            return needs_confirmation(plan)
        args = ["layers", str(run_dir)]
        for i in scenes:
            args += ["--scene", str(i)]
        for each in ids:
            args += ["--redraw", each]
        return start(args, "Redessiner des calques", run, run_dir)

    @app.put("/api/runs/{run}/layers/image", response_model=LayerView)
    async def layer_drop(run: str, layer: str, request: Request) -> LayerView:
        """Drop an image in place of a drawing (free): it is kept as the user's and its marks are computed again."""
        run_dir = editable(run)
        data = await request.body()
        try:
            editing.image_suffix(data)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        # Late: they load NumPy and OpenCV, only for a drawing that is uploaded.
        import cv2
        import numpy as np

        from ...engines.images.layers.analysis import save_png  # late too, same reason

        decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if decoded is None:
            raise HTTPException(422, "Cette image n'est pas lisible.")
        cfg = _settings_of(run_dir)
        raw, _ = _script(run_dir)
        visuals = run_dir / rs.VISUALS_DIR
        generator = LayerGenerator(cfg)
        specs, _used, _bad = generator.specs(raw, None, visuals)
        by_id = {s.id: s for s in specs}
        if layer not in by_id:
            raise HTTPException(422, f"Dessin inconnu : {layer}")
        layers_dir = visuals / LAYERS_DIR
        try:
            with run_lock(run_dir, "layer-drop"):
                layers_dir.mkdir(parents=True, exist_ok=True)
                save_png(layers_dir / by_id[layer].file, np.asarray(decoded, dtype=np.uint8))
                found = LayerGenerator.load_index(visuals)
                generator._adopt(by_id[layer], layers_dir, found)
                generator._marks_pass(by_id, layers_dir, found)
                LayerGenerator.save_index(visuals, found)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        found = LayerGenerator.load_index(visuals)
        return _layer_view(run_dir, layer, found.layers)
