"""Where the sky of a drawing is (#394): from the top edge, else through a window.

Every drawing is whole and opaque, so the sky is only known by its paint. The paint that joins the top edge is tried
first; in a room that edge is a wall or a lintel, so what does not have the colour of a sky is refused, and the sky is
then looked for in the blue patches of the upper half, its clouds and its drawn smoke with it. Better no sky than a
wall that moves. Measured once per picture, at half size or less.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .layer import Image
from .nature import has_water
from .words import has_word

__all__ = ["Sky", "find_sky"]

Mask = NDArray[np.uint8]

#: How far (Lab levels) the paint of a sky may be from the sky colour of its own row (top edge).
ROW_TOLERANCE = 20.0
#: A sky smaller than these shares of the picture is a patch of paint: from the top edge, and seen through a window.
MIN_SKY, MIN_WINDOW_SKY = 0.05, 0.015
#: Words that allow a window to be a sky when it shows no cloud (a blue wall or a dress has none either).
OPENING_WORDS = ("sky", "window", "windows", "balcony", "porthole", "skylight", "doorway", "archway")
#: A drawn smoke: at least this share of the picture and at most this one, taller than wide, with sky around it.
MIN_SMOKE, MAX_SMOKE, SMOKE_SHAPE, SMOKE_IN_SKY = 0.0004, 0.08, 1.1, 0.6


@dataclass(frozen=True)
class Sky:
    #: 0/1, picture size: the sky, its clouds and its drawn smoke.
    mask: Mask
    #: 0-1 clouds of a window sky; None for a sky of the top edge, whose clouds are found by ``sky.cloud_mask``.
    clouds: NDArray[np.float32] | None
    #: 0/1, picture size: the drawn smoke, or None.
    smoke: Mask | None
    window: bool


def _ones(size: int) -> Mask:
    return np.ones((size, size), np.uint8)


def _morph(mask: Mask, op: int, size: int) -> Mask:
    return np.asarray(cv2.morphologyEx(mask, op, _ones(size)), dtype=np.uint8)


def _solid(mask: Mask) -> Mask:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros_like(mask)
    cv2.drawContours(out, contours, -1, 1, -1)
    return out


def _sky_colour(lab: Any, mask: NDArray[np.bool_]) -> bool:
    """Whether the median paint of ``mask`` may be a sky: blue of day or night, grey clouds, a bright sunset.

    A brown or beige wall, a ceiling, a beam (warm and dull), a dark grey and a green are not.
    """
    light, a, b = (float(v) for v in np.median(lab[mask], axis=0))
    chroma = float(np.hypot(a - 128, b - 128))
    if a < 118 and b >= 126:
        return False  # green (a blue may lean towards cyan, but never towards yellow)
    if b - 128 > 3:
        return light >= 130 and chroma >= 30  # warm: only a bright, saturated sunset
    return chroma >= 8 or light >= 100


def _window_colour(lab: Any, paint: NDArray[np.bool_]) -> bool:
    """:func:`_sky_colour` for a sky seen through a window, which may fade from pale blue to cream (#402).

    The median of the whole gradient is warm and dull, like a wall: its blue part, when large enough, speaks for it.
    """
    if _sky_colour(lab, paint):
        return True
    blue = paint & (lab[..., 2] <= 131) & (lab[..., 0] > 165)
    return bool(blue.sum() > 0.25 * paint.sum()) and _sky_colour(lab, blue)


def _from_top(small: Image, lab: Any) -> Mask:
    """The paint followed from the top edge through small steps of colour, stopped by ink."""
    sh, sw = small.shape[:2]
    filled = np.zeros((sh + 2, sw + 2), np.uint8)
    tol = (5, 5, 5)
    for x in range(0, sw, max(1, sw // 12)):
        if filled[1, x + 1]:
            continue
        cv2.floodFill(small.copy(), filled, (x, 0), (0, 0, 0), tol, tol, 4 | (1 << 8) | cv2.FLOODFILL_MASK_ONLY)
    solid = _solid(np.asarray(filled[1:-1, 1:-1], dtype=np.uint8))
    count, labels = cv2.connectedComponents(solid, connectivity=4)
    for i in range(1, count):
        if not _sky_colour(lab, labels == i):
            solid[labels == i] = 0
    # A lit cliff can be joined to the sky by a gentle gradient: keep only the paint that stays close to the colour
    # of the sky on its own row (a sky changes with the height, not from one side to the other).
    for y in np.where(solid.sum(axis=1) >= 4)[0]:
        row = solid[y] > 0
        far = np.abs(lab[y] - np.median(lab[y][row], axis=0)).max(axis=1)
        solid[y] = (row & (far <= ROW_TOLERANCE)).astype(np.uint8)
    return solid


def _window_patches(small: Image, lab: Any) -> list[Mask]:
    """The stretches of blue paint of the upper half, stopped by ink, the largest first."""
    b, g, r = (small[..., k].astype(np.int16) for k in range(3))
    seed = ((b > r + 8) & (b >= g - 6) & (lab[..., 0] > 165)).astype(np.uint8)
    seed[int(0.6 * len(seed)) :] = 0
    seed = _morph(seed, cv2.MORPH_OPEN, 9)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(seed)
    out: list[Mask] = []
    for i in sorted(range(1, count), key=lambda i: -int(stats[i, cv2.CC_STAT_AREA]))[:4]:
        ys, xs = np.where(labels == i)
        filled = np.zeros((small.shape[0] + 2, small.shape[1] + 2), np.uint8)
        for k in range(0, len(ys), max(1, len(ys) // 60)):
            if not filled[ys[k] + 1, xs[k] + 1]:
                flags = 4 | (1 << 8) | cv2.FLOODFILL_MASK_ONLY
                cv2.floodFill(small.copy(), filled, (int(xs[k]), int(ys[k])), (0, 0, 0), (3, 3, 3), (3, 3, 3), flags)
        paint = np.asarray(filled[1:-1, 1:-1], dtype=np.uint8)
        # A smoke drawn without an ink outline lets the paint through: a blue sky never holds grey paint.
        chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
        if paint.any() and float(np.median(chroma[paint > 0])) >= 16:
            paint = _morph(paint & (chroma >= 12).astype(np.uint8), cv2.MORPH_OPEN, 3)
        if paint.mean() < MIN_WINDOW_SKY or float(np.where(paint)[0].mean()) > 0.55 * len(paint):
            continue
        if _window_colour(lab, paint > 0) and not any((paint & other).any() for other in out):
            out.append(paint)
    return out


def _opening(paint: Mask) -> Mask:
    """The inside of the shape that holds the sky paint: where its clouds and its smoke may be."""
    hull = np.zeros_like(paint)
    points = cv2.findNonZero(paint)
    cv2.fillConvexPoly(hull, cv2.convexHull(points), 1)
    return np.asarray(cv2.erode(hull, _ones(3), borderValue=(1,)), dtype=np.uint8)


def _off_gradient(lab: Any, paint: Mask) -> NDArray[np.bool_]:
    """The pixels far from the sky's own vertical gradient (a smooth curve, so that a row full of cloud holds)."""
    rows = np.where((paint > 0).sum(axis=1) > 20)[0]
    if len(rows) < 8:
        return np.zeros(paint.shape, bool)
    medians = np.array([np.median(lab[y][paint[y] > 0], axis=0) for y in rows])
    keep = np.ones(len(rows), bool)
    for _ in range(6):
        curves = [np.polyfit(rows[keep], medians[keep, k], 2) for k in range(3)]
        error = np.abs(medians - np.stack([np.polyval(c, rows) for c in curves], 1)).max(1)
        keep = error <= max(1.5, float(np.median(error)) * 2)
    every = np.clip(np.arange(paint.shape[0]), rows.min(), rows.max())
    model = np.stack([np.polyval(c, every) for c in curves], 1)[:, None, :]
    return np.asarray(np.abs(lab - model).max(axis=2) > 6.5)


def _grow(start: Mask, allowed: Mask, steps: int = 80) -> Mask:
    out = start
    for _ in range(steps):
        out = np.asarray(np.asarray(cv2.dilate(out, _ones(3)), np.uint8) & allowed, dtype=np.uint8)
    return out


def _parts(mask: Mask, minimum: float) -> list[tuple[Mask, Any]]:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    found = ((labels == i, stats[i]) for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= minimum)
    return [(part.astype(np.uint8), stat) for part, stat in found]


def _window_clouds(lab: Any, paint: Mask, inside: Mask, off: NDArray[np.bool_]) -> Mask:
    """Pale shapes wider than tall inside the opening, grown to their outline and their tinted underside."""
    light = lab[..., 0]
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    pale = ((paint == 0) & (inside > 0) & (light > 200)).astype(np.uint8)
    seeds = np.zeros_like(paint)
    for part, stat in _parts(pale, 0.0006 * paint.size):
        if stat[cv2.CC_STAT_WIDTH] > 1.1 * stat[cv2.CC_STAT_HEIGHT]:
            seeds |= part
    if not seeds.any():
        return seeds
    x, y, w, h = cv2.boundingRect(seeds)
    limit = np.zeros_like(paint)
    limit[max(0, y - 60) : y + h + 14, max(0, x - 45) : x + w + 45] = 1
    far = _morph((off & (inside > 0) & (light > 140) & (chroma < 32)).astype(np.uint8), cv2.MORPH_OPEN, 3)
    return _solid(_morph(_grow(seeds, (far | seeds) & limit), cv2.MORPH_CLOSE, 9))


def _find_smoke(lab: Any, paint: Mask, inside: Mask, off: NDArray[np.bool_], clouds: Mask) -> Mask:
    """A grey column taller than wide, outside the clouds, with sky around it (never hair on a wall, nor a rock)."""
    light = lab[..., 0]
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    near = cv2.dilate(clouds, _ones(15))
    grey = (paint == 0) & (inside > 0) & (near == 0) & (light > 140) & (light < 222) & (chroma < 16)
    grey_mask = _morph(grey.astype(np.uint8), cv2.MORPH_OPEN, 3)
    joined = _morph(grey_mask, cv2.MORPH_CLOSE, 15)
    sky = (paint & ~off) | clouds  # true sky around it, not mountain paint the flood ran into
    best: Mask | None = None
    for part, stat in _parts(joined, MIN_SMOKE * paint.size):
        area = int(stat[cv2.CC_STAT_AREA])
        if area > MAX_SMOKE * paint.size or stat[cv2.CC_STAT_HEIGHT] < SMOKE_SHAPE * stat[cv2.CC_STAT_WIDTH]:
            continue
        ring = (cv2.dilate(part, _ones(19)) > 0) & (cv2.dilate(part, _ones(9)) == 0)
        if not ring.any() or float(sky[ring].mean()) < SMOKE_IN_SKY:
            continue
        if best is None or area > int(best.sum()):
            best = part
    if best is None:
        return np.zeros_like(paint)
    allowed = (off & (inside > 0) & (light > 130) & (chroma < 24)).astype(np.uint8) | best
    allowed[cv2.dilate(clouds, _ones(9)) > 0] = 0
    grown = _grow(best, allowed, 30)
    _, y, _, h = cv2.boundingRect(best)
    grown[y + h + 2 :] = 0  # the foot stays where it is: never down the sides of the chimney
    closer = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    return _solid(np.asarray(cv2.morphologyEx(grown, cv2.MORPH_CLOSE, closer), dtype=np.uint8))


def _full(mask: Mask, size: tuple[int, int]) -> Mask:
    return np.asarray(cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST), dtype=np.uint8)


