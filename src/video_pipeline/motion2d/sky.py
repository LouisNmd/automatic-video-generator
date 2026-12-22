"""The living sky (#277): birds that fly across it and clouds that drift.

The sky of a decor is found in the picture: the paint that joins the top edge through small steps of colour and stops
at ink (a horizon, the outline of a cliff). Birds are drawn by code, as ink silhouettes that flap their wings; clouds
are found in the sky and slide over a sky rebuilt behind them. Pure functions of the time, fixed seeds.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image
from .nature import has_water
from .words import has_word

__all__ = [
    "BIRD_WORDS",
    "CLOUD_WORDS",
    "SKY_WORDS",
    "Birds",
    "Clouds",
    "cloud_mask",
    "has_birds",
    "has_clouds",
    "sky_mask",
]

TWO_PI = 2 * math.pi

#: Words that say the picture shows a sky.
SKY_WORDS = ("sky", "cloud", "clouds", "cloudy", "overcast", "sunset", "sunrise", "dawn", "dusk", "horizon", "sunny")
#: Words of an outdoor decor: a sky is shown there, so its clouds may drift (when the picture has some).
CLOUD_WORDS = (
    *SKY_WORDS, "sea", "ocean", "coast", "island", "mountain", "mountains", "hill", "hills", "desert", "field",
    "fields", "valley", "plain", "village", "outdoors", "cliff", "cliffs", "harbour", "harbor", "beach",
)  # fmt: skip
#: Words that name a bird: they are drawn even where no sea is named.
BIRD_WORDS = (
    "bird", "birds", "seagull", "seagulls", "gull", "gulls", "dove", "doves", "swallow", "swallows", "stork",
    "storks", "eagle", "eagles", "crow", "crows", "pigeon", "pigeons", "flock",
)  # fmt: skip

#: How far (Lab levels) the paint of a sky may be from the sky colour of its own row.
ROW_TOLERANCE = 20.0
#: A sky smaller than this share of the picture is a patch of paint, not a sky.
MIN_SKY = 0.05
#: How much lighter than the sky around it (Lab lightness) a cloud is; a darker patch is never moved.
CLOUD_LIGHTER = 9.0
#: A cloud is at least this share of the picture, and at most this share of the sky (more is the glow of the sun).
MIN_CLOUD, MAX_CLOUD_OF_SKY = 0.002, 0.55
#: How fast clouds drift (px per second at 1080 wide).
CLOUD_SPEED = 13.0


def has_clouds(text: str) -> bool:
    """True when the decor description is outdoors (whole words); the picture then decides if it has clouds."""
    return has_word(text, CLOUD_WORDS)


def has_birds(text: str) -> bool:
    """True when birds belong to this decor: a bird is named, or a sea is named under a sky (seagulls).

    A night decor only gets birds when one is named.
    """
    if has_word(text, BIRD_WORDS):
        return True
    return has_water(text) and has_word(text, SKY_WORDS) and not has_word(text, ("night", "midnight"))


def sky_mask(img: Image) -> NDArray[np.uint8] | None:
    """The sky of a decor as a 0/1 mask of the picture's size, or None when no sky joins the top edge.

    The paint is followed from the top edge through steps of colour smaller than a few levels (a gradient or the soft
    edge of a cloud) and stops at ink. What a cloud's outline closes off is part of the sky again.
    """
    h, w = img.shape[:2]
    small = cv2.GaussianBlur(
        cv2.resize(img[..., :3], (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA), (0, 0), 1.2
    )
    sh, sw = small.shape[:2]
    filled = np.zeros((sh + 2, sw + 2), np.uint8)
    tol = (5, 5, 5)
    for x in range(0, sw, max(1, sw // 12)):
        if filled[1, x + 1]:
            continue
        cv2.floodFill(small.copy(), filled, (x, 0), (0, 0, 0), tol, tol, 4 | (1 << 8) | cv2.FLOODFILL_MASK_ONLY)
    sky = np.asarray(filled[1:-1, 1:-1], dtype=np.uint8)
    contours, _ = cv2.findContours(sky, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    solid = np.zeros_like(sky)
    cv2.drawContours(solid, contours, -1, 1, -1)
    # A lit cliff can be joined to the sky by a gentle gradient: keep only the paint that stays close to the colour
    # of the sky on its own row (a sky changes with the height, not from one side to the other).
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    for y in np.where(solid.sum(axis=1) >= 4)[0]:
        row = solid[y] > 0
        far = np.abs(lab[y] - np.median(lab[y][row], axis=0)).max(axis=1)
        solid[y] = (row & (far <= ROW_TOLERANCE)).astype(np.uint8)
    # The row test also removed the clouds (they are far from the sky colour): what the sky encloses is sky again.
    contours, _ = cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(solid, contours, -1, 1, -1)
    if solid.mean() < MIN_SKY:
        return None
    return np.asarray(cv2.resize(solid, (w, h), interpolation=cv2.INTER_NEAREST), dtype=np.uint8)


class Birds:
    """A few ink silhouettes flapping across the sky, each on its own course; a bird that leaves comes back."""

    def __init__(
        self, sky: NDArray[np.uint8] | None, size: tuple[int, int], scale: float = 1.0, seed: int = 9, count: int = 4
    ) -> None:
        h, w = size
        rng = np.random.default_rng(seed)
        self.width, self.margin, self.scale = w, 120.0 * scale, scale
        self.box: tuple[int, int, int, int] | None = None
        if sky is not None and sky.any():
            # A bird is seen only against the sky: it passes behind a cliff, like a cloud.
            ys, xs = np.where(sky > 0)
            self.box = (int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
            a, b, c, d = self.box
            feather = cv2.GaussianBlur(
                cv2.erode(sky[a:b, c:d], np.ones((5, 5), np.uint8)).astype(np.float32), (0, 0), 2.0
            )
            self.mask3 = cv2.merge([np.asarray(feather * 255, dtype=np.uint8)] * 3)
            self.rest3 = 255 - self.mask3
        rows = np.where(sky.any(axis=1))[0] if sky is not None and sky.any() else np.arange(0, int(0.3 * h))
        top, bottom = float(rows.min()), float(rows.max())
        # Birds fly in the upper two thirds of the sky, so that they do not touch the horizon.
        low = top + 0.12 * (bottom - top)
        high = top + 0.65 * (bottom - top)
        self.items: list[tuple[float, float, float, float, float, float, float, float, float]] = []
        for k in range(count):
            y0, left, right = self._course(sky, low, high, w, rng)
            length = right - left + 2 * self.margin
            speed = (52 + 40 * rng.random()) * scale
            span = (20 + 20 * rng.random()) * scale
            offset = (k / count + 0.2 * rng.random()) * length  # the birds are spread along their course
            beat = 1.3 + 0.8 * rng.random()
            self.items.append(
                (offset, y0, speed, span, beat, rng.random() * TWO_PI, rng.random() * TWO_PI, left, right)
            )

    @staticmethod
    def _course(
        sky: NDArray[np.uint8] | None, low: float, high: float, width: int, rng: np.random.Generator
    ) -> tuple[float, float, float]:
        """A row of the upper sky and the longest stretch of open sky on it: ``(y, left, right)``.

        A bird flies along that stretch and goes out of sight behind what closes it (a cliff, a mast), so that it
        spends its time in front of the sky and not behind the hills.
        """
        for _ in range(12):
            y = low + (high - low) * (0.1 + 0.8 * rng.random())
            if sky is None:
                return y, 0.0, float(width)
            row = np.concatenate(([0], (sky[int(y)] > 0).astype(np.int8), [0]))
            edges = np.flatnonzero(np.diff(row))
            starts, ends = edges[::2], edges[1::2]
            if len(starts) and (ends - starts).max() >= 0.15 * width:
                k = int(np.argmax(ends - starts))
                return y, float(starts[k]), float(ends[k])
        return (low + high) / 2, 0.0, float(width)

    def draw(self, frame: Image, t: float) -> None:
        """Draw the birds of instant ``t`` on ``frame`` (BGR) in place."""
        if self.box is None:
            self._paint(frame, t, 0, 0)
            return
        a, b, c, d = self.box
        region: Any = frame[a:b, c:d]
        painted = region.copy()
        self._paint(painted, t, c, a)
        region[:] = cv2.add(
            cv2.multiply(region, self.rest3, scale=1 / 255.0), cv2.multiply(painted, self.mask3, scale=1 / 255.0)
        )

    def _paint(self, canvas: Any, t: float, ox: int, oy: int) -> None:
        for offset, y0, speed, span, beat, phase, drift, left, right in self.items:
            length = right - left + 2 * self.margin
            x = right + self.margin - (offset + speed * t) % length
            y = y0 + 16 * self.scale * math.sin(TWO_PI * 0.15 * t + drift)
            p = math.sin(TWO_PI * beat * t + phase)
            tip = -0.42 * span * p + 0.14 * span
            ctrl = -0.34 * span - 0.10 * span * p
            width = max(2, round(span * 0.13))
            for sign in (-1, 1):
                pts = []
                for u in np.linspace(0.0, 1.0, 9):  # quadratic curve: body, arched wing, tip
                    px = sign * span * (2 * (1 - u) * u * 0.5 + u * u)
                    py = 2 * (1 - u) * u * ctrl + u * u * tip
                    pts.append((round((x + px - ox) * 16), round((y + py - oy) * 16)))
                cv2.polylines(canvas, [np.array(pts, np.int32)], False, (38, 30, 30), width, cv2.LINE_AA, 4)
            cv2.circle(
                canvas,
                (round((x - ox) * 16), round((y - oy) * 16)),
                round(width * 0.9 * 16),
                (38, 30, 30),
                -1,
                cv2.LINE_AA,
                4,
            )


def cloud_mask(img: Image, sky: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """The clouds of a sky as a 0-1 mask of the picture's size (their ink outline included), or None when it has none.

    A cloud is paint lighter than the sky around it. The sky around it is rebuilt by averaging the sky without the
    clouds found so far, twice. A round, bright and isolated patch is the sun or the moon and is never a cloud. A
    sky with no cloud in the drawing gives None: nothing is invented.
    """
    h, w = img.shape[:2]
    size = (max(1, w // 2), max(1, h // 2))
    small = cv2.GaussianBlur(cv2.resize(img[..., :3], size, interpolation=cv2.INTER_AREA), (0, 0), 1.5)
    inside = cv2.erode(cv2.resize(sky, size, interpolation=cv2.INTER_NEAREST), np.ones((5, 5), np.uint8))
    if not inside.any():
        return None
    light = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    sigma = 0.10 * size[0]
    cloud = np.zeros(inside.shape, np.uint8)
    for _ in range(3):
        weight = (inside > 0) & (cloud == 0)
        base = cv2.GaussianBlur(np.where(weight, light, 0).astype(np.float32), (0, 0), sigma) / np.maximum(
            cv2.GaussianBlur(weight.astype(np.float32), (0, 0), sigma), 1e-3
        )
        cloud = ((light - base > CLOUD_LIGHTER) & (inside > 0)).astype(np.uint8)
        cloud = np.asarray(cv2.morphologyEx(cloud, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), dtype=np.uint8)
        cloud = np.asarray(cv2.morphologyEx(cloud, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)), dtype=np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cloud)
    kept = np.zeros(cloud.shape, np.uint8)
    for i in range(1, count):
        area = stats[i, cv2.CC_STAT_AREA]
        if not MIN_CLOUD * cloud.size <= area <= MAX_CLOUD_OF_SKY * float(inside.sum()):
            continue
        contours, _ = cv2.findContours((labels == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        perimeter = cv2.arcLength(max(contours, key=cv2.contourArea), True)
        if area < 0.03 * cloud.size and 4 * math.pi * area / max(perimeter**2, 1.0) > 0.85:
            continue  # a disc: the sun or the moon
        kept[labels == i] = 1
    if not kept.any():
        return None
    kept = np.asarray(cv2.dilate(kept, np.ones((5, 5), np.uint8)), dtype=np.uint8)  # the ink outline drifts too
    soft = cv2.GaussianBlur(cv2.resize(kept.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR), (0, 0), 2.0)
    return np.asarray(np.clip(soft, 0, 1) * (sky > 0), dtype=np.float32)


class Clouds:
    """The clouds of a sky, drifting sideways over the sky rebuilt behind them and clipped to it.

    The sky is cut in two: a plate (the sky with the clouds painted out by the sky around them) and a layer (the
    clouds alone). The layer slides over the plate and goes behind a cliff where the sky stops.
    """

    def __init__(self, img: Image, sky: NDArray[np.uint8], clouds: NDArray[np.float32], scale: float = 1.0) -> None:
        w = sky.shape[1]
        ys, xs = np.where(sky > 0)
        self.speed = CLOUD_SPEED * scale
        self.box = (int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
        a, b, c, d = self.box
        bgr = img[a:b, c:d, :3].astype(np.float32)
        alpha = clouds[a:b, c:d]
        # The sky behind the clouds: the same sky seen without them, a smooth average of what surrounds them.
        weight = ((sky[a:b, c:d] > 0) & (alpha < 0.05)).astype(np.float32)
        sigma = 0.07 * w
        smooth = (
            np.stack([cv2.GaussianBlur(bgr[..., k] * weight, (0, 0), sigma) for k in range(3)], axis=-1)
            / np.maximum(cv2.GaussianBlur(weight, (0, 0), sigma), 1e-3)[..., None]
        )
        self.plate = np.asarray(bgr * (1 - alpha[..., None]) + smooth * alpha[..., None], dtype=np.float32)
        self.layer = np.asarray(bgr * alpha[..., None], dtype=np.float32)
        self.alpha = alpha
        feather = cv2.GaussianBlur(cv2.erode(sky[a:b, c:d], np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 1.5)
        self.sky3 = np.repeat(np.clip(feather, 0, 1)[..., None], 3, axis=2)

    def apply(self, frame: Image, t: float) -> None:
        """Draw the sky of ``frame`` (BGR, the decor at instant ``t``) with its clouds drifted."""
        a, b, c, d = self.box
        shift = np.array([[1, 0, self.speed * t], [0, 1, 0]], dtype=np.float32)
        size = (d - c, b - a)
        layer = cv2.warpAffine(self.layer, shift, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        alpha = cv2.warpAffine(self.alpha, shift, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        sky = self.plate * (1 - alpha[..., None]) + layer
        region: Any = frame[a:b, c:d]
        region[:] = np.clip(np.rint(region * (1 - self.sky3) + sky * self.sky3), 0, 255).astype(np.uint8)
