"""The living seabed (#277): a decor seen under the water.

Nothing of a surface is there to move, so the whole picture lives: a soft ripple bends it as the water does, pale
shafts of light sway from above, specks drift in the water and a few bubbles rise. Pure functions of the time, fixed
seeds, no look at the picture itself.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

from .layer import Image
from .words import has_word

__all__ = ["UNDERWATER_WORDS", "Underwater", "has_underwater"]

TWO_PI = 2 * math.pi

#: Words that say the decor is seen under the water (whole words or phrases).
UNDERWATER_WORDS = (
    "underwater", "undersea", "seabed", "seafloor", "sea floor", "ocean floor", "submerged", "under the sea",
    "under the water", "beneath the waves", "aquarium", "reef", "coral",
)  # fmt: skip

#: Largest slide of the ripple (px at 1080 wide).
RIPPLE = 2.6
#: Strength of the light shafts (share of the way to white) and their colour (BGR: a pale cyan).
SHAFT_STRENGTH = 0.20
SHAFT_COLOR = (255, 240, 205)


def has_underwater(text: str) -> bool:
    """True when the decor description puts the picture under the water."""
    return has_word(text, UNDERWATER_WORDS)


class Underwater:
    """Ripple, shafts of light, drifting specks and rising bubbles over a whole decor."""

    def __init__(self, size: tuple[int, int], scale: float = 1.0, seed: int = 4) -> None:
        h, w = size
        self.h, self.w, self.scale = h, w, scale
        rng = np.random.default_rng(seed)
        # The ripple is computed on a grid a quarter of the size and enlarged: a smooth field needs no more.
        self.qh, self.qw = max(2, h // 4), max(2, w // 4)
        self.qx = np.linspace(0, TWO_PI * 3.1, self.qw, dtype=np.float32)
        self.qy = np.linspace(0, TWO_PI * 5.3, self.qh, dtype=np.float32)
        self.grid_x, self.grid_y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        # Shafts: a low-resolution picture of light, stronger at the top, slanted by a few degrees.
        self.sh, self.sw = max(2, h // 8), max(2, w // 8)
        yy, xx = np.mgrid[0 : self.sh, 0 : self.sw].astype(np.float32)
        slant = math.radians(14)
        self.shaft_u = (xx * math.cos(slant) + yy * math.sin(slant)) / self.sw * TWO_PI * 3.2
        self.shaft_fall = (1 - yy / self.sh) ** 1.3
        # Specks: slow, small, pale. Bubbles: a few, rising with a sway.
        self.light = np.empty((h, w, 3), np.uint8)
        self.light[:] = SHAFT_COLOR
        self.specks = rng.random((90, 5))
        self.bubbles = rng.random((7, 5))

    def apply(self, frame: Image, t: float) -> None:
        """Make ``frame`` (BGR, the decor at instant ``t``) live under the water, in place."""
        out: Any = frame
        dx = (
            np.sin(self.qy[:, None] * 1.0 - TWO_PI * t / 3.7 + self.qx[None, :] * 0.6) * 0.6
            + np.sin(self.qy[:, None] * 0.55 + TWO_PI * t / 5.3 + self.qx[None, :] * 1.1 + 1.2) * 0.4
        ).astype(np.float32)
        dy = np.sin(self.qx[None, :] * 0.8 - TWO_PI * t / 4.4 + self.qy[:, None] * 0.7).astype(np.float32)
        amplitude = RIPPLE * self.scale
        map_x = self.grid_x + cv2.resize(dx * amplitude, (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        map_y = self.grid_y + cv2.resize(dy * amplitude * 0.5, (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        out[:] = cv2.remap(np.ascontiguousarray(out), map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        self._shafts(out, t)
        self._particles(out, t)

    def _shafts(self, out: Any, t: float) -> None:
        sway = 0.5 + 0.5 * np.sin(self.shaft_u + TWO_PI * t / 9.0)
        sway2 = 0.5 + 0.5 * np.sin(self.shaft_u * 0.47 - TWO_PI * t / 13.0 + 2.0)
        beam = np.clip((sway * sway2 - 0.18) * 2.2, 0, 1) ** 1.5 * self.shaft_fall
        level = cv2.resize(
            (beam * 255 * SHAFT_STRENGTH).astype(np.uint8), (self.w, self.h), interpolation=cv2.INTER_LINEAR
        )
        # Additive light, all in bytes: the shafts only ever lift what they fall on.
        out[:] = cv2.add(out, cv2.multiply(self.light, cv2.merge([level] * 3), scale=1 / 255.0))

    def _particles(self, out: Any, t: float) -> None:
        h, w, s = self.h, self.w, self.scale
        alpha = np.zeros((h, w), np.uint8)
        for x, y, z, q, k in self.specks:
            px = (x * w + 9 * s * t * (q - 0.5) + 14 * s * math.sin(TWO_PI * (0.08 + 0.1 * k) * t + q * 6.28)) % w
            py = (y * h + 11 * s * t * (0.3 + z)) % h
            cv2.circle(
                alpha, (round(px), round(py)), max(1, round((1.2 + 1.8 * z) * s)), int(90 + 110 * k), -1, cv2.LINE_AA
            )
        shade = cv2.merge([alpha] * 3)
        out[:] = cv2.add(
            cv2.multiply(out, 255 - shade, scale=1 / 255.0),
            cv2.multiply(np.full_like(out, 235), shade, scale=1 / 255.0),
        )
        rim = np.zeros((h, w), np.uint8)
        for x, y, r, speed, ph in self.bubbles:
            radius = (6 + 12 * r) * s
            span = h + 4 * radius
            py = h + 2 * radius - (y * span + (60 + 80 * speed) * s * t) % span
            px = x * w + 10 * s * math.sin(TWO_PI * (0.35 + 0.3 * speed) * t + ph * 6.28)
            c = (round(px), round(py))
            cv2.circle(rim, c, round(radius), 200, max(1, round(2 * s)), cv2.LINE_AA)
            cv2.circle(
                rim,
                (c[0] - round(radius * 0.38), c[1] - round(radius * 0.38)),
                max(1, round(radius * 0.18)),
                255,
                -1,
                cv2.LINE_AA,
            )
        shade = cv2.merge([rim] * 3)
        out[:] = cv2.add(
            cv2.multiply(out, 255 - shade, scale=0.6 / 255.0 * 255 / 255.0),
            cv2.multiply(np.full_like(out, 245), shade, scale=0.6 / 255.0),
        )
