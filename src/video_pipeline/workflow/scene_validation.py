"""Validation scene by scene (#160): the state of the image, the animation and the montage of every scene.

Like :mod:`validation`, no API is called here. Each part of a scene has a **fingerprint** (its own file
and what it was made from) and a validation stores it with the fingerprints of the parts it depends on.
A part is ``stale`` only when one of them differs, or when the cache rules of the engine would redo it.

* ``image``: waits for the characters (stage ``cast``) to be validated; fingerprint = the hash of the key
  frame file (generated or dropped by hand: a hand-dropped file is its own fingerprint).
* ``animation``: waits for the scene's image and for the voice; fingerprint = the clip file and the whole
  seconds asked to the model (``clip_length``), so a voice that moves a scene by a few milliseconds does not
  invalidate a clip. A scene outside the selection is ``skipped``.
* ``montage``: waits for the image and the animation (or its ``skipped``); fingerprint = image, clip, flash,
  beat change and the duration in frames of the scene.

The global stages ``keyframes`` and ``clips`` stay in :data:`run_state.STAGES`; when a run has scene
validations they are derived from them (see :func:`validation.stage_states`).
"""

from __future__ import annotations

import contextlib
import copy
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..core import costs
from ..core import run_state as rs
from ..core.assembly_options import AssemblyOptions
from ..core.clip_models import get_model
from ..core.config import Settings
from ..core.hashing import sha256_file, sha256_json
from ..core.run_state import RunState, Validation
from ..core.scene2d_choices import load_choices, resolved_mode
from ..engines.clips.generator import ClipGenerator, ClipsIndex, clip_file
from ..engines.images.visuals import KeyframeGenerator, load_script, scene_image
from ..engines.images.visuals.prompts import motion_prompt
from ..engines.sound.ambience import used

PARTS = ("image", "animation", "montage")
PartStatus = Literal["locked", "ready", "running", "failed", "to_validate", "validated", "stale", "skipped"]

LABELS = {"image": "Image", "animation": "Animation", "montage": "Montage"}
#: Parts a part waits for (in the same scene).
UPSTREAM = {"image": (), "animation": ("image",), "montage": ("image", "animation")}


class ScenePartState(BaseModel):
    part: str
    status: PartStatus
    validated_at: str | None = None
    #: Why a validated part must be checked again (French), when ``status`` is ``stale``.
    stale_reason: str | None = None
    error: str | None = None


def _digest(*parts: object) -> str:
    return sha256_json(parts, ensure_ascii=False, sort_keys=True, default=str)


class _Facts(BaseModel):
    """What the run says about the scenes, read once for all of them."""

    model_config = {"arbitrary_types_allowed": True}

    count: int = 0
    selected: set[int] = set()
    clips_enabled: bool = True
    durations: dict[int, float] = {}
    images: dict[int, str | None] = {}
    clip_files: dict[int, str | None] = {}
    image_redo: set[int] = set()
    clip_redo: set[int] = set()
    flash: set[int] = set()
    transitions: set[int] = set()
    #: Cuts between two beats. The removed automatic whoosh (#285) was in the montage fingerprint: its value is kept
    #: there, so that a scene validated before stays validated.
    beat_cuts: set[int] = set()
    #: Hash of the background sound used in a scene (#276); a scene without sound is absent.
    sounds: dict[int, str] = {}
    fps: int = 30
    #: Model and seconds chosen for a scene (#161).
    scene_models: dict[str, str] = {}
    scene_durations: dict[str, int] = {}
    #: The 2D engine choices of a scene (mode, plan type), in their stored form (#181).
    engine: dict[int, str] = {}
    #: Scenes the 2D engine draws (no key frame, #271): « made » without an image file.
    two_d: set[int] = set()


def _cache_redo(run_dir: Path, settings: Settings, raw: dict[str, Any], index: Any) -> tuple[set[int], set[int]]:
    """Scenes the cache rules of the engine would redo now (key frame, clip), without any network call."""
    image_redo: set[int] = set()
    clip_redo: set[int] = set()
    visuals = run_dir / rs.VISUALS_DIR
    try:
        script = load_script(raw)
        _cast, drawn = KeyframeGenerator(settings).plan(raw, visuals, None)
        image_redo = set(drawn)
        if index is not None:
            for i, scene in enumerate(script.scenes):
                entry = index.scenes.get(str(i))
                frame = scene_image(visuals, i)
                if entry is None or entry.status == "manual" or frame is None or not entry.base:
                    continue
                prompt = motion_prompt(script, scene, settings.clips.motion_style)
                if entry.base != ClipGenerator._base(prompt, frame):
                    clip_redo.add(i)
    except (ValueError, OSError):
        pass
    return image_redo, clip_redo


