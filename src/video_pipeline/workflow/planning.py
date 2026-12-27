"""What a command would redo, and what it would cost, before running it (the app's confirmations).

The plan follows the same cache rules as the steps themselves (same keys, same
hand-dropped files kept), without calling any API nor writing any file:

- script: only when missing or regenerated (Claude);
- fact-check: when a text or a claim changed since the last check (Claude + web searches);
- voice: **the whole take** as soon as one scene changes (ElevenLabs reads the script in one take);
- key frames: the characters and scenes whose prompt, model or reference image changed (Gemini);
- clips: only for ``animate``, ``assemble`` and ``regenerate clips`` (MAGI-2).

When the script itself will be rewritten, what follows cannot be known in
advance: the plan then counts everything, as an upper bound, and says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field

from ..core import costs
from ..core import run_state as rs
from ..core.clip_models import get_model
from ..core.config import Settings, with_duration
from ..core.delivery import scene_deliveries
from ..core.diagram_plan import load_plan
from ..core.files import read_json
from ..core.run_files import load_script, scene_image
from ..core.run_state import RunState
from ..core.script_models import MAX_CAST
from ..engines.clips.generator import ClipGenerator
from ..engines.factcheck.fact_checker import FactCheckReport, changed_scenes, script_hash
from ..engines.hook.choice import read_choice
from ..engines.hook.filters import MAX_AUTHOR_CHECKS, MAX_RANKED
from ..engines.images.visuals import CAST_DIR, KeyframeGenerator
from ..engines.sound.ambience import Task
from ..engines.titles.title_engine import read_titles
from ..engines.voice.silent_edits import heard_texts
from ..engines.voice.voice_generator import TAKE, TAKE_DATA, VoiceGenerator, expressive_model, scene_beats
from . import first_image
from .estimates import (
    Estimate,
    estimate_claude,
    estimate_clips,
    estimate_coherence,
    estimate_diagram,
    estimate_first_image,
    estimate_hook,
    estimate_images,
    estimate_review,
    estimate_rewrite,
    estimate_sfx,
    estimate_titles,
    estimate_voice,
)
from .review import load_timeline

Action = Literal["generate", "resume", "regenerate", "animate", "assemble", "layers", "ambience"]
STEPS = ("script", "factcheck", "voice", "visuals", "captions", "clips")

#: What the intonation tags of a new script add to its take (#499).
DELIVERY_CHARACTERS = 300


class PlanItem(BaseModel):
    step: str
    #: What will be redone, in French ("3 images clés : scènes 1, 4, 7").
    label: str
    count: int = 0
    usd_low: float = 0.0
    usd_high: float = 0.0


class PlanScene(BaseModel):
    """What one scene's clip costs: its model, the seconds asked and the price (#161)."""

    scene: int
    model: str
    label: str
    seconds: int
    usd: float


class Plan(BaseModel):
    action: str
    items: list[PlanItem] = Field(default_factory=list)
    #: The clips by scene (model, seconds, cost); the total is the sum of the clip items.
    scenes: list[PlanScene] = Field(default_factory=list)
    usd_low: float = 0.0
    usd_high: float = 0.0
    #: Warnings to show with the confirmation (whole voice take, upper bound…).
    notes: list[str] = Field(default_factory=list)
    #: Low-balance warnings (#125): the known balance of a provider is under the planned cost. Never blocking.
    warnings: list[str] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def paid(self) -> bool:
        return self.usd_high > 0

    def add(self, step: str, label: str, estimate: Estimate | None = None, count: int = 0) -> None:
        low, high = (estimate.usd_low, estimate.usd_high) if estimate else (0.0, 0.0)
        self.items.append(PlanItem(step=step, label=label, count=count, usd_low=round(low, 4), usd_high=round(high, 4)))
        self.usd_low = round(self.usd_low + low, 4)
        self.usd_high = round(self.usd_high + high, 4)


def _scenes_text(indexes: list[int]) -> str:
    return ", ".join(str(i) for i in indexes)


