"""The smoke drawn above an oil lamp (#473): followed from the glass, lifted off the decor, then drawn waving.

Not the smoke of a sky (:mod:`.drawn_smoke`): here it is see-through and passes in front of furniture, so painting a
flat colour behind it would erase the room. It is only looked for above the flame of a lamp. The paint it adds is
followed upwards, its opacity estimated and taken out of each pixel, and the room that shows through is kept.
**In doubt, nothing**: a still smoke is better than a damaged decor. Values are pixels of a 1080-wide picture, scaled
to the picture; nothing is random.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from loguru import logger
from numpy.typing import NDArray

from .candles import Flame
from .layer import Image

__all__ = ["LampSmoke", "find_lamp_smoke"]

TWO_PI = 2 * math.pi
#: The paint of the smoke (BGR), and the ink of a line (grey level).
SMOKE_PAINT, INK = (158, 167, 170), 70
#: Added brightness under which a row shows no smoke, and the least a column must rise to be one.
FAINT, SHORTEST = 10.0, 110
#: A pale run wider than this is a thing (a bottle, a book, a column), not a thread of smoke.
WIDEST = 75
#: A thread that does not wind by at least this much is a straight pale edge or a ray.
WINDING = 14
#: How far the rebuilt decor may stray from what surrounds it before the movement is halved, or given up.
ROUGH, TOO_ROUGH = 14.0, 26.0

Plane = NDArray[np.float32]


class LampSmoke:
    """One found smoke: :meth:`clean` takes it out of the picture, :meth:`draw` puts it back in motion."""

    def __init__(self, box: tuple[int, int, int, int], alpha: Plane, decor: Plane, paint: Plane, rise: int, s: float):
        self.box, self.alpha, self.decor, self.paint = box, alpha, decor, paint
        self.scale, self.amount = s, 1.0
        rows, cols = alpha.shape
        yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
        self.x, self.y = xx, yy
        #: 0 at the glass, 1 where the smoke thins out.
        self.height = np.asarray(np.clip((rows - yy) / max(1, rise), 0, 1.1), np.float32)

    def clean(self, frame: Image) -> None:
        """Put the decor without its smoke in ``frame`` (BGR), only where there was some."""
        a, b, c, d = self.box
        np.copyto(frame[a:b, c:d, :3], self.decor, where=(self.alpha > 0)[..., None], casting="unsafe")

    def draw(self, frame: Image, t: float) -> None:
        """Draw the smoke of instant ``t``: it waves more as it rises, its foot stays on the glass."""
        a, b, c, d = self.box
        u, s = self.height, self.scale * self.amount
        dx = 9 * u**1.1 * np.sin(TWO_PI * (0.42 * t - 1.1 * u)) + 3.5 * u * np.sin(TWO_PI * (0.75 * t - 2.1 * u) + 1)
        mx = np.asarray(self.x - dx * s, np.float32)
        puff = 1 + 0.16 * np.sin(TWO_PI * (3.0 * u - 0.55 * t)) * np.clip(u * 3, 0, 1)
        alpha = np.clip(cv2.remap(self.alpha, mx, self.y, cv2.INTER_LINEAR) * puff, 0, 0.9)[..., None]
        paint = cv2.remap(self.paint, mx, self.y, cv2.INTER_LINEAR)
        region = frame[a:b, c:d, :3]
        mixed = region * (1 - alpha) + paint * alpha
        np.copyto(region, np.rint(np.clip(mixed, 0, 255)), where=alpha > 0.004, casting="unsafe")


def _mouth(gray: Image, flame: Flame, centre: int, s: float) -> int | None:
    """The top of the glass above ``flame``: the first ink line across, then the paper above it."""
    half = max(3, round(10 * s))
    seen = False
    for y in range(flame.y - flame.h, max(0, flame.y - 12 * flame.h), -1):
        across = float((gray[y, centre - half : centre + half + 1] < INK).mean()) > 0.8
        if across:
            seen = True
        elif seen:
            return y
    return None


def _follow(gain: Plane, seed: int, spread: int, step: int) -> NDArray[np.int64]:
    """The column of each row that, from the bottom near ``seed``, gathers the most added light without jumping."""
    rows, cols = gain.shape
    cost = np.full((rows, cols), -1e9, np.float32)
    back = np.zeros((rows, cols), np.int64)
    low, high = max(0, seed - spread), seed + spread + 1
    cost[rows - 1, low:high] = gain[rows - 1, low:high]
    columns = np.arange(cols)
    for y in range(rows - 2, -1, -1):
        best = np.full(cols, -1e9, np.float32)
        for d in range(-step, step + 1):
            moved = np.roll(cost[y + 1], d)
            if d > 0:
                moved[:d] = -1e9
            elif d < 0:
                moved[d:] = -1e9
            moved = moved - abs(d) * 0.6
            better = moved > best
            best[better] = moved[better]
            back[y][better] = columns[better] - d
        cost[y] = best + gain[y]
    path = np.zeros(rows, np.int64)
    path[0] = int(cost[0].argmax())
    for y in range(1, rows):
        path[y] = back[y - 1][path[y - 1]]
    return path


def _thread(gray: Image, gain: Plane, path: NDArray[np.int64], smooth: Plane, s: float) -> int | None:
    """The row where the smoke thins out, or None when the path is no thread of smoke."""
    rows, cols = gain.shape
    near, reach = max(1, round(9 * s)), max(2, round(WIDEST * s))
    strong = np.array([gain[y, max(0, path[y] - near) : path[y] + near + 1].max() >= FAINT for y in range(rows)])
    stop, gap = 0, 0
    for y in range(rows - 1, -1, -1):  # upwards from the glass, until it has been gone for a while
        gap = 0 if strong[y] else gap + 1
        if gap > 25 * s:
            stop = y + gap
            break
    if rows - stop < SHORTEST * s or strong[stop:].mean() < 0.8:
        return None
    widths, inked = [], 0
    for y in range(stop, rows):
        x = int(path[y])
        line = gain[y] >= FAINT
        left, right = x, x
        while left > 0 and line[left - 1] and x - left < reach:
            left -= 1
        while right < cols - 1 and line[right + 1] and right - x < reach:
            right += 1
        widths.append(right - left + 1)
        edge = max(2, round(6 * s))
        inked += bool(
            (gray[y, max(0, left - edge) : left + 1] < 60).any() and (gray[y, right : right + edge + 1] < 60).any()
        )
    # A thing drawn (a bottle, a book, a column) is wide or has its ink on both sides.
    if float(np.percentile(widths, 80)) > reach or inked > 0.4 * len(widths):
        return None
    along, kept = np.arange(stop, rows), smooth[stop:]
    bend = kept - np.polyval(np.polyfit(along, kept, 1), along)
    end = len(bend) // 10  # the two ends of a path are where it strays
    return stop if float(np.ptp(bend[end : len(bend) - end])) >= WINDING * s else None


def find_lamp_smoke(picture: Image, flame: Flame, strength: float = 1.0, keep: Image | None = None) -> LampSmoke | None:
    """The smoke above the lamp of ``flame``, ready to be played, or None when nothing is sure.

    ``keep``: the protected zones, where no smoke is taken nor drawn.
    """
    width = picture.shape[1]
    s = width / 1080
    bgr = picture[..., :3]
    whole = np.asarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), np.uint8)
    centre = flame.x + flame.w // 2
    top = _mouth(whole, flame, centre, s)
    if top is None:
        return None
    a, b = max(0, top - round(420 * s)), top
    c, d = max(0, centre - round(140 * s)), min(width, centre + round(160 * s))
    if b - a < SHORTEST * s:
        return None
    colour, gray = bgr[a:b, c:d], whole[a:b, c:d]
    pale = colour.min(2)
    around = cv2.medianBlur(pale, round(91 * s) | 1).astype(np.float32)
    raised = np.clip(pale.astype(np.float32) - around, 0, 255).astype(np.uint8)
    gain = cv2.GaussianBlur(cv2.medianBlur(raised, round(9 * s) | 1).astype(np.float32), (0, 0), 4 * s)
    # Smoke has little colour.
    spread = colour.max(2).astype(np.float32) - pale
    gain = np.asarray(gain * np.clip((55 - spread) / 30, 0, 1), np.float32)
    path = _follow(gain, centre - c, round(14 * s), max(1, round(3 * s)))
    window = np.hanning(round(25 * s) | 1)
    padded = np.pad(path.astype(np.float32), len(window) // 2, "edge")
    smooth = np.asarray(np.convolve(padded, window / window.sum(), "valid"), np.float32)
    stop = _thread(gray, gain, path, smooth, s)
    if stop is None:
        return None

    rows, cols = gain.shape
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    off = np.abs(xx - smooth[:, None])
    near = np.clip((52 * s - off) / (12 * s), 0, 1)
    fade = np.clip((yy - stop) / (70 * s), 0, 1)
    # The colour of what is behind, without the column of the smoke.
    column = (off < 34 * s).astype(np.uint8) * 255
    behind = cv2.inpaint(colour, column, 5, cv2.INPAINT_TELEA).astype(np.float32)
    paint_of = np.array(SMOKE_PAINT, np.float32)
    now = colour.astype(np.float32)
    share = ((now - behind) * (paint_of - behind)).sum(2) / (((paint_of - behind) ** 2).sum(2) + 1)
    share8 = cv2.medianBlur((np.clip(share, 0, 1) * 255).astype(np.uint8), round(13 * s) | 1)
    alpha = cv2.GaussianBlur(share8.astype(np.float32) / 255, (0, 0), 2.2 * s) * near * fade
    alpha = np.clip(alpha - 0.03, 0, 0.85) * np.clip((rows - 9 * s - yy) / (6 * s), 0, 1)
    if keep is not None:
        alpha = alpha * (keep[a:b, c:d] == 0)
    alpha = np.asarray(alpha, np.float32)
    lifted = np.clip((now - alpha[..., None] * paint_of) / (1 - alpha[..., None]), 0, 255)

    # The decor without its smoke: what was lifted off, its wide tones taken from the clean decor around.
    def blur(x: Plane, sigma: float) -> Plane:
        return np.asarray(cv2.GaussianBlur(x, (0, 0), sigma * s), np.float32)

    def light(x: Plane) -> Plane:
        return np.asarray(x @ np.array((0.114, 0.587, 0.299), np.float32), np.float32)

    taken, kept_behind = light(np.asarray(lifted, np.float32)), light(behind)
    weight = np.asarray((column == 0) + 0.0001, np.float32)
    low = blur(np.asarray(now * weight[..., None], np.float32), 14) / blur(weight, 14)[..., None]
    tone = light(low)
    lines = taken - blur(taken, 7)
    lines[lines > 0] *= 0.25  # mostly the ink is kept
    tint = low / np.maximum(tone, 1)[..., None]
    clean = np.clip(np.maximum(tone * 0.5 + kept_behind * 0.5 + lines, 2)[..., None] * tint, 0, 255)
    mix = np.clip(alpha / 0.12, 0, 1)[..., None]
    decor = np.asarray(lifted * (1 - mix) + clean * mix, np.float32)
    covered = alpha > 0.12
    if not covered.any():
        return None
    rough = float(np.abs(blur(light(decor), 7) - blur(kept_behind, 7))[covered].mean())
    logger.debug("Fumée de lampe : écart du décor reconstruit {:.1f}", rough)
    if rough > TOO_ROUGH:
        return None
    paint = np.where(
        alpha[..., None] > 0.01, (now - (1 - alpha[..., None]) * decor) / np.maximum(alpha[..., None], 0.05), paint_of
    )
    paint = blur(np.asarray(np.clip(paint, 90, 215), np.float32), 3)
    smoke = LampSmoke((a, b, c, d), alpha, decor, paint, rows - stop, s)
    smoke.amount = strength * (0.5 if rough > ROUGH else 1.0)
    return smoke