def _two_d_scenes(scenes: list[Any], choices: Any) -> set[int]:
    """The scenes whose mode is « 2d » (the single rule of ``scene2d_choices.resolved_mode``)."""
    found: set[int] = set()
    for i, raw in enumerate(scenes):
        if resolved_mode(raw, choices.scenes.get(str(i))) == "2d":
            found.add(i)
    return found


def _facts(run_dir: Path, settings: Settings) -> _Facts:
    try:
        raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _Facts()
    scenes = raw.get("scenes") if isinstance(raw, dict) else None
    if not isinstance(scenes, list):
        return _Facts()
    count = len(scenes)
    facts = _Facts(count=count, clips_enabled=settings.clips.enabled, fps=settings.assembler.fps)
    index = ClipGenerator.load_index(run_dir / rs.CLIPS_DIR) if (run_dir / rs.CLIPS_DIR).is_dir() else None
    selected = None if index is None else index.selected
    if index is not None:
        facts.scene_models, facts.scene_durations = dict(index.scene_models), dict(index.scene_durations)
    facts.selected = set(range(count)) if selected is None else {i for i in selected if 0 <= i < count}
    try:
        timeline = json.loads((run_dir / rs.TIMELINE).read_text(encoding="utf-8"))
        for i, timing in enumerate(timeline.get("scenes") or []):
            facts.durations[int(timing.get("index", i))] = float(timing.get("duration") or 0.0)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    visuals = run_dir / rs.VISUALS_DIR
    for i in range(count):
        frame = scene_image(visuals, i)
        facts.images[i] = sha256_file(frame) if frame is not None else None
        found = clip_file(run_dir / rs.CLIPS_DIR, i)
        facts.clip_files[i] = sha256_file(found) if found is not None else None
    for key, choice in load_choices(visuals).scenes.items():
        if key.isdigit():
            facts.engine[int(key)] = choice.model_dump_json()
    facts.two_d = _two_d_scenes(scenes, load_choices(visuals))
    facts.image_redo, facts.clip_redo = _cache_redo(run_dir, settings, raw, index)
    options = AssemblyOptions.load(run_dir)
    facts.flash = set(options.flash_scenes)
    facts.transitions = set(options.transition_scenes or [])
    beats = [s.get("beat") if isinstance(s, dict) else None for s in scenes]
    facts.beat_cuts = {i for i in range(1, count) if not beats[i - 1] or not beats[i] or beats[i - 1] != beats[i]}
    facts.sounds = {scene: entry.sha256 for scene, (_path, entry) in used(run_dir).items()}
    return facts


def _length(facts: _Facts, settings: Settings, i: int) -> int | None:
    """Whole seconds asked to the model for scene ``i`` (its own model and duration when it has them)."""
    try:
        generator = ClipGenerator(settings)
        stored = ClipsIndex(scene_models=facts.scene_models, scene_durations=facts.scene_durations)
        model = generator.model_for(stored, i, get_model(settings))
        return generator.length_for(stored, i, facts.durations.get(i, 0.0), model)
    except ValueError:
        return None


def _fingerprints(facts: _Facts, settings: Settings, i: int) -> dict[str, str | None]:
    image = facts.images.get(i) or ("2d" if i in facts.two_d else None)
    engine = facts.engine.get(i)
    # An old run, or a scene that follows the engine, keeps the fingerprint it always had.
    image_fp = (_digest("image", image, engine) if engine else _digest("image", image)) if image else None
    animated = facts.clips_enabled and i in facts.selected
    clip = facts.clip_files.get(i)
    animation_fp = _digest("animation", clip, _length(facts, settings, i)) if animated and clip else None
    montage_fp = None
    if image and (not animated or clip):
        frames = round(facts.durations.get(i, 0.0) * facts.fps)
        parts: list[object] = [image, clip if animated and clip else None, i in facts.flash, i in facts.beat_cuts]
        # Added only for a scene that has a sound, so that a validated scene without one stays validated.
        sound = [facts.sounds[i]] if i in facts.sounds else []
        # Added only for a scene that has a slide, which also shows the image before (#306).
        slide = ["slide", facts.images.get(i - 1)] if i in facts.transitions else []
        montage_fp = _digest("montage", *parts, frames, *sound, *slide)
    return {"image": image_fp, "animation": animation_fp, "montage": montage_fp}


