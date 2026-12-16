"""What the edit adds to the scenes: key-word impacts, flashes and the sound design (ticket #82).

Everything here happens **inside** a scene or on top of the audio: no effect moves a cut, shortens a scene or
overlaps two scenes, so the image changes exactly when the voice changes scene (``timeline.json`` stays the source
of truth). The positions are computed from the real timings, without any API call.
"""

from __future__ import annotations

import json
import unicodedata
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import run_state as rs
from . import user_folders
from .config import Settings, data_path, resource_path
from .motion_writer import write_json_atomic
from .timeline import Timeline, WordTiming

SoundKind = Literal["whoosh", "impact", "riser"]
SFX_KINDS: tuple[SoundKind, ...] = ("whoosh", "impact", "riser")
#: Where the « hit » of a sound is in its file when the sources do not say (seconds, or a share of its length):
#: a whoosh peaks in its middle (centred on the cut), an impact on its first instant, a riser at its very end.
DEFAULT_PEAK: dict[str, float] = {"whoosh": 0.5, "impact": 0.0, "riser": 1.0}
SFX_EXTENSIONS = (".wav", ".mp3", ".ogg", ".flac", ".m4a")
SOURCES_FILE = "sources.json"
#: A key word is a word or a short group.
EMPHASIS_MAX_WORDS = 3


CAMERA_MOVES = ("in", "out", "left", "right", "none")


class AssemblyOptions(BaseModel):
    """The choices made for one video in the Montage stage (``assembly.json``); absent = the defaults."""

    #: Scenes (0-based) that start with a white flash. Empty = no flash.
    flash_scenes: list[int] = Field(default_factory=list)
    #: Sound design for this video; None = the global setting.
    sfx: bool | None = None
    #: Background music: None = the default one, ``"none"`` / ``""`` = none, else a catalogue id or ``"mine"``.
    music: str | None = None
    #: Scenes (1 to N-1) whose entry, the cut that leads to them, gets a whoosh. None = automatic
    #: (``assembler.sfx.whoosh_on``); an empty list = no whoosh. A chosen whoosh is never removed by the cap (#158).
    whoosh_scenes: list[int] | None = None
    #: Camera move of a still scene (index → ``in``, ``out``, ``left``, ``right`` or ``none``); None or a scene
    #: that is absent = the automatic alternation of ``assembler.ken_burns_moves`` (#161). Hidden from the edit
    #: fingerprint while empty.
    camera_moves: dict[int, str] | None = None
    #: Scenes (0-based) whose key word triggers neither the camera push nor the impact sound; None = none (#161).
    impact_off_scenes: list[int] | None = None
    #: A brief impact on the action of the first scene (its trigger word), kept before every other automatic sound
    #: and never on the very first spoken word (#191). Left out of the edit fingerprint while it stays on.
    opening_sound: bool = True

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


@dataclass
class SceneEffects:
    """What one scene gets: the frame (from its start) of the key-word impact, and whether it opens with a flash."""

    impact_frame: int | None = None
    flash: bool = False
    #: The move chosen for this scene (``in``, ``out``, ``left``, ``right``, ``none``); None = automatic.
    camera_move: str | None = None


@dataclass
class Sound:
    kind: SoundKind
    #: Where the sound starts in the video, in seconds.
    start: float
    #: For a riser: how long it is kept up to its peak (it is cut at its beginning when the scene before is short).
    length: float = 0.0
    #: The sound file chosen for this sound (a variant of its kind), and how much of its beginning is skipped.
    file: Path | None = None
    skip: float = 0.0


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


def sfx_enabled(settings: Settings, options: AssemblyOptions | None) -> bool:
    if options is not None and options.sfx is not None:
        return options.sfx
    return settings.assembler.sfx.enabled


@dataclass(frozen=True)
class SfxFile:
    """One variant of a sound: its file, its real length and the instant of its « hit » (seconds from its start)."""

    kind: SoundKind
    path: Path
    name: str
    duration: float
    peak: float