def find_sky(img: Image, words: str = "") -> Sky | None:
    """The sky of a drawing, or None when nothing is surely one. ``words``: the decor description."""
    h, w = img.shape[:2]
    size = (max(1, w // 2), max(1, h // 2))
    half = cv2.resize(img[..., :3], size, interpolation=cv2.INTER_AREA)
    quarter = cv2.resize(img[..., :3], (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(quarter, (0, 0), 1.2)
    top = _from_top(np.asarray(small, np.uint8), cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32))
    soft = np.asarray(cv2.GaussianBlur(half, (0, 0), 1.0), np.uint8)
    lab = cv2.cvtColor(soft, cv2.COLOR_BGR2LAB).astype(np.float32)
    solid = _solid(top)  # the row test removed the clouds: what the sky encloses is sky again
    if solid.mean() >= MIN_SKY:
        paint = _full(top, size)
        inside = _opening(paint)
        smoke = _find_smoke(lab, paint, inside, _off_gradient(lab, paint), np.zeros_like(paint))
        mask = _full(solid, (w, h))
        if not smoke.any():
            return Sky(mask, None, None, False)
        smoke_full = _full(smoke, (w, h))
        return Sky(mask | smoke_full, None, smoke_full, False)
    for paint in _window_patches(soft, lab):
        inside, off = _opening(paint), _off_gradient(lab, paint)
        clouds = _window_clouds(lab, paint, inside, off)
        if not clouds.any() and (has_water(words) or not has_word(words.lower(), OPENING_WORDS)):
            continue
        smoke = _find_smoke(lab, paint, inside, off, clouds)
        mask = _solid(_morph(paint | clouds | smoke, cv2.MORPH_CLOSE, 5))
        soft_clouds = cv2.resize(cv2.dilate(clouds, _ones(7)).astype(np.float32), (w, h))
        soft_clouds = np.clip(cv2.GaussianBlur(soft_clouds, (0, 0), 1.5), 0, 1)
        full = _full(mask, (w, h))
        return Sky(
            full,
            np.asarray(soft_clouds * (full > 0), np.float32) if clouds.any() else None,
            _full(smoke, (w, h)) if smoke.any() else None,
            True,
        )
    return None
