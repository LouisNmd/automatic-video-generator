"""The living sea (#273): waves that slide and glints that twinkle on the water of a decor.

A decor drawn by Gemini is one flat picture: before this module a sea, a lake or a river stayed frozen for the whole
scene, while only snow, smoke, dust and lit windows moved. The water is found **in the picture** (never by a model:
nothing local runs on the user's Mac) and moves with formulas of the time and fixed seeds: the same decor and the
same instant give the same pixels.

Finding the water. A sea is paint with no ink, between its wave marks, and its colour changes from the sky's
reflection at the horizon to a deep blue near the shore, so no single colour finds it. The seed is the blue-green
paint; the water then grows through the calm pixels around it (a pale sea close to the horizon), and stops at ink
(the horizon line, the shore, the hull of a boat). A blue sky is never water: whatever touches the top edge is left
alone. When the result is too small to be a sea, nothing moves: leaving the picture still is the safe failure.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image
from .words import has_word

__all__ = ["Glints", "Water", "has_water", "water_mask"]

TWO_PI = 2 * math.pi

#: Words (whole words, any case) of a decor description that say there is a stretch of water in the picture.
#: ``underwater`` and ``seabed`` are not in the list on purpose: there the whole picture is water, not a surface.
WATER_WORDS = (
    "sea", "ocean", "lake", "river", "bay", "harbour", "harbor", "lagoon", "pond", "water", "waves", "shore",
    "coast", "canal", "port", "cove", "fjord", "gulf", "strait", "estuary",
)  # fmt: skip

#: A stretch of water smaller than this share of the picture is a puddle or a blue roof, not a sea.
MIN_WATER = 0.02
#: How far (px at 1080 wide) the water slides at the bottom of the picture and near the horizon.
NEAR_SLIDE, FAR_SLIDE = 7.0, 1.6
#: Slowest wave: one band crosses in this many seconds.
WAVE_SECONDS = 3.4


def has_water(text: str) -> bool:
    """True when the decor description names water (whole words: ``seabed`` or ``portrait`` do not count)."""
    return has_word(text, WATER_WORDS)


def _calm(gray: NDArray[np.uint8], value: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """The pixels of flat paint: little change from one pixel to the next and not dark (no ink)."""
    soft = cv2.GaussianBlur(gray, (0, 0), 1.2).astype(np.float32)
    grad = cv2.magnitude(cv2.Sobel(soft, cv2.CV_32F, 1, 0), cv2.Sobel(soft, cv2.CV_32F, 0, 1))
    calm = ((grad < 14.0) & (value > 95)).astype(np.uint8)
    return np.asarray(cv2.morphologyEx(calm, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), dtype=np.uint8)


def water_mask(img: Image) -> NDArray[np.uint8] | None:
    """The water of a decor as a 0/1 mask of the picture's size, or None when no stretch of water is found.

    Measured at half size: the mask is feathered afterwards, and the full-size gradient took seconds on a MacBook
    Air 2017.
    """
    h, w = img.shape[:2]
    small = cv2.resize(img[..., :3], (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hue, sat, val = (np.asarray(c, dtype=np.uint8) for c in cv2.split(hsv))
    seed = ((hue >= 78) & (hue <= 130) & (sat >= 45) & (val >= 70)).astype(np.uint8)
    seed = np.asarray(cv2.morphologyEx(seed, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), dtype=np.uint8)
    if not seed.any():
        return None
    calm = _calm(np.asarray(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), dtype=np.uint8), val)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(calm)
    touched = {int(v) for v in np.unique(labels[(seed > 0) & (calm > 0)]) if v}
    grown = np.isin(labels, [i for i in touched if stats[i, cv2.CC_STAT_TOP] > 0]).astype(np.uint8)
    water = seed | grown
    # What touches the top edge is a sky. It is removed *before* the next step: the thin ink of a horizon is closed
    # by it, and a blue sky would otherwise be joined to the sea below.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(water)
    water[np.isin(labels, [i for i in range(1, count) if stats[i, cv2.CC_STAT_TOP] == 0])] = 0
    # The wave marks (ink dashes) are part of the sea and must move with it: close the small holes they leave.
    closer = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    water = np.asarray(cv2.morphologyEx(water, cv2.MORPH_CLOSE, closer), dtype=np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(water)
    out = np.zeros(water.shape, np.uint8)
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] >= MIN_WATER * water.size:
            out[labels == i] = 1
    if not out.any():
        return None
    return np.asarray(cv2.resize(out, (w, h), interpolation=cv2.INTER_NEAREST), dtype=np.uint8)


class Glints:
    """Short bright dashes on the water that twinkle one after another, bigger and slower near the viewer."""

    def __init__(self, core: NDArray[np.bool_], seed: int = 5, count: int = 70) -> None:
        rng = np.random.default_rng(seed)
        ys, xs = np.nonzero(core[::4, ::4])
        self.items: list[tuple[float, float, float, float, float, float]] = []
        if len(ys) == 0:
            return
        top, bottom = float(ys.min() * 4), float(max(ys.max() * 4, ys.min() * 4 + 1))
        for k in rng.integers(0, len(ys), count):
            y, x = float(ys[k] * 4 + rng.random() * 4), float(xs[k] * 4 + rng.random() * 4)
            depth = (y - top) / (bottom - top)
            length = (9 + 34 * depth) * (0.6 + 0.8 * rng.random())
            period = 1.3 + 2.4 * rng.random()
            self.items.append((x, y, length, 1.4 + 2.6 * depth, period, rng.random() * TWO_PI))

    def draw(self, alpha: NDArray[np.uint8], t: float, origin: tuple[int, int]) -> None:
        """Write the glints of instant ``t`` into ``alpha`` (the box whose top-left corner is ``origin``)."""
        oy, ox = origin
        for x, y, length, thick, period, phase in self.items:
            level = max(0.0, math.sin(TWO_PI * t / period + phase)) ** 3
            if level > 0.05:
                cv2.ellipse(alpha, ((x - ox, y - oy), (2 * length, 2 * thick), 0.0), int(255 * level), -1, cv2.LINE_AA)


class Water:
    """A stretch of water that moves: rows slide sideways in waves, thinner near the horizon, and glints twinkle."""

    def __init__(
        self, mask: NDArray[np.uint8], light: tuple[int, int, int], scale: float = 1.0, gain: float = 1.0
    ) -> None:
        h, w = mask.shape
        reach = math.ceil(NEAR_SLIDE * scale * max(1.0, gain)) + 3  # a wider swell starts further from the shore
        solid = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
        feather = cv2.GaussianBlur(solid.astype(np.float32), (0, 0), 2.5)
        ys, xs = np.where(feather > 0.01)
        self.ready = len(ys) > 0
        if not self.ready:
            return
        self.y0, self.y1 = max(0, int(ys.min()) - 1), min(h, int(ys.max()) + 2)
        self.x0, self.x1 = max(0, int(xs.min()) - 1), min(w, int(xs.max()) + 2)
        box = feather[self.y0 : self.y1, self.x0 : self.x1]
        self.mask3 = cv2.merge([np.asarray(box * 255, dtype=np.uint8)] * 3)
        self.rest3 = 255 - self.mask3
        rows = np.arange(self.y0, self.y1, dtype=np.float32)
        cols = np.arange(self.x0, self.x1, dtype=np.float32)
        # Depth 0 at the far edge of the sea, 1 at its near edge: the slide grows, the waves widen.
        top, bottom = float(ys.min()), float(max(ys.max(), ys.min() + 1))
        depth = np.clip((rows - top) / (bottom - top), 0, 1)
        self.slide = ((FAR_SLIDE + (NEAR_SLIDE - FAR_SLIDE) * depth) * scale * gain).astype(np.float32)
        self.band = (26 * depth**1.7).astype(np.float32)  # bands thin out towards the horizon
        self.band2 = (9 * depth**1.3 + 2).astype(np.float32)
        self.cols = (cols / max(1.0, 0.18 * w)).astype(np.float32)
        # cv2.remap reads the box, so the maps are in the box's own coordinates (0 at its top-left corner).
        self.grid_x, self.grid_y = np.meshgrid(cols - self.x0, rows - self.y0)
        self.light = light
        self.glints = Glints(solid[::1, ::1] > 0, seed=5)

    def apply(self, frame: Image, t: float) -> None:
        """Move the water of ``frame`` (BGR, the decor at instant ``t``) in place."""
        if not self.ready:
            return
        box: Any = frame[self.y0 : self.y1, self.x0 : self.x1]
        # Two waves that never line up. sin(a + b) is split into products of a row term and a column term, so the
        # displacement of every pixel costs two outer products instead of one sine per pixel.
        p1 = TWO_PI * (self.band - t / WAVE_SECONDS)
        p2 = TWO_PI * (self.band2 - t / (WAVE_SECONDS * 1.45))
        sx, cx = np.sin(TWO_PI * self.cols + 1.3), np.cos(TWO_PI * self.cols + 1.3)
        dx = self.slide[:, None] * (
            0.65 * np.sin(p1)[:, None] + 0.35 * (np.sin(p2)[:, None] * cx + np.cos(p2)[:, None] * sx)
        )
        dy = 0.22 * self.slide[:, None] * np.sin(p2 + 0.8)[:, None]
        moved = cv2.remap(
            np.ascontiguousarray(box),
            (self.grid_x + dx).astype(np.float32),
            (self.grid_y + dy).astype(np.float32),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT,
        )
        mixed = cv2.add(
            cv2.multiply(box, self.rest3, scale=1 / 255.0), cv2.multiply(moved, self.mask3, scale=1 / 255.0)
        )
        alpha = np.zeros(mixed.shape[:2], np.uint8)
        self.glints.draw(alpha, t, (self.y0, self.x0))
        a3 = cv2.multiply(cv2.merge([alpha] * 3), self.mask3, scale=1 / 255.0)
        color = np.empty_like(mixed)
        color[:] = self.light
        box[:] = cv2.add(cv2.multiply(mixed, 255 - a3, scale=1 / 255.0), cv2.multiply(color, a3, scale=0.85 / 255.0))
