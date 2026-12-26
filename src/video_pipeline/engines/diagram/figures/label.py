"""« Repère »: a yellow label on the picture."""

from __future__ import annotations

from ..block import BlockBuilder
from ..lettering import label
from .common import Figure


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    half = builder.height / 2
    # A busy picture: a smaller label rather than one laid on what it shows.
    for size in (84, 72, 62):
        text = label(builder.sheet.text, size, max_width=760 * size / 84)
        where = builder.place(text.width, text.height, [(0, half - 30), (0, -half + 30), (-120, half - 150)])
        if where.cost < 0.30:
            break
    builder.pose(text, where.x, where.y, builder.first, -2.5, layer=2)


FIGURE = Figure(build, "large")
