"""Human validation, one stage at a time: what is done, what is validated, what must be checked again.

The stages are the ones the person looks at (:data:`run_state.STAGES`): script, fact-check, voice,
mood (time, place and palette), characters, key frames, animation, assembly, publication. Each stage is validated
by the person, and validating a stage is what allows the next one to run.

No API is called here. A stage has a **fingerprint** (a hash of its own files: script, take key,
character images…), and a validation records the fingerprint of the stage and of the stages it
depends on. A validated stage is ``stale`` (« à revalider ») only when one of these changed since the
validation, or when the cache rules of the engine would redo it (a changed text, a changed shot…).
Reopening a stage, reading it, or validating it again without any change moves nothing: the
fingerprints are the same.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.config import Settings
from ..core.delivery import scene_deliveries
from ..core.files import read_json
from ..core.run_state import STAGES, RunState, Validation
from ..engines.factcheck.fact_checker import changed_scenes, script_hash
from ..engines.hook.choice import read_choice, reverification
from ..engines.images.visuals import KeyframeGenerator
from ..engines.voice.silent_edits import heard_texts
from ..engines.voice.voice_generator import TAKE_DATA, VoiceGenerator, scene_beats
from .fingerprints import (
    factcheck_report,
    fingerprint,
    is_hook_skipped,
    is_mood_skipped,
    raw_script,
)
from .readiness import Readiness, readiness

StageStatus = Literal["locked", "ready", "running", "failed", "to_validate", "validated", "stale", "skipped"]

#: Stages the person validates (publication is confirmed on its own).
VALIDATABLE = tuple(stage for stage in STAGES if stage != "publish")

LABELS: dict[str, str] = {
    "script": "Script",
    "factcheck": "Vérification",
    "hook": "Accroche",
    "voice": "Voix",
    "mood": "Ambiance",
    "cast": "Personnages",
    "keyframes": "Images clés",
    "clips": "Animation",
    "assemble": "Assemblage",
    "publish": "Publication",
}


def screen_label(stage: str) -> str:
    """The name of a stage in the app, where both image stages are « Scènes » (#372)."""
    return "Scènes" if stage in ("keyframes", "clips") else LABELS[stage]


def for_screen(text: str) -> str:
    """The app shows one « Scènes » step where the engine has two stages (#372): its messages name that one."""
    text = re.sub(r"« (?:Images clés|Animation) »(?! de la scène)", "« Scènes »", text)
    text = re.sub(r"^(?:Images clés|Animation) (?:modifiée?|a changé) depuis", "Les scènes ont changé depuis", text)
    return text


#: Stages whose output depends on another stage's output: the dependency's fingerprint is recorded at
#: validation, and a change makes the stage stale. The script itself is not a dependency: its title or
#: hashtags do not change any image, voice or clip; what changes them is caught by the cache rules.
DEPENDS: dict[str, tuple[str, ...]] = {
    "keyframes": ("cast",),
    "clips": ("voice", "keyframes"),
    "assemble": ("voice", "keyframes", "clips"),
}

#: Engine steps (``manifest.json``) behind each stage, to report a failure.
ENGINE_STEPS: dict[str, tuple[str, ...]] = {
    "script": ("script",),
    "factcheck": ("factcheck",),
    "hook": ("hook",),
    "voice": ("voice", "captions"),
    "cast": ("visuals",),
    "keyframes": ("visuals",),
    "clips": ("clips",),
    "assemble": ("assemble",),
}

#: Stage → the job that makes it: ``resume --until`` for the assets, then the paid or final commands.
UNTIL_STAGES = ("script", "factcheck", "voice", "cast", "keyframes")


class StageState(BaseModel):
    stage: str
    label: str
    status: StageStatus
    validated_at: str | None = None
    #: Summary of the stage (the engine's own detail, e.g. "8 scènes").
    detail: str | None = None
    #: Why a validated stage must be checked again (French), when ``status`` is ``stale``.
    stale_reason: str | None = None
    error: str | None = None
    #: True only while a forced validation (``validate --force``) is what holds the stage.
    forced: bool = False
    #: Validated by an all-in-one run (#527): « fait automatiquement, non relu », never « validée ».
    auto: bool = False


class ForceResult(BaseModel):
    """What ``validate --force`` did."""

    stages: list[StageState]
    #: Stages forced, in order.
    forced: list[str]
    #: Forced stages the cache rules would still redo, with why (French).
    redo: dict[str, str]
    #: The assembly, not made yet, was only unlocked.
    unlocked: bool = False


def next_stage(stage: str) -> str | None:
    index = STAGES.index(stage)
    return STAGES[index + 1] if index + 1 < len(STAGES) else None


#: Stages that « Valider et continuer » never starts: they have choices to make before they start (the scenes to
#: animate and the model, paid; the music, the pauses and the sounds of the montage, free), so they only start from
#: their own « run » route (after a confirmation when they are paid).
MANUAL_START = frozenset({"hook", "clips", "assemble"})

#: Stages that only say « complete or not »: they never hold back what comes after (#481).
COMPLETION_STAGES = frozenset({"keyframes", "clips"})


def holds_back(view: StageState) -> bool:
    """Whether ``view`` still has to be validated before a later stage: the one rule of the order of the stages."""
    return view.stage not in COMPLETION_STAGES and view.status not in ("validated", "skipped")


def blocker(states: list[StageState], stage: str) -> str | None:
    """Why ``stage`` cannot be started (French), or None.

    Every earlier stage is validated, except the images and the animation. The assembly also needs a picture for
    every scene.
    """
    views = {view.stage: view for view in states}
    for earlier in VALIDATABLE[: VALIDATABLE.index(stage)]:
        if holds_back(views[earlier]):
            return f"Validez d'abord « {LABELS[earlier]} »."
    return None


def job_args(stage: str, run_dir: Path) -> list[str] | None:
    """Arguments of the engine command that makes ``stage`` (None: nothing to run, e.g. publication)."""
    if stage in UNTIL_STAGES:
        return ["resume", str(run_dir), "--until", stage]
    if stage == "hook":
        return ["hook", str(run_dir)]
    if stage == "clips":
        return ["animate", str(run_dir)]
    if stage == "assemble":
        # The app pays for nothing while assembling: it mounts what exists (#481).
        return ["assemble", str(run_dir), "--existing"]
    return None


# ----------------------------------------------------------------------- files


# ----------------------------------------------------------------- fingerprints


def _scenes_modified(scenes: list[int]) -> str:
    """« scène 3 modifiée », « scènes 3 et 5 modifiées », « scènes 1, 3 et 5 modifiées »."""
    names = [str(i + 1) for i in scenes]  # shown 1-based, like the rest of the app
    if len(names) == 1:
        return f"scène {names[0]} modifiée"
    return f"scènes {', '.join(names[:-1])} et {names[-1]} modifiées"


def _redo_reasons(run_dir: Path, settings: Settings, raw: dict[str, Any]) -> dict[str, str]:
    """Stages the engine's cache rules would redo now (French reason), without calling any API."""
    settings = settings.state_view()
    reasons: dict[str, str] = {}
    if settings.factcheck.enabled:
        report = factcheck_report(run_dir)
        if report is None or report.script_hash != script_hash(raw):
            changed = changed_scenes(raw, report) if report is not None and report.scene_hashes else []
            if changed and len(changed) < len(raw.get("scenes", [])):
                reasons["factcheck"] = f"{_scenes_modified(changed)} : à revérifier"
            else:
                reasons["factcheck"] = "le texte ou une affirmation a changé : à vérifier de nouveau"
    texts = [str(scene.get("text", "")) for scene in raw.get("scenes", []) if isinstance(scene, dict)]
    # Decided from the run, never from a key or a switch of the moment: only an ElevenLabs take records a key.
    cached = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA)
    if isinstance(cached, dict) and cached.get("key") and texts:
        generator = VoiceGenerator(settings)
        beats = scene_beats(raw.get("scenes", []))
        heard = heard_texts(cached, texts)
        deliveries = scene_deliveries(raw.get("scenes", []))
        if not generator.take_matches(cached["key"], heard, beats, deliveries):
            changed_tone = deliveries != cached.get("deliveries", [None] * len(deliveries))
            what = "une intonation a changé" if changed_tone else "le texte a changé"
            reasons["voice"] = f"{what} : toute la voix est à refaire"
    try:
        cast, drawn = KeyframeGenerator(settings).plan(raw, run_dir / rs.VISUALS_DIR, None)
    except ValueError:
        cast, drawn = [], []
    if cast:
        reasons["cast"] = (
            f"{'personnage à redessiner' if len(cast) == 1 else 'personnages à redessiner'} : {', '.join(cast)}"
        )
    if drawn:
        reasons["keyframes"] = f"images à refaire : scènes {', '.join(map(str, drawn))}"
    return reasons


