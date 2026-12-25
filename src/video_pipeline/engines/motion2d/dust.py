"""The dust in the air, seen only where the light touches it (#478): one computation for every plan.

A **light map** comes from the brightness of the drawing, much softened, and gathers around the light that was found
(a flame, else a beam or a lit window). Three planes of grains drift in it: many very fine ones far away, some in the
middle, a few large blurred ones close by, faster as they are closer. A grain dims as it enters the shadow; above a
flame it rises with the warm air. Fixed seed, every value a function of the time: nothing flickers nor jumps.
The figures were approved by Louis (25 December 2026); they are pixels of a 1080×1920 picture, scaled to it.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .ambience import TWO_PI
from .layer import Image

__all__ = ["Dust", "light_map"]

#: Far to near: number, radius, blur, opacity, speed.
PLANS = ((520, 1.35, 0.8, 0.70, 0.6), (150, 2.4, 1.0, 1.0, 1.0), (26, 7.0, 4.5, 0.46, 1.7))
#: The colour of the light on a grain (BGR); neutral by day.
WARM, NEUTRAL = (0.62, 0.86, 1.0), (1.0, 1.0, 1.0)
#: How fast the warm air rises above a flame (px/s), how far around it (share of the width).
RISE, RISE_REACH = 22.0, 0.34
#: A grain fades over this distance before an edge of the picture, and comes back from outside it.
EDGE, OUTSIDE = 60.0, 80.0

Plane = NDArray[np.float32]


def _near(x: Plane, y: Plane, sources: list[tuple[float, float]], width: float) -> Plane:
    """How close (0 to 1) each point is to the nearest source."""
    found = np.zeros_like(x)
    for sx, sy in sources:
        away = ((x - sx) ** 2 + (y - sy) ** 2) / (RISE_REACH * width) ** 2
        found = np.maximum(found, np.asarray((1 + away) ** -1.2, np.float32))
    return found


def light_map(picture: Image, sources: list[tuple[float, float]]) -> Plane:
    """Where the light falls (0 to 1), at a quarter of the size. ``sources``: points of the picture."""
    height, width = picture.shape[:2]
    size = (max(1, width // 4), max(1, height // 4))
    gray = cv2.cvtColor(picture[..., :3], cv2.COLOR_BGR2GRAY)
    small = np.asarray(cv2.resize(gray, size, interpolation=cv2.INTER_AREA), np.uint8)
    s = size[0] / 270
    if not sources:  # a white object is no light: the small bright ones are taken off
        ring = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (round(31 * s) | 1, round(31 * s) | 1))
        small = np.asarray(cv2.morphologyEx(small, cv2.MORPH_OPEN, ring), np.uint8)
    soft = cv2.GaussianBlur(np.minimum(small, 200).astype(np.float32), (0, 0), 9 * s)
    low, high = np.percentile(soft, (35, 97))
    bright = np.asarray(np.clip((soft - low) / max(float(high - low), 25.0), 0, 1) ** 1.3, np.float32)
    if not sources:
        return np.asarray(cv2.GaussianBlur(bright, (0, 0), 6 * s), np.float32)
    yy, xx = np.mgrid[0 : size[1], 0 : size[0]].astype(np.float32)
    near = _near(xx * 4, yy * 4, sources, width)
    lit = np.asarray(near * (0.55 + 0.45 * bright) * 1.25 + 0.10 * bright, np.float32)
    return np.asarray(np.clip(cv2.GaussianBlur(lit, (0, 0), 6 * s), 0, 1), np.float32)


class Dust:
    """The grains of one picture: :meth:`apply` adds those of instant ``t`` to a frame (BGR) in place."""

    def __init__(
        self,
        picture: Image,
        sources: list[tuple[float, float]],
        flames: list[tuple[float, float]],
        day: bool,
        strength: float = 1.0,
    ) -> None:
        """``sources``: the found lights; ``flames``: those that warm the air. ``strength``: how many grains and how
        bright, never how fast."""
        self.height, self.width = picture.shape[:2]
        self.scale = self.width / 1080
        self.lit = light_map(picture, sources)
        self.colour = NEUTRAL if day else WARM
        rng = np.random.default_rng(7)
        self.planes = []
        for count, radius, blur, opacity, speed in PLANS:
            x, y, a, b, c, d, e = np.asarray(rng.random((7, max(1, round(count * strength)))), np.float32)
            x = x * (self.width + 2 * OUTSIDE) - OUTSIDE
            y = y * (self.height + 2 * OUTSIDE) - OUTSIDE
            # Read where the grain starts, so that its climb is continuous.
            warm = _near(x, y, flames, self.width)
            shine = opacity * min(1.25, 0.5 + 0.5 * strength)
            self.planes.append((x, y, a, b, c, d, e, warm, radius, blur, shine, speed))

    def _grains(self, plane: tuple[Any, ...], t: float) -> tuple[Plane, Plane, Plane]:
        x, y, a, b, c, d, e, warm, _radius, _blur, shine, speed = plane
        v = speed * self.scale
        px = x + v * (
            14 * t * (c - 0.4)
            + 34 * np.sin(TWO_PI * (0.05 + 0.05 * b) * t + a * TWO_PI)
            + 12 * np.sin(TWO_PI * (0.13 + 0.06 * d) * t + b * TWO_PI)
        )
        py = y + v * (-9 * t * (0.2 + d) + 26 * np.sin(TWO_PI * (0.045 + 0.05 * d) * t + c * TWO_PI))
        py = py - RISE * self.scale * t * warm
        # A grain that leaves comes back from the other side, while it is out of the picture and unseen.
        px = (px + OUTSIDE) % (self.width + 2 * OUTSIDE) - OUTSIDE
        py = (py + OUTSIDE) % (self.height + 2 * OUTSIDE) - OUTSIDE
        edge = np.clip(np.minimum(np.minimum(px, self.width - px), np.minimum(py, self.height - py)) / EDGE, 0, 1)
        light = cv2.remap(self.lit, (px / 4).reshape(1, -1), (py / 4).reshape(1, -1), cv2.INTER_LINEAR).ravel()
        twinkle = 0.75 + 0.25 * np.sin(TWO_PI * (0.12 + 0.1 * e) * t + a * 9)
        alpha = shine * np.clip(light, 0, 1) ** 1.25 * twinkle * edge
        return px, py, np.asarray(alpha, np.float32)

    def layer(self, t: float) -> Image:
        """The grains of instant ``t`` as one brightness plane."""
        total = np.zeros((self.height, self.width), np.uint8)
        for plane in self.planes:
            radius, blur = plane[8] * self.scale, plane[9] * self.scale
            shrink = 4 if blur > 3 else 1  # a wide blur is made on a smaller plane
            mask = np.zeros((self.height // shrink, self.width // shrink), np.uint8)
            px, py, alpha = self._grains(plane, t)
            seen = alpha > 0.015
            for x, y, value in zip(px[seen], py[seen], alpha[seen], strict=True):
                centre = (round(float(x) * 8 / shrink), round(float(y) * 8 / shrink))
                cv2.circle(mask, centre, round(radius * 8 / shrink), round(255 * min(1.0, float(value))), -1,
                           cv2.LINE_AA, 3)  # fmt: skip
            mask = np.asarray(cv2.GaussianBlur(mask, (0, 0), blur / shrink), np.uint8)
            if shrink > 1:
                mask = np.asarray(cv2.resize(mask, (self.width, self.height)), np.uint8)
            total = np.asarray(cv2.add(total, mask), np.uint8)
        return total

    def apply(self, frame: Image, t: float) -> None:
        grains = self.layer(t)
        light = cv2.merge([cv2.convertScaleAbs(grains, alpha=share) for share in self.colour])
        region = frame[..., :3]
        frame[..., :3] = cv2.add(region, light)
