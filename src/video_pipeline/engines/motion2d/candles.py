"""The candles and oil lamps of a drawing: their flames sway and their halo breathes (#404, #472).

**Found, never invented**: a flame is a small, very hot teardrop, taller than wide and well filled, with a dark wick
under it and then the pale column of a candle edged with ink on both sides. A prism, an eye, a collar or a button
misses one of these; **a forgotten flame is better than anything else set on fire**. The flame of an oil lamp has no
wax under it: it is accepted when it is **shut in a glass** (warm paint closed by ink on both sides and above, the
dark burner just below). Sheltered, it moves half as much and its halo is warmer.

Each flame is erased once from the picture, then drawn again, bent and stretched with its foot on the wick. At every
instant only the small rectangles of the flames and the rectangle of the halos are computed; every value is a pure
function of the time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .ambience import TWO_PI
from .layer import Image

__all__ = ["Candles", "Flame", "find_flames"]

#: The hot heart of a flame, BGR: red and green at the top, blue short of white.
RED, GREEN, BLUE_BELOW = 250, 246, 249
#: Share of its bounding box the heart fills: glints and facets are thinner than a teardrop.
FILL = 0.5
#: The wax under a flame: its paint (red and green above), and how much darker the wick and the ink are.
WAX_RED, WAX_GREEN, DARKER = 165, 115, 25
#: The wax column is at least this many times as long as the heart of the flame.
WAX_LENGTH = 1.5
#: The halo of a flame: its spread (pixels at 1080 wide), what it adds (BGR) and how many may pile up.
HALO_SIGMA, HALO_COLOUR, HALO_PILE = 52.0, (8, 30, 52), 1.2
#: A glass around a flame: the colour of the ink, how far the glass is looked for (in flame widths) and the warm, pale
#: paint inside it (red and green above, red over blue by).
INK, GLASS_REACH, GLASS_PAINT = 70, 8, (190, 140, 35)
#: A sheltered flame: its movement, its halo (share of that movement) and what the halo adds (BGR; the pale glass
#: turns green with the candle's colour when the light fades).
GLASS_STRENGTH, GLASS_HALO, GLASS_COLOUR = 0.5, 1.3, (14, 30, 48)


@dataclass(frozen=True)
class Flame:
    """The hot heart of a flame: its bounding box in the pixels of the picture."""

    x: int
    y: int
    w: int
    h: int
    #: Shut in a glass (an oil lamp) rather than standing on wax.
    glass: bool = False


def _in_glass(picture: Image, gray: Image, flame: Flame) -> bool:
    """Whether the flame is in the middle of a glass: warm paint closed by ink on both sides, higher than the flame,
    with the dark lines of a burner just below."""
    x, y, w, h = flame.x, flame.y, flame.w, flame.h
    height, width = gray.shape
    centre, reach = x + w // 2, GLASS_REACH * w
    colour = picture[..., :3].astype(np.int16)
    red, green, over = GLASS_PAINT
    warm = (colour[..., 2] > red) & (colour[..., 1] > green) & (colour[..., 2] - colour[..., 0] > over)
    edge = max(1, round(3 * width / 756))  # the soft rim of the ink line, left out of the paint

    def sides(row: int) -> list[int] | None:
        """How far the ink is on each side of the flame at ``row``, or None when this is no glass."""
        if not 0 <= row < height:
            return None
        found = []
        for side in (-1, 1):
            cols = centre + side * (np.arange(1, reach) + w // 2 + 2)
            cols = cols[(cols >= 0) & (cols < width)]
            ink = np.flatnonzero(gray[row, cols] < INK)
            if not len(ink) or ink[0] < 0.8 * w or warm[row, cols[: max(1, ink[0] - edge)]].mean() < 0.7:
                return None
            found.append(int(ink[0]))
        return found

    beside = [sides(row) for row in range(y, y + h, 2)]
    closed = [found for found in beside if found]
    if len(closed) <= 0.8 * len(beside):
        return False
    above = [sides(row) for row in range(y - int(1.5 * h), y, 3)]
    if not above or sum(found is not None for found in above) <= 0.5 * len(above):
        return False
    if float(np.median([min(found) / max(found) for found in closed])) <= 0.45:
        return False
    foot = gray[y + h : y + h + int(1.5 * h), max(0, centre - 3 * w) : centre + 3 * w]
    return bool(foot.size) and float((foot.min(0) < INK).mean()) > 0.7


def _wax_under(picture: Image, gray: Image, flame: Flame) -> bool:
    """Whether a wick, then a pale column edged with ink on both sides, stands under ``flame``."""
    x, y, w, h = flame.x, flame.y, flame.w, flame.h
    foot = y + h
    column = picture[foot : foot + 5 * h, x : x + w]
    if len(column) < 2 * h:
        return False
    wax = (np.median(column[..., 2], 1) > WAX_RED) & (np.median(column[..., 1], 1) > WAX_GREEN)
    start = best = run = 0
    for row, pale in enumerate(wax):
        run = run + 1 if pale else 0
        if run > best:
            best, start = run, row - run + 1
    if best < WAX_LENGTH * h:
        return False
    light = float(np.median(gray[foot + start : foot + start + best, x : x + w]))
    wick = gray[foot : foot + max(3, h // 2), x : x + w]
    if float(wick.min()) > light - DARKER:
        return False
    rows = gray[foot + start : foot + start + best]
    reach = int(3.5 * w) + 2
    sides = (rows[:, max(0, x - reach) : x], rows[:, x + w : x + w + reach])
    return all(s.shape[1] and float((s.min(1) < light - DARKER).mean()) > 0.5 for s in sides)


def find_flames(picture: Image) -> list[Flame]:
    """The candle and oil lamp flames of a picture, top to bottom. Empty when none is sure."""
    scale = picture.shape[1] / 1080
    b, g, r = cv2.split(picture[..., :3])
    hot = ((r >= RED) & (g >= GREEN) & (b < BLUE_BELOW)).astype(np.uint8)
    hot = np.asarray(cv2.morphologyEx(hot, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(hot)
    gray = np.asarray(cv2.cvtColor(picture[..., :3], cv2.COLOR_BGR2GRAY), np.uint8)
    found = []
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (20 * scale**2 <= area <= 2500 * scale**2 and 1.2 * w <= h <= 5 * w and w <= 40 * scale):
            continue
        flame = Flame(x, y, w, h)
        if area < FILL * w * h:
            continue
        if _wax_under(picture, gray, flame):
            found.append(flame)
        elif _in_glass(picture, gray, flame):
            found.append(replace(flame, glass=True))
    return sorted(found, key=lambda f: (f.y, f.x))


class Candles:
    """The found flames of one picture, ready to be played."""

    def __init__(self, picture: Image, flames: list[Flame], strength: float = 1.0) -> None:
        """``strength``: the amplitude, never the speed."""
        self.strength = strength
        height, width = picture.shape[:2]
        scale = width / 1080

        def box(x0: float, y0: float, x1: float, y1: float) -> tuple[slice, slice]:
            return slice(max(0, int(y0)), min(height, int(y1))), slice(max(0, int(x0)), min(width, int(x1)))

        def heart_of(f: Flame, area: tuple[slice, slice]) -> Image:
            """The hot pixels of ``f`` inside ``area``."""
            rows, cols = area
            out = np.zeros((rows.stop - rows.start, cols.stop - cols.start), np.uint8)
            top, left = f.y - rows.start, f.x - cols.start
            part = picture[f.y : f.y + f.h, f.x : f.x + f.w]
            hot = (part[..., 2] >= RED) & (part[..., 1] >= GREEN)
            out[top : top + f.h, left : left + f.w] = hot.astype(np.uint8) * 255
            return out

        # What is erased: the heart, widened to its orange edge and tip, never below its foot.
        erased = np.zeros((height, width), np.uint8)
        gray = cv2.cvtColor(picture[..., :3], cv2.COLOR_BGR2GRAY)
        # Never the ink or the dark cloth that may sit just above a flame: only paint a flame's light could be.
        paint = ((picture[..., 2].astype(np.int16) - picture[..., 0] > 40) & (gray > 110)).astype(np.uint8) * 255
        #: Brighter still: what may be taken away. The dim glow of a flame on cloth stays, with the lines in it.
        lit = ((paint > 0) & (gray > 140)).astype(np.uint8) * 255
        shapes = []
        #: What lies behind the flames is read from a copy where the ink over a flame cannot bleed into it.
        source = picture[..., :3].copy()
        #: Dark pixels over each flame, which its stretched tip must never cover.
        blocked = np.zeros((height, width), bool)
        for f in flames:
            area = box(f.x - 2 * f.w, f.y - 1.6 * f.h, f.x + 3 * f.w, f.y + f.h + 2)
            heart = heart_of(f, area)
            grown = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (f.w | 1, max(3, int(0.5 * f.h)) | 1))
            shape = np.asarray(cv2.dilate(heart, grown), np.uint8)
            for up in (0.25, 0.5, 0.75):  # the orange tip is drawn well above the hot heart
                tip = np.array([[1, 0, 0], [0, 1, -up * f.h]], np.float32)
                shape = np.asarray(np.maximum(shape, cv2.warpAffine(shape, tip, shape.shape[::-1])), np.uint8)
            shape = np.asarray(np.maximum(shape & lit[area], heart), np.uint8)
            # The flame ends below the first row of ink or shadow over it: a sleeve just above is left alone.
            over = paint[area[0].start : f.y, f.x : f.x + f.w]
            closed = np.flatnonzero(~over.any(axis=1))
            if len(closed):
                line = int(closed[-1]) + 1
                cut = line + max(1, round(3 * scale))
                shape[:cut] = 0
                top, cols = area[0].start, area[1]
                source[top : top + cut, cols] = source[top + cut : top + cut + 1, cols]
                blocked[top : top + line, cols] |= gray[top : top + line, cols] < 80
            shape = np.asarray(np.maximum(shape, heart), np.uint8)
            wide = np.asarray(cv2.dilate(shape, np.ones((5, 5), np.uint8)), np.uint8)
            erased[area] = np.maximum(erased[area], wide & (lit[area] | heart))
            shapes.append(shape)
        rough = np.asarray(cv2.inpaint(source, erased, 6, cv2.INPAINT_TELEA), np.uint8)
        # Only what really stands out of its background is the flame: the wall caught around it stays where it is.
        differs = np.max(cv2.absdiff(picture[..., :3], rough), axis=2).astype(np.float32)
        opacity = np.clip((differs - 6) / 24, 0, 1)
        erased = np.zeros((height, width), np.uint8)
        for f, shape in zip(flames, shapes, strict=True):
            area = box(f.x - 2 * f.w, f.y - 1.6 * f.h, f.x + 3 * f.w, f.y + f.h + 2)
            kept = shape.astype(np.float32) * opacity[area]
            kept[heart_of(f, area) > 0] = 255
            shape[:] = np.clip(kept, 0, 255).astype(np.uint8)
            wide = np.asarray(cv2.dilate((shape > 25).astype(np.uint8) * 255, np.ones((5, 5), np.uint8)), np.uint8)
            erased[area] = np.maximum(erased[area], wide & (lit[area] | shape))
        plate = np.asarray(cv2.inpaint(source, erased, 6, cv2.INPAINT_TELEA), np.uint8)
        self.where = cv2.boundingRect(erased)
        x, y, w, h = self.where
        self.spot = (slice(y, y + h), slice(x, x + w))
        self.spots = erased[self.spot] > 0
        self.behind = plate[self.spot][self.spots]

        self.flames = []
        for k, (f, shape) in enumerate(zip(flames, shapes, strict=True)):
            area = box(f.x - 2 * f.w, f.y - 1.6 * f.h, f.x + 3 * f.w, f.y + f.h + 2)
            # The part of the picture the bent flame may reach.
            play = box(f.x - 4 * f.w, f.y - 2.3 * f.h, f.x + 5 * f.w, f.y + f.h + 2)
            alpha = np.zeros((height, width), np.float32)
            alpha[area] = shape.astype(np.float32) / 255
            alpha = np.asarray(cv2.GaussianBlur(alpha[play], (0, 0), 0.8), np.float32)
            ceiling = blocked[play]
            colour = picture[play][..., :3].astype(np.float32)
            yy, xx = np.mgrid[0 : alpha.shape[0], 0 : alpha.shape[1]].astype(np.float32)
            base = float(f.y + f.h - play[0].start)
            sway = strength * (GLASS_STRENGTH if f.glass else 1.0)
            self.flames.append((play, alpha, colour, xx, yy, base, float(f.h), k * 1.9, ceiling, sway))

        # The halos, at quarter size over one rectangle: where several pile up they share the light.
        margin = 2.6 * HALO_SIGMA * scale
        xs = [f.x + f.w / 2 for f in flames]
        ys = [f.y + f.h / 2 for f in flames]
        self.glow_area = box(min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)
        rows, cols = self.glow_area
        self.glow_size = (cols.stop - cols.start, rows.stop - rows.start)
        small = (max(1, self.glow_size[0] // 4), max(1, self.glow_size[1] // 4))
        yy, xx = np.mgrid[0 : small[1], 0 : small[0]].astype(np.float32)
        xx = cols.start + (xx + 0.5) * self.glow_size[0] / small[0]
        yy = rows.start + (yy + 0.5) * self.glow_size[1] / small[1]
        maps = [
            np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * (HALO_SIGMA * scale) ** 2))
            for x, y in zip(xs, ys, strict=True)
        ]
        share = np.minimum(1.0, HALO_PILE / np.maximum(np.sum(maps, axis=0), 1e-6))
        self.maps = [np.asarray(m * share, np.float32) for m in maps]
        self.glass = [f.glass for f in flames]

    def clean(self, out: Image) -> None:
        """Erase the drawn flames, before anything else is added to the frame."""
        out[self.spot][..., :3][self.spots] = self.behind

    def apply(self, out: Image, t: float) -> None:
        """Draw the halos and the flames of instant ``t`` on ``out`` (BGR) in place."""
        light = np.zeros((self.glow_size[1], self.glow_size[0], 3), np.float32)
        for glass in sorted(set(self.glass)):  # the flames of one kind share one colour of halo
            field = np.zeros_like(self.maps[0])
            for k, one in enumerate(self.maps):
                if self.glass[k] != glass:
                    continue
                p = k * 1.9
                level = (
                    0.55 * math.sin(TWO_PI * 1.3 * t + p)
                    + 0.30 * math.sin(TWO_PI * 2.3 * t + 2.1 * p)
                    + 0.15 * math.sin(TWO_PI * 0.6 * t + p)
                )
                field += one * np.float32(level)
            amount = self.strength * (GLASS_STRENGTH * GLASS_HALO if glass else 1.0)
            field = cv2.resize(field * np.float32(amount), self.glow_size)
            colour = np.array(GLASS_COLOUR if glass else HALO_COLOUR, np.float32)
            light += cv2.merge([field * share for share in colour])
        region = out[self.glow_area]
        cv2.add(region, cv2.convertScaleAbs(np.maximum(light, 0)), dst=region)
        cv2.subtract(region, cv2.convertScaleAbs(np.maximum(-light, 0)), dst=region)

        for play, alpha, colour, xx, yy, base, high, p, ceiling, amount in self.flames:
            stretch = 1 + amount * (0.20 * math.sin(TWO_PI * 2.1 * t + p) + 0.09 * math.sin(TWO_PI * 3.4 * t + 2 * p))
            up = np.clip((base - yy) / (high * stretch), 0, 1.3)
            lean = 5.0 * math.sin(TWO_PI * 1.4 * t + p) + 2.2 * math.sin(TWO_PI * 3.1 * t + 1.7 * p)
            mx = np.asarray(xx - up**1.6 * np.float32(amount * lean * out.shape[1] / 1080), np.float32)
            my = np.asarray(base - (base - yy) / np.float32(stretch), np.float32)
            a = cv2.remap(alpha, mx, my, cv2.INTER_LINEAR)
            a[ceiling] = 0
            a = a[..., None]
            c = cv2.remap(colour, mx, my, cv2.INTER_LINEAR)
            under = out[play][..., :3].astype(np.float32)
            out[play][..., :3] = np.clip(np.rint(under * (1 - a) + c * a), 0, 255).astype(np.uint8)