# ---------------------------------------------------------------------- states


def _stale_reason(stage: str, validation: Validation, fps: dict[str, str | None], redo: dict[str, str]) -> str | None:
    if stage in redo:
        return redo[stage]
    if fps.get(stage) != validation.fingerprint:
        changed = "modifiée" if stage == "mood" else "modifié"
        return f"{LABELS[stage]} {changed} depuis la validation"
    for dep in DEPENDS.get(stage, ()):
        # A stage never made has no fingerprint, and is recorded as an empty one (animation switched off).
        if (fps.get(dep) or "") != validation.inputs.get(dep, ""):
            return f"{LABELS[dep]} a changé depuis la validation de cette étape"
    return None


def _unchanged(stage: str, validation: Validation, fps: dict[str, str | None]) -> bool:
    """True while the stage and what it depends on are as they were when ``validation`` was recorded."""
    return (fps.get(stage) or "") == validation.fingerprint and all(
        (fps.get(dep) or "") == validation.inputs.get(dep, "") for dep in DEPENDS.get(stage, ())
    )


def stage_states(run_dir: Path, settings: Settings, running: str | None = None) -> list[StageState]:
    """State of every stage of the run, in order (the app's stepper and ``status --json``).

    Args:
        running: the stage a task is making right now, if the caller knows it.
    """
    settings = settings.state_view()
    state = RunState.load(run_dir)
    raw = raw_script(run_dir)
    fps = {stage: fingerprint(run_dir, settings, stage) for stage in STAGES}
    redo = _redo_reasons(run_dir, settings, raw) if raw is not None else {}
    states: list[StageState] = []
    chain_ok = True  # every earlier stage is validated
    ready = readiness(run_dir, settings) if raw is not None else None
    for stage in STAGES:
        validation = state.validations.get(stage)
        engine = [state.steps[name] for name in ENGINE_STEPS.get(stage, ()) if name in state.steps]
        failed = [record for record in engine if record.status == "failed"]
        view = StageState(
            stage=stage,
            label=LABELS[stage],
            status="ready",
            validated_at=validation.at if validation else None,
            detail=engine[0].detail if engine else None,
        )
        if stage == "publish":
            view.status = "validated" if state.published else ("ready" if chain_ok else "locked")
            view.detail = ", ".join(state.published) or None
            states.append(view)
            continue
        hook_skipped = stage == "hook" and running != stage and is_hook_skipped(run_dir, settings)
        if hook_skipped or (stage == "mood" and is_mood_skipped(run_dir)):
            view.status = "skipped"
        elif running == stage:
            view.status = "running"
        elif fps[stage] is None:
            if failed:
                view.status, view.error = "failed", failed[-1].error
            else:
                view.status = "ready" if chain_ok else "locked"
        elif validation is None:
            view.status = "to_validate"
        else:
            reason = _stale_reason(stage, validation, fps, redo)
            if reason:
                view.status, view.stale_reason = "stale", reason
            else:
                view.status = "validated"
        unlocked = state.forced_unlock
        lifted = (
            stage == "assemble" and fps[stage] is None and unlocked is not None and _unchanged(stage, unlocked, fps)
        )
        if stage in COMPLETION_STAGES:
            moved = validation is not None and any(
                fps.get(dep) != validation.inputs.get(dep) for dep in DEPENDS.get(stage, ())
            )
            _completion(view, stage, ready, redo, moved)
        elif stage == "assemble" and view.status == "ready" and ready and ready.missing_images and not lifted:
            view.status = "locked"
        if (
            validation is not None
            and validation.forced
            and fps[stage] is not None
            and view.status not in ("running", "validated", "skipped")
            and _unchanged(stage, validation, fps)
        ):
            view.status, view.stale_reason, view.forced = "validated", None, True
        view.auto = view.status == "validated" and validation is not None and validation.auto
        chain_ok = chain_ok and not holds_back(view)
        states.append(view)
    return states


