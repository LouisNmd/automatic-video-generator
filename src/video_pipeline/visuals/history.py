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

from .images import sha256 as _sha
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
    tmp = visuals_dir / f"{HISTORY}.tmp"
    tmp.write_text(history.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, visuals_dir / HISTORY)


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
    visuals_dir: Path, stem: Path, entry: ImageEntry | None = None, now: datetime | None = None
) -> list[Version]:
    """Move the image(s) found at ``stem`` (any extension) into ``_remplacées/`` and record them.

    Args:
        visuals_dir: The visuals folder of the run.
        stem: The place of the image without extension.
        entry: What the index remembers about the current image (kind, prompt, key), when known.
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
        version_id, target = _unique(visuals_dir, place, suffix, history)
        os.replace(old, target)
        # An index that remembers another file (a drop made by hand since) does not describe this one.
        known = entry if entry is not None and entry.sha256 in (None, digest) else None
        version = Version(
            id=version_id,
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


def record(
    visuals_dir: Path, stem: Path, moved: Path, entry: ImageEntry | None = None, now: datetime | None = None
) -> Version:
    """Record a file that was already moved to ``_remplacées/`` by someone else (``use_composed``)."""
    history = load(visuals_dir)
    place = place_of(visuals_dir, stem)
    version = Version(
        id=f"v{len(history.images.get(place, [])) + 1}",
        file=moved.relative_to(visuals_dir).as_posix(),
        kind=entry.kind if entry else MANUAL,
        prompt=entry.prompt if entry else "",
        key=entry.key if entry else "",
        sha256=_sha(moved),
        date=(now or datetime.now()).isoformat(timespec="seconds"),
    )
    history.images.setdefault(place, []).append(version)
    _save(visuals_dir, history)
    return version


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
    return ImageEntry(
        key=chosen.key,
        file=target.relative_to(visuals_dir).as_posix(),
        kind=MANUAL,
        sha256=_sha(target),
        prompt=chosen.prompt,
    )


def dump(visuals_dir: Path) -> str:
    """For tests and the CLI: the raw history."""
    return json.dumps(load(visuals_dir).model_dump(), ensure_ascii=False, indent=2)