def _no_keyframe_note(raw: dict[str, Any], visuals_dir: Path, force: set[int] | None = None) -> str | None:
    """The note telling which scenes get no key frame because the 2D engine draws them (#271)."""
    try:
        skipped = KeyframeGenerator.skipped(visuals_dir, load_script(raw), force or set())
    except ValueError:
        return None
    if not skipped:
        return None
    numbers = _scenes_text([i + 1 for i in sorted(skipped)])
    noun = "Scène" if len(skipped) == 1 else "Scènes"
    return f"{noun} {numbers} en moteur 2D : pas d'image clé (leur image se dessine avec « Lancer l'animation 2D »)."


def _add_factcheck(plan: Plan, settings: Settings, raw: dict[str, Any], report: Any, full: bool) -> None:
    """The fact-check line: only the scenes changed since the last check are searched again (not when forced)."""
    total = len(raw.get("scenes", [])) or 1
    previous: FactCheckReport | None = None
    if not full and isinstance(report, dict):
        try:
            previous = FactCheckReport.model_validate(report)
        except ValueError:
            previous = None
    count = total if previous is None or not previous.scene_hashes else len(changed_scenes(raw, previous))
    estimate = estimate_claude(settings, "factcheck")
    label = "Vérification des faits (Claude + recherche web)"
    if count < total:
        share = count / total
        estimate = estimate.model_copy(
            update={"usd_low": round(estimate.usd_low * share, 4), "usd_high": round(estimate.usd_high * share, 4)}
        )
        label += f" : {count} scène{'s' if count > 1 else ''} sur {total}"
    plan.add("factcheck", label, estimate, count=count)


def _add_first_image(
    plan: Plan, settings: Settings, run_dir: Path, raw: dict[str, Any], will_draw: bool, explicit: bool = False
) -> None:
    """The call that writes the plan of scene 1 just before it is drawn (#467), when it will happen."""
    if will_draw and first_image.due(run_dir, settings, raw, explicit) == "call":
        plan.add("first_image", "Première image", estimate_first_image(settings))


def _add_review(plan: Plan, settings: Settings) -> None:
    """The reading that follows a written script, when it is switched on."""
    if settings.review.enabled:
        plan.add("review", "Relecture du script (Claude)", estimate_review(settings))


def _add_duration_impact(plan: Plan, settings: Settings) -> None:
    """What a video of this duration costs after the script: scenes, key frames and, if animated, the clips."""

    low, high = settings.project.target_duration_seconds
    min_scenes, max_scenes = settings.project.scene_count
    scenes = round((min_scenes + max_scenes) / 2)
    clip_model = get_model(settings)
    clips = estimate_clips(settings, scenes * 4, clip_model.price_per_second)
    plan.notes.append(
        f"Durée {low}-{high} s : environ {scenes} scènes ({min_scenes} à {max_scenes}), soit "
        f"~{estimate_images(settings, scenes).usd_high:.2f} $ d'images clés."
    )
    plan.notes.append(
        f"Si vous animez toutes les scènes : environ {scenes * 4} s de clips, ~{clips.usd_high:.2f} $ "
        f"(modèle {clip_model.id}, non compris dans le total ci-dessus)."
    )


def _add_style(plan: Plan, settings: Settings) -> None:
    """The style pass that follows the writing of a script (#369)."""
    if settings.project.style_pass:
        plan.add("script", "Passe de style (Claude)", estimate_rewrite(settings))


def plan_new_video(settings: Settings) -> Plan:
    """Cost of ``generate`` (the « Nouvelle vidéo » button): the script only, since stages are validated one by one."""
    plan = Plan(action="generate")
    plan.add("script", "Script (Claude)", estimate_claude(settings, "script"))
    _add_style(plan, settings)
    _add_review(plan, settings)
    plan.notes.append(
        "Les étapes suivantes (vérification, voix, personnages, images) se lancent une à une, après validation."
    )
    return plan