def _completion(view: StageState, stage: str, ready: Readiness | None, redo: dict[str, str], moved: bool) -> None:
    """Images and animation are never « to validate » (#481): complete (« validated »), to complete (« ready ») or
    outdated (« stale », the drawing button stays). Nothing is validated scene by scene to get there.
    """
    if view.status in ("running", "failed", "skipped") or ready is None:
        return
    if stage == "keyframes":
        if view.status == "locked":
            return
        if ready.missing_images:
            view.status, view.stale_reason = "ready", None
        elif stage in redo:
            view.status, view.stale_reason = "stale", redo[stage]
        elif not (moved and view.status == "stale"):  # what they are drawn from changed since they were accepted
            view.status, view.stale_reason = "validated", None
        return
    elif view.status != "locked":
        if ready.missing_clips or ready.pending_clips:
            view.status, view.stale_reason = "ready", None
        else:
            view.status, view.stale_reason = "validated", None


# ------------------------------------------------------------------ validation


def _unfinished_scenes(run_dir: Path) -> str | None:
    """A scene added by hand (#300) has no text or no shot until the person writes them."""
    scenes = (raw_script(run_dir) or {}).get("scenes") or []
    for i, scene in enumerate(scenes):
        if not str(scene.get("text", "")).strip():
            return f"La scène {i + 1} n'a pas de texte : écrivez-le avant de valider le script."
        shot = scene.get("shot") or {}
        if not str(shot.get("frame") or shot.get("action") or "").strip() and "shot" in scene:
            return f"La scène {i + 1} n'a pas de plan d'image : écrivez-le avant de valider le script."
    return None


