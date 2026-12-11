"""The user's own folders of sounds and music (ticket #150): referenced where they are, never copied.

Every access goes through here so that a folder that is missing, empty or refused by macOS (Documents, Desktop,
Downloads, an external disk) never raises: the caller gets nothing and a French sentence that says what to do.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

NO_ACCESS = (
    "L'app n'a pas accès à ce dossier : autorisez-la dans Réglages Système > Confidentialité et sécurité > "
    "Fichiers et dossiers."
)
MUSIC_EXTENSIONS = (".mp3", ".m4a", ".wav", ".flac", ".ogg")
#: More files than this in the music folder are ignored (the Montage page would be unreadable).
MUSIC_LIMIT = 200


def expand(value: str) -> Path | None:
    """The folder written in a setting (``~`` accepted), or None when the setting is empty."""
    text = value.strip()
    return Path(text).expanduser() if text else None


def check_absolute(value: str) -> str:
    """The setting itself, or a ValueError (French) when it is not an absolute path. Empty = no folder."""
    path = expand(value)
    if path is not None and not path.is_absolute():
        raise ValueError("chemin absolu attendu (par exemple /Users/vous/Musique/Bruitages ou ~/Musique)")
    return value.strip()


def listing(folder: Path, extensions: tuple[str, ...]) -> tuple[list[Path], str]:
    """The usable files of ``folder`` (not recursive, visible, readable), sorted by name, and a French problem.

    The problem is empty when the folder could be read (even if it holds nothing).
    """
    try:
        if not folder.is_dir():
            return [], f"Dossier introuvable : {folder} (disque débranché ou dossier déplacé ?)"
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except PermissionError:
        return [], NO_ACCESS
    except OSError as error:
        return [], f"Dossier illisible : {error.strerror or error}"
    files: list[Path] = []
    for entry in entries:
        try:
            if entry.name.startswith(".") or entry.suffix.lower() not in extensions or not entry.is_file():
                continue
            entry.stat()
        except OSError:
            continue
        files.append(entry)
    return files, ""


@dataclass(frozen=True)
class FolderState:
    """What the settings page shows under a folder field."""

    defined: bool = False
    exists: bool = False
    count: int = 0
    message: str = ""