def _plan_whole_run(settings: Settings) -> Plan:
    """Rough cost of a whole run, from the script to the images: used when a new script rewrites everything.

    The script does not exist yet, so the counts are typical values.
    """
    plan = Plan(action="generate")
    scenes = round(sum(settings.project.scene_count) / 2)
    words = round(sum(settings.project.target_duration_seconds) / 2 * settings.project.words_per_second)
    plan.add("script", "Script (Claude)", estimate_claude(settings, "script"))
    _add_style(plan, settings)
    _add_review(plan, settings)
    if settings.factcheck.enabled:
        plan.add(
            "factcheck",
            "Vérification des faits (Claude + recherche web)",
            estimate_claude(settings, "factcheck"),
        )
    characters = words * 6
    if expressive_model(settings.voice.elevenlabs_model):
        characters += DELIVERY_CHARACTERS
    plan.add("voice", f"Voix : environ {characters} caractères", estimate_voice(settings, characters))
    if settings.visuals.first_image:
        plan.add("first_image", "Première image", estimate_first_image(settings))
    images = estimate_images(settings, scenes + MAX_CAST)
    images.usd_low = estimate_images(settings, scenes + 1).usd_low
    plan.add("visuals", f"Images : 1 à {MAX_CAST} personnages et environ {scenes} images de scène", images, scenes)
    plan.notes.append("Estimation : le nombre de scènes et de personnages dépend du script écrit par Claude.")
    plan.notes.append("Les clips animés (payants) ne sont faits qu'après votre validation.")
    return plan


def plan_run(
    run_dir: Path,
    settings: Settings,
    action: Action,
    step: str | None = None,
    scenes: list[int] | None = None,
    clip_model: str | None = None,
    duration: tuple[int, int] | list[int] | None = None,
) -> Plan:
    """What ``action`` (``resume``, ``regenerate STEP --scene…``, ``animate``, ``assemble``) would redo on this run.

    ``clip_model``: the animation model of the clips (the default one when None). ``duration``: the new duration
    of a rewritten script; the plan then shows what a longer or shorter video costs afterwards.
    """
    settings = with_duration(rs.settings_of_run(run_dir, settings), duration)
    if action == "generate":
        return plan_new_video(settings)
    plan = Plan(action=action if action != "regenerate" else f"regenerate {step}")
    force: dict[str, set[int] | None] = {}
    if action == "regenerate":
        if step not in STEPS:
            raise ValueError(f"Étape inconnue : {step}")
        force[step] = set(scenes) if scenes else None

    raw = read_json(run_dir / rs.SCRIPT)
    rewrite = "script" in force or not isinstance(raw, dict)
    if rewrite:
        _add_new_script(plan, settings, action, duration)
        return plan
    assert isinstance(raw, dict)
    texts = [str(scene.get("text", "")) for scene in raw.get("scenes", []) if isinstance(scene, dict)]

    # Fact-check
    if settings.factcheck.enabled:
        report = read_json(run_dir / rs.FACTCHECK)
        stale = not isinstance(report, dict) or report.get("script_hash") != script_hash(raw)
        if "factcheck" in force or stale:
            _add_factcheck(plan, settings, raw, report, full="factcheck" in force)

    voice_changes = _add_voice(plan, settings, run_dir, raw, texts, "voice" in force)
    redrawn = _add_keyframes(plan, settings, run_dir, raw, len(texts), force)

    # Clips (paid): only when the action makes them.
    if (action in ("animate", "assemble") or "clips" in force) and settings.clips.enabled:
        _add_clips(plan, settings, run_dir, raw, len(texts), force, voice_changes, redrawn, clip_model)
    if not plan.items:
        plan.notes.append("Rien de payant à refaire.")
    return plan


def _add_new_script(
    plan: Plan, settings: Settings, action: Action, duration: tuple[int, int] | list[int] | None
) -> None:
    """A script written again: everything after it is redone, at most at this price."""
    plan.add("script", "Nouveau script complet (Claude)", estimate_claude(settings, "script"))
    _add_style(plan, settings)
    rest = _plan_whole_run(settings)
    for item in rest.items[1:]:
        plan.items.append(item)
        plan.usd_low += item.usd_low
        plan.usd_high += item.usd_high
    plan.notes.append("Nouveau script : tout ce qui suit sera refait (montant maximal estimé).")
    if duration is not None:
        _add_duration_impact(plan, settings)
    if action in ("animate", "assemble"):
        plan.notes.append("Les clips seront aussi refaits, après les images.")


