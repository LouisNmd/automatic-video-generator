"""« Un tout et ses parties »: arrows from the source to its parts (split), or from the parts to it (gather)."""

from __future__ import annotations

import math

import numpy as np

from ..arrays import Colour, Image, Matrix, Points
from ..block import BlockBuilder
from ..curves import ease_in_out
from ..ink import arrow, bezier
from ..lettering import label, matching_labels
from ..palette import CREAM
from ..sprite import Sprite
from .common import Figure, word_colour, word_or


def _positions(count: int, middle: float) -> list[tuple[float, float]]:
    """Rows of three parts (one row up to four)."""
    per_row = 3 if count > 4 else count
    rows = math.ceil(count / per_row)
    places = []
    for j in range(count):
        row, column = divmod(j, per_row)
        in_row = min(per_row, count - row * per_row)
        places.append(((column - (in_row - 1) / 2) * 310, middle + (row - (rows - 1) / 2) * 118))
    return places


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    sheet, first = builder.sheet, builder.first
    items = sheet.items
    if not items:
        return
    split = sheet.direction == "split"
    source = label(sheet.source, 84)
    top, bottom = builder.zone - 165, builder.zone + 150
    source_y, parts_y = (top, bottom) if split else (bottom, top)
    source_at = first - 0.35 if split else builder.trigger(1)
    parts = matching_labels(items, 56, 300, 34, lambda n: word_or(n, CREAM))
    for j, (part, (x, y)) in enumerate(zip(parts, _positions(len(items), parts_y), strict=True)):
        at = first + 0.07 * j
        at_source = np.array([0, source_y + (source.height / 2 - 8 if split else -source.height / 2 + 8)])
        at_part = np.array([x, y + (-part.height / 2 + 4 if split else part.height / 2 - 4)])
        ends = (at_source, at_part) if split else (at_part, at_source)
        low, high = min(at_source[1], y), max(at_source[1], y)
        colour = word_colour(items[j], builder.theme.arrow)
        _link(builder, ends, colour, at, (min(x, 0), low, max(x, 0), high))
        _part(builder, part, (x, y), at + (0.16 if split else 0), -2 if j % 2 else 2)
    builder.pose(source, 0, source_y, max(source_at, builder.inputs.start + 0.36), 0, impact=True, layer=3)


def _part(builder: BlockBuilder, part: Sprite, where: tuple[float, float], at: float, degrees: float) -> None:
    builder.pose(part, where[0], where[1], at, degrees, layer=2)


def _link(
    builder: BlockBuilder,
    ends: tuple[Points, Points],
    colour: Colour,
    at: float,
    box: tuple[float, float, float, float],
) -> None:
    start, end = ends
    late = 0 if builder.sheet.direction == "split" else 0.25

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        way = end - start
        path = bezier(start, start + way * [0.1, 0.5], start + way * [0.9, 0.5], end)
        arrow(image, path, matrix, 18, colour, ease_in_out((t - at - late) / 0.32, 2.2), outline_width=6)

    builder.add(at, box, draw, layer=1)


FIGURE = Figure(build)
