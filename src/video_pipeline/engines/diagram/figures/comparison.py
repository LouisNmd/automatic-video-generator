"""« Comparaison »: bars that rise one after the other, or together."""

from __future__ import annotations

import numpy as np

from ....core.diagram_plan import Bar
from ..affine import apply, scale_of
from ..arrays import Colour, Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_in_out, ease_out
from ..elements import BLOCK_WIDTH
from ..ink import fill, portion, rounded_rect, stroke
from ..lettering import label, matching_labels, text_sprite
from ..palette import CREAM, INK, ORANGE, YELLOW
from ..sprite import Sprite
from .common import Figure, word_colour, word_or

#: The line the bars stand on, and the width shared by the bars.
_BASE, _BARS_WIDTH = 400, 330


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    sheet, first = builder.sheet, builder.first
    bars = sheet.bars
    if not bars:
        return
    tallest = max(bar.height for bar in bars)
    middle = -builder.x * 0.94
    names = matching_labels([bar.name for bar in bars], 54, 500 / len(bars) - 6, 30, lambda n: word_or(n, CREAM))
    full = _BASE - (-330 + (90 if any(bar.shown for bar in bars) else 0))
    if sheet.title:
        title = label(sheet.title, 56, YELLOW, max_width=480)
        builder.pose(title, middle, -430, max(builder.inputs.start + 0.35, first - 0.3), -2, layer=3)
    _baseline(builder, middle)
    for j, (bar, name) in enumerate(zip(bars, names, strict=True)):
        x = middle + (j - (len(bars) - 1) / 2) * 500 / len(bars)
        at = first if sheet.together else first + 0.32 * j
        colour = word_colour(bar.name, YELLOW if j == 0 else ORANGE)
        _bar(builder, bar, name, (x, at), colour, max(40, full * bar.height / tallest))


def _baseline(builder: BlockBuilder, middle: float) -> None:
    first, line = builder.first, builder.theme.line

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        path = np.array([(middle - 240.0, _BASE), (middle + 240.0, _BASE)])
        part = portion(path, 0, ease_in_out((t - first + 0.2) / 0.3, 2.2))
        if part is not None:
            stroke(image, apply(matrix, part), line, 9 * scale_of(matrix))

    builder.add(first - 0.2, (middle - 240, _BASE - 4, middle + 240, _BASE + 4), draw)


def _bar(
    builder: BlockBuilder, bar: Bar, name: Sprite, when: tuple[float, float], colour: Colour, height: float
) -> None:
    x, at = when
    width = _BARS_WIDTH / len(builder.sheet.bars)
    rise = 1.2 if builder.sheet.together else 0.6
    # A very long name in the narrow column stays inside the block.
    edge = BLOCK_WIDTH / 2 + 30 - name.width / 2
    builder.pose(name, min(max(x, -edge), edge), _BASE + name.height / 2 + 16, at - 0.12, 0, layer=2)

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        risen = ease_out((t - at) / rise, 2.4)
        if risen > 0.02:
            shape = rounded_rect(x - width / 2, _BASE - height * risen, width, height * risen - 4, 16)
            outline = apply(matrix, shape)
            fill(image, outline, colour, INK, 14 * scale_of(matrix))
            fill(image, outline, colour)

    builder.add(at, (x - width / 2, _BASE - height, x + width / 2, _BASE), draw, layer=1)
    if bar.shown:
        ink, around = (INK, CREAM) if builder.paper else (CREAM, INK)
        value = text_sprite(bar.shown, 96, ink, 9, around)
        builder.pose(value, x, _BASE - height - 52, at + 0.4, 0, layer=3)


FIGURE = Figure(build, "narrow")