def scene_states(run_dir: Path, settings: Settings, running: str | None = None) -> list[dict[str, ScenePartState]]:
    """State of the three parts of every scene, in scene order (empty without a readable script)."""
    facts = _facts(run_dir, settings)
    if not facts.count:
        return []
    state = RunState.load(run_dir)
    stage_ok = _stages_validated(state)
    result: list[dict[str, ScenePartState]] = []
    for i in range(facts.count):
        fps = _fingerprints(facts, settings, i)
        skipped = not (facts.clips_enabled and i in facts.selected)
        recorded = state.scene_validations.get(str(i), {})
        views: dict[str, ScenePartState] = {}
        for part in PARTS:
            view = ScenePartState(part=part, status="ready")
            validation = recorded.get(part)
            if part == "animation" and skipped:
                view.status = "skipped"
                views[part] = view
                continue
            upstream_ok = all(views[up].status in ("validated", "skipped") for up in UPSTREAM[part])
            gate = {"image": "cast" in stage_ok, "animation": "voice" in stage_ok, "montage": True}[part]
            fp = fps[part]
            if fp is None:
                running_stage = {"image": "keyframes", "animation": "clips", "montage": "assemble"}[part]
                if running == running_stage:
                    view.status = "running"
                else:
                    view.status = "ready" if upstream_ok and gate else "locked"
            elif validation is None:
                view.status = "to_validate" if upstream_ok and gate else "locked"
            else:
                reason = _stale_reason(part, validation, fp, fps, facts, i)
                if reason:
                    view.status, view.stale_reason = "stale", reason
                else:
                    view.status = "validated"
                view.validated_at = validation.at
            views[part] = view
        result.append(views)
    return result


def _stages_validated(state: RunState) -> set[str]:
    return set(state.validations)


def _stale_reason(
    part: str, validation: Validation, fp: str, fps: dict[str, str | None], facts: _Facts, i: int
) -> str | None:
    if part == "image" and i in facts.image_redo:
        return "le texte, le plan ou un personnage a changé : image à refaire"
    if part == "animation" and i in facts.clip_redo:
        return "l'image ou le mouvement a changé : animation à refaire"
    if fp != validation.fingerprint:
        return f"{LABELS[part]} modifié depuis la validation"
    for up in UPSTREAM[part]:
        if up in validation.inputs and fps.get(up) != validation.inputs[up] and fps.get(up) is not None:
            return f"{LABELS[up]} a changé depuis la validation de cette partie"
    return None


def validate_part(run_dir: Path, settings: Settings, index: int, part: str) -> list[dict[str, ScenePartState]]:
    """Validate one part of one scene (free).

    Raises:
        ValueError: with a French message when the scene or the part is unknown, the part is not made yet, or
            an upstream part is not validated.
    """
    if part not in PARTS:
        raise ValueError(f"Partie inconnue : {part} (image, animation ou montage).")
    states = scene_states(run_dir, settings)
    if not 0 <= index < len(states):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(states)}).")
    mine = states[index]
    for up in UPSTREAM[part]:
        if mine[up].status not in ("validated", "skipped"):
            raise ValueError(f"Validez d'abord « {LABELS[up]} » de la scène {index + 1}.")
    view = mine[part]
    if view.status == "skipped":
        raise ValueError(f"La scène {index + 1} n'est pas animée : il n'y a rien à valider.")
    needed = {"image": ("cast", "Personnages"), "animation": ("voice", "Voix")}.get(part)
    if needed and needed[0] not in RunState.load(run_dir).validations:
        raise ValueError(f"Validez d'abord « {needed[1]} » : la scène {index + 1} en dépend.")
    if view.status in ("ready", "locked"):
        raise ValueError(f"« {LABELS[part]} » de la scène {index + 1} n'est pas encore fait(e) : lancez-le d'abord.")
    if view.status == "running":
        raise ValueError(f"« {LABELS[part]} » de la scène {index + 1} est en cours : attendez la fin de la tâche.")
    facts = _facts(run_dir, settings)
    fps = _fingerprints(facts, settings, index)
    run = RunState.load(run_dir)
    run.scene_validations.setdefault(str(index), {})[part] = Validation(
        fingerprint=fps[part] or "", inputs={up: fps[up] or "" for up in UPSTREAM[part]}
    )
    run.save(run_dir)
    states = scene_states(run_dir, settings)
    _validate_global_stage(run_dir, settings, states, part)
    return states


def scene_done(views: dict[str, ScenePartState]) -> bool:
    """True when every part of a scene that applies is validated."""
    return all(view.status in ("validated", "skipped") for view in views.values())


def next_scene_to_validate(states: list[dict[str, ScenePartState]], index: int) -> int | None:
    """The scene to open once ``index`` is validated: the first not done after it, else the first left, else None."""
    pending = [i for i, views in enumerate(states) if i != index and not scene_done(views)]
    return next((i for i in pending if i > index), pending[0] if pending else None)


