"""What a block is made of. A block has its own coordinates: origin at its centre, x right, y down, one unit = one
pixel at scale 1."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .arrays import Image, Matrix
from .living import Picture

#: x0, y0, x1, y1.
Box = tuple[float, float, float, float]
#: (image, matrix of the block, instant in seconds): draws one element on the image.
Draw = Callable[[Image, Matrix, float], None]

#: Size a block aims at, and the screen point where the camera puts its centre (above the captions).
BLOCK_WIDTH, BLOCK_HEIGHT = 1000, 1060
ANCHOR = (540.0, 655.0)


@dataclass(frozen=True)
class Element:
    #: When it appears, in seconds of the video.
    at: float
    box: Box
    #: Order of drawing: -1 the picture, then 0 to 5.
    layer: int
    draw: Draw
    is_label: bool = False


@dataclass(frozen=True)
class Block:
    #: Sorted by layer.
    elements: list[Element]
    box: Box
    picture_box: Box
    #: The object shown, for the dive.
    focus_box: Box | None
    #: First appearance after the picture.
    starts_at: float
    #: Bottom of the lowest label.
    labels_bottom: float
    #: The framed drawing: give it a ``living`` to make it move.
    picture: Picture
    notes: list[str] = field(default_factory=list)
