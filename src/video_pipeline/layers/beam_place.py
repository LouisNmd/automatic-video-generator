"""A beam of light placed by hand on a drawing (#401): two clicks and a width, kept next to the drawing.

The placement is filed under the hash of the drawing it was made on: a new drawing goes back to detection, and
restoring the old one finds its placement again. A drawing without placement has no file at all, so nothing about its
cache keys changes. Pure data: no NumPy, no OpenCV.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

__all__ = ["BeamPlacement", "beam_path", "load_placement", "save_placement"]


class BeamPlacement(BaseModel):
    """From the source (``x1, y1``) to the arrival (``x2, y2``), as shares of the drawing; ``half`` of its width."""

    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)
    #: Half the width of the beam, as a share of the width of the drawing.
    half: float = Field(ge=0.01, le=0.2)


class _File(BaseModel):
    source: str = "click"
    #: ``sha256 of the drawing → placement``.
    drawings: dict[str, BeamPlacement] = Field(default_factory=dict)


def beam_path(layers_dir: Path, file: str) -> Path:
    return layers_dir / (Path(file).stem + ".beam.json")


def _load(path: Path) -> _File:
    try:
        return _File.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError):
        return _File()


def _digest(drawing: Path) -> str:
    return hashlib.sha256(drawing.read_bytes()).hexdigest()[:16]


def load_placement(layers_dir: Path, file: str) -> BeamPlacement | None:
    """The placement made on the drawing ``file`` as it is now, else None."""
    path = beam_path(layers_dir, file)
    drawing = layers_dir / file
    if not path.is_file() or not drawing.is_file():
        return None
    return _load(path).drawings.get(_digest(drawing))


def save_placement(layers_dir: Path, file: str, placement: BeamPlacement | None) -> None:
    """Keep (or, with None, forget) the placement of the current drawing; the last one forgotten removes the file."""
    path = beam_path(layers_dir, file)
    data = _load(path)
    digest = _digest(layers_dir / file)
    if placement is None:
        data.drawings.pop(digest, None)
    else:
        data.drawings[digest] = placement
    if not data.drawings:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(data.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)
