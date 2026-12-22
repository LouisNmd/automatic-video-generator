"""Marks computed from the drawings (#179): the ground point and size of a cut-out, the ears and tail of an animal.

Nothing here is typed by hand. Every mark carries a confidence (0 to 1); under ``CONFIDENCE_THRESHOLD`` the app
asks for a click (#181) and a clicked mark is never recomputed over (``merge``). Constants come from the prototype,
validated by the user.

Conventions: x over the width, y over the height of the drawing (0 to 1); lengths over the height.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from .analysis import Image, alpha_mask, bbox
from .models import CONFIDENCE_THRESHOLD, Mark, Marks

__all__ = [
    "animal_marks",
    "light_marks",
    "merge",
    "standing_marks",
]


def _point(x: float, y: float, shape: tuple[int, ...], confidence: float) -> Mark:
    h, w = shape[:2]
    return Mark(
        x=round(float(np.clip(x / w, 0, 1)), 5),
        y=round(float(np.clip(y / h, 0, 1)), 5),
        confidence=round(float(np.clip(confidence, 0, 1)), 3),
    )


def _clip(value: float) -> float:
    return float(np.clip(value, 0.0, 1.0))


def light_marks(picture: Image) -> Marks:
    """Where the off-screen source of a lit object probably is (#310), with how much the picture says so.

    The brightest paint pulls a centroid away from the middle; that direction is prolonged to the edge of the frame.
    When it does not lean anywhere, the light is supposed on the left and the mark asks for a click.
    """
    size = (270, 480)
    gray = cv2.cvtColor(cv2.resize(picture, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    weight = (cv2.GaussianBlur(gray, (0, 0), 9).astype(np.float32) / 255.0) ** 4
    total = float(weight.sum())
    x, y, confidence = 0.0, 0.25, 0.0
    if total > 0:
        ys, xs = np.mgrid[0 : size[1], 0 : size[0]]
        dx = float((weight * xs).sum()) / total / size[0] - 0.5
        dy = float((weight * ys).sum()) / total / size[1] - 0.5
        reach = max(abs(dx), abs(dy))
        if reach >= 0.02:
            x, y, confidence = 0.5 + 0.5 * dx / reach, 0.5 + 0.5 * dy / reach, 0.8
    mark = Mark(x=round(x, 5), y=round(y, 5), confidence=confidence)
    return Marks(points={"light": mark}, confidence=confidence)


def standing_marks(layer: Image) -> Marks:
    """Ground point and size of a drawing cut out alone (standing character, row of people)."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    shape = layer.shape
    return Marks(
        points={
            "ground": _point((left + right) / 2, bottom - 1, shape, 1.0),
            "top": _point((left + right) / 2, top, shape, 1.0),
        },
        values={"height": round((bottom - top) / shape[0], 5), "width": round((right - left) / shape[0], 5)},
    )


def _peaks(layer: Image) -> tuple[list[tuple[int, float, float]], tuple[int, int]]:
    """Upward points of the silhouette (ears), by prominence."""
    alpha = alpha_mask(layer)
    xs = np.where(alpha.any(0))[0]
    x0, x1 = int(xs.min()), int(xs.max())
    top = np.where(alpha.any(0), alpha.argmax(0), alpha.shape[0]).astype(np.float32)
    top = cv2.GaussianBlur(top[None], (9, 1), 2)[0]
    width = x1 - x0
    out: list[tuple[int, float, float]] = []
    for x in range(x0 + 3, x1 - 3):
        if top[x] != top[max(x0, x - 8) : x + 9].min():
            continue
        a = float(top[x])
        left = right = a
        i = x
        while i > x0 and top[i - 1] >= a - 1:
            i -= 1
            left = max(left, float(top[i]))
        i = x
        while i < x1 and top[i + 1] >= a - 1:
            i += 1
            right = max(right, float(top[i]))
        prominence = min(left, right) - a
        if out and x - out[-1][0] < 0.03 * width:
            if prominence > out[-1][2]:
                out[-1] = (x, a, prominence)
            continue
        out.append((x, a, prominence))
    return sorted(out, key=lambda q: -q[2]), (x0, x1)


def _ears(layer: Image) -> tuple[tuple[tuple[int, float, float], tuple[int, float, float]] | None, float]:
    """The two most marked points of the silhouette that look like ears, with a confidence."""
    peaks, (x0, x1) = _peaks(layer)
    peaks = peaks[:6]
    width = x1 - x0
    best: tuple[float, tuple[int, float, float], tuple[int, float, float]] | None = None
    for i in range(len(peaks)):
        for j in range(i + 1, len(peaks)):
            a, b = sorted((peaks[i], peaks[j]))
            d = b[0] - a[0]
            if d < 0.1 * width or abs(a[1] - b[1]) > 0.35 * d:
                continue
            score = min(a[2], b[2]) / d
            if best is None or score > best[0]:
                best = (score, a, b)
    if best is None:
        return None, 0.0
    return (best[1], best[2]), _clip(best[0] / 0.3)


def animal_marks(layer: Image, profile: bool) -> Marks:
    """Ears, head and neck of an animal (in profile) or of a bust seen from the front, from the ears alone.

    In profile the tail is also looked for: a small bump on the side opposite to the head.
    """
    marks = standing_marks(layer)
    shape = layer.shape
    found, confidence = _ears(layer)
    if found is None:
        marks.confidence = 0.0
        marks.flags["ears"] = False
        return marks
    marks.flags["ears"] = True
    (xa, ya, _), (xb, yb, _) = found
    d = xb - xa
    cx, cy = (xa + xb) / 2, (ya + yb) / 2 + 0.66 * d
    marks.points["ear_left"] = _point(xa, ya, shape, confidence)
    marks.points["ear_right"] = _point(xb, yb, shape, confidence)
    marks.values["ear_distance"] = round(d / shape[0], 5)
    if not profile:
        marks.points["head"] = _point(cx, cy, shape, confidence)
        marks.points["neck"] = _point(cx, (ya + yb) / 2 + 1.22 * d, shape, confidence)
        marks.values["head_radius"] = round(0.86 * d / shape[0], 5)
        marks.confidence = round(confidence, 3)
        return marks
    alpha = alpha_mask(layer).astype(np.uint8)
    xs = np.where(alpha.any(0))[0]
    side = 1 if cx > (xs.min() + xs.max()) / 2 else -1
    marks.flags["facing_right"] = side > 0
    marks.points["head"] = _point(cx + 0.10 * d * side, cy + 0.11 * d, shape, confidence)
    marks.points["neck"] = _point(cx, (ya + yb) / 2 + 1.22 * d, shape, confidence)
    marks.values["head_radius"] = round(0.86 * d / shape[0], 5)
    k = int(0.42 * d) | 1
    big = int(1.25 * d) | 1
    rest0 = alpha - cv2.morphologyEx(alpha, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (big, big)))
    rest = cv2.morphologyEx(rest0, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    count, _, stats, centroids = cv2.connectedComponentsWithStats(rest)
    ys = np.where(alpha.any(1))[0]
    tail: tuple[float, float] | None = None
    best_area = 0
    for i in range(1, count):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if (
            area < 0.02 * d * d
            or (centroids[i][0] - cx) * side > -1.2 * d
            or centroids[i][1] > ys.min() + 0.6 * (ys.max() - ys.min())
        ):
            continue
        if area > best_area:
            best_area, tail = area, (float(centroids[i][0]), float(centroids[i][1]))
    del k
    marks.flags["tail"] = tail is not None
    if tail is not None:
        marks.points["tail"] = _point(*tail, shape, confidence)
        marks.values["tail_radius"] = round(math.sqrt(best_area / math.pi) / shape[0], 5)
    marks.confidence = round(confidence, 3)
    return marks


def merge(fresh: Marks, previous: Marks | None) -> Marks:
    """Keep every clicked mark of ``previous``: a mark the user clicked is never recomputed over."""
    if previous is None:
        return fresh
    for name, mark in previous.points.items():
        if mark.source == "click":
            fresh.points[name] = mark
    if fresh.points:
        fresh.confidence = round(min(m.confidence if m.source == "computed" else 1.0 for m in fresh.points.values()), 3)
    return fresh


assert CONFIDENCE_THRESHOLD == 0.40  # the threshold of the ticket; the app (#181) reads it from ``models``
