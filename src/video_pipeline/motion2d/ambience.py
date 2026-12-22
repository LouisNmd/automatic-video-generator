"""The living decor (#180): snow, smoke, flickering windows, dust. Formulas of the time, fixed seeds.

Everything here is a pure function of the time (and of a seed written in the code): the same decor and the same
instant give the same pixels. Nothing draws at random.
"""

from __future__ import annotations

import math
import re
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Canvas, Image
from .words import has_word

__all__ = [
    "RAIN_PROFILES",
    "Glow",
    "Rain",
    "Snow",
    "chimneys",
    "dust_motes",
    "flick",
    "glow",
    "is_daytime",
    "rain_intensity",
    "smoke",
    "warm",
]

MIN_LIGHT_CONTRAST = 110.0
"""Brightness (0-255) a warm zone must have over its ring to count as a light (#217).

Measured on a drawing of Louis: the sunset sky is +71, three lit rocks +44, +49, +76 (as small as a real window,
0.2 to 0.55 % of the image, so size alone does not tell them apart); a sunlit ochre wall +8; night windows on a dark
wall (synthetic) +200. 110 sits between the brightest non-light (76) and the windows. A real window is much
brighter than the wall around it; a sky, a cliff or a lit rock is only a little brighter than its surroundings.
There is deliberately no "touches the top edge" rule: the sky of that drawing does not touch it."""

_DAY_WORDS = (
    "day",
    "daytime",
    "sunny",
    "sunlit",
    "sunshine",
    "morning",
    "noon",
    "midday",
    "afternoon",
    "blue sky",
    "clear sky",
)
_LIGHT_WORDS = (
    "night", "dusk", "evening", "candle", "lantern", "lamp", "torch", "fire", "fireplace", "lit window", "lit windows"
)  # fmt: skip


