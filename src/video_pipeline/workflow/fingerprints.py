"""What each stage was made from: the fingerprints that a validation keeps and compares."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import run_state as rs
from ..core.assembly_options import AssemblyOptions
from ..core.clip_index import ClipsIndex, clip_file
from ..core.config import AssemblerConfig, Settings
from ..core.diagram_plan import plan_path, sightings_path
from ..core.drawings import LAYERS_DIR
from ..core.files import read_json
from ..core.hashing import sha256_file, sha256_json
from ..core.local_models import METHOD_VERSION
from ..core.run_files import cast_image, scene_image
from ..core.run_state import STAGES, RunState
from ..core.scene2d_choices import load_choices, resolved_mode
from ..engines.clips.generator import ClipGenerator
from ..engines.diagram import ENGINE_VERSION as DIAGRAM_VERSION
from ..engines.factcheck.fact_checker import FactCheckReport
from ..engines.hook.choice import read_choice
from ..engines.motion2d.playable import playable
from ..engines.sound.ambience import used
from ..engines.sound.music import USER_PREFIX, resolve_music
from ..engines.voice.pauses import unpaused_hash
from ..engines.voice.voice_generator import TAKE_DATA
from .legacy_edit import assembled_with_diagram, scene_depth, scene_move


def raw_script(run_dir: Path) -> dict[str, Any] | None:
    raw = read_json(run_dir / rs.SCRIPT)
    return raw if isinstance(raw, dict) else None


def factcheck_report(run_dir: Path) -> FactCheckReport | None:
    path = run_dir / rs.FACTCHECK
    if not path.exists():
        return None
    try:
        return FactCheckReport.load(path)
    except (OSError, ValueError):
        return None


def _sha(path: Path) -> str:
    return sha256_file(path)


def _digest(*parts: object) -> str:
    return sha256_json(parts, ensure_ascii=False, sort_keys=True, default=str)


def cast_ids(raw: dict[str, Any]) -> list[str]:
    return [str(member["id"]) for member in raw.get("cast", []) if isinstance(member, dict) and "id" in member]


def fingerprint(run_dir: Path, settings: Settings, stage: str) -> str | None:
    """Hash of what the stage produced, or None when the stage is not done. Reads files only."""
    settings = settings.state_view()
    visuals = run_dir / rs.VISUALS_DIR
    if stage == "script":
        raw = raw_script(run_dir)
        return None if raw is None else _digest("script", raw)
    if stage == "factcheck":
        if not settings.factcheck.enabled:
            return _digest("désactivé") if step_ran(run_dir, "factcheck") else None
        report = factcheck_report(run_dir)
        return None if report is None else _digest("factcheck", report.script_hash, report.accepted_by_user)
    if stage == "hook":
        if is_hook_skipped(run_dir, settings):
            return _digest("sans accroche")

        choice = read_choice(run_dir)
        if choice is None:
            return None
        return _digest("hook", choice.kind, choice.entry_id, choice.text, choice.accepted_edits)
    if stage == "voice":
        if not (run_dir / rs.VOICE).exists():
            return None
        cached = read_json(run_dir / rs.VOICE_DIR / TAKE_DATA)
        key = cached.get("key") if isinstance(cached, dict) else None
        return _digest("take", key) if key else _digest("file", unpaused_hash(run_dir))
    if stage == "mood":
        raw = raw_script(run_dir)
        return None if raw is None else _digest("mood", raw.get("setting"), raw.get("palette"))
    if stage == "cast":
        raw = raw_script(run_dir)
        if raw is None:
            return None
        images = {cid: cast_image(visuals, cid) for cid in cast_ids(raw)}
        if not images or any(path is None for path in images.values()):
            return None
        return _digest("cast", [(cid, _sha(path)) for cid, path in images.items() if path is not None])
    if stage == "keyframes":
        raw = raw_script(run_dir)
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
            return _digest("désactivés") if step_ran(run_dir, "clips") else None
        index = run_dir / rs.CLIPS_DIR / "index.json"
        if not index.exists():
            return None
        if not selection_made(run_dir):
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


def _assembler_choices(cfg: AssemblerConfig, diagram_montage: bool) -> dict[str, Any]:
    """The assembly settings that change the edit, with the music levels as older versions hashed them (#327)."""
    # The music folder is left out: only the file it gives (music_file) changes the edit.
    # The background sounds (#276) count only when one is used: their settings alone change nothing.
    data = cfg.model_dump(exclude={"music_folder", "ambience", "transition_frames", "motion2d_zoom", "motion2d_depth"})
    if diagram_montage:  # the setting that chose the « schéma animé » before #517; absent for the removed montage
        data["montage"] = "diagram"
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
        "pauses": options.pauses,
        "speed": options.speed,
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
    diagram_montage = assembled_with_diagram(run_dir)
    parts: list[object] = [
        "edit",
        # Left out while automatic: a Montage already validated must stay validated (same principle as the title, #115).
        {**options.model_dump(exclude=_automatic_choices(options)), **_LEGACY_SOUND_CHOICES, "title": legacy_title},
        _assembler_choices(settings.assembler, diagram_montage),
        # ``lines`` is left out at its default, so that the videos assembled before it stay validated (#315).
        settings.captions.model_dump(exclude=_unhashed_captions(settings))
        # The reading threshold only drives a warning: hashed as its first default whatever it is (#298).
        | {"max_cps": 20.0}
        | _LEGACY_EMPHASIS,
        _LEGACY_SOUND_FILES,
        music_file,
    ]
    if diagram_montage:
        files = (plan_path(run_dir), sightings_path(run_dir))
        parts.append(["diagram", DIAGRAM_VERSION, [sha256_file(f) if f.is_file() else None for f in files]])
    if level := settings.pauses.level(options.pauses):
        parts.append(["pauses", level.model_dump()])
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
    # Late: it loads NumPy and OpenCV.
    from ..engines.images.layers.generator import LayerGenerator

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


def step_ran(run_dir: Path, step: str) -> bool:
    """True when the engine recorded the step as done (used for the steps that can be switched off)."""
    try:
        return RunState.load(run_dir).steps[step].status == "done"
    except (OSError, ValueError, KeyError):
        return False


def is_hook_skipped(run_dir: Path, settings: Settings) -> bool:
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


def is_mood_skipped(run_dir: Path) -> bool:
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
    return any(cast_image(visuals, cid) is not None for cid in cast_ids(raw_script(run_dir) or {}))


def selection_made(run_dir: Path) -> bool:
    """True when every scene chosen for animation has its clip (an empty selection has nothing to make)."""
    try:
        index = ClipsIndex.model_validate_json((run_dir / rs.CLIPS_DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True  # unreadable index: the fingerprint changes anyway, do not hide the stage
    return all(
        index.scenes.get(str(i)) is not None and index.scenes[str(i)].status != "pending" for i in index.selected or []
    )
