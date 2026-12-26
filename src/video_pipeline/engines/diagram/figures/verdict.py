"""« Verdict »: the same label as its belief; struck line by line when it is not true, then stamped."""

from __future__ import annotations

import numpy as np

from ..arrays import Image, Matrix
from ..block import BlockBuilder
from ..curves import ease_in_out
from ..ink import portion
from ..lettering import label
from ..palette import CREAM, RED, bgr
from ..sprite import Sprite
from .belief import idea
from .common import Figure, underlined


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    belief = builder.inputs.belief
    if belief is None:
        return
    first = builder.first
    text = idea(belief.text)
    y = builder.zone + 36
    builder.pose(text, 0, y, max(builder.inputs.start + 0.42, first - 0.75), -1.5, layer=2)
    true = builder.sheet.verdict == "VRAI"
    stamp = label(builder.sheet.verdict, 120, bgr("#3fb556") if true else RED, colour=CREAM)
    if not true:
        _strike(builder, text, y)
    builder.pose(
        stamp,
        min(300, text.width / 2 - 60),
        y + text.height / 2 + (30 if builder.flipped else 36),
        first + 0.22,
        -9,
        strength=2.8,
        impact=True,
        layer=5,
    )


def _strike(builder: BlockBuilder, text: Sprite, y: float) -> None:
    """One red stroke per line of the idea, one after the other."""
    first = builder.first

    def draw(image: Image, matrix: Matrix, t: float) -> None:
        for j, (line_y, half) in enumerate(text.lines):
            path = np.array([(-half - 22, y + line_y + 12.0), (0, y + line_y + 2.0), (half + 22, y + line_y - 14.0)])
            part = portion(path, 0, ease_in_out((t - first - 0.14 * j) / 0.24, 2.2))
            if part is not None:
                underlined(image, matrix, part, RED, 27, 15)

    builder.add(first, (0, y, 0, y), draw, layer=3)


FIGURE = Figure(build)
