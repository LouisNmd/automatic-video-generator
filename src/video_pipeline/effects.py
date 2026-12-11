"""What the edit adds to the scenes: key-word impacts, flashes and the sound design (ticket #82).

Everything here happens **inside** a scene or on top of the audio: no effect moves a cut, shortens a scene or
overlaps two scenes, so the image changes exactly when the voice changes scene (``timeline.json`` stays the source
of truth). The positions are computed from the real timings, without any API call.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import run_state as rs
from .config import Settings, data_path, resource_path
from .motion_writer import write_json_atomic
from .timeline import Timeline, WordTiming

SoundKind = Literal["whoosh", "impact", "riser"]
SFX_KINDS: tuple[SoundKind, ...] = ("whoosh", "impact", "riser")
#: Length of the shipped sounds (seconds): a whoosh is centred on the cut, an impact starts on its word.
WHOOSH_SECONDS = 0.5
RISER_FILE_SECONDS = 1.5
#: A key word is a word or a short group.
EMPHASIS_MAX_WORDS = 3


class AssemblyOptions(BaseModel):
    """The choices made for one video in the Montage stage (``assembly.json``); absent = the defaults."""

    #: Scenes (0-based) that start with a white flash. Empty = no flash.
    flash_scenes: list[int] = Field(default_factory=list)
    #: Sound design for this video; None = the global setting.
    sfx: bool | None = None
    #: Background music: None = the default one, ``"none"`` / ``""`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None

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


@dataclass
class SceneEffects:
    """What one scene gets: the frame (from its start) of the key-word impact, and whether it opens with a flash."""

    impact_frame: int | None = None
    flash: bool = False


@dataclass
class Sound:
    kind: SoundKind
    #: Where the sound starts in the video, in seconds.
    start: float
    #: For a riser: how long its end is kept (the riser is cut at its beginning when the scene before is short).
    length: float = 0.0


@dataclass
class Effects:
    scenes: list[SceneEffects] = field(default_factory=list)
    sounds: list[Sound] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def scene_starts(durations: list[float]) -> list[float]:
    starts: list[float] = []
    total = 0.0
    for duration in durations:
        starts.append(total)
        total += duration
    return starts


def sfx_enabled(settings: Settings, options: AssemblyOptions | None) -> bool:
    if options is not None and options.sfx is not None:
        return options.sfx
    return settings.assembler.sfx.enabled


def sfx_path(kind: SoundKind) -> Path | None:
    """The sound file: the user's own in the data folder wins over the one shipped with the app."""
    for candidate in (data_path(f"assets/sfx/{kind}.wav"), resource_path(f"assets/sfx/{kind}.wav")):
        if candidate.exists():
            return candidate
    return None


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
    """The impacts, flashes and sounds of a video, from the real timings of its scenes."""
    options = options or AssemblyOptions()
    cfg = settings.assembler
    durations = [scene.duration for scene in timeline.scenes]
    starts = scene_starts(durations)
    count = len(durations)
    effects = Effects(scenes=[SceneEffects() for _ in range(count)])
    key, effects.warnings = key_words(scenes, timeline)
    words = timeline.words
    for index, word_index in key.items():
        frame = round((words[word_index].start - starts[index]) * cfg.fps)
        effects.scenes[index].impact_frame = max(0, frame)
    for index in options.flash_scenes:
        if 0 <= index < count:
            effects.scenes[index].flash = True

    if not sfx_enabled(settings, options):
        return effects
    for index in range(1, count):
        effects.sounds.append(Sound("whoosh", max(0.0, starts[index] - WHOOSH_SECONDS / 2)))
    for word_index in key.values():
        effects.sounds.append(Sound("impact", words[word_index].start))
    for index in range(count):
        if effects.scenes[index].flash:
            effects.sounds.append(Sound("impact", starts[index]))
    turn = next((i for i, scene in enumerate(scenes[:count]) if scene.get("beat") == "turn"), None)
    if turn is not None and turn >= 1:
        length = min(cfg.sfx.riser_seconds, RISER_FILE_SECONDS, durations[turn - 1])
        effects.sounds.append(Sound("riser", starts[turn] - length, length))
    return effects
