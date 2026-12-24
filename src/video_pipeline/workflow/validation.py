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
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.assembly_options import AssemblyOptions
from ..core.camera import scene_depth, scene_move
from ..core.clip_index import ClipsIndex, clip_file
from ..core.config import AssemblerConfig, Settings
from ..core.drawings import LAYERS_DIR
from ..core.files import read_json
from ..core.hashing import sha256_file, sha256_json
from ..core.local_models import METHOD_VERSION
from ..core.run_files import scene_image
from ..core.run_state import STAGES, RunState, Validation
from ..core.scene2d_choices import load_choices, resolved_mode
from ..engines.clips.generator import ClipGenerator
from ..engines.factcheck.fact_checker import FactCheckReport, changed_scenes, script_hash
from ..engines.images.visuals import CAST_DIR, KeyframeGenerator
from ..engines.motion2d.playable import playable
from ..engines.sound.ambience import used
from ..engines.sound.music import USER_PREFIX, resolve_music
from ..engines.voice.silent_edits import heard_texts
from ..engines.voice.voice_generator import TAKE_DATA, VoiceGenerator, scene_beats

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
#: animate and the model, paid; the music, the flashes and the sounds of the montage, free), so they only start from
#: their own « run » route (after a confirmation when they are paid).
MANUAL_START = frozenset({"hook", "clips", "assemble"})


def job_args(stage: str, run_dir: Path) -> list[str] | None:
    """Arguments of the engine command that makes ``stage`` (None: nothing to run, e.g. publication)."""
    if stage in UNTIL_STAGES:
        return ["resume", str(run_dir), "--until", stage]
    if stage == "hook":
        return ["hook", str(run_dir)]
    if stage == "clips":
        return ["animate", str(run_dir)]
    if stage == "assemble":
        return ["assemble", str(run_dir)]
    return None


# ----------------------------------------------------------------------- files


def _raw_script(run_dir: Path) -> dict[str, Any] | None:
    raw = read_json(run_dir / rs.SCRIPT)
    return raw if isinstance(raw, dict) else None


def _report(run_dir: Path) -> FactCheckReport | None:
    path = run_dir / rs.FACTCHECK
    if not path.exists():
        return None
    try:
        return FactCheckReport.load(path)
    except (OSError, ValueError):
        return None


def _ran(run_dir: Path, step: str) -> bool:
    """True when the engine recorded the step as done (used for the steps that can be switched off)."""
    try:
        return RunState.load(run_dir).steps[step].status == "done"
    except (OSError, ValueError, KeyError):
        return False


def _hook_skipped(run_dir: Path, settings: Settings) -> bool:
    """The stage « Accroche » does not apply: switched off, or a run made before it that already went further.

    A run whose voice exists (or whose later stages were validated) and that has no ``hook.json`` and no choice keeps
    the path it had: the new stage must not turn it back into « to validate ».
    """
    if not settings.hook.enabled:
        return True
    if (run_dir / rs.HOOK).exists() or (run_dir / "hook_choice.json").exists():
        return False
    try:
        state = RunState.load(run_dir)
    except (OSError, ValueError):
        return False
    later = any(name in state.validations for name in STAGES[STAGES.index("hook") + 1 :])
    return later or (run_dir / rs.VOICE).exists()


def _mood_skipped(run_dir: Path) -> bool:
    """The stage « Ambiance » (#407) does not apply: characters were drawn before anyone validated it.

    A run made before the stage that already has characters, or a validation of a later stage, keeps the path it had.
    Once validated, the stage stays: a new palette then sends it back to « to redo ».
    """
    try:
        state = RunState.load(run_dir)
    except (OSError, ValueError):
        return False
    if "mood" in state.validations:
        return False
    if any(name in state.validations for name in STAGES[STAGES.index("mood") + 1 :]) or state.scene_validations:
        return True
    visuals = run_dir / rs.VISUALS_DIR
    return any(_cast_image(visuals, cid) is not None for cid in _cast_ids(_raw_script(run_dir) or {}))