def validate_stage(
    run_dir: Path, settings: Settings, stage: str, accept_factcheck: bool = False, auto: bool = False
) -> list[StageState]:
    """Validate ``stage`` (after every earlier stage was validated) and return the states.

    Raises:
        ValueError: with a French message when the stage cannot be validated yet.
    """
    if stage == "publish":
        raise ValueError("La publication ne se valide pas : elle se fait par « Publier » (confirmation).")
    if stage not in VALIDATABLE:
        raise ValueError(f"Étape inconnue : {stage}")
    if stage == "hook":
        _settle_hook(run_dir, settings, accept_factcheck)
    states = {view.stage: view for view in stage_states(run_dir, settings)}
    why = blocker(list(states.values()), stage)
    if why:
        raise ValueError(why)
    target = states[stage]
    if target.status == "skipped":
        raise ValueError(f"« {target.label} » ne s'applique pas à cette vidéo.")
    if target.status == "ready":
        raise ValueError(f"« {target.label} » n'est pas encore faite : lancez-la d'abord.")
    if target.status == "running":
        raise ValueError(f"« {target.label} » est en cours : attendez la fin de la tâche.")
    if target.status == "failed":
        raise ValueError(f"« {target.label} » a échoué ({target.error}) : relancez-la avant de la valider.")

    if stage == "script":
        unfinished = _unfinished_scenes(run_dir)
        if unfinished:
            raise ValueError(unfinished)

    if stage == "factcheck" and settings.factcheck.enabled:
        report = factcheck_report(run_dir)
        if report is not None and report.false_claims and settings.factcheck.block_on_false:
            if not accept_factcheck:
                raise ValueError(
                    "Affirmations jugées fausses : corrigez le script (« Corriger le script »), ou maintenez "
                    "le texte en confirmant qu'il est juste."
                )
            report.accepted_by_user = True
            report.save(run_dir / rs.FACTCHECK)
            (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")

    # Fingerprints are read after any write above, so the validation matches what is on disk.
    fps = {name: fingerprint(run_dir, settings, name) for name in STAGES}
    run = RunState.load(run_dir)
    run.validations[stage] = _record(stage, fps).model_copy(update={"auto": auto})
    if stage == "assemble":
        run.forced_unlock = None
    run.save(run_dir)
    return stage_states(run_dir, settings)


def _record(stage: str, fps: dict[str, str | None], forced: bool = False) -> Validation:
    return Validation(
        fingerprint=fps[stage] or "",
        inputs={dep: fps[dep] or "" for dep in DEPENDS.get(stage, ())},
        forced=forced,
    )


def force_stage(run_dir: Path, settings: Settings, stage: str, accept_factcheck: bool = False) -> ForceResult:
    """Validate ``stage`` and every earlier one that is not, whatever the order and the cache rules say (#352).

    For a bug that leaves a video stuck: nothing is repaired. All or nothing: every refusal is checked before the
    first write. A stage never made and facts judged false are still refused (``accept_factcheck``).

    Raises:
        ValueError: with a French message naming the stage that cannot be forced.
    """
    if stage == "publish":
        raise ValueError("La publication ne se force pas : elle se fait par « Publier » (confirmation).")
    if stage not in VALIDATABLE:
        raise ValueError(f"Étape inconnue : {stage}")
    settings = settings.state_view()
    states = {view.stage: view for view in stage_states(run_dir, settings)}
    if states[stage].status == "skipped":
        raise ValueError(f"« {LABELS[stage]} » ne s'applique pas à cette vidéo.")
    chain = VALIDATABLE[: VALIDATABLE.index(stage) + 1]
    # The images and the animation never hold the assembly back (#481): only forced when asked for themselves.
    targets = [
        name for name in chain if (holds_back(states[name]) if name != stage else states[name].status != "validated")
    ]
    fps = {name: fingerprint(run_dir, settings, name) for name in STAGES}
    unlock = False
    for name in targets:
        if states[name].status == "running":
            raise ValueError(f"« {LABELS[name]} » est en cours : attendez la fin de la tâche.")
        if fps[name] is None:
            if name == stage == "assemble":
                unlock = True
                continue
            raise ValueError(f"« {LABELS[name]} » n'a encore rien produit : lancez-la avant de forcer.")
    if "script" in targets and (unfinished := _unfinished_scenes(run_dir)):
        raise ValueError(f"« {LABELS['script']} » : {unfinished}")
    report = factcheck_report(run_dir)
    contested: list[str] = []
    blocking = settings.factcheck.enabled and settings.factcheck.block_on_false
    if "factcheck" in targets and blocking and report is not None and report.false_claims:
        contested.append(f"« {LABELS['factcheck']} » : des affirmations sont jugées fausses.")
    if "hook" in targets:
        found = reverification(run_dir, read_choice(run_dir))
        if found.status in ("pending", "contested"):
            contested.append(f"« {LABELS['hook']} » : une affirmation est à revérifier ou n'est pas confirmée.")
    if contested:
        if not accept_factcheck:
            raise ValueError(" ".join(contested) + " Ajoutez --accept-factcheck pour maintenir le texte.")
        if report is not None:
            report.accepted_by_user = True
            report.save(run_dir / rs.FACTCHECK)
            (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")
            fps = {name: fingerprint(run_dir, settings, name) for name in STAGES}

    run = RunState.load(run_dir)
    forced = [name for name in targets if fps[name] is not None]
    for name in forced:
        run.validations[name] = _record(name, fps, forced=True)
    if unlock:
        run.forced_unlock = _record("assemble", {**fps, "assemble": None}, forced=True)
    run.save(run_dir)
    raw = raw_script(run_dir)
    redo = _redo_reasons(run_dir, settings, raw) if raw is not None else {}
    return ForceResult(
        stages=stage_states(run_dir, settings),
        forced=forced,
        redo={name: redo[name] for name in forced if name in redo},
        unlocked=unlock,
    )


def _settle_hook(run_dir: Path, settings: Settings, accept: bool) -> None:
    """Before validating « Accroche »: the facts of the scenes the choice changed must be checked, and sound.

    Nothing is paid here. The scenes are checked by the stage itself (a confirmed, paid run). When every check is
    confirmed (or doubtful and said as a legend), « Vérification » is validated again by itself if it was. A claim
    that is false, unverified or doubtful without the legend only passes when the person keeps it explicitly
    (``accept``, like ``accept_factcheck``): no path sends such a hook to the voice by itself.

    Raises:
        ValueError: with a French message.
    """

    choice = read_choice(run_dir)
    found = reverification(run_dir, choice)
    if found.status == "pending":
        scenes = ", ".join(str(i + 1) for i in found.scenes)
        raise ValueError(
            f"La scène {scenes} a changé avec l'accroche : revérifiez les faits avant de valider "
            "(ou revenez au texte d'avant)."
        )
    if found.status == "contested":
        if not accept:
            raise ValueError(
                "Une affirmation de l'accroche n'est pas confirmée : " + " ".join(found.problems) + " Corrigez la "
                "scène, revenez au texte d'avant, ou maintenez le texte en confirmant qu'il est juste."
            )
        report = factcheck_report(run_dir)
        if report is not None:
            report.accepted_by_user = True
            report.save(run_dir / rs.FACTCHECK)
            (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")
    if choice is not None and choice.changed_scenes:
        revalidate_after_edit(run_dir, settings, "factcheck")


@contextmanager
def keeping_validations(run_dir: Path, settings: Settings) -> Iterator[None]:
    """Around an edit that moves files without changing what the video shows (#475): what was validated and up to
    date stays so. A stage that was already stale, or never validated, is left alone.
    """
    before = (
        {name: fingerprint(run_dir, settings, name) for name in STAGES} if (run_dir / rs.MANIFEST).is_file() else {}
    )
    yield
    if not before:
        return
    run = RunState.load(run_dir)
    changed = False
    after = {name: fingerprint(run_dir, settings, name) for name in STAGES}
    for name, found in run.validations.items():
        if found.fingerprint == (before.get(name) or "") and found.fingerprint != (after[name] or ""):
            found.fingerprint, changed = after[name] or "", True
        for dep, value in found.inputs.items():
            if value == (before.get(dep) or "") and value != (after[dep] or ""):
                found.inputs[dep], changed = after[dep] or "", True
    if changed:
        run.save(run_dir)


def revalidate_after_edit(run_dir: Path, settings: Settings, stage: str) -> list[StageState]:
    """Record ``stage`` as validated again, with its current fingerprint, if it was validated before the edit.

    Reserved to the fact-check fix (a correction made from the Vérification stage must not send the user
    back to validate the script again): none of the checks of :func:`validate_stage` apply, because the
    user is validating the very text they just wrote. A stage that was not validated stays as it is.
    """
    if stage not in VALIDATABLE:
        raise ValueError(f"Étape inconnue : {stage}")
    run = RunState.load(run_dir)
    if stage in run.validations:
        fps = {name: fingerprint(run_dir, settings, name) for name in STAGES}
        run.validations[stage] = Validation(
            fingerprint=fps[stage] or "",
            inputs={dep: fps[dep] or "" for dep in DEPENDS.get(stage, ())},
            # An edit made by the chain itself stays « non relu »; only « Valider » says the person reviewed it.
            auto=run.validations[stage].auto,
        )
        run.save(run_dir)
    return stage_states(run_dir, settings)
