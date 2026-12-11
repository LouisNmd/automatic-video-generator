"""The background music of a video: a small CC0 catalogue shipped with the app, chosen per video (ticket #94).

Where the music comes from, in order:

1. the choice of the video (``assembly.json`` > ``music``): ``"none"`` or ``""`` = no music, a catalogue ``id``, or
   ``"mine"`` (the user's own file, ``assembler.music_path``, when it exists);
2. else the general setting ``assembler.music_default`` (same values; ``""`` = the user's own file if there is one,
   else no music: what the app did before the catalogue existed);
3. an unknown ``id`` (a track that was removed) gives step 2 with a warning, never an error.

The catalogue is instrumental only (``vocals`` is required and ``true`` is refused): lyrics hurt verbal
memory and comprehension, and our videos rely on the voice (#107).

Nothing here touches the duration of a video: the music is mixed under the voice and never sets the length.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from loguru import logger
from pydantic import BaseModel, ValidationError

from .config import Settings, data_path, resource_path

NONE = "none"
MINE = "mine"
CATALOG = "assets/music/catalog.json"
#: The moods of the catalogue, in the order the app shows them.
MOODS = ("Mystère", "Tension", "Léger et curieux", "Épique")
MINE_MOOD = "Ma musique"


class MusicTrack(BaseModel):
    """One track of ``assets/music/catalog.json``."""

    id: str
    title: str
    artist: str
    #: Mood, in French, as shown in the app (one of :data:`MOODS`).
    mood: str
    #: Length of the prepared file, in seconds.
    duration: float
    #: Name of the file in ``assets/music/``.
    file: str
    url: str = ""
    license: str = "CC0-1.0"
    downloaded: str | None = None
    processing: str = ""
    #: Where the music starts in the file (skips a long intro), in seconds.
    start_seconds: float = 0.0
    #: Whether the track has sung words. Required (an entry without it is left out): lyrics compete with the
    #: voice-over (ticket #107), so a track with ``vocals: true`` is never offered.
    vocals: bool


@dataclass(frozen=True)
class MusicChoice:
    """What a video plays: the file (None = no music), where it starts, and what to show or warn about."""

    id: str
    path: Path | None = None
    start: float = 0.0
    title: str = ""
    artist: str = ""
    license: str = ""
    warning: str | None = None


def load_catalog() -> list[MusicTrack]:
    """The shipped tracks. Tolerant: a missing or damaged file, or an entry whose file is missing, is left out."""
    try:
        raw = json.loads(resource_path(CATALOG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    tracks: list[MusicTrack] = []
    for entry in raw if isinstance(raw, list) else []:
        try:
            track = MusicTrack.model_validate(entry)
        except ValidationError as error:
            logger.warning(f"Musique ignorée (entrée du catalogue illisible) : {error.errors()[0]['msg']}")
            continue
        if track.vocals:
            logger.warning(
                f"Musique « {track.id} » ignorée : elle a des paroles. Seules les musiques instrumentales "
                "sont acceptées (des paroles chantées gênent la compréhension de la voix)."
            )
        elif track_path(track).is_file():
            tracks.append(track)
        else:
            logger.warning(f"Musique « {track.id} » ignorée : fichier {track.file} introuvable dans assets/music")
    return tracks


def track_path(track: MusicTrack) -> Path:
    return resource_path(f"assets/music/{track.file}")


def user_music(settings: Settings) -> Path | None:
    """The user's own music (``assembler.music_path`` in the data folder), when the file exists."""
    path = data_path(settings.assembler.music_path)
    return path if path.is_file() else None


def resolve_music(settings: Settings, choice: str | None) -> MusicChoice:
    """The music of a video from its choice (see the module docstring)."""
    warning: str | None = None
    if choice is not None:
        wanted = choice.strip()
        if wanted in ("", NONE):
            return MusicChoice(NONE)
        found = _find(settings, wanted)
        if found is not None:
            return found
        warning = f"la musique « {wanted} » n'existe plus : musique par défaut utilisée"
    default = settings.assembler.music_default.strip()
    if default == NONE:
        return _with_warning(MusicChoice(NONE), warning)
    if default not in ("", MINE):
        found = _find(settings, default)
        if found is not None:
            return _with_warning(found, warning)
        warning = warning or f"la musique par défaut « {default} » n'existe plus"
    return _with_warning(_find(settings, MINE) or MusicChoice(NONE), warning)


def _with_warning(choice: MusicChoice, warning: str | None) -> MusicChoice:
    return choice if warning is None else MusicChoice(**{**choice.__dict__, "warning": warning})


def _find(settings: Settings, wanted: str) -> MusicChoice | None:
    """The music named ``wanted`` (a catalogue id or ``"mine"``), or None when it does not exist."""
    if wanted == MINE:
        mine = user_music(settings)
        return MusicChoice(MINE, mine, 0.0, MINE_MOOD, "", "") if mine else None
    for track in load_catalog():
        if track.id == wanted:
            return MusicChoice(
                track.id, track_path(track), track.start_seconds, track.title, track.artist, track.license
            )
    return None


def credit_line(choice: MusicChoice) -> str | None:
    """The optional credit (``assembler.music_credit``): none for the user's own music or without music."""
    if choice.path is None or choice.id == MINE:
        return None
    return (
        f"Musique : {choice.title} – {choice.artist} ({'CC0' if choice.license.startswith('CC0') else choice.license})"
    )