def _selection_made(run_dir: Path) -> bool:
    """True when every scene chosen for animation has its clip (an empty selection has nothing to make)."""
    try:
        index = ClipsIndex.model_validate_json((run_dir / rs.CLIPS_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True  # unreadable index: the fingerprint changes anyway, do not hide the stage
    return all(
        index.scenes.get(str(i)) is not None and index.scenes[str(i)].status != "pending" for i in index.selected or []
    )


def _sha(path: Path) -> str:
    return sha256_file(path)


def _digest(*parts: object) -> str:
    return sha256_json(parts, ensure_ascii=False, sort_keys=True, default=str)


def _cast_ids(raw: dict[str, Any]) -> list[str]:
    return [str(member["id"]) for member in raw.get("cast", []) if isinstance(member, dict) and "id" in member]


def _cast_image(visuals: Path, member_id: str) -> Path | None:
    matches = sorted((visuals / CAST_DIR).glob(f"{member_id}.*")) if (visuals / CAST_DIR).is_dir() else []
    return matches[0] if matches else None


# ----------------------------------------------------------------- fingerprints


def fingerprint(run_dir: Path, settings: Settings, stage: str) -> str | None:
    """Hash of what the stage produced, or None when the stage is not done. Reads files only."""
    settings = settings.state_view()
    visuals = run_dir / rs.VISUALS_DIR
    if stage == "script":
        raw = _raw_script(run_dir)
        return None if raw is None else _digest("script", raw)
    if stage == "factcheck":
        if not settings.factcheck.enabled:
            return _digest("désactivé") if _ran(run_dir, "factcheck") else None
        report = _report(run_dir)
        return None if report is None else _digest("factcheck", report.script_hash, report.accepted_by_user)
    if stage == "hook":
        if _hook_skipped(run_dir, settings):
            return _digest("sans accroche")
        from ..engines.hook.choice import read_choice

        choice = read_choice(run_dir)
        if choice is None:
            return None
        return _digest("hook", choice.kind, choice.entry_id, choice.text, choice.accepted_edits)
    if stage == "voice":
        if not (run_dir / rs.VOICE).exists():
            return None
        cached = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA)
        key = cached.get("key") if isinstance(cached, dict) else None
        return _digest("take", key) if key else _digest("file", _sha(run_dir / rs.VOICE))
    if stage == "mood":
        raw = _raw_script(run_dir)
        return None if raw is None else _digest("mood", raw.get("setting"), raw.get("palette"))
    if stage == "cast":
        raw = _raw_script(run_dir)
        if raw is None:
            return None
        images = {cid: _cast_image(visuals, cid) for cid in _cast_ids(raw)}
        if not images or any(path is None for path in images.values()):
            return None
        return _digest("cast", [(cid, _sha(path)) for cid, path in images.items() if path is not None])
    if stage == "keyframes":
        raw = _raw_script(run_dir)
        if raw is None:
            return None
        scenes = raw.get("scenes", [])
        choices = load_choices(visuals)
        # A scene of the 2D engine has no key frame (#271): it does not hold the stage back, and when none exists
        # the digest is the one an old run had.
        wanted = [i for i in range(len(scenes)) if resolved_mode(scenes[i], choices.scenes.get(str(i))) != "2d"]
        frames = [scene_image(visuals, i) for i in range(len(scenes))]
        if not frames or any(frames[i] is None for i in wanted):
            return None
        shas = [_sha(frame) for frame in frames if frame is not None]
        return _digest("keyframes", shas if shas else "2d")
    if stage == "clips":
        if not settings.clips.enabled:
            return _digest("désactivés") if _ran(run_dir, "clips") else None
        index = run_dir / rs.CLIPS_DIR / "index.json"
        if not index.exists():
            return None
        if not _selection_made(run_dir):
            return None  # a chosen scene has no clip yet: the animation is still to do
        return _sha(index)
    if stage == "assemble":
        final = run_dir / rs.FINAL
        if not final.exists():
            return None
        info = final.stat()
        # The choices of the Montage stage and the settings of the edit are part of it: changing them makes the
        # video « to redo » (the next « Assembler » applies them).
        return _digest("final", info.st_size, info.st_mtime_ns, _edit_choices(run_dir, settings))
    return None  # publish: no output of its own


#: What the removed « title on screen » option (#115, removed in #191) put in the fingerprint: kept as it was, so a
#: Montage validated before the removal is not sent back to « to redo ». The option does nothing any more.
_LEGACY_TITLE_SETTINGS = {"title_font_size": 70, "title_margin_v": 260, "title_seconds": 2.0}


#: What the removed automatic sounds (whooshes, impacts, riser; #285) put in the edit fingerprint with the default
#: settings and no explicit choice: kept as it was, so that a Montage validated before the removal is not sent back
#: to « à refaire ». None of it does anything any more.
_LEGACY_SOUND_CHOICES: dict[str, object] = {"sfx": None}
_LEGACY_SOUND_SETTINGS: dict[str, object] = {
    "impact": {"enabled": True, "zoom": 0.04, "frames": 12},
    "sfx": {
        "enabled": True,
        "whoosh_volume": 0.35,
        "impact_volume": 0.5,
        "riser_volume": 0.3,
        "riser_seconds": 1.5,
        "max_per_video": 8,
        "whoosh_on": "beats",
    },
}
_LEGACY_SOUND_FILES = [["whoosh/synth_01.wav", 45060], ["impact/synth_01.wav", 39768], ["riser/synth_01.wav", 132378]]


#: The colour and size the key word had before it got its own font (#376): kept in the fingerprint so that a Montage
#: validated before stays validated. The new style shows at the next assembly.
_LEGACY_EMPHASIS: dict[str, object] = {"emphasis_color": "&H2D5AFF&", "emphasis_scale": 135}


def _unhashed_captions(settings: Settings) -> set[str]:
    """``emphasis_font`` at its default is left out; choosing another font is a change of the edit."""
    captions = settings.captions
    return (
        {"warn_reading"}
        | ({"lines"} if captions.lines == 1 else set())
        | ({"emphasis_font"} if captions.emphasis_font == "Playball" else set())
    )


def _level(value: float, old: float, new: float) -> float:
    """The level as hashed: the new default counts as the old one, so that a validated Montage stays validated.

    The two are swapped rather than merged: going back to the old value is still a change.
    """
    return old if value == new else new if value == old else value


def _assembler_choices(cfg: AssemblerConfig) -> dict[str, Any]:
    """The assembly settings that change the edit, with the music levels as older versions hashed them (#327)."""
    # The music folder is left out: only the file it gives (music_file) changes the edit.
    # The background sounds (#276) count only when one is used: their settings alone change nothing.
    data = cfg.model_dump(exclude={"music_folder", "ambience", "transition_frames", "motion2d_zoom", "motion2d_depth"})
    data["music_volume"] = _level(cfg.music_volume, 0.15, 0.3)
    data["ducking"]["threshold"] = _level(cfg.ducking.threshold, 0.05, 0.1)
    data["ducking"]["ratio"] = _level(cfg.ducking.ratio, 8.0, 3.0)
    return data | _LEGACY_SOUND_SETTINGS


def _automatic_choices(options: AssemblyOptions) -> set[str] | None:
    """Choices left out of the fingerprint while they are automatic: a validated Montage must stay validated."""
    empty = {
        "camera_moves": options.camera_moves,
        "depth_choices": options.depth_choices,
        "transition_scenes": options.transition_scenes,
    }
    return {name for name, value in empty.items() if not value} or None


def edit_fingerprint(run_dir: Path, settings: Settings) -> str:
    """Public name of what the edit of the final video depends on (recorded at assembly, #230)."""
    return _edit_choices(run_dir, settings)


def _edit_choices(run_dir: Path, settings: Settings) -> str:
    """What the edit of the final video depends on besides the images and the voice (hashed)."""
    options = AssemblyOptions.load(run_dir)
    # The music that would actually play (a removed track or a replaced own file changes the video too).
    music = resolve_music(settings, options.music)
    music_file: tuple[object, ...] = (music.id, music.path.stat().st_size if music.path and music.path.exists() else 0)
    if music.id.startswith(USER_PREFIX) and music.path is not None and music.path.exists():
        # A file of the user's folder: replaced in place, it is another music (and another measured level).
        music_file += (music.path.stat().st_mtime_ns,)
    legacy_title = _legacy_title(run_dir)
    parts: list[object] = [
        "edit",
        # Left out while automatic: a Montage already validated must stay validated (same principle as the title, #115).
        {**options.model_dump(exclude=_automatic_choices(options)), **_LEGACY_SOUND_CHOICES, "title": legacy_title},
        _assembler_choices(settings.assembler),
        # ``lines`` is left out at its default, so that the videos assembled before it stay validated (#315).
        settings.captions.model_dump(exclude=_unhashed_captions(settings))
        # The reading threshold only drives a warning: hashed as its first default whatever it is (#298).
        | {"max_cps": 20.0}
        | _LEGACY_EMPHASIS,
        _LEGACY_SOUND_FILES,
        music_file,
    ]
    if options.transition_scenes:
        parts.append(["transition", settings.assembler.transition_frames])
    moves = _moves_2d(run_dir, settings, options)
    depths = {i: scene_depth(settings, (options.depth_choices or {}).get(i), move) for i, move in moves}
    # Only for a video with a 2D scene that moves (#409, #422): the others stay validated.
    if flat := [(i, move) for i, move in moves if depths[i] is None and settings.assembler.motion2d_zoom > 0]:
        parts.append(["camera2d", settings.assembler.motion2d_zoom, flat])
    if deep := [(i, move, depths[i]) for i, move in moves if depths[i] is not None]:
        parts.append(["depth2d", METHOD_VERSION, deep])
    if legacy_title:
        parts += [_screen_title(run_dir), _LEGACY_TITLE_SETTINGS]
    take = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA)
    if isinstance(take, dict) and take.get("accepted"):
        parts.append(["silent", sorted(take["accepted"].items())])  # the captions changed, not the voice (#302)
    sounds = used(run_dir)
    if sounds:
        cfg = settings.assembler.ambience
        parts.append(["ambience", cfg.ambience_volume, cfg.ambience_fade, _sound_hashes(sounds)])
    return _digest(*parts)