def validate_scene(run_dir: Path, settings: Settings, index: int) -> tuple[list[dict[str, ScenePartState]], int | None]:
    """Validate every part of one scene in one gesture (free): image, animation (unless skipped), montage.

    All or nothing: when a part is not made yet (missing image, a clip chosen but absent), nothing is written.
    A part already validated is left as it is, so a second call changes nothing.

    Returns:
        The states of every scene and the next scene to validate (see ``next_scene_to_validate``).

    Raises:
        ValueError: with a French message when the scene is unknown or a part cannot be validated.
    """
    states = scene_states(run_dir, settings)
    if not 0 <= index < len(states):
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {len(states)}).")
    number = index + 1
    facts = _facts(run_dir, settings)
    fps = _fingerprints(facts, settings, index)
    mine = states[index]
    if mine["image"].status == "running" or mine["animation"].status == "running":
        raise ValueError(f"Une tâche travaille sur la scène {number} : attendez sa fin.")
    if fps["image"] is None:
        raise ValueError(f"L'image de la scène {number} n'est pas encore faite : dessinez-la d'abord.")
    if mine["animation"].status != "skipped" and fps["animation"] is None:
        raise ValueError(
            f"Un clip est choisi pour la scène {number} mais il n'existe pas : lancez-le, "
            "ou retirez la scène de la liste des scènes à animer."
        )
    if fps["montage"] is None:
        raise ValueError(f"Le montage de la scène {number} n'est pas encore prêt.")
    run = RunState.load(run_dir)
    before_scenes = copy.deepcopy(run.scene_validations)
    before_stages = copy.deepcopy(run.validations)
    try:
        for part in PARTS:
            current = scene_states(run_dir, settings)[index][part]
            if current.status in ("validated", "skipped"):
                continue
            validate_part(run_dir, settings, index, part)
    except ValueError:
        # Nothing stays half done: the scene and the global stages go back to what they were.
        run = RunState.load(run_dir)
        run.scene_validations = before_scenes
        run.validations = before_stages
        run.save(run_dir)
        raise
    states = scene_states(run_dir, settings)
    return states, next_scene_to_validate(states, index)


#: The global stage each part completes.
GLOBAL_STAGE = {"image": "keyframes", "animation": "clips", "montage": "assemble"}


def _validate_global_stage(
    run_dir: Path, settings: Settings, states: list[dict[str, ScenePartState]], part: str
) -> None:
    """The last scene validated validates the global stage, by the same path as the stage's own button."""
    from .validation import validate_stage

    concerned = [views[part].status for views in states if views[part].status != "skipped"]
    if not concerned or any(status != "validated" for status in concerned):
        return
    # An earlier stage not validated, or the stage not made: the scenes stay validated, nothing more.
    with contextlib.suppress(ValueError):
        validate_stage(run_dir, settings, GLOBAL_STAGE[part])


def reopen_part(run_dir: Path, settings: Settings, index: int, part: str) -> list[dict[str, ScenePartState]]:
    """Forget the validation of one part (free). Nothing else changes: files and the other parts stay as they are."""
    if part not in PARTS:
        raise ValueError(f"Partie inconnue : {part} (image, animation ou montage).")
    run = RunState.load(run_dir)
    count = len(scene_states(run_dir, settings))
    if not 0 <= index < count:
        raise ValueError(f"Scène inconnue : {index + 1} (la vidéo en a {count}).")
    changed = run.scene_validations.get(str(index), {}).pop(part, None) is not None
    # Reopening takes the forced mark away: the global stage follows its scenes again (#352).
    stage = run.validations.get(GLOBAL_STAGE[part])
    if stage is not None and stage.forced:
        stage.forced, changed = False, True
    if part == "montage" and run.forced_unlock is not None:
        run.forced_unlock, changed = None, True
    if changed:
        run.save(run_dir)
    return scene_states(run_dir, settings)


def derived_stage_status(states: list[dict[str, ScenePartState]], stage: str) -> tuple[str, str | None] | None:
    """What the scenes say about ``keyframes``, ``clips`` or ``assemble``: ``(status, reason)`` or None.

    None means « the scenes do not say anything » (no scene validated at all, or nothing to ask of them).
    """
    part = {"keyframes": "image", "clips": "animation", "assemble": "montage"}[stage]
    parts = [(i, views[part]) for i, views in enumerate(states) if views[part].status != "skipped"]
    if not parts:
        return ("validated", None) if stage == "clips" else None
    for i, view in parts:
        if view.status == "stale":
            return "stale", f"scène {i + 1} : {view.stale_reason}"
    if all(view.status == "validated" for _, view in parts):
        return "validated", None
    return "to_validate", None


def costs_by_scene(run_dir: Path) -> dict[int, dict[str, float]]:
    """Billed cost of each scene by step, from ``costs.jsonl`` (a failed but billed clip task counts)."""
    result: dict[int, dict[str, float]] = {}
    for entry in costs.load_entries(run_dir / costs.COSTS):
        if isinstance(entry.scene, int) and not isinstance(entry.scene, bool):
            steps = result.setdefault(entry.scene, {})
            steps[entry.step or "autre"] = round(steps.get(entry.step or "autre", 0.0) + entry.usd, 6)
    return result
