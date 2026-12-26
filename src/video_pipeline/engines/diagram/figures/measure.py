"""« Mesure »: a yellow dimension line with two heads along the object (vertical when it is taller than wide)."""

from __future__ import annotations

import numpy as np

from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_in_out
from ..elements import BLOCK_WIDTH, Box
from ..ink import arrow
from ..lettering import label
from ..palette import YELLOW
from ..sprite import Sprite
from . import label as label_figure
from .common import Figure, underlined


def build(builder: BlockBuilder) -> None:
    if builder.inputs.moving:  # a dimension line needs an object that stays where it was read
        builder.notes.append("Clip : « Mesure » montrée comme un repère, sans cote sur l'image")
        label_figure.build(builder)
        return
    builder.stamp_date()
    box = builder.focus_box
    if box is None:
        return
    text = label(builder.sheet.text, 78, max_width=520)
    vertical = (box[3] - box[1]) >= (box[2] - box[0])
    ends, where = _upright(builder, box, text) if vertical else _lying(builder, box, text)
    start, end = np.array(ends[0], float), np.array(ends[1], float)
    middle, first = (start + end) / 2, builder.first
    normal = np.array([1, 0]) if vertical else np.array([0, 1])

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        grown = ease_in_out((t - first + 0.10) / 0.45, 2.4)
        if grown > 0:
            for tip in (start, end):
                path = np.linspace(middle, middle + (tip - middle) * grown, 12)
                arrow(image, path, matrix, 17, YELLOW, 1, outline_width=6)
            if grown > 0.97:
                for tip in (start, end):
                    underlined(image, matrix, np.array([tip - normal * 36, tip + normal * 36]), YELLOW, 24, 11)

    around = (min(start[0], end[0]) - 40, min(start[1], end[1]), max(start[0], end[0]) + 40, max(start[1], end[1]))
    builder.add(first - 0.1, around, draw, layer=2)
    builder.pose(text, where[0], where[1], first + 0.18, -3, layer=3)


Point = tuple[float, float]


def _upright(builder: BlockBuilder, box: Box, text: Sprite) -> tuple[tuple[Point, Point], Point]:
    """The two ends of a vertical line beside the object, and where its label goes."""
    half = builder.height / 2
    x = (box[0] + box[2]) / 2
    top, bottom = max(box[1], builder.y - half + 30), min(box[3], builder.y + half - 30)
    side = 1 if x < 0 else -1
    x = min(max(x + side * ((box[2] - box[0]) / 2 + 46), -440), 440)
    text_x = x + side * (text.width / 2 + 14)
    text_x = min(max(text_x, -BLOCK_WIDTH / 2 + text.width / 2), BLOCK_WIDTH / 2 - text.width / 2)
    text_y = min((top + bottom) / 2, builder.lowest - text.height / 2)
    return ((x, top), (x, bottom)), (text_x, text_y)


def _lying(builder: BlockBuilder, box: Box, text: Sprite) -> tuple[tuple[Point, Point], Point]:
    half = builder.width / 2
    y = (box[1] + box[3]) / 2
    left, right = max(box[0], -half + 30), min(box[2], half - 30)
    side = 1 if y < builder.y else -1
    y = min(max(y + side * ((box[3] - box[1]) / 2 + 46), -460), 460)
    text_x = (left + right) / 2
    text_y = y + side * (text.height / 2 + 18)
    text_x = min(max(text_x, -BLOCK_WIDTH / 2 + text.width / 2), BLOCK_WIDTH / 2 - text.width / 2)
    return ((left, y), (right, y)), (text_x, text_y)


FIGURE = Figure(build, "large")
