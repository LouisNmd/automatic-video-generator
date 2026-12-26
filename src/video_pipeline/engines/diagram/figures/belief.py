"""« Idée à trancher »: a small heading, the idea in big and a red « ? »."""

from __future__ import annotations

from ..affine import compose, transform
from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import pop
from ..lettering import label, text_sprite
from ..palette import CREAM, RED, YELLOW
from ..sprite import Sprite, paste
from .common import Figure


def idea(text: str) -> Sprite:
    """The label of the idea: the verdict shows the same one."""
    return label(text, 92, CREAM, max_width=740)


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    first, start = builder.first, builder.inputs.start
    text = idea(builder.sheet.text)
    y = builder.zone + 36
    heading = label(builder.sheet.title, 50, YELLOW, max_width=500)
    builder.pose(text, 0, y, first, -1.5, impact=True, layer=2)
    builder.pose(
        heading,
        -text.width / 2 + heading.width / 2 - 14,
        y - text.height / 2 - heading.height / 2 + 22,
        max(start + 0.4, first - 0.35),
        -4,
        layer=3,
    )
    mark = text_sprite("?", 230, RED, 12, CREAM)
    x = min(text.width / 2 + 48, 440)

    def ask(image: Image, matrix: Matrix, t: float) -> None:
        paste(image, mark, compose(matrix, transform(x, y - 10, pop(t - first - 0.25, 0.32, 2.6), 10)))

    builder.add(first + 0.2, (x - 80, y - 110, x + 80, y + 110), ask, layer=4)


FIGURE = Figure(build)
