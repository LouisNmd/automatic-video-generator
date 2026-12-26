"""2×3 affine matrices."""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from .arrays import Matrix


def transform(
    x: float = 0,
    y: float = 0,
    scale: float = 1,
    degrees: float = 0,
    stretch_x: float = 1,
    stretch_y: float = 1,
) -> Matrix:
    """Stretch, then scale and turn, then move to ``(x, y)``."""
    angle = math.radians(degrees)
    cos, sin = math.cos(angle) * scale, math.sin(angle) * scale
    return np.array([[cos * stretch_x, -sin * stretch_y, x], [sin * stretch_x, cos * stretch_y, y]], float)


def compose(outer: Matrix, inner: Matrix) -> Matrix:
    """``inner`` applied first, then ``outer``."""
    offset = outer[:, :2] @ inner[:, 2] + outer[:, 2]
    return np.asarray(np.hstack([outer[:, :2] @ inner[:, :2], offset[:, None]]), dtype=np.float64)


def apply(matrix: Matrix, points: npt.ArrayLike) -> Matrix:
    """The points moved by ``matrix``, always as an ``(n, 2)`` array."""
    moved = np.atleast_2d(np.asarray(points, float)) @ matrix[:, :2].T + matrix[:, 2]
    return np.asarray(moved, dtype=np.float64)


def invert(matrix: Matrix) -> Matrix:
    return np.asarray(np.linalg.inv(np.vstack([matrix, [0, 0, 1]]))[:2], dtype=np.float64)


def scale_of(matrix: Matrix) -> float:
    return math.sqrt(abs(np.linalg.det(matrix[:, :2])))
