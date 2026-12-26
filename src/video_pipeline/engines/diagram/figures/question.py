"""« Question »: the label, then a big red « ? » that swings."""

from __future__ import annotations

import math

from ..affine import compose, transform
from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import pop
from ..lettering import label, text_sprite
from ..palette import CREAM, RED
from ..sprite import paste
from .common import Figure


def build(builder: BlockBuilder) -> None:
    half, first = builder.height / 2, builder.first
    text = label(builder.sheet.text, 84, max_width=760)
    preferred = [(0.0, -half + 20), (0.0, half - 40)] if builder.index else [(0.0, -half + 30)]
    where = builder.place(text.width, text.height, preferred)
    box = builder.pose(text, where.x, where.y, first, -2.5, layer=2)
    builder.obstacles.append((box, 6.0))
    mark = text_sprite("?", 400, RED, 16, CREAM)
    corners: list[tuple[float, float]] = [(330, -250), (-330, -250), (340, 40), (-340, 40), (340, 250), (-340, 250)]
    x, y, _ = builder.place(mark.width * 0.7, mark.height * 0.7, corners)

    def swing(image: Image, matrix: Matrix, t: float) -> None:
        angle = (8 if x > 0 else -8) + 5 * math.sin((t - first) * 7) * math.exp(-1.5 * max(0, t - first))
        paste(image, mark, compose(matrix, transform(x, y, pop(t - first - 0.12, 0.34, 2.6), angle)))

    builder.add(first + 0.12, (x - 140, y - 190, x + 140, y + 190), swing, layer=3)


FIGURE = Figure(build, "large")