def _add_voice(
    plan: Plan, settings: Settings, run_dir: Path, raw: dict[str, Any], texts: list[str], forced: bool
) -> bool:
    """The voice take, when it has to be read again; returns whether the voice changes."""
    # Voice: one take, redone entirely when anything changed.
    voice_changes = forced
    if settings.use_elevenlabs and settings.elevenlabs_api_key:
        generator = VoiceGenerator(settings)
        cached = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA) or {}
        heard = heard_texts(cached, texts)
        deliveries = scene_deliveries(raw.get("scenes", []))
        take = generator.take_text(heard, deliveries)
        if (
            voice_changes
            or not (run_dir / rs.VOICE_DIR / TAKE).exists()
            or not generator.take_matches(cached.get("key"), heard, scene_beats(raw.get("scenes", [])), deliveries)
        ):
            plan.add(
                "voice",
                f"Voix : toute la prise ({len(take)} caractères)",
                estimate_voice(settings, len(take)),
            )
            plan.notes.append("La voix est lue d'une seule prise : modifier une scène refait toute la voix.")
            voice_changes = True
    elif voice_changes or not (run_dir / rs.VOICE).exists():
        plan.add("voice", "Voix de secours edge-tts (gratuite)")
    return voice_changes


def _add_keyframes(
    plan: Plan,
    settings: Settings,
    run_dir: Path,
    raw: dict[str, Any],
    count: int,
    force: dict[str, set[int] | None],
) -> set[int]:
    """The characters and key frames to draw; returns the scenes drawn again."""
    # Key frames
    redrawn: set[int] = set()
    try:
        load_script(raw)
        cast, drawn = KeyframeGenerator(settings).plan(
            raw, run_dir / rs.VISUALS_DIR, set(force["visuals"] or range(count)) if "visuals" in force else None
        )
    except ValueError as e:
        plan.notes.append(str(e))
        cast, drawn = [], []
    else:
        forced = set(force["visuals"] or range(count)) if "visuals" in force else None
        note = _no_keyframe_note(raw, run_dir / rs.VISUALS_DIR, forced)
        if note:
            plan.notes.append(note)
    forced_zero = "visuals" in force and 0 in (force["visuals"] or range(count))
    _add_first_image(plan, settings, run_dir, raw, 0 in drawn, forced_zero)
    if cast or drawn:
        parts = []
        if cast:
            parts.append(f"personnages {', '.join(cast)}")
        if drawn:
            parts.append(f"images des scènes {_scenes_text(drawn)}")
        plan.add(
            "visuals",
            "Images : " + " ; ".join(parts),
            estimate_images(settings, len(cast) + len(drawn)),
            len(drawn),
        )
        redrawn = set(drawn)
    return redrawn


