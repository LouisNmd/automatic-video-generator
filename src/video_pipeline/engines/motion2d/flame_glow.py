"""« Lueur de la flamme » (#474): the light of a found flame, which follows its rhythm and fades with the distance.

Three factors, worked out once at a quarter of the size: the distance to the flame, in the picture **and in depth**
(the map of the parallax, when there is one); what the drawing already shows as lit (warm paint answers fully, the
rest at a quarter); the level of the flame, the same as its halo's. The light **multiplies** the picture: black stays
black. Figures tried on Louis's drawing and approved by him.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from numpy.typing import NDArray

from .ambience import TWO_PI
from .candles import Flame
from .layer import Image

__all__ = ["FlameGlow"]

#: The brightness added or removed at 100 %, and its share on blue, green and red.
GAIN, TINT = 0.20, (0.70, 0.90, 1.0)
#: Weight of the depth in the distance, the distance (share of the width) at which the light is down, and how fast.
DEPTH_WEIGHT, REACH, FALL = 1.15, 0.42, 1.35
#: How much the paint that is not warm still answers, and the warmth that answers fully.
COLD_ANSWER, WARM_FULL = 0.25, 0.5
#: Under this weight the light would not change a level: left out of the rectangle worked on.
FAINTEST = 0.02

Plane = NDArray[np.float32]


class FlameGlow:
    """The light of the flames of one picture: :meth:`apply` lights a frame (BGR) of instant ``t`` in place."""

    def __init__(self, picture: Image, flames: list[Flame], depth: Plane | None, strength: float = 1.0) -> None:
        """``depth``: 0 far to 1 near, at any size, or None to do without."""
        height, width = picture.shape[:2]
        self.strength = strength
        small = (max(1, width // 4), max(1, height // 4))
        q = cv2.resize(picture[..., :3], small, interpolation=cv2.INTER_AREA).astype(np.float32)
        s = small[0] / 270  # the pixels below are those of a quarter of a 1080-wide picture
        warmth: Plane = np.asarray(np.clip((q[..., 2] - q[..., 0]) / np.maximum(q.max(2), 30), 0, 1), np.float32)
        warmth = np.asarray(cv2.GaussianBlur(warmth, (0, 0), 2 * s), np.float32)
        answer = COLD_ANSWER + (1 - COLD_ANSWER) * np.clip(warmth / WARM_FULL, 0, 1)
        far = None if depth is None else cv2.resize(depth, small, interpolation=cv2.INTER_LINEAR)
        yy, xx = np.mgrid[0 : small[1], 0 : small[0]].astype(np.float32)
        maps: list[Plane] = []
        for flame in flames:
            x, y = (flame.x + flame.w / 2) / 4, (flame.y + flame.h / 2) / 4
            away = ((xx - x) ** 2 + (yy - y) ** 2) / small[0] ** 2
            if far is not None:
                # The depth of the foot of the flame, surer than that of the glass or the flame itself.
                foot = far[int(y + 20 * s) : int(y + 60 * s), max(0, int(x - 10 * s)) : int(x + 10 * s) + 1]
                at = float(np.median(foot)) if foot.size else float(far[min(int(y), small[1] - 1), int(x)])
                away = away + (DEPTH_WEIGHT * (far - at)) ** 2
            lit: Plane = np.asarray((1 + away / REACH**2) ** -FALL * answer, np.float32)
            lit = np.asarray(cv2.GaussianBlur(lit, (0, 0), 1.5 * s), np.float32)
            maps.append(np.asarray(np.clip(lit / max(1e-6, float(np.percentile(lit, 99.7))), 0, 1), np.float32))
        # Several flames share the light: together they never add up to more than one.
        total = np.sum(maps, axis=0)
        share = np.minimum(1.0, 1.0 / np.maximum(total, 1e-6))
        x0, y0, w, h = cv2.boundingRect((total > FAINTEST).astype(np.uint8))
        self.area = (slice(4 * y0, min(height, 4 * (y0 + h))), slice(4 * x0, min(width, 4 * (x0 + w))))
        self.size = (self.area[1].stop - self.area[1].start, self.area[0].stop - self.area[0].start)
        self.maps = [np.asarray((m * share)[y0 : y0 + h, x0 : x0 + w], np.float32) for m in maps]
        # One flame only changes its level: its map is enlarged and tinted once.
        self.full: Image | None = None
        if len(self.maps) == 1:
            full = cv2.resize(self.maps[0] * np.float32(255), self.size)
            self.full = np.asarray(cv2.convertScaleAbs(cv2.merge([full * share for share in TINT])), np.uint8)

    def apply(self, frame: Image, t: float) -> None:
        levels = []
        for k in range(len(self.maps)):
            p = k * 1.9  # the rhythm of the halo of the same flame (``Candles``)
            levels.append(
                0.55 * math.sin(TWO_PI * 1.3 * t + p)
                + 0.30 * math.sin(TWO_PI * 2.3 * t + 2.1 * p)
                + 0.15 * math.sin(TWO_PI * 0.6 * t + p)
            )
        region = frame[self.area][..., :3]
        if self.full is not None:
            gain = GAIN * self.strength * levels[0]
            change = cv2.multiply(region, self.full, scale=abs(gain) / 255.0)
            frame[self.area][..., :3] = cv2.add(region, change) if gain > 0 else cv2.subtract(region, change)
            return
        field: Plane = np.zeros_like(self.maps[0])
        for one, level in zip(self.maps, levels, strict=True):
            field += one * np.float32(level)
        field = np.asarray(cv2.resize(field * np.float32(GAIN * self.strength * 255), self.size), np.float32)
        light = cv2.merge([field * share for share in TINT])
        more = cv2.multiply(region, cv2.convertScaleAbs(np.maximum(light, 0)), scale=1 / 255.0)
        less = cv2.multiply(region, cv2.convertScaleAbs(np.maximum(-light, 0)), scale=1 / 255.0)
        frame[self.area][..., :3] = cv2.subtract(cv2.add(region, more), less)
