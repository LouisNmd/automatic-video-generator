"""« Qui fait quoi à qui »: two medallions and an arrow; it can hit a cross (refuses) or part in two (against)."""

from __future__ import annotations

import numpy as np

from ....core.diagram_plan import Node
from ..affine import apply, compose, scale_of, transform
from ..arrays import Colour, Image, Matrix, Points
from ..block import BlockBuilder
from ..curves import ease_in_out, pop
from ..elements import BLOCK_WIDTH
from ..frames import framed
from ..ink import arrow, stroke
from ..lettering import label
from ..palette import CREAM, INK, RED, YELLOW
from ..sprite import Sprite
from .common import Figure

_SIZE = 300


def _side(builder: BlockBuilder, node: Node, round_only: bool) -> tuple[Sprite, float, str]:
    """The medallion of one side, its half width and the name written under it."""
    if node.kind == "object" and builder.sees(node.name):
        sprite, half_wide, half_tall, _ = builder.copy_of(node.name, _SIZE, round_only)
        return sprite, max(half_wide, half_tall), ""
    member = builder.inputs.cast.get(node.name) if node.kind == "character" else None
    if member is None:
        text = label(node.name.upper() if node.kind == "character" else node.name, 64, CREAM, max_width=_SIZE * 1.5)
        return text, text.width / 2, ""
    height, width = member.drawing.shape[:2]
    head = member.head
    x0, y0 = head[0] * width / 1000, head[1] * height / 1000
    x1, y1 = head[2] * width / 1000, head[3] * height / 1000
    radius = 0.72 * max(x1 - x0, y1 - y0)
    x, y = (x0 + x1) / 2, (y0 + y1) / 2 + 0.06 * (y1 - y0)
    side = int(_SIZE * 0.94)
    window = (x - radius, y - radius, x + radius, y + radius)
    sprite = framed(member.drawing, window, side, side, border=15, radius=0, circle=True)
    return sprite, side / 2 + 15, member.name


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    sheet, first = builder.sheet, builder.first
    # Both medallions look alike: one object that cannot be cut out puts both in a magnifier.
    seen = [node.name for node in (sheet.left, sheet.right) if node.kind == "object" and builder.sees(node.name)]
    round_only = not all(builder.cutout(name) is not None for name in seen)
    left, left_half, left_name = _side(builder, sheet.left, round_only)
    right, right_half, right_name = _side(builder, sheet.right, round_only)
    y = builder.zone - 10
    left_x, right_x = -BLOCK_WIDTH / 2 + left_half + 8, BLOCK_WIDTH / 2 - right_half - 8
    at = max(builder.inputs.start + 0.40, first - 0.55)
    builder.pose(left, left_x, y, at, -3, layer=2)
    builder.pose(right, right_x, y, at + 0.12, 3, layer=2)
    for x, name, half in ((left_x, left_name, left_half), (right_x, right_name, right_half)):
        if name:
            under = label(name, 42, CREAM, max_width=300, min_size=36)
            builder.pose(under, x, y + half + 4, at + 0.25, 0, layer=4)
    start, end = np.array([left_x + left_half + 6, y]), np.array([right_x - right_half - 6, y])
    middle = (start + end) / 2
    _action(builder, start, end, y)
    text = label(sheet.text, 62, max_width=380)
    x = min(max(middle[0], -BLOCK_WIDTH / 2 + text.width / 2), BLOCK_WIDTH / 2 - text.width / 2)
    builder.pose(text, x, y - 150, first + 0.12, -3, impact=True, layer=3)


def _action(builder: BlockBuilder, start: Points, end: Points, y: float) -> None:
    """The arrow between the two sides, by the kind of the action."""
    first, kind, plain = builder.first, builder.sheet.kind, builder.theme.arrow
    hostile = kind in ("against", "refuses")
    colour: Colour = RED if (hostile and not builder.paper) or builder.paper else YELLOW
    middle = (start + end) / 2

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        grown = ease_in_out((t - first) / 0.36, 2.4)
        if kind == "against":
            if grown > 0.05:
                for tip in (start, end):
                    half = tip - middle
                    path = np.linspace(middle - half * 0.12 * grown, middle + half * max(0.05, grown), 12)
                    arrow(image, path, matrix, 24, colour, 1, outline_width=7)
        elif kind == "refuses":
            path = np.linspace(start, middle + (end - middle) * 0.1, 20)
            arrow(image, path, matrix, 24, plain, grown, outline_width=7)
            landed = pop(t - first - 0.26, 0.28, 2.6)
            if landed > 0:
                _cross(image, compose(matrix, transform(middle[0] + (end - middle)[0] * 0.42, y, landed)))
        else:
            arrow(image, np.linspace(start, end, 20), matrix, 24, colour, grown, outline_width=7)

    builder.add(first, (start[0], y - 30, end[0], y + 30), draw, layer=1)


def _cross(image: Image, matrix: Matrix) -> None:
    for colour, width in ((INK, 46), (RED, 30)):
        for sx, sy in ((-1, -1), (1, -1)):
            ends = apply(matrix, [(sx * 52, sy * 52), (-sx * 52, -sy * 52)])
            stroke(image, ends, colour, width * scale_of(matrix))


FIGURE = Figure(build)
