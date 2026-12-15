"""Marks computed from the drawings (#179): where the hip, the knee, the eyes, the object and its target are.

Nothing here is typed by hand. Every mark carries a confidence (0 to 1); under ``CONFIDENCE_THRESHOLD`` the app
asks for a click (#181) and a clicked mark is never recomputed over (``merge``). Formulas and constants come from
the prototype (``auto.py``, ``seg.py``, ``arms.py``, ``marks.py``, ``t5.py``), validated by the user on three
walkers and confirmed without retouching on two others.

Not done here, on purpose: the separation of the legs and the garment along the ink lines and the cutting of the
arms produce **masks**, not points, and only serve the render: they stay with the render engine (#180), which
reads the points below (``hip``, ``crotch``, ``hand_near``…). ``flags["free_hands"]`` tells whether the arms swing.

Conventions: x over the width, y over the height of the drawing (0 to 1); lengths over the height; a walker is
drawn facing LEFT (the render mirrors it to make it walk to the right).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from .analysis import Image, Mask, alpha_mask, bbox, components, difference, largest, runs
from .checks import matte_of, thumb_mask
from .models import CONFIDENCE_THRESHOLD, Mark, Marks

__all__ = [
    "WalkerRig",
    "animal_marks",
    "face_marks",
    "gesture_marks",
    "merge",
    "standing_marks",
    "walker_marks",
    "walker_rig",
]

# Proportions of a walker (share of its height), from the prototype.
HIP_ABOVE_GROUND = 0.434
HIP_ABOVE_CROTCH = 0.149
ANKLE_ABOVE_GROUND = 0.098
KNEE_DEPTH = 0.36  # share of the hip-ground distance
KNEE_BEHIND = 0.028  # of the height, behind the front edge of the leg
STEP_RANGE = (0.74, 0.91)  # of the leg length
MIN_GAP_DEPTH = 0.22  # the empty space between the legs is at least this share of the height tall
ACCESSORY_AREA = 0.0018  # of the height squared


@dataclass(frozen=True)
class WalkerRig:
    """The walker's geometry in pixels, before it is turned into relative marks."""

    crotch: tuple[float, float]
    hip: tuple[float, float]
    ground: int
    top: int
    height: int
    gap_depth: float
    gap_width: float
    front: Mask


def _point(x: float, y: float, shape: tuple[int, ...], confidence: float) -> Mark:
    h, w = shape[:2]
    return Mark(
        x=round(float(np.clip(x / w, 0, 1)), 5),
        y=round(float(np.clip(y / h, 0, 1)), 5),
        confidence=round(float(np.clip(confidence, 0, 1)), 3),
    )


def _clip(value: float) -> float:
    return float(np.clip(value, 0.0, 1.0))


def walker_rig(layer: Image) -> WalkerRig | None:
    """The crotch of a walker drawn in profile: the highest point of the empty space that opens downwards between
    the two legs. None when the legs cannot be told apart (long dress, legs together): paper cut-out."""
    alpha = alpha_mask(layer)
    if not alpha.any():
        return None
    left, top, right, bottom = bbox(alpha)
    height = bottom - 1 - top
    if height < 1.4 * (right - left):
        return None
    ground = bottom - 1
    best: tuple[int, float, int] | None = None
    widest = 0  # the stride opening: the apex of the inverted V is always narrow, the feet are not
    for y in range(ground - int(0.10 * height), top + int(0.35 * height), -1):
        found = [r for r in runs(alpha[y]) if r[1] - r[0] > 0.03 * height]
        if len(found) < 2:
            break
        gap, a, b = max((b0 - a1, a1, b0) for (_, a1), (b0, _) in itertools.pairwise(found))
        widest = max(widest, gap)
        best = (y, (a + b) / 2, gap)
    if best is None or (ground - best[0]) / height < MIN_GAP_DEPTH:
        return None
    cy, cx, _ = best
    gap = widest
    hip = (cx, (cy - HIP_ABOVE_CROTCH * height + ground - HIP_ABOVE_GROUND * height) / 2)
    below = np.zeros_like(alpha)
    below[cy + 2 :] = alpha[cy + 2 :]
    front = below.copy()
    front[:, round(cx) :] = False
    return WalkerRig((float(cx), float(cy)), hip, ground, top, height, (ground - cy) / height, gap / height, front)


