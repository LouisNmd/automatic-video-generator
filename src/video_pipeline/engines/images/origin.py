"""Where the image of a scene or of a character comes from (#507): one answer, read by the screen, the first image
and the script edits.

``visuals/index.json`` says it for an image drawn or put there since #475. A video made before may hold a drawing of
the 2D engine that the index does not know, or that was marked « manuel » when its two pictures were put together:
the drawing itself (``layers/index.json``, same file content) then says it was generated. In doubt the image is the
person's: it is never drawn again by itself.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

from ...core.drawings import LayerEntry, load_index
from ...core.hashing import sha256_file
from .visuals.models import MANUAL, ImageEntry

Source = Literal["generated", "dropped", "restored", "archive"]


def drawings_of(visuals_dir: Path, scene: int) -> list[LayerEntry]:
    """The drawings of the 2D engine that draw ``scene``."""
    return [entry for entry in load_index(visuals_dir).layers.values() if scene in entry.scenes]


def image_source(
    image: Path,
    entry: ImageEntry | Mapping[str, Any] | None,
    drawn: Iterable[LayerEntry] = (),
    archived: bool = False,
) -> Source:
    """Where ``image`` comes from.

    Args:
        entry: What ``index.json`` remembers of this place.
        drawn: The drawings of the scene (:func:`drawings_of`); none for a character.
        archived: The scene shows an archive picture (``archive/records.active``).
    """
    if archived:
        return "archive"
    data: Mapping[str, Any] = entry.model_dump() if isinstance(entry, ImageEntry) else entry or {}
    digest = sha256_file(image)
    if data and data.get("sha256") in (None, "", digest):
        if data.get("restored"):
            return "restored"
        if data.get("kind") != MANUAL:
            return "generated"
    if any(drawing.sha256 == digest and drawing.origin != "manual" for drawing in drawn):
        return "generated"
    return "dropped"