def _add_clips(
    plan: Plan,
    settings: Settings,
    run_dir: Path,
    raw: dict[str, Any],
    count: int,
    force: dict[str, set[int] | None],
    voice_changes: bool,
    redrawn: set[int],
    clip_model: str | None,
) -> None:
    """The clips the action would make, by model."""
    timeline = load_timeline(run_dir)
    durations = [scene.spoken_duration for scene in timeline.scenes] if timeline else []
    if voice_changes or len(durations) != count:
        plan.notes.append("Les durées des clips seront recalculées après la nouvelle voix (estimation).")
    frames = [scene_image(run_dir / rs.VISUALS_DIR, i) for i in range(count)]
    chosen = force.get("clips")
    only = set(chosen) if chosen else None
    selected = ClipGenerator.selection(run_dir / rs.CLIPS_DIR)
    if selected is not None and "clips" not in force:
        if selected:
            plan.notes.append(
                f"Seules les scènes {_scenes_text(sorted(selected))} sont animées (sélection du run) ; "
                "les autres restent des images fixes."
            )
        else:
            plan.notes.append("Aucune scène n'est choisie pour l'animation : toutes restent des images fixes.")
    clip_force = (set(chosen) if chosen else set(range(count))) if "clips" in force else set()
    try:
        clip_model_obj = get_model(settings, clip_model)
        todo = ClipGenerator(settings).plan(
            raw, frames, durations, run_dir / rs.CLIPS_DIR, clip_force, only, redrawn, model=clip_model_obj
        )
    except ValueError as e:
        plan.notes.append(str(e))
        todo = {}
    if todo:
        clip_gen = ClipGenerator(settings)
        index = clip_gen.load_index(run_dir / rs.CLIPS_DIR)
        by_model: dict[str, list[int]] = {}
        models = {}
        for i in sorted(todo):
            model_i = clip_gen.model_for(index, i, clip_model_obj)
            models[model_i.id] = model_i
            by_model.setdefault(model_i.id, []).append(i)
            plan.scenes.append(
                PlanScene(
                    scene=i,
                    model=model_i.id,
                    label=model_i.label,
                    seconds=todo[i],
                    usd=round(todo[i] * model_i.price_per_second, 4),
                )
            )
        for model_id, scenes in by_model.items():
            seconds = sum(todo[i] for i in scenes)
            plan.add(
                "clips",
                f"Clips {models[model_id].label} : scènes {_scenes_text(scenes)} ({seconds} s)",
                estimate_clips(settings, seconds, models[model_id].price_per_second),
                len(scenes),
            )
        plan.notes.append(
            "Une tâche de clip est facturée dès sa création ; si vous arrêtez le suivi, elle continue chez le "
            "fournisseur et sera reprise sans être payée deux fois."
        )


def plan_ambience(settings: Settings, tasks: list[Task]) -> Plan:
    """What generating these background sounds would pay (#276): the translation and ElevenLabs, by scene."""
    plan = Plan(action="ambience")
    model = settings.assembler.ambience.translate_model
    translation = costs.claude_usd(settings, model, {"input_tokens": 200, "output_tokens": 30})
    for task in tasks:
        usd = (translation if task.translate else 0.0) + (
            estimate_sfx(settings, task.seconds).usd_high if task.generate else 0.0
        )
        if usd > 0:
            estimate = Estimate(usd_low=usd, usd_high=usd, detail="")
            plan.add("sfx", f"Bruitage de la scène {task.scene + 1} ({task.seconds:g} s)", estimate, 1)
    return plan


def plan_layers(
    run_dir: Path,
    settings: Settings,
    scenes: list[int] | None = None,
    redraw: list[str] | None = None,
    override: dict[int, str] | None = None,
) -> Plan:
    """What ``video-gen layers`` would draw (layered drawings of the 2D engine) and its cost, calling nothing.

    One call per drawing (#275), so the cost is exact.
    """
    # Late: it loads NumPy and OpenCV.
    from ..engines.images.layers.generator import LayerGenerator

    settings = rs.settings_of_run(run_dir, settings)
    raw = read_json(run_dir / rs.SCRIPT)
    plan = Plan(action="layers")
    if not isinstance(raw, dict):
        raise ValueError("Pas de script dans cette vidéo : écrivez-le d'abord.")
    found = LayerGenerator(settings).plan(
        raw, run_dir / rs.VISUALS_DIR, set(scenes) if scenes else None, set(redraw) if redraw else None, override
    )
    zero = [name for name in found.new if name.endswith(":0")]
    _add_first_image(plan, settings, run_dir, raw, bool(zero), any(n.endswith(":0") for n in redraw or []))
    low = estimate_images(settings, len(found.new))
    high = estimate_images(settings, len(found.new) + found.extra)
    plan.add(
        "layers",
        found.label(),
        Estimate(usd_low=low.usd_low, usd_high=high.usd_high, detail=low.detail),
        len(found.new),
    )
    plan.notes.extend(f"Scène {i + 1} : {why}" for i, why in sorted(found.unplayable.items()))
    return plan


