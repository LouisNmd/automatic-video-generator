"""What the 2D panel of a scene shows, computed without any network."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from ..core import run_files
from ..core import run_state as rs
from ..core.beam_place import load_placement
from ..core.config import Settings
from ..core.drawings import (
    CONFIDENCE_THRESHOLD,
    LayerEntry,
    LayersIndex,
    layer_name,
    load_marks,
)
from ..core.hashing import sha256_file
from ..core.run_files import load_script
from ..core.scene2d_choices import SceneChoice, load_choices, resolved_mode
from ..core.script_models import Script
from ..core.staging import RECIPE_LABELS, plan_recipes, reason
from ..engines.images.layers.generator import LAYERS_DIR, LayerGenerator, find_cast
from ..engines.montage.preview_state import PreviewState
from ..engines.motion2d.scene2d_effects import EFFECTS, BeamShape, read_seen
from ..workflow.engine2d_actions import ZONE_NAMES, drawing_of_scene
from ..workflow.planning import Plan, plan_layers
from ..workflow.scene_validation import scene_states
from .layers_review import ReviewItem, layers_review

NO_ZONE_NOTICE = (
    "Aucune zone protégée : pour ne déformer aucun personnage, l'eau, le feuillage, les oiseaux et la fumée restent "
    "immobiles. Cliquez sur chaque personnage dans le dessin pour le protéger."
)


#: What the user is asked to click, in French, by mark name (« Clique sur … »).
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


def read_scene_script(run_dir: Path) -> tuple[dict[str, Any], Script]:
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
        return {member.id: member.name for member in read_scene_script(run_dir)[1].cast}
    except HTTPException:
        return {}


def _missing_view(layer_id: str, kind: str, scene: int) -> LayerView:
    """A drawing not made yet: « à dessiner »."""
    return LayerView(
        id=layer_id, name=layer_name(layer_id, kind, [scene], {}), kind=kind, status="missing", scenes=[scene]
    )


def layer_view(run_dir: Path, layer_id: str, entries: dict[str, LayerEntry]) -> LayerView:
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
    found = drawing_of_scene(visuals, index, layers_index)
    if found is not None:
        layer_id, entry = found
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
    raw, script = read_scene_script(run_dir)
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
        layer_view(run_dir, i, entries) if i in entries else _missing_view(i, missing.get(i, i.split(":")[0]), index)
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


def draw_all(run_dir: Path, cfg: Settings, scenes: list[int] | None) -> tuple[list[int], Plan, LayersSummary]:
    """The scenes of the « tout dessiner » button, its plan and its summary. One function for the summary, the
    confirmation and the command line, so that what is shown is exactly what is launched."""
    raw, script = read_scene_script(run_dir)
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
