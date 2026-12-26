"""« Grand nombre »: the number counts up to its value in 0.7 s."""

from __future__ import annotations

import math

from ..affine import compose, transform
from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_out, pop
from ..lettering import label, text_sprite
from ..palette import CREAM, INK, RED
from ..sprite import Sprite, paste
from .common import Figure


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    sheet, first = builder.sheet, builder.first
    x = -builder.x * 0.92
    unit = label(sheet.unit, 64, max_width=480)
    colour = RED if builder.paper else CREAM
    shown = {sheet.value: text_sprite(str(sheet.value), 360, colour, 16, INK)}
    fit = min(1, 470 / shown[sheet.value].width)

    def count(image: Image, matrix: Matrix, t: float) -> None:
        scale = pop(t - first, 0.3, 1.8)
        if scale <= 0:
            return
        value = round(sheet.value * ease_out((t - first) / 0.7, 3))
        if value not in shown:
            shown[value] = text_sprite(str(value), 360, colour, 16, INK)
        sprite: Sprite = shown[value]
        bump = 1 + 0.10 * math.exp(-9 * max(0, t - first - 0.7)) * (t > first + 0.7)
        paste(image, sprite, compose(matrix, transform(x, -40, fit * scale * bump, -2)))

    builder.add(first, (x - 230, -190, x + 230, 130), count, layer=2)
    builder.pose(unit, x, 210, first + 0.35, -2, layer=3)
    if sheet.before:
        builder.pose(label(sheet.before, 56, CREAM), x, -270, first - 0.05, -4, layer=3)


FIGURE = Figure(build, "narrow")