def _moves_2d(run_dir: Path, settings: Settings, options: AssemblyOptions) -> list[tuple[int, str]]:
    """The camera move of each scene the 2D engine draws (no clip), for those that have one."""
    from ..engines.images.layers.generator import LayerGenerator  # it loads NumPy and OpenCV: not for every command

    visuals = run_dir / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    if not index.scenes:
        return []
    clips = run_dir / rs.CLIPS_DIR
    numbers = sorted(int(key) for key in index.scenes if key.isdigit())
    filmed: set[int] = set()
    if settings.clips.enabled and clips.is_dir() and numbers:
        chosen = ClipGenerator._chosen(ClipGenerator.load_index(clips), numbers[-1] + 1, clips)
        filmed = {i for i in chosen if clip_file(clips, i) is not None}
    return [
        (i, move)
        for i in numbers
        if i not in filmed
        and playable(index, i, visuals / LAYERS_DIR) is not None
        and (move := scene_move(settings, i, (options.camera_moves or {}).get(i)))
    ]


def _sound_hashes(sounds: dict[int, tuple[Path, Any]]) -> list[tuple[int, str]]:
    return [(scene, entry.sha256) for scene, (_path, entry) in sorted(sounds.items())]


def _legacy_title(run_dir: Path) -> bool:
    """``title`` of an old ``assembly.json``: ignored by the edit, still read for the fingerprint."""
    raw = read_json(run_dir / rs.ASSEMBLY)
    return isinstance(raw, dict) and raw.get("title") is True


