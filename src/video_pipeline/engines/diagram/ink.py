"""Inked vector shapes. Every outline is drawn with sub-pixel precision, else the arrows tremble."""

from __future__ import annotations

import math
from collections.abc import Sequence

import cv2
import numpy as np
import numpy.typing as npt

from .affine import apply, scale_of
from .arrays import Image, Matrix, Points
from .curves import clamp, ease_out
from .palette import INK

_SHIFT = 4
_SUBPIXEL = 1 << _SHIFT


def _fixed(points: npt.ArrayLike) -> npt.NDArray[np.int32]:
    return np.asarray(np.round(np.asarray(points) * _SUBPIXEL), dtype=np.int32)


def fill(
    image: Image,
    points: npt.ArrayLike,
    colour: Sequence[int] | None,
    outline: Sequence[int] | None = None,
    width: float = 0,
) -> None:
    """A filled polygon, with an outline when ``outline`` is given and ``width`` is 1 or more."""
    shape = _fixed(points)
    if colour is not None:
        cv2.fillPoly(image, [shape], colour, cv2.LINE_AA, _SHIFT)
    if outline is not None and width >= 1:
        cv2.polylines(image, [shape], True, outline, max(1, round(width)), cv2.LINE_AA, _SHIFT)


def stroke(
    image: Image,
    points: npt.ArrayLike,
    colour: Sequence[int] | int,
    width: float,
    closed: bool = False,
) -> None:
    value = (colour,) if isinstance(colour, int) else colour
    cv2.polylines(image, [_fixed(points)], closed, value, max(1, round(width)), cv2.LINE_AA, _SHIFT)


def rounded_rect(x: float, y: float, width: float, height: float, radius: float, steps: int = 10) -> Points:
    corners = (
        (x + width - radius, y + radius, -90),
        (x + width - radius, y + height - radius, 0),
        (x + radius, y + height - radius, 90),
        (x + radius, y + radius, 180),
    )
    points = []
    for centre_x, centre_y, start in corners:
        for i in range(steps + 1):
            angle = math.radians(start + 90 * i / steps)
            points.append((centre_x + radius * math.cos(angle), centre_y + radius * math.sin(angle)))
    return np.array(points)


def bezier(
    start: npt.ArrayLike,
    first: npt.ArrayLike,
    second: npt.ArrayLike,
    end: npt.ArrayLike,
    count: int = 60,
) -> Points:
    """A cubic Bézier curve."""
    t = np.linspace(0, 1, count)[:, None]
    a, b, c, d = (np.array(point, float) for point in (start, first, second, end))
    return np.asarray((1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * b + 3 * t * t * (1 - t) * c + t**3 * d)


def _lengths(points: Points) -> Points:
    """The distance travelled at each point of a path."""
    return np.asarray(np.r_[0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))])


def portion(points: Points, start: float, end: float) -> Points | None:
    """The part of a path between two fractions of its length, or None when there is nothing to draw."""
    travelled = _lengths(points)
    total = travelled[-1]
    first, last = clamp(start) * total, clamp(end) * total
    if last - first < 0.5:
        return None
    inside = (travelled > first) & (travelled < last)

    def at(distance: float) -> Points:
        x = np.interp(distance, travelled, points[:, 0])
        y = np.interp(distance, travelled, points[:, 1])
        return np.array([x, y])

    return np.asarray(np.vstack([at(first), points[inside], at(last)]))


def arrow(
    image: Image,
    points: Points,
    matrix: Matrix,
    width: float,
    colour: Sequence[int],
    until: float = 1.0,
    start: float = 0.0,
    head: float = 1.0,
    outline: Sequence[int] | None = INK,
    outline_width: float = 7,
) -> None:
    """An inked arrow along ``points``, whose tip advances with ``until``."""
    drawn = portion(points, start, until)
    if drawn is None:
        return
    scale = scale_of(matrix)
    path = apply(matrix, drawn)
    width, outline_width = width * scale, outline_width * scale
    head_length = min(width * 3.0 * head, np.hypot(*np.diff(path, axis=0).T).sum() * 0.8)
    travelled = _lengths(path)
    tip = path[-1]
    cut = int(np.searchsorted(travelled, travelled[-1] - head_length))
    base = path[min(cut, len(path) - 2)]
    direction = (tip - base) / max(1e-6, np.hypot(*(tip - base)))
    normal = np.array([-direction[1], direction[0]])
    back = tip - direction * head_length
    body = np.vstack([path[: max(1, cut)], back + direction * head_length * 0.3])
    point = np.array(
        [
            tip,
            back + normal * head_length * 0.62,
            back + direction * head_length * 0.18,
            back - normal * head_length * 0.62,
        ]
    )
    if outline is not None:
        stroke(image, body, outline, width + 2 * outline_width)
        fill(image, point, outline, outline, 2 * outline_width)
    stroke(image, body, colour, width)
    fill(image, point, colour)


def scribble(
    centre_x: float,
    centre_y: float,
    radius_x: float,
    radius_y: float,
    turns: float = 1.12,
    seed: int = 1,
    degrees: float = -8,
    count: int = 90,
) -> Points:
    """The path of a circle drawn by hand."""
    random = np.random.default_rng(seed)
    angle = np.linspace(-2.2, -2.2 + 2 * math.pi * turns, count)
    wobble = 1 + 0.035 * np.sin(angle * 1.7 + random.random() * 6) + np.linspace(-0.05, 0.05, count)
    x, y = radius_x * wobble * np.cos(angle), radius_y * wobble * np.sin(angle)
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.stack([centre_x + cos * x - sin * y, centre_y + sin * x + cos * y], 1)


def burst(
    image: Image,
    matrix: Matrix,
    radius_x: float,
    radius_y: float,
    progress: float,
    colour: Sequence[int] = INK,
    count: int = 16,
    width: float = 9,
    seed: int = 0,
    length: float = 95,
) -> None:
    """Impact strokes around an element that lands; nothing outside ``0 < progress < 1``."""
    if not 0 < progress < 1:
        return
    random = np.random.default_rng(seed)
    for i in range(count):
        angle = 2 * math.pi * (i + 0.35 * random.random()) / count
        edge = 1 / max(abs(math.cos(angle)) / radius_x, abs(math.sin(angle)) / radius_y)
        size = length * (0.6 + 0.7 * random.random())
        near = edge + 18 + size * 1.5 * ease_out(progress, 2)
        far = near + size * (1 - progress) ** 1.2
        ends = [
            [near * math.cos(angle), near * math.sin(angle)],
            [far * math.cos(angle), far * math.sin(angle)],
        ]
        stroke(image, apply(matrix, ends), colour, width * scale_of(matrix) * (1 - progress * 0.6))