def _has_word(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def is_daytime(text: str) -> bool:
    """True when the decor description says daylight and names no artificial light (whole words, any case).

    ``birthday``, ``holiday`` or ``today`` do not count as ``day``. Nothing said means False: the decor keeps
    flickering as before.
    """
    words = text.lower()
    return _has_word(words, _DAY_WORDS) and not _has_word(words, _LIGHT_WORDS)


def _contrast(gray: NDArray[np.float32], zone: NDArray[np.bool_], area: int) -> float:
    """Mean brightness of ``zone`` minus the mean of its ring (the zone grown by ``0.5*sqrt(area)+15`` px)."""
    ys, xs = np.where(zone)
    reach = int(0.5 * math.sqrt(area) + 15)
    a, b = max(0, int(ys.min()) - reach - 1), int(ys.max()) + reach + 2
    c, d = max(0, int(xs.min()) - reach - 1), int(xs.max()) + reach + 2
    crop: Any = gray[a:b, c:d]
    inner: Any = zone[a:b, c:d].astype(np.uint8)
    # A sky is huge and its ring wider still: measure at a reduced size (about 20 px of reach), the mean of a
    # ring does not need every pixel and the full-size dilation took seconds.
    shrink = max(1, reach // 20)
    if shrink > 1:
        small = (max(1, inner.shape[1] // shrink), max(1, inner.shape[0] // shrink))
        crop = cv2.resize(crop, small, interpolation=cv2.INTER_AREA)
        inner = cv2.resize(inner, small, interpolation=cv2.INTER_NEAREST)
        reach = max(1, reach // shrink)
    size = 2 * reach + 1
    grown = cv2.dilate(inner, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))).astype(bool)
    mask = inner.astype(bool)
    ring = grown & ~mask
    if not ring.any() or not mask.any():
        return 255.0
    return float(crop[mask].mean() - crop[ring].mean())


TWO_PI = 2 * math.pi


def flick(t: float, seed: float = 0.0) -> float:
    """A flicker between about −1 and 1: three slow waves that never line up."""
    return (
        0.5 * math.sin(TWO_PI * 1.3 * t + seed)
        + 0.3 * math.sin(TWO_PI * 3.1 * t + 1.7 + seed)
        + 0.2 * math.sin(TWO_PI * 5.3 * t + 0.4 + seed)
    )


def chimneys(layer: Image) -> list[tuple[float, float, float]]:
    """Narrow peaks at the top of a roof line, as ``(x, top y, width)``; empty when the layer has no roofs."""
    alpha = layer[..., 3] > 128
    h, w = alpha.shape
    top = np.where(alpha.any(0), alpha.argmax(0), h).astype(np.float32)[None]
    kernel = np.ones((1, int(0.024 * w) | 1), np.uint8)
    prominence = (cv2.morphologyEx(top, cv2.MORPH_CLOSE, kernel) - top)[0]
    count, labels = cv2.connectedComponents((prominence > 0.018 * h).astype(np.uint8)[None])
    out: list[tuple[float, float, float]] = []
    for i in range(1, count):
        cols = np.where(labels[0] == i)[0]
        if 0.004 * w < len(cols) < 0.02 * w and 0.01 * w < cols.mean() < 0.99 * w:
            out.append((float(cols.mean()), float(top[0, cols].min()), float(len(cols))))
    return out


def warm(img: Image) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """Lit windows and lamps (orange and bright): the pane (core) and its halo, 0 to 1."""
    hsv = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 0] > 8) & (hsv[..., 0] < 30) & (hsv[..., 1] > 95) & (hsv[..., 2] > 165)).astype(np.uint8)
    h, w = mask.shape
    q = max(3, int(0.004 * min(h, w)) | 1)
    mask = np.asarray(cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((q, q), np.uint8)), dtype=np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((4 * q + 1, 4 * q + 1), np.uint8))
    )
    gray = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2GRAY).astype(np.float32)
    core = np.zeros(mask.shape, np.float32)
    halo = core.copy()
    limit = 0.0012 * min(h * w, (w * 16 / 9) * w, (h * 9 / 16) * h)
    for i in range(1, count):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < max(400, limit * 0.8):
            continue
        if _contrast(gray, labels == i, int(area)) < MIN_LIGHT_CONTRAST:
            continue
        zone = (labels == i).astype(np.float32)
        core = np.maximum(core, cv2.GaussianBlur(zone, (0, 0), 3))
        sigma = 0.55 * math.sqrt(area)
        f = max(1, int(sigma / 8))
        small = cv2.resize(zone, (w // f, h // f), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), sigma / f)
        small = cv2.resize(small, (w, h))
        halo = np.maximum(halo, small / max(1e-6, float(small.max())))
    return np.asarray(core, dtype=np.float32), np.asarray(halo, dtype=np.float32)


class Glow:
    """A decor whose lit windows flicker: only the lit zone is recomputed at each instant."""

    def __init__(self, img: Image, core: NDArray[np.float32], halo: NDArray[np.float32], amp: float = 1.0) -> None:
        self.img = img
        self.amp = amp
        ys, xs = np.where(halo * 49.5 > 0.5)
        self.box: tuple[int, int, int, int] | None = None
        if len(ys):
            a, b, c, d = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
            self.box = (a, b, c, d)
            self.halo = np.clip(halo[a:b, c:d, None] * np.array([30, 95, 165], np.float32), 0, 255).astype(np.uint8)
            mask = (np.clip(core[a:b, c:d], 0, 1) * 255).astype(np.uint8)
            self.core3 = cv2.merge([mask] * 3)
            self.rest3 = 255 - self.core3
            self.base = img[a:b, c:d, :3].copy()

    def __call__(self, t: float, seed: float = 0.0) -> Image:
        out = self.img.copy()
        if self.box is None:
            return out
        a, b, c, d = self.box
        k = flick(t, seed) * self.amp
        lit = cv2.add(self.base, cv2.convertScaleAbs(self.halo, alpha=0.34 + 0.30 * k))
        hot = cv2.convertScaleAbs(self.base, alpha=1.02 + 0.24 * k, beta=6 + 10 * k)
        out[a:b, c:d, :3] = cv2.add(
            cv2.multiply(lit, self.rest3, scale=1 / 255.0), cv2.multiply(hot, self.core3, scale=1 / 255.0)
        )
        return np.asarray(out, dtype=np.uint8)


def glow(img: Image, amp: float = 1.0) -> Glow:
    """The flickering version of ``img`` (a BGR or BGRA decor)."""
    if amp <= 0:  # daylight: nothing flickers, the zones are not even looked for
        empty = np.zeros(img.shape[:2], np.float32)
        return Glow(img, empty, empty, 0.0)
    core, halo = warm(img)
    return Glow(img, core, halo, amp)


class Snow:
    """Snowflakes at one depth: bigger, faster and more blurred when close. A fixed seed places every flake."""

    def __init__(
        self,
        canvas: Canvas,
        n: int,
        size: float,
        speed: float,
        wind: float,
        seed: int,
        op: float = 1.0,
        blur: float = 0,
    ) -> None:
        rng = np.random.default_rng(seed)
        self.canvas = canvas
        self.p = rng.random((n, 5))
        self.size, self.speed, self.wind, self.op, self.blur = size, speed, wind, op, blur

    def draw(self, frame: Image, t: float, dx: float = 0.0) -> None:
        w, h = self.canvas.width, self.canvas.height
        alpha = np.zeros((h, w), np.uint8)
        for x, y, z, q, k in self.p:
            yy = ((y * (h + 80) + self.speed * (0.75 + 0.5 * z) * t) % (h + 80)) - 40
            xx = (
                (x * (w + 160) + dx + self.wind * t + 22 * (1 + z) * math.sin(TWO_PI * (0.25 + 0.2 * k) * t + q * 6.28))
                % (w + 160)
            ) - 80
            r = self.size * (0.6 + 0.8 * k)
            cv2.ellipse(
                alpha, ((float(xx), float(yy)), (2 * r, 1.7 * r), q * 180), int(255 * (0.7 + 0.3 * z)), -1, cv2.LINE_AA
            )
        if self.blur:
            alpha = np.asarray(cv2.GaussianBlur(alpha, (0, 0), self.blur), dtype=np.uint8)
        alpha = np.asarray(cv2.convertScaleAbs(alpha, alpha=self.op), dtype=np.uint8)
        color = np.dstack([alpha, cv2.convertScaleAbs(alpha, alpha=0.97), cv2.convertScaleAbs(alpha, alpha=0.93)])
        frame[:] = cv2.add(cv2.multiply(frame, cv2.merge([255 - alpha] * 3), scale=1 / 255.0), color)


_RAIN_WORDS = (
    "rain",
    "rainy",
    "raining",
    "rainfall",
    "drizzle",
    "downpour",
    "storm",
    "stormy",
    "thunderstorm",
    "sleet",
)
_INDOOR_WORDS = ("indoors", "inside", "interior", "room", "cabin", "hall", "cellar")
#: Three depths per strength, far to near: (streaks, width px, length px, speed px/s, wind px/s, opacity, blur).
RAIN_PROFILES: dict[str, tuple[tuple[int, int, int, int, int, float, float], ...]] = {
    "drizzle": (
        (160, 1, 14, 700, -40, 0.30, 0),
        (80, 1, 22, 900, -55, 0.40, 0),
        (25, 2, 30, 1100, -70, 0.45, 0.8),
    ),
    "medium": (
        (220, 1, 26, 1300, -170, 0.35, 0),
        (110, 2, 44, 1700, -220, 0.45, 0),
        (35, 3, 70, 2200, -290, 0.55, 1.0),
    ),
    "heavy": (
        (320, 1, 34, 1700, -380, 0.40, 0),
        (170, 2, 58, 2200, -490, 0.52, 0),
        (55, 3, 92, 2800, -620, 0.62, 1.2),
    ),
}


def rain_intensity(text: str) -> str | None:
    """The strength of the rain a decor description asks for, ``None`` when it asks for none (whole words).

    No rain indoors (it would cross the ceiling). With snow, the snow wins, except for ``sleet``. Under the water is
    decided by the caller, with the other surface effects.
    """
    if not has_word(text, _RAIN_WORDS) or has_word(text, _INDOOR_WORDS):
        return None
    if "snow" in text.lower() and not has_word(text, ("sleet",)):
        return None
    if has_word(text, ("downpour", "storm", "stormy", "thunderstorm")):
        return "heavy"
    return "drizzle" if has_word(text, ("drizzle",)) else "medium"


class Rain:
    """Slanted streaks of rain at one depth, falling under a constant wind. A fixed seed places every streak.

    No lightning and no flash of any kind: a storm is only heavier rain.
    """

    def __init__(
        self,
        canvas: Canvas,
        n: int,
        width: int,
        length: int,
        speed: int,
        wind: int,
        op: float,
        blur: float,
        seed: int,
        night: bool = False,
    ) -> None:
        self.canvas = canvas
        self.p = np.random.default_rng(seed).random((n, 3))
        self.width, self.length, self.speed, self.wind, self.blur = width, length, speed, wind, blur
        self.op = op * (0.75 if night else 1.0)
        self.color = (225, 195, 170) if night else (235, 225, 215)  # BGR: colder by night

    def draw(self, frame: Image, t: float) -> None:
        w, h = self.canvas.width, self.canvas.height
        span, height = w + 160, h + 2 * self.length
        lean = self.wind / self.speed
        alpha = np.zeros((h, w), np.uint8)
        for x, y, z in self.p:
            pace = 0.85 + 0.3 * z
            yy = (y * height + self.speed * pace * t) % height - self.length
            xx = (x * span + self.wind * pace * t) % span - 80
            start = (int(xx * 8), int(yy * 8))
            end = (int((xx + lean * self.length) * 8), int((yy + self.length) * 8))
            cv2.line(alpha, start, end, int(255 * (0.7 + 0.3 * z)), self.width, cv2.LINE_AA, 3)
        if self.blur:
            alpha = np.asarray(cv2.GaussianBlur(alpha, (0, 0), self.blur), dtype=np.uint8)
        alpha = np.asarray(cv2.convertScaleAbs(alpha, alpha=self.op), dtype=np.uint8)
        color = cv2.merge([cv2.convertScaleAbs(alpha, alpha=c / 255) for c in self.color])
        frame[:] = cv2.add(cv2.multiply(frame, cv2.merge([255 - alpha] * 3), scale=1 / 255.0), color)


def smoke(shape: tuple[int, int], x: float, y: float, w: float, t: float, seed: float = 0.0) -> Image:
    """Smoke drawn as swirls (a union of circles, filled then outlined in ink), as a BGRA layer of ``shape``."""
    h, width = shape
    k = np.zeros((h, width), np.uint8)
    reach = w * 5.2
    count, life = 17, 4.2
    for i in range(count):
        u = (t / life + i / count) % 1
        r = w * (0.72 + 1.75 * u) * (1 - 0.55 * max(0.0, (u - 0.6) / 0.4) ** 2)
        cx = x + w * (5.5 * u**1.3 + 0.9 * math.sin(6.28 * (u * 1.4 + seed + i * 0.31)))
        cy = y - reach * 2.5 * u
        if u < 0.96:
            cv2.circle(k, (int(cx * 8), int(cy * 8)), int(r * 8), 255, -1, cv2.LINE_AA, 3)
    k = np.asarray(cv2.threshold(cv2.GaussianBlur(k, (0, 0), w * 0.28), 120, 255, cv2.THRESH_BINARY)[1], dtype=np.uint8)
    k = np.asarray(cv2.GaussianBlur(k, (3, 3), 0), dtype=np.uint8)
    fade = np.clip((np.arange(h, dtype=np.float32) - (y - reach * 2.6)) / (reach * 1.3), 0, 1)[:, None] * 0.92
    edge = cv2.subtract(k, cv2.erode(k, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))))
    shifted = np.roll(np.roll(k, int(w * 0.35), 0), int(-w * 0.3), 1)
    lit = cv2.bitwise_and(k, shifted)
    col = np.zeros((h, width, 3), np.float32) + np.array([150, 132, 120])
    col = col * (1 - lit[..., None] / 255.0) + np.array([186, 170, 160]) * (lit[..., None] / 255.0)
    col = col * (1 - edge[..., None] / 255.0) + np.array([30, 24, 20]) * (edge[..., None] / 255.0)
    a = (k / 255.0 * fade)[..., None]
    return np.asarray(np.dstack([col * a, a * 255]), dtype=np.uint8)


