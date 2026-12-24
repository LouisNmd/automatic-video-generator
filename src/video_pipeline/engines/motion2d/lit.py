"""The lights of « Objet éclairé » (#310), also ticked on any animated plan (#381): a source, a light that lives.

Ported from the prototype of #280 with the settings the user approved: a flame and its dust indoors or at night, the
shadow of a cloud and a breathing vignette by day. Every effect is a pure function of the time with fixed seeds;
frames stay ``uint8`` and the masks are computed at a quarter of the size.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import cv2
import numpy as np
from numpy.typing import NDArray

from .ambience import dust_motes
from .layer import Image
from .table import CANVAS

__all__ = ["breathing", "cloud_shadow", "dust", "flame"]

W, H = CANVAS.width, CANVAS.height
QW, QH = W // 4, H // 4
TAU = 2 * math.pi
#: Specks of the lit object at 100 %, and how much faster than ``dust_motes`` they drift (#398: seen, yet light).
DUST_COUNT, DUST_PACE = 140, 3.0
#: Warm tint of the light (BGR share of the added brightness).
WARM = (0.60, 0.85, 1.0)
Effect = Callable[[Image, float], Image]
Mask = NDArray[np.float32]


def _halo(x: float, y: float) -> Mask:
    """Soft radial light (0 to 1) from the source, at a quarter of the size."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    distance = np.hypot(xs - x * QW, ys - y * QH) / (0.95 * QW)
    return np.asarray(np.exp(-(distance**2)), dtype=np.float32)


def _enlarge(small: Mask) -> Image:
    full = cv2.resize(np.clip(small * 255, 0, 255).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
    return np.asarray(cv2.cvtColor(full, cv2.COLOR_GRAY2BGR), dtype=np.uint8)


def flame(img: Image, light: tuple[float, float], outside: Image | None = None) -> Effect:
    """The halo pulses like a flame, the brightest paint follows. Deep enough to be seen, below 3 Hz (#398).

    ``outside``: 0/1 mask of what the flame does not reach, the sky seen through a window (#402).
    """
    bright = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (QW, QH), interpolation=cv2.INTER_AREA)
    paint = np.clip((cv2.GaussianBlur(bright, (0, 0), 3).astype(np.float32) - 90) / 130, 0, 1)
    mask = np.asarray(np.clip(_halo(*light) * (0.55 + 0.45 * paint) * 1.25, 0, 1), dtype=np.float32)
    if outside is not None:
        sky = cv2.resize(outside.astype(np.float32), (QW, QH), interpolation=cv2.INTER_AREA)
        mask = np.asarray(mask * (1 - np.clip(cv2.GaussianBlur(sky, (0, 0), 1.0) * 1.2, 0, 1)), dtype=np.float32)
    lit = cv2.multiply(img, _enlarge(mask), scale=1 / 255.0)
    boost = cv2.merge([cv2.convertScaleAbs(lit[..., c], alpha=share) for c, share in enumerate(WARM)])

    def apply(frame: Image, t: float) -> Image:
        level = 0.55 * (0.65 * math.sin(TAU * 1.7 * t) + 0.35 * math.sin(TAU * 2.8 * t + 1.7))
        return np.asarray(cv2.addWeighted(frame, 1.0, boost, level, 0), dtype=np.uint8)

    return apply


def dust(light: tuple[float, float], strength: float = 1.0) -> Effect:
    """Specks of dust drifting where the light falls."""
    count = max(1, round(DUST_COUNT * strength))
    beam = np.asarray(np.clip(cv2.resize(_halo(*light), (W, H)) * 1.6, 0, 1), dtype=np.float32)

    def apply(frame: Image, t: float) -> Image:
        specks = dust_motes((H, W), beam, t * DUST_PACE, count=count)
        level = min(1.0, strength)
        layer = cv2.merge([cv2.convertScaleAbs(specks, alpha=level * share) for share in WARM])
        return np.asarray(cv2.add(frame, layer), dtype=np.uint8)

    return apply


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
