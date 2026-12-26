"""The choices of the Montage stage: what they change on this video, and writing them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..core import run_files
from ..core.assembly_options import CAMERA_MOVES, PAUSE_LEVELS, AssemblyOptions
from ..core.clip_index import clip_file
from ..core.config import Settings
from ..core.run_lock import run_lock
from ..core.run_state import CAPTIONS, TIMELINE
from ..core.timeline import Timeline
from ..engines.clips.generator import ClipGenerator
from ..engines.montage.captions import CaptionsGenerator
from ..engines.montage.effects import limit_flashes, scene_starts
from ..engines.montage.scene_render import undrawn_2d_warning
from ..engines.montage.transitions import limit_transitions
from ..engines.voice.pauses import apply_pauses


class AssemblyChoice(BaseModel):
    flash_scenes: list[int] = []
    #: Absent = left as it is; ``null`` or ``[]`` = no transition.
    transition_scenes: list[int] | None = None
    #: Absent = the music choice is left as it is.
    music: str | None = None
    #: Absent = left as it is; ``null`` or ``{}`` = back to automatic; else the move of each scene named (#161).
    camera_moves: dict[int, str] | None = None
    #: Absent = left as it is; ``null`` or ``{}`` = the general setting; else the depth of each scene named (#422).
    depth_choices: dict[int, str] | None = None
    #: Absent = left as it is; else the pauses between scenes (#498).
    pauses: str | None = None


def warnings_of(run_dir: Path, settings: Settings, options: AssemblyOptions) -> list[str]:
    """What the edit would change of the choices, from the real timings (none before the voice exists)."""
    try:
        timeline = Timeline.load(run_dir / TIMELINE)
    except (OSError, ValueError):
        return []
    warnings = limit_flashes(options.flash_scenes, scene_starts([scene.duration for scene in timeline.scenes]))[1]
    warnings += limit_transitions(options.transition_scenes or [], len(timeline.scenes))[1]
    animated = animated_scenes(run_dir, settings)
    for index, move in sorted((options.camera_moves or {}).items()):
        if index in animated and move != "none":
            warnings.append(
                f"scène {index + 1} : animée par un clip, le mouvement de caméra choisi n'aura aucun effet visible"
            )

    undrawn = undrawn_2d_warning(run_dir, len(timeline.scenes), animated)
    if undrawn and settings.assembler.montage == "classic":
        warnings.append(undrawn)
    return warnings


def animated_scenes(run_dir: Path, settings: Settings) -> set[int]:
    """Scenes the video shows as a clip (selected for animation and with a clip on disk): no Ken Burns."""
    if not settings.clips.enabled:
        return set()
    clips_dir = run_dir / "clips"
    if not clips_dir.is_dir():
        return set()
    try:
        index = ClipGenerator.load_index(clips_dir)
    except ValueError:
        return set()
    return {
        i
        for i in range(len(run_files.read_script(run_dir).get("scenes") or []))
        if (index.selected is None or i in index.selected) and clip_file(clips_dir, i) is not None
    }


def camera_effective(run_dir: Path, settings: Settings, options: AssemblyOptions, count: int) -> list[str]:
    """The move each scene really gets (chosen or automatic)."""
    cfg = settings.assembler
    animated = animated_scenes(run_dir, settings) if count else set()
    moves = cfg.ken_burns_moves or ["in"]
    result = []
    for i in range(count):
        if i in animated or not cfg.ken_burns:
            result.append("none")
        else:
            result.append((options.camera_moves or {}).get(i) or moves[i % len(moves)])
    return result


def _check(body: AssemblyChoice, count: int) -> None:
    unknown = sorted({n for n in body.flash_scenes if not 0 <= n < count})
    if unknown:
        raise ValueError(
            f"Scène(s) inconnue(s) pour le flash : {', '.join(map(str, unknown))} (la vidéo en a {count})."
        )
    wrong = sorted({n for n in body.transition_scenes or [] if not 0 < n < count})
    if wrong:
        raise ValueError(
            f"Pas de transition possible en scène {', '.join(str(n + 1) for n in wrong)} : "
            f"choisissez une scène de 2 à {count}."
        )
    if body.camera_moves:
        bad_scene = sorted({n for n in body.camera_moves if not 0 <= n < count})
        if bad_scene:
            raise ValueError(
                f"Scène(s) inconnue(s) pour la caméra : {', '.join(str(n + 1) for n in bad_scene)} "
                f"(la vidéo en a {count})."
            )
        bad_move = sorted({m for m in body.camera_moves.values() if m not in CAMERA_MOVES})
        if bad_move:
            raise ValueError(
                f"Mouvement de caméra inconnu : {', '.join(bad_move)} (choix : {', '.join(CAMERA_MOVES)})."
            )
    if body.pauses is not None and body.pauses not in PAUSE_LEVELS:
        raise ValueError(f"Pauses inconnues : {body.pauses} (choix : {', '.join(PAUSE_LEVELS)}).")
    if body.depth_choices:
        if wrong_scene := sorted({n for n in body.depth_choices if not 0 <= n < count}):
            raise ValueError(
                f"Scène(s) inconnue(s) pour la profondeur : {', '.join(str(n + 1) for n in wrong_scene)} "
                f"(la vidéo en a {count})."
            )
        if wrong_value := sorted({v for v in body.depth_choices.values() if v not in ("soft", "strong", "flat")}):
            raise ValueError(f"Profondeur inconnue : {', '.join(wrong_value)} (choix : soft, strong, flat).")


def _kept(body: AssemblyChoice, previous: AssemblyOptions, name: str) -> Any:
    """The value of ``name`` in the request when it mentions it, else the one already stored."""
    return getattr(body, name) if name in body.model_fields_set else getattr(previous, name)


def store(run_dir: Path, settings: Settings, body: AssemblyChoice) -> None:
    """Keep the choices (free): the next « Assembler » applies them. The pauses change the voice and its timings at
    once, so that they are heard in the preview.

    Raises:
        ValueError: an unknown scene, move or depth; nothing is written.
    """
    _check(body, len(run_files.read_script(run_dir).get("scenes") or []))
    with run_lock(run_dir, "assembly"):
        # Read under the lock: a field the request does not mention keeps its value.
        previous = AssemblyOptions.load(run_dir)
        AssemblyOptions(
            flash_scenes=sorted(set(body.flash_scenes)),
            music=body.music if "music" in body.model_fields_set else previous.music,
            camera_moves=_kept(body, previous, "camera_moves") or None,
            transition_scenes=sorted(set(_kept(body, previous, "transition_scenes") or [])) or None,
            depth_choices=_kept(body, previous, "depth_choices") or None,
            pauses=_kept(body, previous, "pauses"),
        ).save(run_dir)
        if "pauses" in body.model_fields_set and apply_pauses(run_dir, settings):
            captions = run_dir / CAPTIONS
            if captions.exists():
                CaptionsGenerator(settings).generate(
                    Timeline.load(run_dir / TIMELINE), captions, run_files.read_script(run_dir).get("scenes") or []
                )
