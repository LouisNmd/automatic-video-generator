"""Versions of an image that was replaced (#238): nothing generated is ever deleted.

Before an image is replaced (redrawn, dropped by hand, composed from the layers), its file is **moved** to
``visuals/_remplacées/`` and one :class:`Version` is written to ``visuals/history.json`` (additive: a run without
history loads without error, the images already overwritten before this feature are lost). Going back to a version is
free: the current image joins the history and the chosen file takes its place as a choice of the person
(``kind = manuel``), so the next ``resume`` keeps it and never redraws it.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from loguru import logger
from pydantic import BaseModel, Field

from ....core.files import write_text_atomic
from ....core.hashing import sha256_file as _sha
from ....core.run_lock import run_lock
from .models import MANUAL, ImageEntry

HISTORY = "history.json"
REPLACED_DIR = "_remplacées"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


class Version(BaseModel):
    """An image that is no longer the current one of its place."""

    id: str
    #: Path relative to the visuals folder (``_remplacées/scene_03.v1.png``).
    file: str
    #: How it was obtained: ``generated``, ``composed`` or ``manuel`` (dropped by hand).
    kind: str = "generated"
    prompt: str = ""
    key: str = ""
    sha256: str | None = None
    #: ISO date of the moment it was set aside.
    date: str = ""


class History(BaseModel):
    #: Versions by place: ``scene_03``, ``cast/edward``, ``layers/<id>``; oldest first.
    images: dict[str, list[Version]] = Field(default_factory=dict)


def load(visuals_dir: Path) -> History:
    """The history, empty when there is none or when the file cannot be read (never an error)."""
    path = visuals_dir / HISTORY
    if not path.exists():
        return History()
    try:
        return History.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        logger.warning("Historique des images illisible : ignoré, aucune image n'est supprimée")
        return History()


def _save(visuals_dir: Path, history: History) -> None:
    write_text_atomic(visuals_dir / HISTORY, history.model_dump_json(indent=2))


def place_of(visuals_dir: Path, stem: Path) -> str:
    """``scene_03`` or ``cast/edward`` for the file stem ``visuals/scene_03`` or ``visuals/cast/edward``."""
    return stem.relative_to(visuals_dir).as_posix()


def _unique(visuals_dir: Path, place: str, suffix: str, history: History) -> tuple[str, Path]:
    spare = visuals_dir / REPLACED_DIR
    spare.mkdir(exist_ok=True)
    flat = place.replace("/", "_")
    n = len(history.images.get(place, [])) + 1
    while True:
        target = spare / f"{flat}.v{n}{suffix}"
        if not target.exists():
            return f"v{n}", target
        n += 1


def archive(
    visuals_dir: Path,
    stem: Path,
    entry: ImageEntry | None = None,
    now: datetime | None = None,
    version_id: str = "",
) -> list[Version]:
    """Move the image(s) found at ``stem`` (any extension) into ``_remplacées/`` and record them.

    Args:
        visuals_dir: The visuals folder of the run.
        stem: The place of the image without extension.
        entry: What the index remembers about the current image (kind, prompt, key), when known.
        version_id: The name of the version, for an image that was already listed under it (#475).
        now: For tests.

    Returns:
        The versions added (empty when there was no file).
    """
    history = load(visuals_dir)
    place = place_of(visuals_dir, stem)
    added: list[Version] = []
    for suffix in IMAGE_SUFFIXES:
        old = stem.with_suffix(suffix)
        if not old.is_file():
            continue
        digest = _sha(old)
        number, target = _unique(visuals_dir, place, suffix, history)
        os.replace(old, target)
        # An index that remembers another file (a drop made by hand since) does not describe this one.
        known = entry if entry is not None and entry.sha256 in (None, digest) else None
        version = Version(
            id=version_id or number,
            file=target.relative_to(visuals_dir).as_posix(),
            kind=known.kind if known else MANUAL if entry is not None else "generated",
            prompt=known.prompt if known else "",
            key=known.key if known else "",
            sha256=digest,
            date=(now or datetime.now()).isoformat(timespec="seconds"),
        )
        history.images.setdefault(place, []).append(version)
        added.append(version)
    if added:
        _save(visuals_dir, history)
    return added


def keep_as(visuals_dir: Path, stem: Path, file: Path, version_id: str, prompt: str = "") -> None:
    """Move ``file``, wherever it is, into the history of the place ``stem`` under ``version_id`` (#475)."""
    history = load(visuals_dir)
    place = place_of(visuals_dir, stem)
    _, target = _unique(visuals_dir, place, file.suffix, history)
    os.replace(file, target)
    version = Version(
        id=version_id,
        file=target.relative_to(visuals_dir).as_posix(),
        prompt=prompt,
        sha256=_sha(target),
        date=datetime.now().isoformat(timespec="seconds"),
    )
    history.images.setdefault(place, []).append(version)
    _save(visuals_dir, history)


def move(visuals_dir: Path, source: Path, stem: Path, prefix: str) -> None:
    """The versions of the place ``source`` become versions of the place ``stem``; their files stay where they are."""
    history = load(visuals_dir)
    found = history.images.pop(place_of(visuals_dir, source), [])
    if not found:
        return
    renamed = [v.model_copy(update={"id": prefix + v.id}) for v in found]
    place = place_of(visuals_dir, stem)
    history.images[place] = renamed + history.images.get(place, [])
    _save(visuals_dir, history)


def versions(visuals_dir: Path, stem: Path) -> list[Version]:
    """The versions of a place whose file still exists, newest first."""
    found = load(visuals_dir).images.get(place_of(visuals_dir, stem), [])
    return [v for v in reversed(found) if (visuals_dir / v.file).is_file()]


def restore(visuals_dir: Path, stem: Path, version_id: str, current: ImageEntry | None) -> ImageEntry:
    """Put an older version back (free). The current image joins the history.

    Returns:
        The index entry to write: ``manuel`` with the file's hash, so that the next ``resume`` keeps the image
        instead of redrawing it, whatever the prompt it was made with.

    Raises:
        ValueError: in French, when the version does not exist any more.
    """
    place = place_of(visuals_dir, stem)
    history = load(visuals_dir)
    chosen = next((v for v in history.images.get(place, []) if v.id == version_id), None)
    source = visuals_dir / chosen.file if chosen else None
    if chosen is None or source is None or not source.is_file():
        raise ValueError("Cette version n'existe plus sur le disque.")
    # Take the chosen one out of the history first, then set the current image aside, then put the chosen one back.
    history.images[place] = [v for v in history.images[place] if v.id != version_id]
    _save(visuals_dir, history)
    archive(visuals_dir, stem, current)
    target = stem.with_suffix(source.suffix)
    os.replace(source, target)
    os.utime(target)  # a new date: what was made from the replaced image is older than it (#288)
    return ImageEntry(
        key=chosen.key,
        file=target.relative_to(visuals_dir).as_posix(),
        kind=MANUAL,
        sha256=_sha(target),
        prompt=chosen.prompt,
        restored=True,
    )


class PlaceUsage(BaseModel):
    """What the history of one place (a scene, a character, a drawing) takes on disk."""

    place: str
    #: ``scene`` (name = the 0-based index), ``cast`` (name = the character id) or ``layers`` (name = the drawing id).
    kind: str = ""
    name: str = ""
    versions: int
    bytes: int


class Usage(BaseModel):
    """What the history of a run takes on disk, as the server measures it (the front computes nothing)."""

    versions: int = 0
    bytes: int = 0
    places: list[PlaceUsage] = Field(default_factory=list)
    #: Files of ``_remplacées/`` that no entry of the history describes (set aside before #238): counted, never deleted.
    unlisted_files: int = 0
    unlisted_bytes: int = 0


class Cleared(BaseModel):
    """What :func:`clear` removed (the freed size is what the person was told before confirming)."""

    files: int = 0
    bytes: int = 0
    unlisted_files: int = 0
    unlisted_bytes: int = 0


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _spare_files(visuals_dir: Path) -> list[Path]:
    spare = visuals_dir / REPLACED_DIR
    return sorted(p for p in spare.iterdir() if p.is_file()) if spare.is_dir() else []


def _inside_spare(visuals_dir: Path, file: Path) -> bool:
    """Whether ``file`` really is in ``_remplacées/``: nothing else is ever deleted by :func:`clear`."""
    try:
        file.resolve().relative_to((visuals_dir / REPLACED_DIR).resolve())
    except ValueError:
        return False
    return True


def _kind_and_name(place: str) -> tuple[str, str]:
    if place.startswith("scene_") and place[6:].isdigit():
        return "scene", str(int(place[6:]))
    kind, _, name = place.partition("/")
    return (kind, name) if name else ("", place)


def usage(visuals_dir: Path, places: list[str] | None = None) -> Usage:
    """How many old versions the run keeps and how much room they take (free, reads nothing but file sizes).

    Args:
        places: Only these places (``scene_03``, ``cast/edward``); None = the whole run.
    """
    history = load(visuals_dir)
    found: list[PlaceUsage] = []
    listed: set[Path] = set()
    for place, items in sorted(history.images.items()):
        files = [visuals_dir / v.file for v in items if (visuals_dir / v.file).is_file()]
        listed.update(f.resolve() for f in files)
        if files and (places is None or place in places):
            kind, name = _kind_and_name(place)
            found.append(
                PlaceUsage(place=place, kind=kind, name=name, versions=len(files), bytes=sum(_size(f) for f in files))
            )
    unlisted = [f for f in _spare_files(visuals_dir) if f.resolve() not in listed] if places is None else []
    return Usage(
        versions=sum(p.versions for p in found),
        bytes=sum(p.bytes for p in found),
        places=found,
        unlisted_files=len(unlisted),
        unlisted_bytes=sum(_size(f) for f in unlisted),
    )


def clear(visuals_dir: Path, places: list[str] | None = None) -> Cleared:
    """Delete the old versions for good: the only place where the history is ever deleted (#256).

    Only files of ``_remplacées/`` that the history lists are removed, and their entries with them. The current
    images, the index, the images dropped in place and the drawings of the 2D engine are never touched, and a file
    of ``_remplacées/`` that no entry describes is counted (``unlisted_*``) but kept. Takes the run lock.

    Args:
        visuals_dir: The visuals folder of the run.
        places: Only these places (``scene_03``, ``cast/edward``); None = the whole run.

    Raises:
        RunLockedError: another command is working on the run.
    """

    with run_lock(visuals_dir.parent, "clear-image-history"):
        history = load(visuals_dir)
        result = Cleared()
        for place in list(history.images):
            if places is not None and place not in places:
                continue
            kept: list[Version] = []
            for version in history.images[place]:
                file = visuals_dir / version.file
                if not file.is_file():
                    continue  # already gone from the disk: the entry is only a stale line
                if not _inside_spare(visuals_dir, file):
                    kept.append(version)  # never delete a file outside the spare folder
                    continue
                size = _size(file)
                file.unlink()
                result.files += 1
                result.bytes += size
            if kept:
                history.images[place] = kept
            else:
                del history.images[place]
        if (visuals_dir / HISTORY).exists():
            _save(visuals_dir, history)
        if places is None:
            rest = usage(visuals_dir)
            result.unlisted_files, result.unlisted_bytes = rest.unlisted_files, rest.unlisted_bytes
        return result


def dump(visuals_dir: Path) -> str:
    """For tests and the CLI: the raw history."""
    return json.dumps(load(visuals_dir).model_dump(), ensure_ascii=False, indent=2)
