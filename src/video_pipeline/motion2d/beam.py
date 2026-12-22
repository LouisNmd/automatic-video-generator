"""A shaft of light drawn in a decor, found in the picture and brought to life (#380).

**Found, never invented**: a beam is a straight band brighter than *both* of its sides along its whole length. A
lit wall has one dark side only, a frame or a road crosses the border or lies flat, a plank or a curtain is drawn
with an ink line around it: all are refused, and a picture without a clear enough band gets no effect.

**Alive without deforming**: streaks of light slide down the ray and specks of dust fall in it, fast enough to be
seen in a scene of three seconds (#398); the light breathes below 1 Hz. The dots drawn in the ray are painted out
once. Nothing changes far from the beam; every value is a pure function of the time.

The search turns a small copy of the picture so that the looked-for band stands upright: sums along and across it
are then box filters, a few milliseconds per angle on a 2017 Mac. It is done once per render.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from .ambience import TWO_PI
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
#: A reading is only lit above this: between the two, it still tells what is there, but in doubt no effect (#401).
SURE = 20.0
#: An inked band hides the readings of its structure, but not an ink-free one this many times longer: a ray that
#: passes behind a head reads as inked there, and as a long clean band beside it.
BEYOND = 1.5
#: The faintest segment of a ray has at least this share of the clearest one.
EVEN = 0.45
#: A ray is at least this many times longer than it is wide: a lamp's halo is not one.
SLENDER = 2.5
#: An ink line is this much darker than what lies on both sides of it; a band edged by one is an object.
INK_DEPTH, INK_SHARE = 14.0, 0.45
#: The outer share of the picture is ignored (drawn frames).
BORDER = 0.05
#: Version B of #398, as approved: speed and amplitude at 100 % (the intensity changes the amplitude only).
SPEED, AMPLITUDE = 1.5, 1.7
#: Light a placed beam adds where none is drawn, in shares of its tint.
BARE_LIGHT = 0.7
#: Pixels per second at which the two layers of streaks slide down the ray.
STREAK_SPEEDS = (150 * SPEED, 85 * SPEED)
NOISE_ROWS, NOISE_COLUMNS = 1200, 220
#: Moving specks at 100 %, their colour (BGR), and how far they fall past the end of the ray.
SPECKS, FALL = 64, 150
SPECK_COLOUR = np.array([170, 225, 255], np.float32)
#: A drawn speck stands this much above what surrounds it, and reaches this grey level.
SPECK_CONTRAST, SPECK_LEVEL = 28, 175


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
    #: Placed by hand (#401): the light goes from ``start`` to ``end``, whichever way that points.
    placed: bool = False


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

    A structure judged not to be light takes with it every weaker reading of itself: a flat one all of them, one
    edged with ink all but those that run much further without any ink.
    """
    scale = picture.shape[1] / SEARCH_WIDTH
    size = (SEARCH_WIDTH, max(1, round(picture.shape[0] / scale)))
    small = cv2.resize(picture[..., :3], size, interpolation=cv2.INTER_AREA)
    sharp = np.asarray(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), np.float32)  # thin ink lines must survive
    gray = np.asarray(cv2.cvtColor(cv2.medianBlur(small, 5), cv2.COLOR_BGR2GRAY), np.float32)
    seen: list[tuple[Band, bool]] = []  # each reading judged, and whether ink alone refused it
    found: list[Band] = []
    for band in _candidates(gray):
        if len(found) >= count or band.score < SURE:
            break
        length = band.end - band.start
        if length < SLENDER * 2 * band.half:
            continue
        veto = [(other, inked) for other, inked in seen if _near_axis(other, band)]
        if any(not inked or length < BEYOND * (other.end - other.start) for other, inked in veto):
            continue
        # A second beam must be nearly as clear as the first: a weak echo is not one.
        if found and band.score < found[0].score * 0.6:
            break
        if not FLATTEST <= band.angle <= 180 - FLATTEST:
            seen.append((band, False))  # a floor, a table, a road
            continue
        turned, _, matrix = _rotated(sharp, band.angle)
        column, row = matrix @ np.array([band.x, band.y, 1.0])
        rows = (max(0, int(row - band.end)), min(len(turned), int(row - band.start) + 1))
        inked = _outlined(turned, round(column), int(band.half), rows)
        seen.append((band, inked))
        if not inked:
            found.append(band)
    return [
        Band(b.x * scale, b.y * scale, b.angle, b.half * scale, b.start * scale, b.end * scale, b.score) for b in found
    ]


