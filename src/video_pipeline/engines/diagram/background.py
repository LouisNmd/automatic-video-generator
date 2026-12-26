"""The background: one tile with soft grain and a grid, repeated without end."""

from __future__ import annotations

import math

import cv2
import numpy as np

from .affine import apply, compose, invert, scale_of
from .arrays import Image, Matrix
from .camera import HEIGHT, WIDTH
from .palette import Theme
from .sprite import Sprite, level_for

#: Side of the tile: a multiple of the two grid steps (90 and 450).
TILE_SIDE = 1800


def tile(theme: Theme, side: int = TILE_SIDE) -> Image:
    random = np.random.default_rng(5)
    noise = np.tile(random.normal(0, 1, (side // 16, side // 16)).astype(np.float32), (3, 3))
    blurred = cv2.GaussianBlur(noise, (0, 0), 10)
    large = cv2.resize(blurred, (3 * side, 3 * side))[side : 2 * side, side : 2 * side]
    grain = np.asarray(large, dtype=np.float32)
    grain /= np.abs(grain).max()
    base = np.array(theme.background, np.float32)
    image = np.clip(base + grain[..., None] * 13, 0, 255).astype(np.uint8)
    for step, colour, width in ((90, theme.grid, 2), (450, theme.grid_strong, 4)):
        for at in range(0, side + 1, step):
            cv2.line(image, (at, 0), (at, side), colour, width)
            cv2.line(image, (0, at), (side, at), colour, width)
    return np.asarray(image, dtype=np.uint8)


class Backdrop:
    """What the camera sees of the endless tile.

    Each halving of the tile is extended once, and only the window seen is read from it: drawing the whole world
    took 1.9 GB of memory, and ``BORDER_WRAP`` in ``warpAffine`` gives the same image twice as slowly.
    """

    def __init__(self, image: Image) -> None:
        self.tile = Sprite(image, (0, 0))
        self.extended: dict[int, Image] = {}

    def view(self, matrix: Matrix, size: tuple[int, int] = (WIDTH, HEIGHT)) -> Image:
        image, level = self.tile.level(level_for(scale_of(matrix)))
        side = int(image.shape[0])
        ratio = self.tile.width / side
        full = compose(matrix, np.array([[ratio, 0, (ratio - 1) / 2], [0, ratio, (ratio - 1) / 2]]))
        corners = apply(invert(full), [(0, 0), (size[0], 0), (0, size[1]), size])
        x0, y0 = np.floor(corners.min(0)).astype(int) - 2
        width, height = np.ceil(np.ptp(corners, axis=0)).astype(int) + 6
        big = self.extended.get(level)
        if big is None or big.shape[0] < side + height or big.shape[1] < side + width:

            def repeats(length: int) -> int:
                return math.ceil((side + length + 200) / side)

            tiled = np.tile(image, (repeats(int(height)), repeats(int(width)), 1))
            big = self.extended[level] = tiled[: side + height + 200, : side + width + 200].copy()
        left, top = x0 % side, y0 % side
        full = compose(full, np.array([[1, 0, x0], [0, 1, y0]], float))
        window = big[top : top + height, left : left + width]
        seen = cv2.warpAffine(window, full, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return np.asarray(seen, dtype=np.uint8)
