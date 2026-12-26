"""Where a label goes: the candidate place that hides the least (heads, object, other labels)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import numpy as np

from .elements import BLOCK_HEIGHT, BLOCK_WIDTH, Box

BLOCK_LIMITS: Box = (-BLOCK_WIDTH / 2, -BLOCK_HEIGHT / 2, BLOCK_WIDTH / 2, BLOCK_HEIGHT / 2)
#: A box already taken and how bad it is to cover it.
Obstacle = tuple[Box, float]


class Place(NamedTuple):
    x: float
    y: float
    #: 0 = hides nothing and is the first preferred place.
    cost: float


def place(
    width: float,
    height: float,
    preferred: Sequence[tuple[float, float]],
    obstacles: Sequence[Obstacle],
    lowest: float,
    limits: Box = BLOCK_LIMITS,
) -> Place:
    """The best centre for a ``width`` × ``height`` element: the preferred places, then a 9 × 11 grid.

    Args:
        lowest: the element never goes below it (the top of the captions, in the block).
    """
    limits = (limits[0], limits[1], limits[2], min(limits[3], lowest))
    candidates: list[tuple[float, float, float]] = [(x, y, n * 0.004) for n, (x, y) in enumerate(preferred)]
    candidates += [
        (x, y, 0.12 + 0.10 * (1 - max(abs(x) / (BLOCK_WIDTH / 2), abs(y) / (BLOCK_HEIGHT / 2))))
        for x in np.linspace(limits[0] + width / 2, limits[2] - width / 2, 9)
        for y in np.linspace(limits[1] + height / 2, limits[3] - height / 2, 11)
    ]
    best: Place | None = None
    for x, y, cost in candidates:
        x = min(max(x, limits[0] + width / 2), limits[2] - width / 2)
        y = min(max(y, limits[1] + height / 2), limits[3] - height / 2)
        for box, weight in obstacles:
            across = max(0, min(x + width / 2, box[2]) - max(x - width / 2, box[0]))
            down = max(0, min(y + height / 2, box[3]) - max(y - height / 2, box[1]))
            cost += weight * across * down / (width * height)
            cost += weight * 0.5 * across * down / max(1, (box[2] - box[0]) * (box[3] - box[1]))
        if best is None or cost < best.cost:
            best = Place(x, y, cost)
    assert best is not None  # the grid always gives candidates
    return best
