"""« Objet éclairé » (#310): one object in the centre, an off-screen source, a light that lives.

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

from .ambience import flick, is_daytime
from .layer import Image
from .table import CANVAS

__all__ = ["lit_frames"]

W, H = CANVAS.width, CANVAS.height
QW, QH = W // 4, H // 4
TAU = 2 * math.pi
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


def _flame(img: Image, light: tuple[float, float]) -> Effect:
    """The halo pulses like a flame, the brightest paint follows."""
    bright = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (QW, QH), interpolation=cv2.INTER_AREA)
    paint = np.clip((cv2.GaussianBlur(bright, (0, 0), 3).astype(np.float32) - 90) / 130, 0, 1)
    mask = np.asarray(np.clip(_halo(*light) * (0.55 + 0.45 * paint) * 1.25, 0, 1), dtype=np.float32)
    lit = cv2.multiply(img, _enlarge(mask), scale=1 / 255.0)
    boost = cv2.merge([cv2.convertScaleAbs(lit[..., c], alpha=share) for c, share in enumerate(WARM)])

    def apply(frame: Image, t: float) -> Image:
        return np.asarray(cv2.addWeighted(frame, 1.0, boost, 0.16 * flick(t), 0), dtype=np.uint8)

    return apply


def _specks(beam: Mask, t: float) -> NDArray[np.uint8]:
    """A few small specks of dust (0.9 to 2.3 px of radius), seen only where the light falls. Fixed seed."""
    mask = np.zeros((H, W), np.uint8)
    for x, y, a, k, v, e in np.random.default_rng(7).random((110, 6)):
        px = (x * W + 26 * t * (v - 0.35) + 20 * math.sin(TAU * (0.10 + 0.12 * k) * t + a * 6.28)) % W
        py = (y * H - 20 * t * (0.4 + v) + 16 * math.sin(TAU * (0.08 + 0.10 * e) * t + k * 6.28)) % H
        s = float(beam[int(py), int(px)]) * (0.55 + 0.45 * math.sin(TAU * (0.3 + 0.4 * e) * t + a * 9))
        if s > 0.04:
            centre, radius = (int(px * 8), int(py * 8)), int((0.9 + 1.4 * k) * 8)
            cv2.circle(mask, centre, radius, int(235 * min(1.0, s)), -1, cv2.LINE_AA, 3)
    return np.asarray(cv2.GaussianBlur(mask, (0, 0), 0.7), dtype=np.uint8)


def _dust(light: tuple[float, float]) -> Effect:
    beam = np.asarray(cv2.resize(_halo(*light), (W, H)), dtype=np.float32)

    def apply(frame: Image, t: float) -> Image:
        specks = _specks(beam, t)
        layer = cv2.merge([cv2.convertScaleAbs(specks, alpha=0.75 * share) for share in WARM])
        return np.asarray(cv2.add(frame, layer), dtype=np.uint8)

    return apply


def _cloud(duration: float) -> Effect:
    """The soft shadow of a cloud crosses the picture."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    along = xs + 0.35 * ys
    sigma = 0.45 * QW
    start, end = -1.4 * sigma, float(along.max()) + 1.4 * sigma

    def apply(frame: Image, t: float) -> Image:
        centre = start + (end - start) * t / duration
        band = np.asarray(np.exp(-(((along - centre) / sigma) ** 2)), dtype=np.float32)
        shade = cv2.multiply(frame, _enlarge(band), scale=0.22 / 255.0)
        return np.asarray(cv2.subtract(frame, shade), dtype=np.uint8)

    return apply


def _breathing(img: Image, duration: float) -> Effect:
    """A vignette that closes in and opens again, twice over the scene."""
    ys, xs = np.mgrid[0:QH, 0:QW].astype(np.float32)
    radius = np.hypot((xs / QW - 0.5) * 2, (ys / QH - 0.5) * 2) / math.sqrt(2)
    edges = _enlarge(np.asarray(np.clip((radius - 0.15) / 0.75, 0, 1), dtype=np.float32))
    dark = cv2.multiply(img, edges, scale=1 / 255.0)

    def apply(frame: Image, t: float) -> Image:
        depth = 0.30 + 0.22 * math.sin(TAU * 2 * t / duration)
        return np.asarray(cv2.addWeighted(frame, 1.0, dark, -depth, 0), dtype=np.uint8)

    return apply


def lit_frames(
    img: Image, light: tuple[float, float], description: str, fps: int, frames: int
) -> Callable[[int], Image]:
    """The frame function of a lit object: ``img`` is the drawing already at the size of the video."""
    duration = frames / fps
    if is_daytime(description):
        effects = [_cloud(duration), _breathing(img, duration)]
    else:
        effects = [_flame(img, light), _dust(light)]

    def frame(i: int) -> Image:
        out = img
        for effect in effects:
            out = effect(out, i / fps)
        return out

    return frame
