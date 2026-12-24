"""The layout and the choices of a thumbnail (#424), shared by the drawing of its background and of its title."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

BASE_DIR = "cover"


WIDTH = 1080


HEIGHT = 1920


BLOCK = 395


#: Where the title block starts (at the top) or ends (at the bottom): inside the central 3:4 (240 to 1680).
TOP_Y = 265


BOTTOM_Y = 1570


Style = Literal["A", "B", "C"]


class Choices(BaseModel):
    """``cover.json``. ``None`` means automatic (``style``, ``scene``) or the text of the titles (``text``)."""

    scene: int | None = None
    style: Style | None = None
    text: str | None = None
    #: Index of the yellow line; None = the last one, -1 = none.
    strong_line: int | None = None
    outline: bool = True
    #: Fingerprint of what ``cover.png`` was made from.
    made: str | None = None


class Background(BaseModel):
    """What the worker says about a background, beside it."""

    style: Style = "A"
    zone: Literal["top", "bottom"] = "top"
    figure: bool = False
    note: str = ""


def background_files(run_dir: Path, key: str) -> tuple[Path, Path]:
    folder = run_dir / BASE_DIR
    return folder / f"base-{key}.png", folder / f"base-{key}.json"


def read_background(run_dir: Path, key: str) -> Background | None:
    picture, info = background_files(run_dir, key)
    if not picture.is_file():
        return None
    try:
        return Background.model_validate_json(info.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