class Beam:
    """One found beam, ready to be lit: only its rectangle is computed at each instant.

    Version B of the prototype of #398, approved by the user: streaks of light and specks of dust go down the ray.
    The specks *drawn* by the image model are painted out, else they stay still and hide the moving ones.
    """

    def __init__(
        self, picture: Image, band: Band, keep: Image | None = None, seed: int = 7, strength: float = 1.0
    ) -> None:
        height, width = picture.shape[:2]
        a = math.radians(band.angle)
        ux, uy = math.cos(a), -math.sin(a)
        # The ray goes down the picture: ``s0`` is its upper end, ``s1`` its lower one, along (ux, uy).
        s0, s1 = band.start, band.end
        if uy < 0 and not band.placed:
            ux, uy, s0, s1 = -ux, -uy, -band.end, -band.start
        self.band = band
        self.x, self.y, self.half, self.s0, self.ux, self.uy = band.x, band.y, band.half, s0, ux, uy
        self.length = s1 - s0 + FALL

        def window(s_from: float, s_to: float, margin: float) -> tuple[slice, slice]:
            xs = (band.x + ux * s_from, band.x + ux * s_to)
            ys = (band.y + uy * s_from, band.y + uy * s_to)
            x0, x1 = max(0, int(min(xs) - margin)), min(width, int(max(xs) + margin))
            y0, y1 = max(0, int(min(ys) - margin)), min(height, int(max(ys) + margin))
            return slice(y0, y1), slice(x0, x1)

        def coordinates(area: tuple[slice, slice]) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
            grid = np.mgrid[area].astype(np.float32)
            yy, xx = grid[0] - np.float32(band.y), grid[1] - np.float32(band.x)
            return xx * ux + yy * uy, -xx * uy + yy * ux

        core_area = window(s0, s1, band.half * 1.6 + 20)
        along, across = coordinates(core_area)
        shape = np.clip((band.half * 1.35 - np.abs(across)) / max(band.half * 0.5, 1.0), 0, 1)
        shape *= np.clip((along - (s0 - 60)) / 120, 0, 1) * np.clip(((s1 + 60) - along) / 120, 0, 1)

        crop = picture[core_area][..., :3]
        gray = cv2.GaussianBlur(np.asarray(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), np.float32), (0, 0), 5)
        core = np.abs(across) < band.half * 0.7
        sides = (np.abs(across) > band.half * 1.35) & (np.abs(across) < band.half * 2.1)
        floor = float(np.median(gray[sides])) if sides.any() else 0.0
        top = float(np.median(gray[core])) if core.any() else 255.0
        lit = np.clip((gray - floor) / max(10.0, (top - floor) * 0.8), 0, 1)
        #: Placed where no light is drawn: the beam is then only added, its dark streaks never dig into the wall.
        self.bare = band.placed and top - floor < 10
        if self.bare:
            lit = np.ones_like(gray)  # nothing is drawn there: the light follows the clicks
        mask = np.asarray(cv2.GaussianBlur(shape * lit, (0, 0), 9), np.float32)
        if keep is not None:
            mask[keep[core_area] > 0] = 0

        # The specks fall further than the end of the ray: the rectangle computed holds their way too.
        self.area = window(s0, s1 + FALL, band.half * 1.7 + 30)
        ys, xs = self.area
        self.mask = np.zeros((ys.stop - ys.start, xs.stop - xs.start), np.float32)
        dy, dx = core_area[0].start - ys.start, core_area[1].start - xs.start
        rows, cols = min(mask.shape[0], self.mask.shape[0] - dy), min(mask.shape[1], self.mask.shape[1] - dx)
        self.mask[dy : dy + rows, dx : dx + cols] = mask[:rows, :cols]

        self._erase_drawn_specks(picture, keep, window(s0 - 90, s1 + 190, band.half * 3.2 + 40), coordinates, s1)

        # The colour of the light: what the ray adds to the wall around it.
        clean = picture[core_area][..., :3].copy()
        self._paint_out(clean, core_area)
        ray, wall = mask > 0.6, sides & (along > s0) & (along < s1)
        tint = np.zeros(3, np.float32)
        if ray.any() and wall.any():
            tint = np.asarray(clean[ray].mean(0) - clean[wall].mean(0), np.float32)
        # Pale when the difference says nothing.
        self.tint = np.full(3, 60.0, np.float32) if float(tint.max()) < 8 else tint
        if band.placed:
            self.tint = np.maximum(self.tint, 0)

        self.amplitude = AMPLITUDE * strength
        rng = np.random.default_rng(seed)
        self.streaks = [_noise(rng, 46, 9), _noise(rng, 95, 16)]
        self.specks = rng.random((max(1, round(SPECKS * strength)), 7))
        along, across = coordinates(self.area)
        # The maps are fixed (in fixed point, which OpenCV reads faster): it is the noise that slides.
        self.maps = cv2.convertMaps(
            np.asarray(np.clip(across + NOISE_COLUMNS // 2, 0, NOISE_COLUMNS - 1), np.float32),
            np.asarray(np.mod(along - s0, NOISE_ROWS), np.float32),
            cv2.CV_16SC2,
        )
        self.colour = np.zeros((3, 1), np.float32)
        self.colour[:, 0] = self.tint

    def _erase_drawn_specks(
        self,
        picture: Image,
        keep: Image | None,
        area: tuple[slice, slice],
        coordinates: Callable[[tuple[slice, slice]], tuple[NDArray[np.float32], NDArray[np.float32]]],
        s1: float,
    ) -> None:
        """Find once the small bright dots drawn in and around the ray, and what lies behind them."""
        along, across = coordinates(area)
        near = (np.abs(across) < self.half * 3.2) & (along > self.s0 - 90) & (along < s1 + 190)
        crop = np.ascontiguousarray(picture[area][..., :3])
        gray = np.asarray(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), np.uint8)
        stands_out = cv2.subtract(gray, cv2.medianBlur(gray, 31))
        dots = ((stands_out > SPECK_CONTRAST) & near).astype(np.uint8)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(dots)
        found = np.zeros_like(gray)
        for i in range(1, count):
            x, y, w, h, size = (int(v) for v in stats[i])
            # A speck is small and round: a highlight on a hand or a fold of rock stretches, and is left alone.
            if 4 <= size < 420 and max(w, h) < 32 and max(w, h) <= 1.6 * min(w, h) and size >= 0.6 * w * h:
                box = (slice(y, y + h), slice(x, x + w))
                mine = labels[box] == i
                # A line of the wood stands out too, but it is not that bright.
                if int(gray[box][mine].max()) > SPECK_LEVEL:
                    found[box][mine] = 255
        found = np.asarray(cv2.dilate(found, np.ones((7, 7), np.uint8)), np.uint8)
        if keep is not None:
            found[keep[area] > 0] = 0
        self.spot_area = area
        self.spots = found > 0
        self.behind = np.asarray(cv2.inpaint(crop, found, 5, cv2.INPAINT_TELEA), np.uint8)[self.spots]

    def _paint_out(self, image: Image, area: tuple[slice, slice]) -> None:
        """Erase the drawn specks from ``image``, the part ``area`` of the picture."""
        sy, sx = self.spot_area
        ys, xs = area
        y0, y1 = max(sy.start, ys.start), min(sy.stop, ys.stop)
        x0, x1 = max(sx.start, xs.start), min(sx.stop, xs.stop)
        whole = np.zeros((*self.spots.shape, 3), np.uint8)
        whole[self.spots] = self.behind
        inside = (slice(y0 - sy.start, y1 - sy.start), slice(x0 - sx.start, x1 - sx.start))
        target = image[y0 - ys.start : y1 - ys.start, x0 - xs.start : x1 - xs.start, :3]
        target[self.spots[inside]] = whole[inside][self.spots[inside]]

    def clean(self, out: Image) -> None:
        """Paint out the drawn specks, before anything else is added to the frame."""
        region = out[self.spot_area]
        region[..., :3][self.spots] = self.behind

    def apply(self, out: Image, t: float) -> None:
        slid = [
            cv2.remap(np.roll(noise, round(speed * t), 0), *self.maps, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
            for noise, speed in zip(self.streaks, STREAK_SPEEDS, strict=True)
        ]
        streaks = cv2.addWeighted(slid[0], 0.62, slid[1], 0.55, 0)
        streaks = np.clip(streaks, -1.5, 1.7, out=streaks)
        k = self.amplitude
        level = 0.12 + 0.16 * k * math.sin(TWO_PI * 0.55 * t)
        if self.bare:
            level += BARE_LIGHT
        light = cv2.multiply(self.mask, cv2.addWeighted(streaks, 0.5 * k, streaks, 0, level))
        if self.bare:
            light = np.maximum(light, 0, out=light)
        region = out[self.area]
        lit = np.ascontiguousarray(region[..., :3])
        cv2.add(lit, cv2.transform(light, self.colour), dst=lit, dtype=cv2.CV_8U)
        dots = self._dots(t)
        specks = dots > 0.004
        under = lit[specks].astype(np.float32)
        under += (dots[specks] * 0.95)[:, None] * (SPECK_COLOUR - under)
        lit[specks] = np.clip(under, 0, 255).astype(np.uint8)
        region[..., :3] = lit

    def _dots(self, t: float) -> NDArray[np.float32]:
        """The specks going down the ray at ``t``, as one layer from 0 to 1."""
        ys, xs = self.area
        dots = np.zeros(self.mask.shape, np.float32)
        height, width = self.mask.shape[0], self.mask.shape[1]
        for u, c, v, w, z, p, f in self.specks:
            s = (u * self.length + (70 + 90 * v) * SPEED * t) % self.length
            spread = self.half * (0.75 + 0.5 * s / self.length)
            side = (c * 2 - 1) * spread * 1.35 + 11 * math.sin(TWO_PI * (0.25 + 0.3 * w) * t + p * 6.28)
            fade = min(1.0, s / 70, (self.length - s) / 90)
            twinkle = 0.62 + 0.38 * math.sin(TWO_PI * (0.5 + 0.7 * f) * t + w * 6.28)
            px = self.x + (self.s0 + s) * self.ux - side * self.uy - xs.start
            py = self.y + (self.s0 + s) * self.uy + side * self.ux - ys.start
            if not (0 < px < width and 0 < py < height):
                continue
            x0, y0 = max(0, int(px) - 14), max(0, int(py) - 14)
            patch = dots[y0 : int(py) + 15, x0 : int(px) + 15]
            dot = np.zeros_like(patch)
            centre, radius = (int((px - x0) * 8), int((py - y0) * 8)), int((2.2 + 3.4 * z**2) * 8)
            cv2.circle(dot, centre, radius, 1.0, -1, cv2.LINE_AA, 3)
            np.maximum(patch, cv2.GaussianBlur(dot, (0, 0), 0.9) * float(fade * twinkle), out=patch)
        return dots


def _noise(rng: np.random.Generator, long: float, wide: float) -> NDArray[np.float32]:
    """Noise stretched along the ray, of standard deviation 1, that repeats without a seam along its length."""
    tiled = np.tile(rng.standard_normal((NOISE_ROWS, NOISE_COLUMNS)).astype(np.float32), (3, 1))
    soft = cv2.GaussianBlur(tiled, (0, 0), sigmaX=wide, sigmaY=long)[NOISE_ROWS : 2 * NOISE_ROWS]
    return np.asarray(soft / soft.std(), np.float32)
