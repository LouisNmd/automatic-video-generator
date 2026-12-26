"""Cutting an object out of a drawing, from its box (thousandths of the image).

Accepted only when it is **stable** (three GrabCut runs started from three slightly different rectangles give the
same shape), follows the ink lines and is never cut by its rectangle. Else the caller shows the object in a round
magnifier: in doubt, nothing is cut.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from .arrays import Image

#: How much each rectangle is enlarged on each side; the middle one gives the mask.
_GROWTHS = (0.05, 0.11, 0.17)
#: The crop is reduced to this longest side before GrabCut.
_WORKING_SIDE = 380
_SMALLEST_SIDE = 12


@dataclass(frozen=True)
class Cutout:
    #: Where the object is, 0 to 255, over a window of the drawing.
    mask: Image
    #: Top left corner of that window.
    origin: tuple[int, int]


def _grab(crop: Image, rect: Sequence[int]) -> Image:
    """The biggest shape GrabCut finds in ``rect``, filled, as 0 and 1."""
    marks = np.zeros(crop.shape[:2], np.uint8)
    background, foreground = np.zeros((1, 65)), np.zeros((1, 65))
    cv2.setRNGSeed(1)
    cv2.grabCut(crop, marks, (rect[0], rect[1], rect[2], rect[3]), background, foreground, 6, cv2.GC_INIT_WITH_RECT)
    kept = ((marks == 1) | (marks == 3)).astype(np.uint8)
    brush = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    cleaned = cv2.morphologyEx(cv2.morphologyEx(kept, cv2.MORPH_OPEN, brush), cv2.MORPH_CLOSE, brush)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cleaned)
    if count < 2:
        return np.zeros(crop.shape[:2], np.uint8)
    biggest = (labels == 1 + int(np.argmax(stats[1:, 4]))).astype(np.uint8)
    contours = cv2.findContours(biggest, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    return np.asarray(cv2.drawContours(np.zeros_like(biggest), contours, -1, (1,), -1), dtype=np.uint8)


def _overlap(first: Image, second: Image) -> float:
    return int((first & second).sum()) / max(1, int((first | second).sum()))


def _is_safe(crop: Image, shapes: list[Image], rect: Sequence[int]) -> bool:
    """Stable, not touching its rectangle, on ink lines, of a believable size and with a clean outline."""
    stable = min(_overlap(shapes[0], shapes[1]), _overlap(shapes[1], shapes[2]), _overlap(shapes[0], shapes[2]))
    shape = shapes[1]
    x, y, width, height = rect
    edge = np.asarray(cv2.morphologyEx(shape, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)), dtype=np.uint8)
    frame = np.zeros_like(shape)
    cv2.rectangle(frame, (x, y), (x + width, y + height), (1,), 5)
    touching = (edge & frame).sum() / max(1, int(edge.sum()))
    grey = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    around = cv2.GaussianBlur(grey, (0, 0), 9).astype(np.float32)
    lines = ((grey < 0.62 * around) | (grey < 38)).astype(np.uint8)
    inked = np.asarray(cv2.dilate(lines, np.ones((5, 5), np.uint8)), dtype=np.uint8)
    on_ink = (inked & edge).sum() / max(1, int(edge.sum()))
    area = shape.sum() / (width * height)
    bounds = cv2.boundingRect(shape) if shape.any() else (0, 0, 0, 0)
    covered = min(bounds[2] / width, bounds[3] / height)
    contours = cv2.findContours(shape, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    if not contours:
        return False
    outline = max(contours, key=cv2.contourArea)
    around_it = cv2.arcLength(outline, True)
    smoothed = cv2.arcLength(cv2.approxPolyDP(outline, 0.006 * around_it, True), True)
    roughness = around_it / max(1, smoothed)
    return bool(
        stable > 0.93 and touching < 0.02 and on_ink > 0.62 and 0.18 < area < 0.92 and covered > 0.66
        and roughness < 1.12
    )  # fmt: skip


def cut_out(drawing: Image, box: Sequence[float]) -> Cutout | None:
    """The object of ``box`` cut out of ``drawing``, or None when that would not be safe."""
    height, width = drawing.shape[:2]
    x0, y0, x1, y1 = np.array(box, float) * [width / 1000, height / 1000, width / 1000, height / 1000]
    wide, tall = x1 - x0, y1 - y0
    pad = 0.35 * max(wide, tall) + 20
    left, top = int(max(0, x0 - pad)), int(max(0, y0 - pad))
    right, bottom = int(min(width, x1 + pad)), int(min(height, y1 + pad))
    window = drawing[top:bottom, left:right]
    ratio = min(1.0, _WORKING_SIDE / max(window.shape[:2]))
    if ratio < 1:
        crop = np.asarray(cv2.resize(window, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA), dtype=np.uint8)
    else:
        crop = window.copy()
    crop_height, crop_width = crop.shape[:2]
    shapes: list[Image] = []
    rects: list[list[int]] = []
    for growth in _GROWTHS:
        corners = [
            (x0 - growth * wide - left) * ratio,
            (y0 - growth * tall - top) * ratio,
            (x1 + growth * wide - left) * ratio,
            (y1 + growth * tall - top) * ratio,
        ]
        first_x, first_y = int(max(1, corners[0])), int(max(1, corners[1]))
        last_x, last_y = int(min(crop_width - 2, corners[2])), int(min(crop_height - 2, corners[3]))
        rect = [first_x, first_y, last_x - first_x, last_y - first_y]
        if min(rect[2:]) < _SMALLEST_SIDE:
            return None
        shapes.append(_grab(crop, rect))
        rects.append(rect)
    if not _is_safe(crop, shapes, rects[1]):
        return None
    mask = cv2.resize(shapes[1] * 255, (window.shape[1], window.shape[0]), interpolation=cv2.INTER_CUBIC)
    mask = cv2.GaussianBlur(mask, (0, 0), max(1.2, 0.9 / ratio))
    hardened = np.clip((mask.astype(np.float32) - 85) * 255 / 85, 0, 255).astype(np.uint8)
    return Cutout(hardened, (left, top))