def plan_redraw(run_dir: Path, settings: Settings, raw: dict[str, Any]) -> Plan:
    """The images already there that the script ``raw`` (not saved yet) would have drawn again, and their cost."""
    plan = Plan(action="redraw")
    visuals = run_dir / rs.VISUALS_DIR
    try:
        cast, drawn = KeyframeGenerator(settings).plan(raw, visuals)
    except ValueError:
        return plan
    cast = [cid for cid in cast if any((visuals / CAST_DIR).glob(f"{cid}.*"))]
    drawn = [i for i in drawn if scene_image(visuals, i) is not None]
    if cast:
        plan.add("visuals", f"Personnages : {', '.join(cast)}", estimate_images(settings, len(cast)), len(cast))
    if drawn:
        label = f"Images des scènes {_scenes_text([i + 1 for i in drawn])}"
        plan.add("visuals", label, estimate_images(settings, len(drawn)), len(drawn))
    return plan


def plan_scene_check(run_dir: Path, settings: Settings, scene: int) -> Plan:
    """What checking one scene again would cost, asked on purpose (the person's own hook, #465)."""
    plan = Plan(action="resume")
    raw, report = read_json(run_dir / rs.SCRIPT), read_json(run_dir / rs.FACTCHECK)
    if settings.factcheck.enabled and isinstance(raw, dict) and isinstance(report, dict):
        kept = {k: v for k, v in (report.get("scene_hashes") or {}).items() if k != str(scene)}
        others = [s for i, s in enumerate(raw.get("scenes", [])) if i != scene]
        if len(kept) >= len(others):
            _add_factcheck(plan, settings, raw, {**report, "scene_hashes": kept}, full=False)
    return plan


def plan_auto(run_dir: Path, settings: Settings) -> Plan:
    """What an all-in-one run (#527) would still cost on this video, calling nothing. The high bound holds the two
    rewrites a false claim may need.
    """
    settings = rs.settings_of_run(run_dir, settings)
    raw = read_json(run_dir / rs.SCRIPT)
    written = isinstance(raw, dict)
    plan = Plan(action="auto")
    _add_items(plan, plan_run(run_dir, settings, "resume") if written else _plan_whole_run(settings))
    state = RunState.load(run_dir)
    scenes = len(raw["scenes"]) if written else _typical_scenes(settings)
    if "hook" not in state.validations and read_choice(run_dir) is None:
        _add_hook(plan, settings)
    if written:
        _add_items(plan, plan_layers(run_dir, settings))
    else:
        _add_possible_layers(plan, settings, scenes)
    if load_plan(run_dir).scenes == {}:
        plan.add("diagram", "Schéma animé (Claude)", estimate_diagram(settings, scenes, scenes))
    if not read_titles(run_dir).searches:
        plan.add("titles", "Titres (Claude)", estimate_titles(settings))
    if "factcheck" not in state.validations:
        _add_corrections(plan, settings)
    plan.notes = list(AUTO_NOTES)
    return plan


def plan_new_auto(settings: Settings) -> Plan:
    """:func:`plan_auto` for a video that does not exist yet: typical counts."""
    plan = Plan(action="auto")
    scenes = _typical_scenes(settings)
    _add_items(plan, _plan_whole_run(settings))
    _add_hook(plan, settings)
    _add_possible_layers(plan, settings, scenes)
    plan.add("diagram", "Schéma animé (Claude)", estimate_diagram(settings, scenes, scenes))
    plan.add("titles", "Titres (Claude)", estimate_titles(settings))
    _add_corrections(plan, settings)
    plan.notes = list(AUTO_NOTES)
    return plan


#: What the one confirmation of an all-in-one run says (#528).
AUTO_NOTES = (
    "Aucun arrêt pour relire. Si une étape est ratée, les suivantes seront peut-être à refaire, et à repayer.",
    "Aucun clip animé. Rien n'est publié.",
    "Gardez le Mac ouvert et branché.",
)


