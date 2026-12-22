"""The smoke that is drawn (#394): painted out of the sky, then drawn again, waving.

Its foot stays on the chimney and the wave grows as it rises. The formulas and their figures were validated by Louis
on a prototype (22 December 2026). Only the box around the smoke is worked on at each frame.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image

__all__ = ["DrawnSmoke"]

TWO_PI = 2 * math.pi
#: A pixel darker than this (grey level) next to the smoke is its ink line.
INK = 60


class DrawnSmoke:
    """The drawn smoke of a sky: :meth:`clean` takes it out of the picture, :meth:`draw` puts it back in motion."""

    def __init__(
        self, img: Image, sky: NDArray[np.uint8], smoke: NDArray[np.uint8], scale: float = 1.0, strength: float = 1.0
    ) -> None:
        h, w = sky.shape
        self.scale, self.strength = scale, strength
        x, y, bw, bh = cv2.boundingRect(smoke)
        mx, my = 10 + round(30 * scale * max(1.0, strength)) + 4, round(10 * scale * max(1.0, strength)) + 4
        self.box = (max(0, y - my), min(h, y + bh + my), max(0, x - mx), min(w, x + bw + mx))
        a, b, c, d = self.box
        bgr = img[a:b, c:d, :3].astype(np.float32)
        # The ink line drawn around the smoke goes with it, else it stays behind as a second, still outline.
        ink = (cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2GRAY) < INK).astype(np.uint8)
        ink[y + bh + 4 :] = 0  # nor the outline of the chimney below the foot
        line = np.asarray(cv2.dilate(smoke, np.ones((21, 21), np.uint8)), np.uint8) & ink
        wide = np.asarray(cv2.dilate(smoke | line, np.ones((7, 7), np.uint8)), dtype=np.uint8)
        # The sky with its smoke, the ink around the smoke included; never the chimney nor what stands in front.
        open_air = np.asarray(
            cv2.morphologyEx(sky | smoke | line, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8)), np.uint8
        )
        soft = cv2.GaussianBlur(wide[a:b, c:d].astype(np.float32), (0, 0), 1.5)
        self.alpha = np.clip(soft, 0, 1) * open_air[a:b, c:d]
        self.layer = np.asarray(bgr * self.alpha[..., None], np.float32)
        # The sky behind the smoke, averaged from the open sky around it (measured at quarter size).
        size = (max(1, w // 4), max(1, h // 4))
        open_sky = (cv2.erode(sky, np.ones((5, 5), np.uint8)) > 0) & (cv2.dilate(wide, np.ones((9, 9), np.uint8)) == 0)
        weight = cv2.resize(open_sky.astype(np.float32), size, interpolation=cv2.INTER_AREA)
        picture = cv2.resize(img[..., :3], size, interpolation=cv2.INTER_AREA).astype(np.float32)
        if weight.any():  # clouds are part of the sky mask but not of the colour behind the smoke
            usual = np.median(picture[weight > 0.5], axis=0) if (weight > 0.5).any() else picture.mean((0, 1))
            weight = weight * (np.abs(picture - usual).max(2) < 40)
        sigma = 45 * scale / 4
        total = cv2.GaussianBlur(picture * weight[..., None], (0, 0), sigma)
        plate = total / np.maximum(cv2.GaussianBlur(weight, (0, 0), sigma), 1e-4)[..., None]
        self.plate = np.asarray(cv2.resize(plate, (w, h))[a:b, c:d], np.float32)
        self.allowed = np.asarray(cv2.GaussianBlur(open_air[a:b, c:d].astype(np.float32), (0, 0), 1.0), np.float32)
        gy, gx = np.mgrid[a:b, c:d].astype(np.float32)
        self.x, self.y = gx - c, gy - a
        self.height = np.clip((y + bh - gy) / max(1, bh), 0, 1.2).astype(np.float32)

    def clean(self, frame: Image) -> None:
        """Paint the smoke out of ``frame`` (BGR) in place."""
        a, b, c, d = self.box
        region: Any = frame[a:b, c:d]
        alpha = self.alpha[..., None]
        region[:] = np.clip(np.rint(region * (1 - alpha) + self.plate * alpha), 0, 255).astype(np.uint8)

    def draw(self, frame: Image, t: float) -> None:
        """Draw the smoke of instant ``t`` over ``frame`` (BGR) in place."""
        u, s = self.height, self.scale * self.strength
        dx = 16 * u**1.2 * np.sin(TWO_PI * (0.45 * t - 1.1 * u)) + 6 * u * np.sin(TWO_PI * (0.8 * t - 2.1 * u) + 1)
        dy = 5 * u * np.sin(TWO_PI * (0.6 * t - 1.6 * u))
        mx = np.asarray(self.x - dx * s, np.float32)
        my = np.asarray(self.y - dy * s, np.float32)
        alpha = cv2.remap(self.alpha, mx, my, cv2.INTER_LINEAR)[..., None]
        layer = cv2.remap(self.layer, mx, my, cv2.INTER_LINEAR)
        allowed = self.allowed[..., None]
        a, b, c, d = self.box
        region: Any = frame[a:b, c:d]
        out = region * (1 - alpha * allowed) + layer * allowed
        region[:] = np.clip(np.rint(out), 0, 255).astype(np.uint8)
