"""What the edit adds to the scenes: the flashes and the camera moves chosen at the Montage (ticket #82).

Everything here happens **inside** a scene: no effect moves a cut, shortens a scene or
overlaps two scenes, so the image changes exactly when the voice changes scene (``timeline.json`` stays the source
of truth). The positions are computed from the real timings, without any API call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...core.assembly_options import AssemblyOptions
from ...core.config import Settings
from ...core.emphasis import find_emphasis
from ...core.timeline import Timeline
from .transitions import limit_transitions


@dataclass(frozen=True)
class Background:
    """The background sound of one scene (#276): where it starts in the video and how long it is heard."""

    path: Path
    start: float
    length: float


@dataclass
class SceneEffects:
    """What one scene gets: whether it opens with a flash, and its camera move."""

    flash: bool = False
    #: The scene slides in over the last frame of the one before (#306).
    transition: bool = False
    #: The move chosen for this scene (``in``, ``out``, ``left``, ``right``, ``none``); None = automatic.
    camera_move: str | None = None


@dataclass
class Effects:
    scenes: list[SceneEffects] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: The depth chosen by scene (#422). Apart from ``SceneEffects``, whose content is in the preview fingerprints.
    depth: dict[int, str] = field(default_factory=dict)


def scene_starts(durations: list[float]) -> list[float]:
    starts: list[float] = []
    total = 0.0
    for duration in durations:
        starts.append(total)
        total += duration
    return starts


#: Photosensitivity safety (WCAG 2.3.1): never more than this many flashes in any one second of the video.
MAX_FLASHES_PER_SECOND = 3


def limit_flashes(flash_scenes: list[int], starts: list[float]) -> tuple[list[int], list[str]]:
    """The flash scenes kept so that no window of one second holds more than :data:`MAX_FLASHES_PER_SECOND` flashes.

    The first flashes of a window are kept and the extra ones removed (so a run of very short scenes keeps its
    first three). A flash happens at the start of its scene: only ``starts`` matter, so neither the duration of the
    video nor a cut moves. Returns the kept scenes and a French warning when some were removed.
    """
    wanted = sorted({i for i in flash_scenes if 0 <= i < len(starts)}, key=lambda i: starts[i])
    kept: list[int] = []
    removed: list[int] = []
    for index in wanted:
        recent = [i for i in kept if starts[index] - starts[i] <= 1.0]
        if len(recent) >= MAX_FLASHES_PER_SECOND:
            removed.append(index)
        else:
            kept.append(index)
    if not removed:
        return sorted(kept), []
    names = ", ".join(str(i + 1) for i in sorted(removed))
    plural = len(removed) > 1
    return sorted(kept), [
        f"flash retiré{'s' if plural else ''} en scène{'s' if plural else ''} {names} : "
        f"pas plus de {MAX_FLASHES_PER_SECOND} flashs par seconde (sécurité pour les personnes photosensibles)"
    ]


def key_words(scenes: list[dict[str, Any]], timeline: Timeline) -> tuple[dict[int, int], list[str]]:
    """Scene index → index (in ``timeline.words``) of its key word, and a warning for each one not found."""
    found: dict[int, int] = {}
    warnings: list[str] = []
    offset = 0
    for scene in timeline.scenes:
        index = scene.index
        emphasis = str(scenes[index].get("emphasis") or "").strip() if 0 <= index < len(scenes) else ""
        if emphasis:
            local = find_emphasis(scene.words, emphasis)
            if local is None:
                warnings.append(f"scène {index + 1} : mot clé « {emphasis} » introuvable dans le texte lu")
            else:
                found[index] = offset + local
        offset += len(scene.words)
    return found, warnings


def build_effects(
    settings: Settings,
    timeline: Timeline,
    scenes: list[dict[str, Any]],
    options: AssemblyOptions | None = None,
) -> Effects:
    """The flashes and camera moves of a video, from the real timings of its scenes, and what to warn about."""
    options = options or AssemblyOptions()
    starts = scene_starts([scene.duration for scene in timeline.scenes])
    count = len(starts)
    effects = Effects(scenes=[SceneEffects() for _ in range(count)])
    effects.warnings = key_words(scenes, timeline)[1]
    effects.depth = dict(options.depth_choices or {})
    for index, move in (options.camera_moves or {}).items():
        if 0 <= index < count:
            effects.scenes[index].camera_move = move
    if 0 in options.flash_scenes:
        # The opening has no fade-in, not even a white one: the first image must be readable at once (#110).
        effects.warnings.append("pas de flash en scène 1 : la première image doit être lisible tout de suite")
    transitions, transition_warnings = limit_transitions(options.transition_scenes or [], count)
    effects.warnings += transition_warnings
    for index in transitions:
        effects.scenes[index].transition = True
    both = sorted(set(transitions) & set(options.flash_scenes))
    if both:
        names = ", ".join(str(i + 1) for i in both)
        effects.warnings.append(f"flash ignoré en scène {names} : la coupure a déjà une transition")
    flashes, flash_warnings = limit_flashes(
        [i for i in options.flash_scenes if 0 < i < count and i not in transitions], starts
    )
    effects.warnings += flash_warnings
    for index in flashes:
        effects.scenes[index].flash = True
    return effects
