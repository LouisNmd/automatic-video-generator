"""Living vegetation (#277): trees, bushes and grass that sway in the wind.

The green paint of a decor is found in the picture (never by a model). Each mass of green sways sideways with an
amplitude that grows with the height above its own base: the foot of a tree or of a bush does not move, its top does,
and a gust travels along the picture instead of every leaf moving together. Pure functions of the time, no chance.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image
from .words import has_word

__all__ = ["FOLIAGE_WORDS", "Foliage", "foliage_mask", "has_foliage"]

TWO_PI = 2 * math.pi

#: Words of a decor description that say there is vegetation in the picture.
FOLIAGE_WORDS = (
    "tree", "trees", "forest", "wood", "woods", "grass", "meadow", "meadows", "field", "fields", "bush", "bushes",
    "shrub", "shrubs", "scrub", "garden", "gardens", "olive", "olives", "vineyard", "vineyards", "vines", "wheat",
    "palm", "palms", "leaves", "jungle", "hill", "hills", "vegetation", "orchard", "reeds", "cypress", "cypresses",
    "pine", "pines", "oak", "oaks", "grove", "countryside",
)  # fmt: skip

#: Green masses smaller than this share of the picture are a leaf on a hat, not vegetation.
MIN_FOLIAGE = 0.004
#: How far (px at 1080 wide) the top of a mass sways, and the height above its base that sways in full.
SWAY, REACH = 4.0, 260.0


def has_foliage(text: str) -> bool:
    """True when the decor description names vegetation (whole words)."""
    return has_word(text, FOLIAGE_WORDS)


def foliage_mask(img: Image, exclude: NDArray[np.uint8] | None = None) -> NDArray[np.uint8] | None:
    """The green masses of a decor as a 0/1 mask of the picture's size (ink around them included), or None.

    ``exclude`` is a mask of what is not vegetation whatever its colour (the water of the same picture: a pale sea
    is as green as a meadow).
    """
    h, w = img.shape[:2]
    small = cv2.resize(img[..., :3], (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
    hue, sat, val = (np.asarray(c, dtype=np.uint8) for c in cv2.split(cv2.cvtColor(small, cv2.COLOR_BGR2HSV)))
    green = ((hue >= 30) & (hue <= 85) & (sat >= 70) & (val >= 35)).astype(np.uint8)
    if exclude is not None:
        green[cv2.resize(exclude, (green.shape[1], green.shape[0]), interpolation=cv2.INTER_NEAREST) > 0] = 0
    green = np.asarray(cv2.morphologyEx(green, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), dtype=np.uint8)
    green = np.asarray(cv2.morphologyEx(green, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)), dtype=np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(green)
    out = np.zeros(green.shape, np.uint8)
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] >= MIN_FOLIAGE * green.size:
            out[labels == i] = 1
    if not out.any():
        return None
    # The ink around the leaves sways with them.
    out = np.asarray(cv2.dilate(out, np.ones((5, 5), np.uint8)), dtype=np.uint8)
    return np.asarray(cv2.resize(out, (w, h), interpolation=cv2.INTER_NEAREST), dtype=np.uint8)


class Foliage:
    """The green masses of a decor, swaying: the foot of every mass is still, its top moves most."""

    def __init__(self, mask: NDArray[np.uint8], scale: float = 1.0, gain: float = 1.0) -> None:
        h, w = mask.shape
        self.scale = scale
        ys, xs = np.where(mask > 0)
        self.ready = len(ys) > 0
        if not self.ready:
            return
        self.y0, self.y1 = int(ys.min()), int(ys.max()) + 1
        self.x0, self.x1 = int(xs.min()), int(xs.max()) + 1
        box = mask[self.y0 : self.y1, self.x0 : self.x1]
        # Height above the foot of the mass, per column of each mass: computed at half size, the weights are smooth.
        half = cv2.resize(box, (max(1, box.shape[1] // 2), max(1, box.shape[0] // 2)), interpolation=cv2.INTER_NEAREST)
        count, labels = cv2.connectedComponents(half)
        weight = np.zeros(half.shape, np.float32)
        rows = np.arange(half.shape[0], dtype=np.float32)[:, None]
        for i in range(1, count):
            part = labels == i
            cols = part.any(axis=0)
            foot = np.where(cols, half.shape[0] - 1 - np.argmax(part[::-1], axis=0), 0).astype(np.float32)
            height = np.clip((foot[None, :] - rows) * 2 / (REACH * scale), 0, 1) ** 1.4
            weight[part] = height[part]
        full = cv2.resize(weight, (box.shape[1], box.shape[0]), interpolation=cv2.INTER_LINEAR)
        feather = cv2.GaussianBlur(box.astype(np.float32), (0, 0), 2.0)
        self.weight = (full * SWAY * scale * gain).astype(np.float32)
        self.mask3 = cv2.merge([np.asarray(feather * 255, dtype=np.uint8)] * 3)
        self.rest3 = 255 - self.mask3
        self.cols = np.arange(self.x0, self.x1, dtype=np.float32)
        gx, gy = np.meshgrid(np.arange(box.shape[1], dtype=np.float32), np.arange(box.shape[0], dtype=np.float32))
        self.grid_x, self.grid_y = gx, gy
        self.size = (h, w)

    def apply(self, frame: Image, t: float) -> None:
        """Sway the green masses of ``frame`` (BGR, the decor at instant ``t``) in place."""
        if not self.ready:
            return
        box: Any = frame[self.y0 : self.y1, self.x0 : self.x1]
        # A gust travels along the picture: the phase depends on the column, two waves that never line up.
        gust = 0.7 * np.sin(TWO_PI * 0.33 * t + 0.011 * self.cols) + 0.3 * np.sin(
            TWO_PI * 0.83 * t + 0.027 * self.cols + 1.1
        )
        moved = cv2.remap(
            np.ascontiguousarray(box),
            (self.grid_x + self.weight * gust[None, :].astype(np.float32)).astype(np.float32),
            self.grid_y,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT,
        )
        box[:] = cv2.add(
            cv2.multiply(box, self.rest3, scale=1 / 255.0), cv2.multiply(moved, self.mask3, scale=1 / 255.0)
        )