def _hands(layer: Image, rig: WalkerRig, accessory: bool) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Two free hands, of the colour of the face, at hip height; otherwise the arms stay fixed."""
    if accessory:
        return None
    bgr = layer[..., :3]
    alpha = alpha_mask(layer)
    ycc = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    skin = (
        (ycc[..., 1] > 140)
        & (ycc[..., 1] < 180)
        & (ycc[..., 2] > 95)
        & (ycc[..., 2] < 128)
        & (ycc[..., 0] > 70)
        & (layer[..., 3] > 200)
    ).astype(np.uint8)
    skin = np.asarray(
        cv2.morphologyEx(
            cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)),
            cv2.MORPH_CLOSE,
            np.ones((11, 11), np.uint8),
        ),
        dtype=np.uint8,
    )
    ht = rig.height
    face = skin.copy()
    face[int(rig.top + 0.24 * ht) :] = 0
    if int(face.sum()) < 50:
        return None
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    face_color = np.median(lab[face > 0], 0)
    close = np.linalg.norm((cv2.GaussianBlur(lab, (0, 0), 3) - face_color) * np.array([0.6, 1, 1]), axis=2) < 19
    skin = np.asarray(
        cv2.morphologyEx((skin.astype(bool) & close).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8)),
        dtype=np.uint8,
    )
    count, _, stats, centroids = cv2.connectedComponentsWithStats(skin)
    found = []
    for i in range(1, count):
        w_, h_, area = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT], stats[i, cv2.CC_STAT_AREA]
        cy = centroids[i][1]
        if (
            area > 0.0008 * ht * ht
            and rig.top + 0.45 * ht < cy < rig.top + 0.72 * ht
            and h_ < 0.16 * ht
            and w_ < 0.12 * ht
        ):
            found.append((int(area), (float(centroids[i][0]), float(cy))))
    found = sorted(found, key=lambda q: -q[0])[:2]
    found.sort(key=lambda q: q[1][0])
    del alpha
    if len(found) < 2 or not (found[0][1][0] < rig.hip[0] - 0.04 * ht and found[1][1][0] > rig.hip[0] + 0.04 * ht):
        return None
    return found[0][1], found[1][1]


def _accessory(alpha: Mask, rig: WalkerRig) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """A thin element that touches the ground in front of the leg (a cane): its tip and its top."""
    parts = components(rig.front)
    if len(parts) < 2:
        return None
    ground, ht = rig.ground, rig.height
    for part, area in parts[1:]:
        ys, xs = np.where(part)
        if area <= ACCESSORY_AREA * ht * ht or ys.max() < ground - 0.06 * ht:
            continue
        cy = int(rig.crotch[1])
        widths = [r[1] - r[0] for y in range(cy + 6, min(cy + 80, part.shape[0])) for r in runs(part[y])]
        if not widths:
            continue
        median = float(np.median(widths))
        tip = (float(xs[ys > ys.max() - 8].mean()), float(ys.max()))
        y = cy + 2
        x = (
            float(np.mean(np.where(part[min(cy + 4, part.shape[0] - 1)])[0]))
            if part[min(cy + 4, part.shape[0] - 1)].any()
            else tip[0]
        )
        while y > 0:
            near = [r for r in runs(alpha[y]) if r[0] - 3 <= x <= r[1] + 3]
            if not near or near[0][1] - near[0][0] > 1.7 * median + 4:
                break
            x = (near[0][0] + near[0][1]) / 2
            y -= 1
        return tip, (x, float(y))
    return None


def walker_marks(layer: Image) -> Marks:
    """Marks of a walker (premultiplied BGRA, facing left); ``flags["paper_cutout"]`` when the legs are not separable.

    The confidence of a walker is new in this ticket (the prototype had none): it is the smaller of the depth and
    the width of the empty space between the legs, each brought to 0..1 (0.22 of the height deep and 0.04 wide is
    the least that was ever seen on a drawing the user judged good). Not yet checked against a refused drawing.
    """
    alpha = alpha_mask(layer)
    left, top, right, bottom = bbox(alpha)
    shape = layer.shape
    marks = Marks(
        points={"ground": _point((left + right) / 2, bottom - 1, shape, 1.0)},
        values={"height": round((bottom - top) / shape[0], 5), "width": round((right - left) / shape[0], 5)},
    )
    rig = walker_rig(layer)
    if rig is None:
        marks.flags["paper_cutout"] = True
        marks.confidence = 0.0
        return marks
    ht = rig.height
    cx, cy = rig.crotch
    hx, hy = rig.hip
    confidence = min(_clip((rig.gap_depth - MIN_GAP_DEPTH) / 0.10 + 0.5), _clip(rig.gap_width / (0.04 * 1.0)))
    marks.points["crotch"] = _point(cx, cy, shape, confidence)
    marks.points["hip"] = _point(hx, hy, shape, confidence)
    # Ankle: 9.8 % of the height above the ground, in the middle of the front leg.
    row = round(rig.ground - ANKLE_ABOVE_GROUND * ht)
    leg_runs = [r for r in runs(rig.front[row]) if r[1] - r[0] > 0.02 * ht]
    ankle_conf = confidence if leg_runs else 0.0
    ax = (leg_runs[0][0] + leg_runs[0][1]) / 2 if leg_runs else cx
    marks.points["ankle"] = _point(ax, row, shape, ankle_conf)
    # Knee: 36 % of the way from the hip to the ground, a little behind the front edge of the leg.
    ky = hy + KNEE_DEPTH * (rig.ground - hy)
    foot_rows = np.where(rig.front[int(rig.ground - 0.10 * ht) : rig.ground + 1].any(1))[0]
    foot_x = np.where(rig.front[int(rig.ground - 0.10 * ht) : rig.ground + 1])[1]
    foot_left = float(foot_x.min()) if foot_x.size else cx
    del foot_rows
    edges = []
    for y in range(int(ky) - 12, int(ky) + 13):
        found = [r for r in runs(alpha[y]) if r[1] - r[0] > 0.06 * ht and r[1] > foot_left and r[0] < cx]
        if found:
            edges.append(min(found, key=lambda r: abs(r[0] - (hx + ax) / 2))[0])
    knee_conf = confidence if len(edges) >= 5 else min(confidence, 0.3)
    kx = (float(np.median(edges)) + KNEE_BEHIND * ht) if edges else (hx + ax) / 2
    marks.points["knee"] = _point(kx, ky, shape, knee_conf)
    # Step length, toe to toe, kept between 74 and 91 % of the leg.
    rear = np.zeros_like(alpha)
    rear[int(cy) + 2 :, round(cx) :] = alpha[int(cy) + 2 :, round(cx) :]
    ry, rx = np.where(rear)
    rear_toe = float(rx[ry > rig.ground - 0.06 * ht].min()) if rx.size else foot_left
    leg_length = math.hypot(hx - kx, hy - ky) + math.hypot(kx - ax, ky - row)
    raw = rear_toe - foot_left
    marks.values["leg"] = round(leg_length / shape[0], 5)
    marks.values["step"] = round(
        float(np.clip(raw, STEP_RANGE[0] * leg_length, STEP_RANGE[1] * leg_length)) / shape[0], 5
    )
    inside = 0.55 * leg_length <= raw <= 1.05 * leg_length
    # Accessory (a cane) and free hands.
    accessory = _accessory(alpha, rig)
    marks.flags["accessory"] = accessory is not None
    if accessory is not None:
        marks.points["accessory_tip"] = _point(*accessory[0], shape, 1.0)
        marks.points["accessory_top"] = _point(*accessory[1], shape, 1.0)
    hands = _hands(layer, rig, accessory is not None)
    marks.flags["free_hands"] = hands is not None
    if hands is not None:
        marks.points["hand_far"] = _point(*hands[0], shape, 0.8)
        marks.points["hand_near"] = _point(*hands[1], shape, 0.8)
    marks.confidence = round(min(m.confidence for m in marks.points.values()) * (1.0 if inside else 0.6), 3)
    return marks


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


def _eye_boxes(open_: Image, closed: Image) -> list[tuple[int, int, int, int]]:
    """The two eyes: the two biggest zones that differ between the open and the closed eyes."""
    diff = cv2.GaussianBlur(cv2.absdiff(open_, closed).max(2), (9, 9), 0)
    k = cv2.morphologyEx((diff > 25).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(k)
    best = sorted(range(1, count), key=lambda i: -int(stats[i, cv2.CC_STAT_AREA]))[:2]
    boxes = [tuple(int(v) for v in stats[i][:4]) for i in sorted(best, key=lambda i: int(stats[i, cv2.CC_STAT_LEFT]))]
    return [(b[0], b[1], b[2], b[3]) for b in boxes]


def face_marks(open_: Image, closed: Image, animal: bool = False) -> Marks:
    """Marks of a face drawn twice (eyes open, then closed): both eyes, and the neck two eye-distances below.

    ``open_`` and ``closed`` are the BGR drawings. For an animal the ears give the head and the neck.
    """
    shape = open_.shape
    layer = matte_of(open_)
    marks = animal_marks(layer, profile=False) if animal else standing_marks(layer)
    boxes = _eye_boxes(open_, closed)
    if len(boxes) < 2:
        marks.flags["eyes"] = False
        marks.confidence = 0.0
        return marks
    centers = [np.array([b[0] + b[2] / 2, b[1] + b[3] / 2]) for b in boxes]
    areas = [b[2] * b[3] for b in boxes]
    distance = float(np.hypot(*(centers[1] - centers[0])))
    level = abs(centers[0][1] - centers[1][1]) < 0.25 * distance
    confidence = _clip(min(areas) / max(areas)) * (1.0 if level else 0.5)
    mid = (centers[0] + centers[1]) / 2
    marks.flags["eyes"] = True
    marks.points["eye_left"] = _point(centers[0][0], centers[0][1], shape, confidence)
    marks.points["eye_right"] = _point(centers[1][0], centers[1][1], shape, confidence)
    marks.values["eye_distance"] = round(distance / shape[0], 5)
    if not animal:
        marks.points["neck"] = _point(mid[0], mid[1] + 2.0 * distance, shape, confidence)
    marks.confidence = round(min(m.confidence for m in marks.points.values() if m.source == "computed"), 3)
    return marks


def _hue_vector(hsv: Any) -> Any:
    return np.stack([np.cos(hsv[..., 0] * math.pi / 90), np.sin(hsv[..., 0] * math.pi / 90)], -1)


def _object_zone(empty: Image, placed: Image) -> tuple[Mask, Mask, float]:
    """The object placed on its support: what changes between the two decors, minus the shadow it casts.

    A zone whose hue is closer to the support than to the object is a shadow. Returns the whole changed zone,
    the object alone, and a confidence (the share of the zone that is the object).
    """
    changed = largest(difference(empty, placed, 22))
    if not changed.any():
        return changed, changed, 0.0
    k = np.ones((7, 7), np.uint8)
    zone = (cv2.dilate(changed.astype(np.uint8), k) > 0) & np.asarray(
        cv2.GaussianBlur(cv2.absdiff(empty, placed).max(2), (3, 3), 0) > 16
    )
    zone = np.asarray(
        cv2.morphologyEx(zone.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0, dtype=np.bool_
    )
    hsv_a = cv2.cvtColor(cv2.GaussianBlur(empty, (3, 3), 0), cv2.COLOR_BGR2HSV).astype(np.int32)
    hsv_b = cv2.cvtColor(cv2.GaussianBlur(placed, (3, 3), 0), cv2.COLOR_BGR2HSV).astype(np.int32)
    vivid = zone & (hsv_b[..., 1] > 90) & (hsv_b[..., 2] > 110) & (hsv_a[..., 1] < 90)
    if int(vivid.sum()) < 20:
        return changed, largest(zone), 0.5
    target = np.median(_hue_vector(hsv_b)[vivid], 0)

    def angle(u: Any, v: Any) -> Any:
        return np.arccos(np.clip((u * v).sum(-1), -1, 1))

    shadow = (
        (hsv_a[..., 1] > 90)
        & (hsv_b[..., 1] > 60)
        & (angle(_hue_vector(hsv_b), _hue_vector(hsv_a)) < 0.65 * angle(_hue_vector(hsv_a), target))
    )
    outside = cv2.dilate((~zone).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    obj = zone & ~(shadow & outside)
    obj = np.asarray(
        cv2.morphologyEx(obj.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0, dtype=np.bool_
    )
    obj = largest(obj)
    return changed, obj, _clip(float(obj.sum()) / max(1, int(zone.sum())) * 1.2)


def _tilt(held: Mask, placed: Mask) -> tuple[float, float]:
    """Rotation (degrees) that best overlaps the held object and the placed one, and how well (0 to 1)."""

    def solid(mask: Mask) -> Mask:
        hull_pts = np.vstack(
            [
                c
                for c in cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
                if len(c) > 30
            ]
        )
        out = np.zeros(mask.shape, np.uint8)
        cv2.drawContours(out, [cv2.convexHull(hull_pts)], -1, 1, -1)
        return np.asarray(out, dtype=np.uint8)

    def normalise(z: Any) -> Any:
        ys, xs = np.where(z > 0)
        x0, x1, y1 = xs.min(), xs.max(), ys.max()
        s = 200 / max(1, x1 - x0)
        return np.asarray(
            cv2.warpAffine(z, np.array([[s, 0, 20 - x0 * s], [0, s, 280 - y1 * s]], np.float32), (240, 300))
        )

    try:
        a = cv2.copyMakeBorder(
            np.asarray(solid(held), dtype=np.uint8), 300, 300, 300, 300, cv2.BORDER_CONSTANT, value=0
        )
        b = normalise(solid(placed))
    except ValueError:
        return 0.0, 0.0
    ys, xs = np.where(a)
    center = (float(xs.mean()), float(ys.mean()))
    h, w = a.shape
    best = (0.0, 0.0)
    for r in np.arange(-45, 45.5, 0.5):
        q = normalise(cv2.warpAffine(a, cv2.getRotationMatrix2D(center, -float(r), 1), (w, h), flags=cv2.INTER_NEAREST))
        inter = float((q & b).sum() / max(1, (q | b).sum()))
        best = max(best, (inter, float(r)))
    return best[1], best[0]


def gesture_marks(held: Image, opened: Image, empty: Image, placed: Image) -> Marks:
    """Marks of a gesture: the object in the hand, where it ends up, its tilt and the thumb.

    Args:
        held: the hand holding the object (BGR, green background).
        opened: the same hand, open.
        empty: the decor without the object.
        placed: the decor with the object where it ends up.
    """
    shape = held.shape
    marks = Marks()
    layer_held, layer_open = matte_of(held), matte_of(opened)
    # The held object: in the drawing of the held hand, not in the open one.
    obj = (
        difference(held, opened)
        & alpha_mask(layer_held)
        & (cv2.dilate(layer_open[..., 3], np.ones((9, 9), np.uint8)) < 60)
    )
    obj = largest(
        np.asarray(
            cv2.morphologyEx(obj.astype(np.uint8), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)) > 0, dtype=np.bool_
        )
    )
    thumb = thumb_mask(held, opened)
    marks.flags["thumb"] = bool(thumb.any())
    if thumb.any():
        ys, xs = np.where(thumb)
        marks.points["thumb"] = _point(float(xs.mean()), float(ys.mean()), shape, 1.0)
        marks.values["thumb_area"] = round(float(thumb.sum()) / (shape[0] * shape[1]), 6)
    if not obj.any() or empty.shape != placed.shape:
        marks.flags["object"] = False
        marks.confidence = 0.0
        return marks
    x0, y0, x1, y1 = bbox(obj)
    marks.flags["object"] = True
    marks.points["object_in_hand"] = _point((x0 + x1) / 2, (y0 + y1) / 2, shape, 1.0)
    marks.values["object_width"] = round((x1 - x0) / shape[0], 5)
    changed, target, zone_conf = _object_zone(empty, placed)
    if not target.any():
        marks.flags["target"] = False
        marks.confidence = 0.0
        return marks
    tx0, ty0, tx1, ty1 = bbox(target)
    th, tw = empty.shape[:2]
    marks.flags["target"] = True
    marks.points["target_center"] = _point((tx0 + tx1) / 2, (ty0 + ty1) / 2, (th, tw), zone_conf)
    marks.points["target_base"] = _point((tx0 + tx1) / 2, ty1, (th, tw), zone_conf)
    marks.values["target_width"] = round((tx1 - tx0) / th, 5)
    tilt, overlap = _tilt(obj, target)
    marks.values["tilt"] = round(tilt, 1)
    marks.values["tilt_overlap"] = round(overlap, 3)
    marks.points["object_base"] = _point((x0 + x1) / 2, y1, shape, _clip(overlap))
    marks.confidence = round(min(m.confidence for m in marks.points.values()), 3)
    del changed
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