def _screen_title(run_dir: Path) -> str:
    raw = read_json(run_dir / rs.SCRIPT)
    title = raw.get("title") if isinstance(raw, dict) else None
    return title if isinstance(title, str) else ""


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
        report = _report(run_dir)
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
        if not generator.take_matches(cached["key"], heard_texts(cached, texts), beats):
            reasons["voice"] = "le texte a changé : toute la voix est à refaire"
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
        if fps.get(dep) != validation.inputs.get(dep):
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
    raw = _raw_script(run_dir)
    fps = {stage: fingerprint(run_dir, settings, stage) for stage in STAGES}
    redo = _redo_reasons(run_dir, settings, raw) if raw is not None else {}
    states: list[StageState] = []
    chain_ok = True  # every earlier stage is validated
    # Runs validated scene by scene (#160): the global stages follow their scenes.
    scenes = _scene_states(run_dir, settings, running) if state.scene_validations else []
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
        hook_skipped = stage == "hook" and running != stage and _hook_skipped(run_dir, settings)
        if hook_skipped or (stage == "mood" and _mood_skipped(run_dir)):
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
        if scenes and stage in ("keyframes", "clips", "assemble") and not lifted:
            _follow_scenes(view, scenes, stage, chain_ok)
        if stage == "clips" and scenes and _nothing_to_animate(view, scenes, states):
            # Every scene is a still or a 2D scene: no clip is wanted, so the stage has no object (#223).
            view.status, view.stale_reason = "skipped", None
        if (
            validation is not None
            and validation.forced
            and fps[stage] is not None
            and view.status not in ("running", "validated", "skipped")
            and _unchanged(stage, validation, fps)
        ):
            view.status, view.stale_reason, view.forced = "validated", None, True
        chain_ok = chain_ok and view.status in ("validated", "skipped")
        states.append(view)
    return states