def _file_duration(path: Path) -> float:
    """Real length of a sound file. WAV is read directly; another format goes through ffprobe."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as handle:
                return handle.getnframes() / float(handle.getframerate())
        except (wave.Error, EOFError, OSError):
            pass
    from .utils import probe_duration

    return probe_duration(path)


def _sources() -> dict[str, dict[str, Any]]:
    """The notes of the shipped sounds (``assets/sfx/sources.json``) by file name; tolerant: missing = empty."""
    try:
        entries = json.loads(resource_path(f"assets/sfx/{SOURCES_FILE}").read_text(encoding="utf-8"))
        return {str(entry["file"]): entry for entry in entries}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _folder_files(folder: Path) -> list[Path]:
    """The sounds of a folder; one that cannot be read (missing, refused by macOS) gives none, never an error."""
    return user_folders.listing(folder, SFX_EXTENSIONS)[0]


#: A sound of the user longer than this is warned about: its hit would be badly placed (no peak is known).
MAX_USER_SFX_SECONDS = 4.0


def sfx_folder(settings: Settings) -> Path | None:
    """The folder of sounds of the settings (``assembler.sfx.folder``), or None."""
    return user_folders.expand(settings.assembler.sfx.folder)


def _is_shipped(path: Path) -> bool:
    try:
        return path.resolve().is_relative_to(resource_path("assets/sfx").resolve())
    except OSError:
        return False


def sfx_variants(kind: SoundKind, folder: Path | None = None) -> list[SfxFile]:
    """The variants of a sound, in a fixed order (by file name).

    The user's own sounds replace the ones of the app, per type: the first of these that holds a file wins and
    replaces **all** the variants of the app: ``<folder>/<kind>/`` (the folder of the settings), then
    ``<data>/assets/sfx/<kind>/``, then the former single ``<data>/assets/sfx/<kind>.wav``, then the app's own.
    """
    user, shipped = data_path("assets/sfx"), resource_path("assets/sfx")
    candidates: list[list[Path]] = [
        _folder_files(folder / kind) if folder is not None else [],
        _folder_files(user / kind),
        [user / f"{kind}.wav"] if (user / f"{kind}.wav").is_file() else [],
        _folder_files(shipped / kind),
        [shipped / f"{kind}.wav"] if (shipped / f"{kind}.wav").is_file() else [],
    ]
    paths = next((files for files in candidates if files), [])
    notes = _sources()  # the notes of the app's own files (by name); the user's files have none
    variants: list[SfxFile] = []
    for path in paths:
        name = f"{kind}/{path.name}" if path.parent.name == kind else path.name
        duration = _file_duration(path)
        note = notes.get(name, {}) if _is_shipped(path) else {}
        peak = (
            float(note["peak_seconds"])
            if "peak_seconds" in note
            else DEFAULT_PEAK[kind] * (duration if kind != "impact" else 1.0)
        )
        variants.append(SfxFile(kind, path, name, duration, min(max(peak, 0.0), duration)))
    return variants


def sfx_signature(folder: Path | None = None) -> list[list[str | int]]:
    """Which sound files an edit would use: part of the fingerprint of the Montage stage.

    The app's own files count by name and size (as before); a file of the user also by place and modification time,
    so that replacing a file, or the folder, makes the edit stale.
    """
    rows: list[list[str | int]] = []
    for kind in SFX_KINDS:
        for variant in sfx_variants(kind, folder):
            stat = variant.path.stat()
            row: list[str | int] = [variant.name, stat.st_size]
            if not _is_shipped(variant.path):
                row += [str(variant.path.parent), stat.st_mtime_ns]
            rows.append(row)
    return rows


def sfx_folder_warnings(settings: Settings) -> list[str]:
    """What is wrong with the folder of sounds of the settings (empty when none is set or all is well)."""
    folder = sfx_folder(settings)
    if folder is None:
        return []
    problem = user_folders.listing(folder, ())[1]
    if problem == user_folders.NO_ACCESS:
        return [f"{problem} Les sons de l'app sont utilisés."]
    if problem:
        return [f"le dossier de bruitages {folder} est introuvable : les sons de l'app sont utilisés"]
    for kind in SFX_KINDS:
        if user_folders.listing(folder / kind, SFX_EXTENSIONS)[1] == user_folders.NO_ACCESS:
            return [f"{user_folders.NO_ACCESS} Les sons de l'app sont utilisés."]
    return []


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


def _beat_changes(scenes: list[dict[str, Any]], index: int) -> bool:
    """Whether scene ``index`` opens a new beat (event boundary); no beat counts as a change."""
    if index >= len(scenes):
        return True
    before, now = scenes[index - 1].get("beat"), scenes[index].get("beat")
    return not before or not now or before != now


def auto_whoosh_scenes(scenes: list[dict[str, Any]], settings: Settings) -> list[int]:
    """The scenes whose entry the automatic rule gives a whoosh: what the screen proposes and ``build_effects`` uses.

    Scene 0 has no cut before it. With ``whoosh_on: beats`` only the scenes that open a new beat qualify.
    """
    on = settings.assembler.sfx.whoosh_on
    return [i for i in range(1, len(scenes)) if on == "all" or _beat_changes(scenes, i)]


def _count_removed(removed: list[Sound]) -> str:
    """« 3 whoosh, 2 impacts »: what the cap took out, so that the loss is not discreet."""
    names = {"whoosh": ("whoosh", "whoosh"), "impact": ("impact", "impacts"), "riser": ("montée", "montées")}
    parts = []
    for kind in SFX_KINDS:
        n = sum(1 for sound in removed if sound.kind == kind)
        if n:
            parts.append(f"{n} {names[kind][0 if n == 1 else 1]}")
    return ", ".join(parts)


#: The opening sound starts at least this long after the first spoken word, so it never covers the first word (#191).
OPENING_SOUND_AFTER = 0.25


def _opening_instant(scenes: list[dict[str, Any]], timeline: Timeline, options: AssemblyOptions) -> float | None:
    """The instant (seconds in the video) of the action of the first scene, or None when it gets no sound."""
    if not options.opening_sound or not scenes or not timeline.scenes:
        return None
    trigger = (scenes[0].get("staging") or {}).get("trigger")
    words = timeline.scenes[0].words
    if not trigger or not words:
        return None
    found = find_emphasis(words, trigger)
    if found is None or words[found].start < words[0].start + OPENING_SOUND_AFTER:
        return None
    return words[found].start


def build_effects(
    settings: Settings,
    timeline: Timeline,
    scenes: list[dict[str, Any]],
    options: AssemblyOptions | None = None,
    essential_scenes: set[int] | None = None,
) -> Effects:
    """The impacts, flashes and sounds of a video, from the real timings of its scenes.

    ``essential_scenes``: the scenes (0-based) that say an essential piece of information (``Script.essentials``);
    their key-word impact is kept first when ``assembler.sfx.max_per_video`` forces a choice.
    """
    options = options or AssemblyOptions()
    cfg = settings.assembler
    durations = [scene.duration for scene in timeline.scenes]
    starts = scene_starts(durations)
    count = len(durations)
    effects = Effects(scenes=[SceneEffects() for _ in range(count)])
    key, effects.warnings = key_words(scenes, timeline)
    words = timeline.words
    impact_off = set(options.impact_off_scenes or [])
    key = {index: word_index for index, word_index in key.items() if index not in impact_off}
    for index, word_index in key.items():
        frame = round((words[word_index].start - starts[index]) * cfg.fps)
        effects.scenes[index].impact_frame = max(0, frame)
    for index, move in (options.camera_moves or {}).items():
        if 0 <= index < count:
            effects.scenes[index].camera_move = move
    if 0 in options.flash_scenes:
        # The opening has no fade-in, not even a white one: the first image must be readable at once (#110).
        effects.warnings.append("pas de flash en scène 1 : la première image doit être lisible tout de suite")
    flashes, flash_warnings = limit_flashes([i for i in options.flash_scenes if 0 < i < count], starts)
    effects.warnings += flash_warnings
    for index in flashes:
        effects.scenes[index].flash = True

    if not sfx_enabled(settings, options):
        return effects
    effects.warnings += sfx_folder_warnings(settings)
    banks: dict[SoundKind, list[SfxFile]] = {kind: sfx_variants(kind, sfx_folder(settings)) for kind in SFX_KINDS}
    for kind, variants in banks.items():
        if not variants:
            effects.warnings.append(f"aucun son « {kind} » dans assets/sfx : ces sons sont ignorés")
        for variant in variants:
            if variant.duration > MAX_USER_SFX_SECONDS and not _is_shipped(variant.path):
                effects.warnings.append(
                    f"le son perso {variant.path.name} dure {variant.duration:.1f} s : le coup risque d'être mal "
                    f"placé (au-delà de {MAX_USER_SFX_SECONDS:g} s)"
                )

    def pick(kind: SoundKind, n: int) -> SfxFile | None:
        """Variant number ``n`` of ``kind``: the same every time for the same video, never twice in a row."""
        variants = banks[kind]
        return variants[n % len(variants)] if variants else None

    def add(kind: SoundKind, n: int, anchor: float, length: float = 0.0) -> None:
        chosen = pick(kind, n)
        if chosen is None:
            return
        if kind == "riser":
            # Ends on its peak at ``anchor``; cut at its beginning when the scene before is shorter than the riser.
            kept = min(length, chosen.peak)
            effects.sounds.append(Sound(kind, anchor - kept, kept, chosen.path, chosen.peak - kept))
        else:
            effects.sounds.append(Sound(kind, max(0.0, anchor - chosen.peak), 0.0, chosen.path, 0.0))

    # (priority, instant, sound): the lower the priority number, the more the sound is worth keeping.
    ranked: list[tuple[int, float, Sound]] = []

    def collect(priority: int, instant: float, kind: SoundKind, n: int, length: float = 0.0) -> None:
        before = len(effects.sounds)
        add(kind, n, instant, length)
        ranked.extend((priority, instant, sound) for sound in effects.sounds[before:])
        del effects.sounds[before:]

    essential = essential_scenes or set()
    # Whooshs: the ones the user chose go straight in (outside the cap); else the automatic rule competes for the
    # places, those at a change of beat before the other impacts, the others after them (#158).
    if options.whoosh_scenes is not None:
        for index in sorted({i for i in options.whoosh_scenes if 0 < i < count}):
            add("whoosh", index - 1, starts[index])
    else:
        for index in (i for i in auto_whoosh_scenes(scenes, settings) if i < count):
            collect(3 if _beat_changes(scenes, index) else 5, starts[index], "whoosh", index - 1)
    opening = _opening_instant(scenes, timeline, options)
    if opening is not None:
        collect(1, opening, "impact", 0)
    elif options.opening_sound and scenes and (scenes[0].get("staging") or {}).get("trigger"):
        effects.warnings.append(
            "pas de bruitage d'ouverture : le mot déclencheur de la scène 1 est le premier mot dit "
            "(le son couvrirait la voix) ou n'a pas été trouvé"
        )
    impacts = [
        (2 if index in essential else 4, words[word_index].start)
        for index, word_index in key.items()
        if not (index == 0 and opening is not None)
    ]
    impacts += [(4, starts[index]) for index in range(count) if effects.scenes[index].flash]
    for n, (priority, instant) in enumerate(sorted(impacts, key=lambda item: item[1])):
        collect(priority, instant, "impact", n)
    turn = next((i for i, scene in enumerate(scenes[:count]) if scene.get("beat") == "turn"), None)
    if turn is not None and turn >= 1:
        riser = pick("riser", turn)
        wanted = min(cfg.sfx.riser_seconds, durations[turn - 1])
        collect(1, starts[turn], "riser", turn, wanted if riser is not None else 0.0)
    ranked.sort(key=lambda item: (item[0], item[1]))
    kept = ranked[: cfg.sfx.max_per_video]
    if len(ranked) > len(kept):
        removed = _count_removed([sound for _, _, sound in ranked[cfg.sfx.max_per_video :]])
        verb = "retiré" if removed.startswith("1 ") and "," not in removed else "retirés"
        effects.warnings.append(
            f"{removed} {verb} : plafond de {cfg.sfx.max_per_video} bruitages automatiques par vidéo ; "
            "un whoosh choisi à l'assemblage est toujours gardé"
        )
    effects.sounds = sorted([*effects.sounds, *(sound for _, _, sound in kept)], key=lambda sound: sound.start)
    return effects
