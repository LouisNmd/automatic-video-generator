"""Premultiplied BGRA images and the way they are laid on a frame: ``result = frame × (1 − alpha) + sprite``."""

from __future__ import annotations

import math
from collections.abc import Sequence

import cv2
import numpy as np

from .affine import apply, compose, scale_of
from .arrays import Image, Matrix

#: A sprite is not halved below this side.
_SMALLEST_HALVED = 24


def level_for(scale: float) -> int:
    """Which halving of an image to draw at ``scale``: drawing a much reduced image makes it flicker."""
    return max(0, math.floor(math.log2(1 / scale) + 0.35)) if scale < 0.8 else 0


class Sprite:
    """A premultiplied image with its pivot and its halvings, made when first needed."""

    def __init__(self, image: Image, pivot: tuple[float, float] | None = None) -> None:
        self.levels = [image]
        self.height, self.width = image.shape[:2]
        self.pivot = (self.width / 2, self.height / 2) if pivot is None else pivot
        #: For a label: the centre (from the pivot) and half width of each line of text.
        self.lines: list[tuple[float, float]] = []

    def level(self, wanted: int) -> tuple[Image, int]:
        """The halving ``wanted``, or the smallest one that exists, and its number."""
        while len(self.levels) <= wanted:
            last = self.levels[-1]
            if min(last.shape[:2]) < _SMALLEST_HALVED:
                break
            half = (last.shape[1] // 2, last.shape[0] // 2)
            self.levels.append(np.asarray(cv2.resize(last, half, interpolation=cv2.INTER_AREA), dtype=np.uint8))
        number = min(wanted, len(self.levels) - 1)
        return self.levels[number], number


def paste(
    frame: Image,
    sprite: Sprite,
    matrix: Matrix,
    opacity: float = 1.0,
    add: bool = False,
    clip: Image | None = None,
) -> None:
    """Lay ``sprite`` (its pivot at the origin of ``matrix``) on ``frame``, in place.

    Args:
        add: add the colours (light) instead of covering.
        clip: a mask of the size of the frame that cuts the sprite.
    """
    scale = scale_of(matrix)
    if scale < 1e-3 or opacity <= 0.003:
        return
    image, _ = sprite.level(level_for(scale))
    height, width = image.shape[:2]
    ratio_x, ratio_y = sprite.width / width, sprite.height / height
    shift = np.array(
        [
            [ratio_x, 0, -sprite.pivot[0] + (ratio_x - 1) / 2],
            [0, ratio_y, -sprite.pivot[1] + (ratio_y - 1) / 2],
        ]
    )
    full = compose(matrix, shift)
    corners = apply(full, [[0, 0], [width, 0], [0, height], [width, height]])
    left, top = max(0, int(corners[:, 0].min()) - 1), max(0, int(corners[:, 1].min()) - 1)
    right = min(frame.shape[1], int(corners[:, 0].max()) + 2)
    bottom = min(frame.shape[0], int(corners[:, 1].max()) + 2)
    if right <= left or bottom <= top:
        return
    local = full.copy()
    local[0, 2] -= left
    local[1, 2] -= top
    drawn = cv2.warpAffine(
        image,
        local,
        (right - left, bottom - top),
        flags=cv2.INTER_LINEAR if scale < 1.02 else cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0,) * image.shape[2],
    )
    if opacity < 1:
        drawn = cv2.convertScaleAbs(drawn, alpha=opacity)
    if clip is not None:
        window = clip[top:bottom, left:right]
        drawn = cv2.multiply(drawn, cv2.merge([window] * drawn.shape[2]), scale=1 / 255.0)
    region = frame[top:bottom, left:right]
    if add:
        region[:] = cv2.add(region, drawn[..., :3])
        return
    left_through = cv2.bitwise_not(drawn[..., 3])
    covered = cv2.multiply(region, cv2.merge([left_through] * 3), scale=1 / 255.0)
    region[:] = cv2.add(covered, drawn[..., :3])


def solid(alpha: Image, colour: Sequence[int]) -> Image:
    """A premultiplied image of one colour cut by ``alpha``."""
    channels = [cv2.convertScaleAbs(alpha, alpha=value / 255.0) for value in colour]
    return np.asarray(np.dstack([*channels, alpha]), dtype=np.uint8)


def over(below: Image, above: Image) -> Image:
    """``above`` laid on ``below``, both premultiplied."""
    through = cv2.bitwise_not(above[..., 3])
    covered = cv2.multiply(below, cv2.merge([through] * 4), scale=1 / 255.0)
    return np.asarray(cv2.add(covered, above), dtype=np.uint8)


def disc(radius: int) -> Image:
    """The round brush that thickens a mask."""
    return np.asarray(cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2), dtype=np.uint8)
