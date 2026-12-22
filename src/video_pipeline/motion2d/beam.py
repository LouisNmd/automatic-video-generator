"""A shaft of light drawn in a decor, found in the picture and brought to life (#380).

**Found, never invented**: a beam is a straight band brighter than *both* of its sides along its whole length. A
lit wall has one dark side only, a frame or a road crosses the border or lies flat, a plank or a curtain is drawn
with an ink line around it: all are refused, and a picture without a clear enough band gets no effect.

**Alive without deforming**: the light breathes slowly (below 1 Hz), veils of dust slide along the ray and specks
drift inside it. Only the light is added, only where the beam is; every value is a pure function of the time.

The search turns a small copy of the picture so that the looked-for band stands upright: sums along and across it
are then box filters, a few milliseconds per angle on a 2017 Mac. It is done once per render.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from .ambience import TWO_PI, dust_motes
from .layer import Image

__all__ = ["BEAM_WORDS", "Band", "Beam", "find_beams"]

#: Whole words of the decor description that ask for a beam to be looked for (as does ``ambience: dust``).
BEAM_WORDS = (
    "sunbeam",
    "sunbeams",
    "light ray",
    "light rays",
    "sun ray",
    "sun rays",
    "beam of light",
    "beams of light",
    "beam of sunlight",
    "shaft of light",
    "shafts of light",
    "ray of light",
    "rays of light",
)

#: The search works on a picture this wide: a beam is large, its details do not matter.
SEARCH_WIDTH = 270
#: Directions looked at, degrees from the horizontal (90 = vertical), and the flattest a beam may be.
ANGLES, FLATTEST = range(0, 180, 5), 25
#: Candidates kept per direction and width.
PEAKS = 3
#: Half widths looked for, pixels of the small picture (×4 on the canvas).
HALVES = (8, 11, 15, 20, 26)
#: A beam is at least four segments long (with their overlap, about 350 canvas pixels).
SEGMENT, OFFSETS = 30, (-33, -11, 11, 33)
#: Grey levels the core must have over its brighter side, on every segment.
MIN_SCORE = 14.0
#: The faintest segment of a ray has at least this share of the clearest one.
EVEN = 0.45
#: A ray is at least this many times longer than it is wide: a lamp's halo is not one.
SLENDER = 2.5
#: An ink line is this much darker than what lies on both sides of it; a band edged by one is an object.
INK_DEPTH, INK_SHARE = 14.0, 0.45
#: The outer share of the picture is ignored (drawn frames).
BORDER = 0.05
#: Amplitude of the light added: a constant part and the part that breathes.
BASE_LIGHT, BREATH_LIGHT = 0.05, 0.30


@dataclass(frozen=True)
class Band:
    """A beam in the pixels of the picture it was found in."""

    x: float
    y: float
    #: Degrees from the horizontal, counter-clockwise (90 = vertical).
    angle: float
    half: float
    #: From the centre to each end, along the axis (``start`` is negative).
    start: float
    end: float
    score: float


def _rotated(gray: NDArray[np.float32], angle: float) -> tuple[NDArray[np.float32], NDArray[np.float32], Image]:
    """The picture turned so that a band at ``angle`` stands upright, the valid pixels, and the matrix."""
    h, w = gray.shape
    size = math.ceil(math.hypot(h, w)) + 2
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 90 - angle, 1.0)
    matrix[0, 2] += (size - w) / 2
    matrix[1, 2] += (size - h) / 2
    turned = cv2.warpAffine(gray, matrix, (size, size), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    margin = max(1, int(BORDER * w))
    inside = np.zeros((h, w), np.float32)
    inside[margin : h - margin, margin : w - margin] = 1
    valid = cv2.warpAffine(inside, matrix, (size, size), flags=cv2.INTER_NEAREST)
    return np.asarray(turned, np.float32), np.asarray(valid, np.float32), np.asarray(matrix, np.float64)


def _shift(values: NDArray[np.float32], rows: int) -> NDArray[np.float32]:
    """``values`` read ``rows`` further down; what leaves the picture is never a candidate."""
    out = np.full_like(values, -999)
    if rows >= 0:
        out[: len(values) - rows] = values[rows:]
    else:
        out[-rows:] = values[:rows]
    return out


def _outlined(turned: NDArray[np.float32], column: int, half: int, rows: tuple[int, int]) -> bool:
    """Whether an ink line runs along either side of the band (a plank, a shelf, a curtain)."""
    a, b = rows
    for side in (-1, 1):
        lo, hi = sorted((column + side * int(half * 0.4), column + side * int(half * 1.8 + 3)))
        strip = turned[a:b, max(0, lo) : min(turned.shape[1] - 1, hi) + 1]
        if strip.shape[1] < 5 or not len(strip):
            continue
        ends = np.minimum(strip[:, :2].mean(1), strip[:, -2:].mean(1))
        if float((strip.min(1) < ends - INK_DEPTH).mean()) > INK_SHARE:
            return True
    return False


def _extent(profile: NDArray[np.float32], row: int, level: float) -> tuple[int, int]:
    """The contiguous rows around ``row`` where the band stands out by at least ``level``."""
    good = profile > level
    a = b = row
    while a > 0 and good[a - 1]:
        a -= 1
    while b < len(good) - 1 and good[b + 1]:
        b += 1
    return a, b


def _candidates(gray: NDArray[np.float32]) -> list[Band]:
    """Every straight band of the small picture brighter than both sides, clearest first. Nothing is judged yet."""
    found: list[Band] = []
    h, w = gray.shape
    for angle in ANGLES:
        turned, valid, matrix = _rotated(gray, angle)
        along = cv2.blur(turned, (1, SEGMENT))
        inside = cv2.erode(valid, np.ones((SEGMENT + OFFSETS[-1] * 2, 3), np.uint8))
        back = cv2.invertAffineTransform(matrix)
        for half in HALVES:
            core = cv2.blur(along, (int(half * 1.4) | 1, 1))
            sides = cv2.blur(along, (max(3, int(half * 0.8)) | 1, 1))
            reach = int(half * 1.7)
            left, right = np.roll(sides, reach, axis=1), np.roll(sides, -reach, axis=1)
            contrast = np.asarray(core - np.maximum(left, right), np.float32)
            segments = [_shift(contrast, offset) for offset in OFFSETS]
            score = np.minimum.reduce(segments)
            # A round lit spot also stands out of its sides, but only in its middle: a ray does all along.
            score[score < EVEN * np.maximum.reduce(segments)] = -999
            score[inside < 0.5] = -999
            score[:, : reach + half] = score[:, -(reach + half) :] = -999
            for _ in range(PEAKS):
                row, column = (int(v) for v in np.unravel_index(int(score.argmax()), score.shape))
                value = float(score[row, column])
                if value < MIN_SCORE:
                    break
                cv2.circle(score, (column, row), half * 3, -999, -1)
                px, py = back @ np.array([float(column), float(row), 1.0])
                if not (0 <= px < w and 0 <= py < h):
                    continue
                # Rows of the turned picture go *down* the axis: the positive end of the beam is the upper one.
                a, b = _extent(contrast[:, column] * valid[:, column], row, value * 0.5)
                found.append(
                    Band(float(px), float(py), float(angle), float(half), float(row - b), float(row - a), value)
                )
    return sorted(found, key=lambda band: -band.score)


def _near_axis(band: Band, other: Band) -> bool:
    """Whether ``other`` sits on the structure ``band`` already stands for (the same line, or right beside it)."""
    a = math.radians(band.angle)
    ux, uy = math.cos(a), -math.sin(a)
    dx, dy = other.x - band.x, other.y - band.y
    return abs(dx * -uy + dy * ux) < band.half + other.half


def find_beams(picture: Image, count: int = 2) -> list[Band]:
    """The beams of a picture, clearest first (at most ``count``), in its own pixels. Empty when none is sure.

    A structure judged not to be light (flat, or edged with ink) takes with it every weaker reading of itself.
    """
    scale = picture.shape[1] / SEARCH_WIDTH
    size = (SEARCH_WIDTH, max(1, round(picture.shape[0] / scale)))
    small = cv2.resize(picture[..., :3], size, interpolation=cv2.INTER_AREA)
    sharp = np.asarray(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), np.float32)  # thin ink lines must survive
    gray = np.asarray(cv2.cvtColor(cv2.medianBlur(small, 5), cv2.COLOR_BGR2GRAY), np.float32)
    seen: list[Band] = []
    found: list[Band] = []
    for band in _candidates(gray):
        if len(found) >= count:
            break
        if band.end - band.start < SLENDER * 2 * band.half:
            continue
        if any(_near_axis(other, band) for other in seen):
            continue
        # A second beam must be nearly as clear as the first: a weak echo is not one.
        if found and band.score < found[0].score * 0.6:
            break
        seen.append(band)
        if not FLATTEST <= band.angle <= 180 - FLATTEST:
            continue  # a floor, a table, a road
        turned, _, matrix = _rotated(sharp, band.angle)
        column, row = matrix @ np.array([band.x, band.y, 1.0])
        rows = (max(0, int(row - band.end)), min(len(turned), int(row - band.start) + 1))
        if _outlined(turned, round(column), int(band.half), rows):
            continue
        found.append(band)
    return [
        Band(b.x * scale, b.y * scale, b.angle, b.half * scale, b.start * scale, b.end * scale, b.score) for b in found
    ]


class Beam:
    """One found beam, ready to be lit: only its rectangle is computed at each instant."""

    def __init__(self, picture: Image, band: Band, keep: Image | None = None, seed: int = 7) -> None:
        height, width = picture.shape[:2]
        a = math.radians(band.angle)
        ux, uy = math.cos(a), -math.sin(a)
        margin = band.half * 1.6 + 20
        xs = (band.x + ux * band.start, band.x + ux * band.end)
        ys = (band.y + uy * band.start, band.y + uy * band.end)
        x0, x1 = max(0, int(min(xs) - margin)), min(width, int(max(xs) + margin))
        y0, y1 = max(0, int(min(ys) - margin)), min(height, int(max(ys) + margin))
        self.area = (slice(y0, y1), slice(x0, x1))
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        xx -= band.x
        yy -= band.y
        along = xx * ux + yy * uy
        across = np.abs(xx * -uy + yy * ux)
        side = max(band.half * 0.5, 1.0)
        shape = np.clip((band.half * 1.35 - across) / side, 0, 1)
        shape *= np.clip((along - (band.start - 60)) / 120, 0, 1) * np.clip(((band.end + 60) - along) / 120, 0, 1)

        crop = picture[self.area][..., :3]
        gray = cv2.GaussianBlur(np.asarray(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), np.float32), (0, 0), 5)
        core = across < band.half * 0.7
        sides = (across > band.half * 1.35) & (across < band.half * 2.1)
        floor = float(np.median(gray[sides])) if sides.any() else 0.0
        top = float(np.median(gray[core])) if core.any() else 255.0
        lit = np.clip((gray - floor) / max(10.0, (top - floor) * 0.8), 0, 1)
        mask = np.asarray(cv2.GaussianBlur(shape * lit, (0, 0), 9), np.float32)
        if keep is not None:
            mask[keep[self.area] > 0] = 0
        self.mask = mask
        # The veils are a sine sliding along the ray: its two halves are computed once, then only mixed.
        self.sin = np.asarray(mask * np.sin(along / 150), np.float32)
        self.cos = np.asarray(mask * np.cos(along / 150), np.float32)

        light = crop[core].mean(0) if core.any() else np.full(3, 255.0)
        around = crop[sides].mean(0) if sides.any() else np.zeros(3)
        tint = np.clip(np.asarray(light, np.float32) - np.asarray(around, np.float32), 0, None)
        # The colour of the light itself (cold day or warm sun), pale when the difference says nothing.
        tint = np.full(3, 215.0) if tint.max() < 8 else tint / tint.max() * 215
        self.tint = [float(c) for c in tint]
        area = mask.shape[0] * mask.shape[1]
        self.specks = max(120, min(900, round(900 * area / (width * height))))
        self.seed = seed

    def apply(self, out: Image, t: float) -> None:
        breath = 0.5 + 0.4 * math.sin(TWO_PI * 0.22 * t) + 0.1 * math.sin(TWO_PI * 0.57 * t + 1)
        level = BASE_LIGHT + BREATH_LIGHT * breath
        turn = TWO_PI * 0.12 * t
        veil = cv2.addWeighted(self.sin, 0.18 * math.cos(turn), self.cos, -0.18 * math.sin(turn), 0)
        light = cv2.add(self.mask, veil)
        motes = dust_motes(self.mask.shape, self.mask, t, seed=self.seed, count=self.specks).astype(np.float32)
        motes *= 0.9 / 215
        added = [cv2.convertScaleAbs(cv2.addWeighted(light, level, motes, 1.0, 0), alpha=c) for c in self.tint]
        region = out[self.area]
        region[..., :3] = cv2.add(region[..., :3], cv2.merge(added))
