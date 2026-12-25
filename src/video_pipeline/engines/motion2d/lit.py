"""The lights of a lit picture (#310), also ticked on any animated plan (#381): the shadow of a cloud and a breathing
vignette by day. Every effect is a pure function of the time; frames stay ``uint8`` and the masks are computed at a
quarter of the size. The dust has its own module (``dust.py``).
"""

from __future__ import annotations

import math
from collections.abc import Callable

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image
from .table import CANVAS

__all__ = ["breathing", "cloud_shadow"]

W, H = CANVAS.width, CANVAS.height
QW, QH = W // 4, H // 4
TAU = 2 * math.pi
Effect = Callable[[Image, float], Image]
Mask = NDArray[np.float32]


def _enlarge(small: Mask) -> Image:
    full = cv2.resize(np.clip(small * 255, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
    return np.asarray(cv2.cvtColor(full, cv2.COLOR_GRAY2BGR), dtype=np.uint8)


def cloud_shadow(duration: float) -> Effect:
    """The soft shadow of a cloud crosses the picture, one and a half times over the scene (#398)."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    along = xs + 0.35 * ys
    sigma = 0.28 * QW
    far = float(along.max())
    speed = 1.5 * (far + 2.8 * sigma) / duration
    # It leaves and comes back further out than the picture shows it: no jump from one crossing to the next.
    start, end = -2.6 * sigma, far + 2.6 * sigma

    def apply(frame: Image, t: float) -> Image:
        centre = start + (1.2 * sigma + speed * t) % (end - start)
        band = np.asarray(np.exp(-(((along - centre) / sigma) ** 2)), dtype=np.float32)
        shade = cv2.multiply(frame, _enlarge(band), scale=0.45 / 255.0)
        return np.asarray(cv2.subtract(frame, shade), dtype=np.uint8)

    return apply


def breathing(img: Image, duration: float) -> Effect:
    """A vignette that closes in and opens again, twice over the scene."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    radius = np.hypot((xs / QW - 0.5) * 2, (ys / QH - 0.5) * 2) / math.sqrt(2)
    edges = _enlarge(np.asarray(np.clip((radius - 0.15) / 0.75, 0, 1), dtype=np.float32))

    def apply(frame: Image, t: float) -> Image:
        # Darkened from the frame, not from the still picture: a cloud that moved would leave its outline behind.
        dark = cv2.multiply(frame, edges, scale=1 / 255.0)
        depth = 0.30 + 0.22 * math.sin(TAU * 2 * t / duration)
        return np.asarray(cv2.addWeighted(frame, 1.0, dark, -depth, 0), dtype=np.uint8)

    return apply
