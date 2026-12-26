"""« Frise »: a line, two stamps; between two years, « + N ANS » is computed."""

from __future__ import annotations

import numpy as np

from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_in_out
from ..elements import BLOCK_WIDTH
from ..ink import arrow
from ..lettering import label
from ..palette import CREAM, RED, YELLOW
from .common import Figure


def _marks(builder: BlockBuilder) -> list[tuple[str, str]]:
    """The mark and caption of each point; « +6 » is six years after the point before."""
    points: list[tuple[str, str]] = []
    for point in builder.sheet.points:
        mark = point.mark
        if mark.startswith("+") and points and points[-1][0].isdigit() and mark[1:].isdigit():
            mark = str(int(points[-1][0]) + int(mark[1:]))
        points.append((mark, point.caption))
    return points


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    points = _marks(builder)
    if not points:
        return
    first = builder.first
    years = all(mark.isdigit() for mark, _ in points)
    y = builder.zone - 10
    spread = np.linspace(-300, 300, len(points))
    size, colour = (92, RED) if years else (70, CREAM)
    stamps = [label(mark, size, colour, max_width=420) for mark, _ in points]
    drawn_at = max(builder.inputs.start + 0.42, first - 0.55)
    _axis(builder, y, drawn_at)
    half = BLOCK_WIDTH / 2
    for k, (_, caption) in enumerate(points):
        at = drawn_at if k == 0 else first + 0.05
        x = min(max(spread[k], -half + stamps[k].width / 2 + 5), half - stamps[k].width / 2 - 5)
        builder.pose(stamps[k], x, y, at, -2 if k % 2 else 2, impact=k > 0, layer=2)
        if caption:
            under = label(caption, 50, YELLOW, max_width=430, min_size=40)
            x = min(max(spread[k], -half + under.width / 2), half - under.width / 2)
            builder.pose(under, x, y + 118, at + 0.2, -2, layer=3)
    between = f"+ {int(points[-1][0]) - int(points[0][0])} ANS" if years else builder.sheet.between
    if between:
        middle = label(between, 70, CREAM if years else YELLOW)
        builder.pose(middle, 0, y - 122, first + 0.35, -3, impact=True, layer=3)


def _axis(builder: BlockBuilder, y: float, at: float) -> None:
    colour, half = builder.theme.arrow, BLOCK_WIDTH / 2

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        path = np.linspace((-half + 20, y), (half - 10, y), 40)
        arrow(image, path, matrix, 24, colour, ease_in_out((t - at) / 0.8, 2.2), outline_width=7)

    builder.add(at, (-half, y - 30, half, y + 30), draw, layer=1)


FIGURE = Figure(build)