def dust_motes(
    canvas_shape: tuple[int, int], beam: NDArray[np.float32], t: float, seed: int = 7, count: int = 280
) -> NDArray[np.uint8]:
    """Specks of dust drifting in the lit zone (``beam``, 0 to 1), as one 8-bit mask. Fixed seed."""
    bh, bw = canvas_shape
    q = np.random.default_rng(seed).random((count, 6))
    mask = np.zeros((bh, bw), np.uint8)
    for x, y, a, k, v, e in q:
        px = (x * bw + 26 * t * (v - 0.35) + 20 * math.sin(TWO_PI * (0.10 + 0.12 * k) * t + a * 6.28)) % bw
        py = (y * bh - 20 * t * (0.4 + v) + 16 * math.sin(TWO_PI * (0.08 + 0.10 * e) * t + k * 6.28)) % bh
        s = float(beam[int(py), int(px)]) * (0.55 + 0.45 * math.sin(TWO_PI * (0.3 + 0.4 * e) * t + a * 9))
        if s > 0.04:
            cv2.circle(
                mask, (int(px * 8), int(py * 8)), int((1.6 + 2.6 * k) * 8), int(235 * min(1.0, s)), -1, cv2.LINE_AA, 3
            )
    return np.asarray(cv2.GaussianBlur(mask, (0, 0), 1.1), dtype=np.uint8)
