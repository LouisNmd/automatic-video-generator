"""The arrows that join two neighbour blocks, edge to edge, with the linking word half way."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .affine import compose, transform
from .arrays import Image, Matrix, Points
from .curves import ease_in_out, pop
from .ink import arrow, bezier
from .lettering import label
from .palette import CREAM, THEMES, YELLOW
from .shots import Route
from .sprite import Sprite, paste

#: An arrow is drawn from this long before its cut; it is at most this wide on each side of it.
DRAWN_BEFORE = 0.45


@dataclass(frozen=True)
class Link:
    #: In world coordinates, from one block to the next.
    points: Points
    word: str
    sprite: Sprite | None
    #: The cut it leads to, in seconds.
    cut: float


def _curve(route: Route, i: int) -> Points:
    """From the edge of block ``i`` to the edge of the next: sideways along a row, downwards between two rows."""
    here, there = route.positions[i], route.positions[i + 1]
    first, second = route.blocks[i], route.blocks[i + 1]
    out, into = first.box, second.box
    gap = there - here
    if abs(gap[0]) > abs(gap[1]):
        side = np.sign(gap[0])
        middle = (first.picture_box[1] + first.picture_box[3]) / 2 * 0.35 + 20
        a = here + np.array([(out[2] if side > 0 else out[0]) + side * 16, middle])
        middle = (second.picture_box[1] + second.picture_box[3]) / 2
        b = there + np.array([(into[0] if side > 0 else into[2]) - side * 18, middle])
        half = 0.5 * (b - a)[0]
        return bezier(a, a + np.array([half, -60]), b - np.array([half, 60]), b)
    a = here + np.array([70, out[3] + 16])
    b = there + np.array([-40, into[1] - 18])
    half = 0.5 * (b - a)[1]
    return bezier(a, a + np.array([60, half]), b - np.array([60, half]), b)


def links(route: Route, words: Sequence[str], theme: str) -> list[Link]:
    """One arrow between each scene and the next; ``words`` gives, by scene, the word written on the one it leaves."""
    background = YELLOW if theme == "paper" else CREAM
    return [
        Link(_curve(route, i), words[i], label(words[i], 66, background) if words[i] else None, route.cuts[i + 1])
        for i in range(len(route.blocks) - 1)
    ]


def draw_links(image: Image, matrix: Matrix, t: float, found: Sequence[Link], theme: str, dives: set[int]) -> None:
    for j, link in enumerate(found):
        cut = link.cut
        if t < cut - DRAWN_BEFORE:
            break
        if j + 1 in dives:
            if t < cut + DRAWN_BEFORE:
                continue
            cut -= 2  # there was no arrow on the way: it is simply there afterwards
        until = ease_in_out((t - cut + 0.44) / 0.52, 2.4)
        arrow(image, link.points, matrix, 30, THEMES[theme].arrow, until, outline_width=8)
        if link.sprite is not None:
            x, y = link.points[len(link.points) // 2]
            placed = transform(float(x), float(y), pop(t - cut + 0.12, 0.3, 2.0), -4)
            paste(image, link.sprite, compose(matrix, placed))
