"""What a figure is, and the strokes several of them draw."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..affine import apply, scale_of
from ..arrays import Colour, Image, Matrix, Points
from ..block import BlockBuilder
from ..framing import Layout
from ..ink import stroke
from ..lettering import WORD_COLOURS
from ..palette import INK, bgr


@dataclass(frozen=True)
class Figure:
    build: Callable[[BlockBuilder], None]
    layout: Layout = "beside"


def underlined(image: Image, matrix: Matrix, points: Points, colour: Colour, under: float, over: float) -> None:
    """A coloured stroke on a wider ink one; ``points`` are in the block, widths at scale 1."""
    moved = apply(matrix, points)
    scale = scale_of(matrix)
    stroke(image, moved, INK, under * scale)
    stroke(image, moved, colour, over * scale)


def word_or(text: str, other: Colour) -> Colour | None:
    """The background of a label: its own colour when it names one (None lets ``label`` take it), else ``other``."""
    return None if text in WORD_COLOURS else other


def word_colour(text: str, other: Colour) -> Colour:
    return bgr(WORD_COLOURS[text]) if text in WORD_COLOURS else other