def _scene_states(run_dir: Path, settings: Settings, running: str | None) -> list[dict[str, Any]]:
    from .scene_validation import scene_states

    try:
        return scene_states(run_dir, settings, running)
    except (OSError, ValueError):
        return []


def _nothing_to_animate(view: StageState, scenes: list[dict[str, Any]], states: list[StageState]) -> bool:
    """True when no scene is animated and the key frames are validated: ``clips`` is then without object.

    Computed at reading time, so a video already validated scene by scene is unblocked without any migration; a
    scene that goes back to « Clip IA » makes the animation count again.
    """
    if view.status in ("running", "failed"):
        return False
    if not all(views["animation"].status == "skipped" for views in scenes):
        return False
    keyframes = next((earlier for earlier in states if earlier.stage == "keyframes"), None)
    return keyframes is not None and keyframes.status == "validated"


def _follow_scenes(view: StageState, scenes: list[dict[str, Any]], stage: str, chain_ok: bool = False) -> None:
    """The global stage as the scenes see it: a downgrade, or a validation the scenes already made (#283).

    The last scene validated validates its stage only if every earlier stage is validated at that moment
    (``scene_validation._validate_global_stage``). A script edited after its validation, then revalidated once the
    scenes were done, used to leave « Images clés » to validate for ever and the Montage locked: the scenes had all
    said yes, and nothing asked again. Computed at reading time, like ``_nothing_to_animate``, so nothing is migrated.
    """
    from .scene_validation import derived_stage_status

    derived = derived_stage_status(scenes, stage)
    if derived is None or view.status in ("running", "failed"):
        return
    status, reason = derived
    if stage == "assemble":
        # The video itself is made once every montage is validated; a validated video stays so until a scene changes.
        if status != "validated" and view.status == "ready":
            view.status = "locked"
        elif status == "stale" and view.status == "validated":
            view.status, view.stale_reason = "stale", reason
        return
    if view.status == "validated" and status != "validated":
        view.status = "stale" if status == "stale" else "to_validate"
        view.stale_reason = reason
    elif view.status == "to_validate" and status == "validated" and chain_ok:
        view.status = "validated"


# ------------------------------------------------------------------ validation


def _unfinished_scenes(run_dir: Path) -> str | None:
    """A scene added by hand (#300) has no text or no shot until the person writes them."""
    scenes = (_raw_script(run_dir) or {}).get("scenes") or []
    for i, scene in enumerate(scenes):
        if not str(scene.get("text", "")).strip():
            return f"La scène {i + 1} n'a pas de texte : écrivez-le avant de valider le script."
        shot = scene.get("shot") or {}
        if not str(shot.get("frame") or shot.get("action") or "").strip() and "shot" in scene:
            return f"La scène {i + 1} n'a pas de plan d'image : écrivez-le avant de valider le script."
    return None


def validate_stage(run_dir: Path, settings: Settings, stage: str, accept_factcheck: bool = False) -> list[StageState]:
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
    for earlier in VALIDATABLE[: VALIDATABLE.index(stage)]:
        if states[earlier].status not in ("validated", "skipped"):
            raise ValueError(f"Validez d'abord « {LABELS[earlier]} » : cette étape n'est pas validée.")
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
        report = _report(run_dir)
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
    run.validations[stage] = _record(stage, fps)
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
    targets = [name for name in chain if states[name].status not in ("validated", "skipped")]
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
    report = _report(run_dir)
    contested: list[str] = []
    blocking = settings.factcheck.enabled and settings.factcheck.block_on_false
    if "factcheck" in targets and blocking and report is not None and report.false_claims:
        contested.append(f"« {LABELS['factcheck']} » : des affirmations sont jugées fausses.")
    if "hook" in targets:
        from ..engines.hook.choice import read_choice, reverification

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
    raw = _raw_script(run_dir)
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
    from ..engines.hook.choice import read_choice, reverification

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
        report = _report(run_dir)
        if report is not None:
            report.accepted_by_user = True
            report.save(run_dir / rs.FACTCHECK)
            (run_dir / rs.FACTCHECK_REPORT).write_text(report.to_markdown(), encoding="utf-8")
    if choice is not None and choice.changed_scenes:
        revalidate_after_edit(run_dir, settings, "factcheck")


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
        )
        run.save(run_dir)
    return stage_states(run_dir, settings)
