"""What the edit adds to the scenes: the flashes and the camera moves chosen at the Montage (ticket #82).

Everything here happens **inside** a scene: no effect moves a cut, shortens a scene or
overlaps two scenes, so the image changes exactly when the voice changes scene (``timeline.json`` stays the source
of truth). The positions are computed from the real timings, without any API call.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from . import run_state as rs
from .config import Settings
from .motion_writer import write_json_atomic
from .timeline import Timeline, WordTiming
from .transitions import limit_transitions

#: A key word is a word or a short group.
EMPHASIS_MAX_WORDS = 3


CAMERA_MOVES = ("in", "out", "left", "right", "none")


class AssemblyOptions(BaseModel):
    """The choices made for one video in the Montage stage (``assembly.json``); absent = the defaults."""

    #: Scenes (0-based) that start with a white flash. Empty = no flash.
    flash_scenes: list[int] = Field(default_factory=list)
    #: Background music: None = the default one, ``"none"`` / ``""`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: Camera move of a still scene (index → ``in``, ``out``, ``left``, ``right`` or ``none``); None or a scene
    #: that is absent = the automatic alternation of ``assembler.ken_burns_moves`` (#161). Hidden from the edit
    #: fingerprint while empty.
    camera_moves: dict[int, str] | None = None
    #: Scenes (0-based) that slide in over the last frame of the one before (#306); None = no transition. Hidden
    #: from the edit fingerprint while empty.
    transition_scenes: list[int] | None = None

    @classmethod
    def load(cls, run_dir: Path) -> AssemblyOptions:
        """Tolerant: a missing or hand-broken file means « defaults »."""
        try:
            return cls.model_validate(json.loads((run_dir / rs.ASSEMBLY).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def save(self, run_dir: Path) -> None:
        write_json_atomic(run_dir / rs.ASSEMBLY, self.model_dump())


def normalize(word: str) -> str:
    """Lower-case letters and digits only, without accents: « Soudain, » and « soudain » are the same word."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(c for c in decomposed if c.isalnum() and not unicodedata.combining(c))


def emphasis_words(emphasis: str) -> list[str]:
    return [token for token in (normalize(part) for part in emphasis.split()) if token]


def find_emphasis(words: list[WordTiming], emphasis: str) -> int | None:
    """Index (in ``words``) of the first word where the key word, or group of words, is spoken."""
    wanted = emphasis_words(emphasis)
    if not wanted:
        return None
    heard = [normalize(word.text) for word in words]
    for start in range(len(heard) - len(wanted) + 1):
        if heard[start : start + len(wanted)] == wanted:
            return start
    return None


def emphasis_problem(text: str, emphasis: str) -> str | None:
    """Why ``emphasis`` cannot be the key word of a scene reading ``text`` (French), or None when it can."""
    wanted = emphasis_words(emphasis)
    if not wanted:
        return None
    if len(wanted) > EMPHASIS_MAX_WORDS:
        return f"le mot clé fait {len(wanted)} mots, {EMPHASIS_MAX_WORDS} au plus"
    spoken = [normalize(word) for word in text.split()]
    if not any(spoken[i : i + len(wanted)] == wanted for i in range(len(spoken))):
        return f"le mot clé « {emphasis.strip()} » n'est pas dans le texte de la scène"
    return None


def trigger_problem(text: str, trigger: str) -> str | None:
    """Why ``trigger`` cannot be the trigger word of a scene reading ``text`` (French), or None when it can.

    Same comparison as the key word (accents, case and punctuation do not count), but exactly one word.
    """
    wanted = emphasis_words(trigger)
    if not wanted:
        return "mot déclencheur vide : choisis un mot du texte de la scène"
    if len(wanted) > 1:
        return f"le mot déclencheur fait {len(wanted)} mots, un seul est attendu"
    spoken = [normalize(word) for word in text.split()]
    if wanted[0] not in spoken:
        return f"le mot déclencheur « {trigger.strip()} » n'est pas dans le texte de la scène"
    return None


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
