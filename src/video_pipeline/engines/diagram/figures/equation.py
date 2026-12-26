"""« Égal ou différent »: two labels and « = » or « ≠ », side by side, or one under the other when too wide."""

from __future__ import annotations

from ....core.diagram_plan import Pair
from ..block import BlockBuilder
from ..elements import BLOCK_WIDTH
from ..lettering import label, sign
from ..palette import CREAM, YELLOW
from ..sprite import Sprite
from .common import Figure, word_or


def build(builder: BlockBuilder) -> None:
    builder.stamp_date()
    pairs = builder.sheet.pairs
    for j, pair in enumerate(pairs):
        _pair(builder, pair, j, builder.zone + (j - (len(pairs) - 1) / 2) * 175, len(pairs))


def _labels(pair: Pair, size: int, max_width: float) -> tuple[Sprite, Sprite]:
    left = label(pair.left, size, word_or(pair.left, CREAM), max_width=max_width)
    return left, label(pair.right, size, word_or(pair.right, YELLOW), max_width=max_width)


def _pair(builder: BlockBuilder, pair: Pair, j: int, y: float, count: int) -> None:
    operator = sign(pair.sign, builder.paper)
    # One pair: its two sides on two words; two pairs: one word each.
    first = builder.trigger(j if count > 1 else 0)
    second = builder.trigger(j) + 0.38 if count > 1 else builder.trigger(1)
    second = max(second, first + 0.3)
    for size in (84, 76, 68, 60):
        left, right = _labels(pair, size, 2000)
        total = left.width + right.width + 120
        if total <= BLOCK_WIDTH - 10:
            break
    if total > BLOCK_WIDTH - 10 and count > 1:
        # Two stacked pairs would cover each other: each side goes on two lines instead.
        left, right = _labels(pair, 60, (BLOCK_WIDTH - 130) / 2)
        total = left.width + right.width + 120
    if total <= BLOCK_WIDTH - 10 or count > 1:
        # The room round the sign is what gives when two long words leave none.
        room = min(120, max(88, BLOCK_WIDTH - 10 - left.width - right.width))
        x = -(left.width + right.width + room) / 2
        builder.pose(left, x + left.width / 2, y, first, -2, layer=2)
        builder.pose(operator, x + left.width + room / 2, y, second - 0.14, 0, layer=3)
        builder.pose(right, x + left.width + room + right.width / 2, y, second, 2, impact=True, layer=2)
        return
    left, right = _labels(pair, 84, 860)
    gap = 92
    top = y - (left.height + right.height + gap) / 2
    builder.pose(left, 0, top + left.height / 2, first, -1.5, layer=2)
    builder.pose(operator, 0, top + left.height + gap / 2, second - 0.14, 0, layer=3)
    builder.pose(right, 0, top + left.height + gap + right.height / 2, second, 1.5, impact=True, layer=2)


FIGURE = Figure(build)