def _typical_scenes(settings: Settings) -> int:
    return round(sum(settings.project.scene_count) / 2)


def _add_items(plan: Plan, other: Plan) -> None:
    for item in other.items:
        estimate = Estimate(usd_low=item.usd_low, usd_high=item.usd_high, detail="")
        plan.add(item.step, item.label, estimate, item.count)


def _add_hook(plan: Plan, settings: Settings) -> None:
    if settings.hook.enabled:
        hook = estimate_hook(settings, author_checks=MAX_AUTHOR_CHECKS, ranked=MAX_RANKED)
        plan.add("hook", "Recherche d'accroche (Claude)", hook)


def _add_possible_layers(plan: Plan, settings: Settings, scenes: int) -> None:
    high = estimate_images(settings, scenes).usd_high
    plan.add("layers", "Dessins 2D (selon le script)", Estimate(usd_low=0, usd_high=high, detail=""))


def _add_corrections(plan: Plan, settings: Settings) -> None:
    if settings.factcheck.enabled:
        one = estimate_rewrite(settings).usd_high + estimate_coherence(settings).usd_high
        high = 2 * one + estimate_claude(settings, "factcheck").usd_high
        plan.add("corrections", "Corrections de faits, si besoin", Estimate(usd_low=0, usd_high=high, detail=""))


def plan_stage(run_dir: Path, settings: Settings, stage: str, clip_model: str | None = None) -> Plan:
    """What making ``stage`` would cost, for the « Valider et continuer » confirmation.

    Only the stage's own work is counted: the earlier stages are validated, so they have nothing left to do.
    ``publish`` and ``assemble`` are free.
    """
    plan = Plan(action=f"stage {stage}")
    if stage == "clips":
        animate = plan_run(run_dir, settings, "animate", clip_model=clip_model)
        for item in animate.items:
            if item.step == "clips":
                plan.items.append(item)
                plan.usd_low = round(plan.usd_low + item.usd_low, 4)
                plan.usd_high = round(plan.usd_high + item.usd_high, 4)
        plan.notes.extend(note for note in animate.notes if "clip" in note.lower() or "scène" in note.lower())
        return plan
    if stage == "hook":
        if settings.hook.enabled:
            plan.add(
                "hook",
                "Recherche d'accroche (Claude)",
                estimate_hook(settings, author_checks=MAX_AUTHOR_CHECKS, ranked=MAX_RANKED),
            )
        return plan
    if stage in ("factcheck", "voice"):
        resume = plan_run(run_dir, settings, "resume")
        for item in resume.items:
            if item.step == stage:
                plan.items.append(item)
                plan.usd_low = round(plan.usd_low + item.usd_low, 4)
                plan.usd_high = round(plan.usd_high + item.usd_high, 4)
        plan.notes.extend(note for note in resume.notes if "voix" in note.lower() or "prise" in note.lower())
        return plan
    if stage in ("cast", "keyframes"):
        raw = read_json(run_dir / rs.SCRIPT)
        if not isinstance(raw, dict):
            return plan
        cast, drawn = KeyframeGenerator(settings).plan(raw, run_dir / rs.VISUALS_DIR)
        if stage == "keyframes":
            note = _no_keyframe_note(raw, run_dir / rs.VISUALS_DIR)
            if note:
                plan.notes.append(note)
        if stage == "cast" and cast:
            plan.add("visuals", f"Personnages : {', '.join(cast)}", estimate_images(settings, len(cast)), len(cast))
        if stage == "keyframes":
            _add_first_image(plan, settings, run_dir, raw, 0 in drawn)
        if stage == "keyframes" and drawn:
            plan.add(
                "visuals",
                f"Images des scènes {_scenes_text(drawn)}",
                estimate_images(settings, len(drawn)),
                len(drawn),
            )
        return plan
    if stage == "script":
        plan.add("script", "Script (Claude)", estimate_claude(settings, "script"))
        _add_style(plan, settings)
        _add_review(plan, settings)
    return plan
