"""The walker (#180): a character drawn once in profile, walking by formulas. Ported from the validated prototype.

* One leg is drawn and used twice in opposition, so there is no limp.
* The hip, the knee and the ankle are computed together so that the foot on the ground stays still on the ground:
  heel strike, flat foot, push off on the toes.
* The height of the pelvis is one sine wave, never dictated by the leg on the ground (that made a « fall » at every
  step).
* The step is a whole number of frames (``Cycle``): a pose is computed once, then reused.
* The legs are told apart from the garment by following the ink lines: crossing fabric costs nothing, crossing an
  ink line costs a lot. Hidden parts that show up (back under the arm, thigh under the coat) are completed with the
  neighbouring texture and a closed ink outline.

A walker whose legs cannot be separated (long dress) is a :class:`PaperWalker`: it glides, hops and leans.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from ..layers.analysis import runs
from ..layers.marks import WalkerRig, walker_rig
from . import layer as lay
from .curves import lerp, smooth, smoother
from .layer import Canvas, Image

__all__ = ["Cycle", "PaperWalker", "Walker", "WalkerError", "make_walker", "split_walker"]

PI = math.pi
#: Leg swing around the hip (degrees) and arm swing (degrees), validated by Louis.
LEG_SWING = 21.0
ARM_SWING = 20.0


class WalkerError(ValueError):
    """The drawing cannot walk (legs not separable): the caller falls back on the paper cut-out."""


def _rot(a: float) -> Any:
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def _hermite(a: float, b: float, va: float, vb: float, t: float) -> float:
    return (
        (2 * t**3 - 3 * t * t + 1) * a + (t**3 - 2 * t * t + t) * va + (-2 * t**3 + 3 * t * t) * b + (t**3 - t * t) * vb
    )


def geodesic(cost: Any, seeds: Any) -> Any:
    """Cheapest path length from the seeds to every pixel (8 neighbours; cost ≥ 1e8 is a wall)."""
    h, w = cost.shape
    best = np.full((h, w), np.inf)
    queue: list[tuple[float, int, int]] = []
    ys, xs = np.where(seeds)
    for y, x in zip(ys.tolist(), xs.tolist(), strict=True):
        best[y, x] = 0.0
        queue.append((0.0, y, x))
    heapq.heapify(queue)
    c = cost.tolist()
    d = best.tolist()
    steps = (
        (0, 1, 1.0),
        (1, 0, 1.0),
        (0, -1, 1.0),
        (-1, 0, 1.0),
        (1, 1, 1.41),
        (1, -1, 1.41),
        (-1, 1, 1.41),
        (-1, -1, 1.41),
    )
    while queue:
        dist, y, x = heapq.heappop(queue)
        if dist > d[y][x]:
            continue
        for dy, dx, k in steps:
            a, b = y + dy, x + dx
            if 0 <= a < h and 0 <= b < w and c[a][b] < 1e8:
                n = dist + k * c[a][b]
                if n < d[a][b]:
                    d[a][b] = n
                    heapq.heappush(queue, (n, a, b))
    return np.array(d)


def _ink_cost(layer: Image, alpha: Any, y0: int, y1: int) -> Any:
    """Cost of crossing each pixel: 1 in a fabric, up to 61 across an ink line, a wall outside the silhouette."""
    sub = layer[y0:y1]
    lum = cv2.cvtColor(sub[..., :3], cv2.COLOR_BGR2GRAY).astype(np.float32)
    inside = alpha[y0:y1]
    local = cv2.GaussianBlur(np.where(inside, lum, 60).astype(np.float32), (0, 0), 9)
    ink = np.clip((local * 0.62 + 4 - lum) / 10, 0, 1)
    ink[lum < 17] = 1
    cost = 1 + 60 * ink
    cost[~inside] = 1e9
    return cost


@dataclass
class Split:
    """The walker cut in zones, all in the picture facing left."""

    layer: Image  # BGRA premultiplied
    rig: WalkerRig
    legs: Any  # bool: everything below the crotch that belongs to a leg (cut by ink)
    leg: Any  # bool: the front leg alone
    acc: Any  # bool: a thin object touching the ground in front (cane)
    pivot: tuple[float, float] | None
    knee: tuple[float, float]
    step: float  # px, between 74 and 91 % of the leg
    leg_length: float


def split_walker(layer: Image, knee: tuple[float, float] | None = None, step: float | None = None) -> Split:
    """Separate the body (garment) from the legs along the ink lines.

    Args:
        layer: the walker, premultiplied BGRA, facing left.
        knee: the knee mark in pixels (computed again if None).
        step: the step length in pixels (measured again if None).

    Raises:
        WalkerError: when the legs are not separable.
    """
    rig = walker_rig(layer)
    if rig is None:
        raise WalkerError("jambes non séparables : ce personnage sera un papier découpé")
    alpha = layer[..., 3] > 128
    h, w = alpha.shape
    ht = rig.height
    cx, cy = rig.crotch
    cy_i = int(cy)
    ground = rig.ground
    # An accessory: everything in front of the leg that touches the ground without being the leg (a cane).
    count, lab, stats, _ = cv2.connectedComponentsWithStats(rig.front.astype(np.uint8))
    main = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    leg = lab == main
    acc = np.zeros_like(alpha)
    pivot: tuple[float, float] | None = None
    for i in range(1, count):
        if i != main and stats[i, cv2.CC_STAT_AREA] > 400 and stats[i, 1] + stats[i, 3] > ground - 0.06 * ht:
            c = lab == i
            acc |= c
            widths = [r[1] - r[0] for y in range(cy_i + 6, cy_i + 80) for r in runs(c[y])]
            wd = float(np.median(widths)) if widths else 10.0
            y = cy_i + 2
            x = float(np.mean(np.where(c[cy_i + 4])[0])) if c[cy_i + 4].any() else float(np.where(c)[1].mean())
            while y > 0:
                found = [q for q in runs(alpha[y]) if q[0] - 3 <= x <= q[1] + 3]
                if not found or found[0][1] - found[0][0] > 1.7 * wd + 4:
                    break
                acc[y, found[0][0] : found[0][1] + 1] = True
                x = (found[0][0] + found[0][1]) / 2
                y -= 1
            pivot = (x, float(y))
    # The separation by ink lines, at half resolution.
    s = 2
    hip_y = cy - 0.085 * ht
    y0 = max(0, int(hip_y - 0.22 * ht))
    y1 = min(h, ground + 2)
    cost = _ink_cost(layer, alpha & ~acc, y0, y1)
    cost = cv2.resize(cost, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA)
    cost[cost > 1e7] = 1e9
    h2, w2 = cost.shape
    yy, xx = np.mgrid[0:h2, 0:w2]
    yf, xf = yy * s + y0, xx * s
    ok = cost < 1e8
    rows = (np.arange(h)[:, None] > cy_i + 12) & leg
    seeds_leg = ok & (cv2.resize(rows[y0:y1].astype(np.uint8), (w2, h2), interpolation=cv2.INTER_NEAREST) > 0)
    seeds_leg |= ok & (xf > cx) & (yf > ground - 0.16 * ht)
    seeds_body = ok & (yf < hip_y - 0.10 * ht)
    d_leg, d_body = geodesic(cost, seeds_leg), geodesic(cost, seeds_body)
    t = ((d_leg < d_body) & ok).astype(np.uint8)
    t = cv2.medianBlur(t * 255, 7)
    legs = np.zeros_like(alpha)
    legs[y0:y1] = cv2.resize(t, (w, y1 - y0), interpolation=cv2.INTER_LINEAR) > 127
    legs &= alpha & ~acc
    count, lab, _, _ = cv2.connectedComponentsWithStats(legs.astype(np.uint8))
    keep = np.zeros_like(legs)
    for i in range(1, count):
        if (lab == i)[cy_i + 12 :].any():
            keep |= lab == i
    legs = keep
    hx, hy = rig.hip
    if knee is None:
        knee = (hx - 0.1 * ht, hy + 0.36 * (ground - hy))
    # The distance between the toes of the two feet, kept between 74 and 91 % of the leg.
    fy, fx = np.where(rig.front)
    foot = fx[fy > fy.max() - 0.10 * ht]
    rear = np.zeros_like(alpha)
    rear[cy_i + 2 :, round(cx) :] = alpha[cy_i + 2 :, round(cx) :]
    ry, rx = np.where(rear)
    rear_toe = rx[ry > ground - 0.06 * ht]
    ankle_y = ground - 0.098 * ht
    leg_length = math.hypot(hx - knee[0], hy - knee[1]) + math.hypot(knee[0] - float(foot.mean()), knee[1] - ankle_y)
    raw = float(rear_toe.min() - foot.min()) if len(rear_toe) else 0.83 * leg_length
    if step is not None:
        raw = step
    return Split(
        layer, rig, legs, leg, acc, pivot, knee, float(np.clip(raw, 0.74 * leg_length, 0.91 * leg_length)), leg_length
    )


def _dt(mask: Any) -> Any:
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)


def _core(mask: Any) -> Any:
    return cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0


@dataclass
class Parts:
    body: Image
    under: Image
    leg: Image
    acc: Image | None
    leg_mask: Any
    cloth: Any


def make_parts(sp: Split) -> Parts:
    """Body, thigh pocket, the full leg and the accessory, with hidden parts completed (prototype ``layers``)."""
    m = sp.layer
    h, w = m.shape[:2]
    alpha = m[..., 3]
    legs = sp.legs
    rig = sp.rig
    ht = rig.height
    hx, hy = rig.hip
    cy = rig.crotch[1]
    yy, xx = np.mgrid[0:h, 0:w]
    r = 0.088 * ht
    has_acc = bool(sp.acc.any())
    body_z = (
        (alpha > 128) & ~legs & ~sp.acc & (cv2.erode((alpha > 128).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    )
    near_body = _dt(_core(body_z)) <= np.minimum(_dt(_core(legs)), _dt(_core(sp.acc)) if has_acc else 1e9)
    k = np.where(
        near_body,
        1.0,
        np.clip((hy + 10 - 0.05 * ht * np.clip((hx - xx) / (0.1 * ht), 0, 1.3) ** 2 - yy) / 18, 0, 1)
        * ((_dt(sp.acc) > 3) if has_acc else 1),
    )
    count, lab, stats, _ = cv2.connectedComponentsWithStats(((k > 0.1) & (alpha > 20)).astype(np.uint8))
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    for i in range(1, count):
        if i != big and stats[i, cv2.CC_STAT_AREA] < 0.004 * ht * ht:
            k[lab == i] = 0
    body = (m * cv2.GaussianBlur(k.astype(np.float32), (3, 3), 0)[..., None]).astype(np.uint8)
    # The pocket between two panels of garment: a dark background attached to the body, behind the legs.
    q = int(0.07 * ht)
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (q | 1, q | 1))
    padded = cv2.copyMakeBorder(
        (near_body & (alpha > 128) & (yy > hy - 0.1 * ht)).astype(np.uint8), q, q, q, q, cv2.BORDER_CONSTANT, value=0
    )
    closed = cv2.morphologyEx(padded, cv2.MORPH_CLOSE, kern)[q:-q, q:-q] > 0
    under = m.copy()
    under[~(closed & legs & (yy > hy) & (yy <= cy))] = 0
    under = lay.tint(under, (0.45, 0.45, 0.45))
    # The leg: its drawing under the crotch + the thigh up to a rounding centred on the hip.
    leg0 = cv2.morphologyEx(
        sp.leg.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(0.04 * ht) | 1,) * 2)
    )
    count, lab, stats, _ = cv2.connectedComponentsWithStats(leg0)
    leg_m = lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    leg_m = (cv2.dilate(leg_m.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0) & sp.leg
    fe = np.where(legs[int(hy) + 4])[0]
    rf = max(float(np.clip(hx - fe.min() if len(fe) else r, 0.07 * ht, 0.15 * ht)), r * 0.8)
    disc = (
        np.where(
            xx < hx,
            ((xx - hx) / rf) ** 2 + ((yy - hy) / (0.5 * (rf + r))) ** 2,
            ((xx - hx) / (0.84 * r)) ** 2 + ((yy - hy) / (0.84 * r)) ** 2,
        )
        <= 1
    )
    # The back of the thigh: a taut tangent from the hip to the back of the leg (no angle at the crotch).
    px_ = hx + r * 0.8
    best: tuple[float, int, int] | None = None
    for y in range(int(cy + 0.02 * ht), int(cy + 0.075 * ht)):
        run = max(runs(leg_m[y]), key=lambda v: v[1] - v[0], default=None)
        if run and (best is None or (run[1] - px_) / (y - hy) < best[0]):
            best = ((run[1] - px_) / (y - hy), y, run[1])
    if best is None:
        raise WalkerError("cuisse introuvable : ce personnage sera un papier découpé")
    _, ye, xr = best
    tq = np.clip((yy - hy) / max(1, ye - hy), 0, 1)
    rear = px_ + (xr + 2 - px_) * (tq * tq * (3 - 2 * tq) * 0.35 + tq * 0.65)
    leg_m &= (yy >= ye) | (xx <= rear)
    upz = (yy >= hy) & (yy <= cy + 2) & (xx <= rear) & (legs | disc | ((xx >= hx - r * 0.8) & (alpha > 128)))
    mk = leg_m | upz | disc
    q = int(0.12 * ht)
    z = cv2.copyMakeBorder(mk.astype(np.uint8), q, q, q, q, cv2.BORDER_CONSTANT, value=0)
    mk |= (
        (
            cv2.morphologyEx(z, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (q | 1,) * 2))[q:-q, q:-q]
            > 0
        )
        & (yy < cy)
        & (xx < hx)
    )
    smooth_mk = cv2.GaussianBlur(mk.astype(np.float32), (0, 0), 3) > 0.5
    mk = np.where(yy < ye, smooth_mk, mk)
    # Fabric hidden by the garment: the texture of the thigh folded upwards, never a flat colour.
    leg_img = np.zeros_like(m)
    drawn = mk & legs
    leg_img[drawn] = m[drawn]
    leg_img[leg_m & mk] = m[leg_m & mk]
    garment = (alpha > 128) & ~legs & (yy < cy)
    near = _dt(garment) < 11
    src = mk & legs & ~near & (yy >= hy - 0.03 * ht)
    src = cv2.erode(src.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    fill = mk & (~legs | (near & (yy < cy))) & (yy < ye)
    lum = cv2.cvtColor(m[..., :3], cv2.COLOR_BGR2GRAY)
    zone = leg_m & (yy < cy + 0.12 * ht)
    zone &= lum >= np.percentile(lum[zone], 40)
    cloth = np.median(m[zone][:, :3], 0)
    if src.any() and fill.any():
        _, raw_labels = cv2.distanceTransformWithLabels(
            (~src).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
        )
        labels = np.asarray(raw_labels, dtype=np.intp)  # an index array of a known type (newer numpy stubs insist)
        iy, ix = np.where(src)
        nearest = np.zeros((int(labels.max()) + 1, 2), int)
        nearest[labels[iy, ix]] = np.stack([iy, ix], 1)
        ys_, xs_ = np.where(fill)
        q_ = nearest[labels[ys_, xs_]]
        mirrored = 2 * q_ - np.stack([ys_, xs_], 1)
        mirrored[:, 0] = np.clip(mirrored[:, 0], 0, h - 1)
        mirrored[:, 1] = np.clip(mirrored[:, 1], 0, w - 1)
        good = src[mirrored[:, 0], mirrored[:, 1]]
        values = np.empty((len(ys_), 4), np.uint8)
        values[:] = (*(int(c) for c in cloth), 255)
        values[good] = m[mirrored[good, 0], mirrored[good, 1]]
        leg_img[ys_, xs_] = values
        soft = cv2.GaussianBlur(leg_img, (0, 0), 5)
        wgt = np.clip(1 - np.abs(_dt(src) - 3) / 12, 0, 1) * fill
        leg_img = (leg_img * (1 - wgt[..., None]) + soft * wgt[..., None]).astype(np.uint8)
    leg_img[mk, 3] = 255
    rest = mk & (leg_img[..., 3] == 0)
    leg_img[rest] = (*(int(c) for c in cloth), 255)
    contours = cv2.findContours(mk.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    c = max(contours, key=cv2.contourArea)
    line = np.zeros((h, w), np.uint8)
    cv2.polylines(line, [c], True, 255, 7, cv2.LINE_AA)
    fade = np.clip((ye + 8 - yy) / 16, 0, 1)
    ink = (
        line / 255.0 * fade * cv2.GaussianBlur(cv2.dilate(mk.astype(np.float32), np.ones((3, 3), np.uint8)), (5, 5), 0)
    )[..., None]
    leg_img = (leg_img * (1 - ink) + np.array([13, 13, 14, 255]) * ink).astype(np.uint8)
    acc_img: Image | None = None
    if sp.pivot is not None:
        acc_img = m.copy()
        acc_img[~sp.acc] = 0
    return Parts(body, under, leg_img, acc_img, leg_m, cloth)


def foot_geometry(leg: Any, ht: int) -> tuple[Any, float, float, float, float]:
    """Ankle, sole tilt, ankle height, heel and ball of the foot, measured on the drawing."""
    ys, xs = np.where(leg)
    gr = int(ys.max())
    row = int(gr - 0.098 * ht)
    run = max(runs(leg[row]), key=lambda q: q[1] - q[0])
    n = np.array([(run[0] + run[1]) / 2, row], float)
    z = ys > gr - 0.11 * ht
    x0, x1 = int(xs[z].min()), int(xs[z].max())
    cols = np.arange(x0, x1 + 1)
    low = np.array([ys[z][xs[z] == x].max() for x in cols])
    length = x1 - x0
    a, b = cols[int(0.2 * length)], cols[int(0.92 * length)]
    u = (cols >= a) & (cols <= b)
    k, c = np.polyfit(cols[u], low[u], 1)
    for _ in range(3):
        e = low - (k * cols + c)
        v = u & (e > -0.012 * ht)
        k, c = np.polyfit(cols[v], low[v], 1)
    ph = math.atan(k)
    d = np.array([math.cos(ph), math.sin(ph)])
    p = np.array([0, c])
    nrm = np.array([-d[1], d[0]])
    ha = abs((n - p) @ nrm)

    def t(q: Any) -> float:
        return float((q - n) @ d)

    heel = t(np.array([x1 - 0.06 * length, k * (x1 - 0.06 * length) + c]))
    ball = t(np.array([x0 + 0.27 * length, k * (x0 + 0.27 * length) + c]))
    return n, ph, float(ha), heel, ball


class Walker:
    """A character walking in profile. ``draw(frame, x, ground, p)`` draws it after ``p`` steps (a float)."""

    C_ = 0.49
    D_ = 1.13

    def __init__(
        self, layer: Image, scale: float, knee: tuple[float, float] | None = None, step: float | None = None
    ) -> None:
        sp = split_walker(layer, knee, step)
        parts = make_parts(sp)
        self.sp, self.scale = sp, scale
        rig = sp.rig
        ht = rig.height
        self.ht = ht * scale
        self.hip_body = np.array(rig.hip, float) * scale
        self.arms = Arms.make(sp, parts, scale)
        body = self.arms.body if self.arms.ok else parts.body
        n, self.ph0, ha, heel, ball = foot_geometry(parts.leg_mask, ht)
        hip = np.array(rig.hip, float)
        kn = np.array(sp.knee, float)
        self.ha, self.heel, self.ball = ha * scale, heel * scale, ball * scale
        self.body = lay.upscale(body, scale, 0.2)
        self.under = lay.upscale(parts.under, scale)
        pad = int(0.06 * ht)
        right = int(0.42 * ht)
        padded = cv2.copyMakeBorder(parts.leg, pad, int(0.22 * ht), pad, right, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
        self.leg = lay.upscale(np.asarray(padded, dtype=np.uint8), scale, 0.2)
        self.leg_far = lay.tint(self.leg, (0.74, 0.74, 0.74))
        o = np.array([pad, pad])
        self.H, self.K, self.N = ((q + o) * scale for q in (hip, kn, n))
        self.l1 = float(np.linalg.norm(self.K - self.H))
        self.l2 = float(np.linalg.norm(self.N - self.K))

        def ang(a: Any, b: Any) -> float:
            return math.atan2(a[0] - b[0], b[1] - a[1])

        self.t0, self.q0 = ang(self.H, self.K), ang(self.K, self.N)
        h, w = self.leg.shape[:2]
        self.X, self.Y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        total = self.l1 + self.l2
        self.S = float(np.clip(sp.step * scale, 0.74 * total, 0.91 * total))
        self.amp = 0.031 * total
        reach = 0.988 * total
        lo, hi = 0.8 * reach, 1.8 * reach
        samples = np.linspace(0, 2, 161)
        for _ in range(40):
            mid = (lo + hi) / 2
            ok = all(
                math.hypot(a[0], mid + self.bob(u) - a[1]) <= reach for u in samples for a in [self.ankle(float(u))[0]]
            )
            lo, hi = (mid, hi) if ok else (lo, mid)
        self.h0 = lo
        self.cane: Image | None = None
        if parts.acc is not None and sp.pivot is not None:
            self.cane = lay.upscale(parts.acc, scale, 0.2)
            self.pv = np.array(sp.pivot) * scale
            ay, ax = np.where(sp.acc)
            tip = np.array([ax[ay > ay.max() - 8].mean(), ay.max()]) * scale
            self.cane_length = float(np.linalg.norm(tip - self.pv))
            self.c0 = ang(self.pv, tip)

    def bob(self, p: float) -> float:
        """Height of the pelvis: one sine wave, without any break."""
        return -self.amp * math.cos(2 * PI * (p - 0.06))

    def ankle(self, u: float) -> tuple[Any, float]:
        """Ankle (x relative to the pelvis, height above the ground) and tilt of the foot, for phase ``u`` (0 to 2)."""
        u %= 2
        d = self.D_
        up, down = math.radians(15), math.radians(-44)

        def stance(v: float) -> tuple[Any, float]:
            xa = self.S * (v - self.C_)
            if v < 0.22:
                ph = up * (1 - smooth(v / 0.22))
            elif v > 0.62:
                ph = down * smooth((v - 0.62) / (d - 0.62)) ** 1.15
            else:
                ph = 0.0
            if ph == 0:
                return np.array([xa, self.ha]), 0.0
            c = self.heel if ph > 0 else self.ball
            vec = _rot(ph) @ np.array([-c, -self.ha])
            return np.array([xa + c + vec[0], -vec[1]]), ph

        if u <= d:
            return stance(u)
        v = (u - d) / (2 - d)
        a, pa = stance(d)
        b, pb = stance(0.0)
        dd = 2 - d
        x = _hermite(a[0], b[0], self.S * dd * 0.9, self.S * dd * 0.55, v)
        y = lerp(a[1], b[1], smoother(v)) + 0.030 * self.ht * math.sin(PI * v) ** 1.5
        return np.array([x, y]), lerp(pa, pb, smoother(min(1.0, v * 1.08)))

    def solve(self, u: float, hh: float) -> tuple[float, float, float]:
        a, ph = self.ankle(u)
        dx, dy = a[0], hh - a[1]
        d = min(math.hypot(dx, dy), 0.9995 * (self.l1 + self.l2))
        g = math.atan2(-dx, dy)
        big = math.acos(float(np.clip((self.l1**2 + d * d - self.l2**2) / (2 * self.l1 * d), -1, 1)))
        small = math.acos(float(np.clip((self.l2**2 + d * d - self.l1**2) / (2 * self.l2 * d), -1, 1)))
        return g + big, g - small, ph

    def pose(self, img: Image, th: float, ps: float, ph: float) -> Image:
        """The leg bent at the knee and at the ankle (smooth warps), one single piece."""
        rk = (ps - self.q0) - (th - self.t0)
        ra = (ph - self.ph0) - (ps - self.q0)

        def dt(a: float) -> Any:
            return np.array([-math.sin(a), math.cos(a)])

        def st(z: Any) -> Any:
            q = np.clip(z, 0, 1)
            return (q * q * (3 - 2 * q)).astype(np.float32)

        u1 = dt(self.t0 + rk * 0.5 + (self.q0 - self.t0) * 0.5)
        w = 0.045 * self.ht
        dx, dy = self.X - np.float32(self.K[0]), self.Y - np.float32(self.K[1])
        a = -rk * st((dx * u1[0] + dy * u1[1] + w) / (2 * w))
        x = self.K[0] + np.cos(a) * dx - np.sin(a) * dy
        y = self.K[1] + np.sin(a) * dx + np.cos(a) * dy
        u2 = dt(self.q0 + ra * 0.35)
        w = 0.026 * self.ht
        dx, dy = x - np.float32(self.N[0]), y - np.float32(self.N[1])
        a = -ra * st((dx * u2[0] + dy * u2[1] + w) / (2 * w))
        x = self.N[0] + np.cos(a) * dx - np.sin(a) * dy
        y = self.N[1] + np.sin(a) * dx + np.cos(a) * dy
        out = cv2.remap(
            img, x.astype(np.float32), y.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT
        )
        out[..., :3] = np.minimum(out[..., :3], out[..., 3:])
        count, lab, stats, _ = cv2.connectedComponentsWithStats((out[..., 3] > 60).astype(np.uint8))
        if count > 2:  # one leg only: no isolated speck
            keep = cv2.dilate(
                (lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8) * 255,
                np.ones((3, 3), np.uint8),
            )
            out = cv2.bitwise_and(out, out, mask=keep)
        return np.asarray(out, dtype=np.uint8)

    def draw(self, frame: Image, x: float, ground: float, p: float) -> None:
        """Draw the walker after ``p`` steps: ``frame`` is BGR or BGRA, ``x`` the pelvis, ``ground`` the feet."""
        hh = self.h0 + self.bob(p)
        hy = ground - hh
        lean = 1.2 - 0.7 * math.cos(2 * PI * (p - 0.1))

        def pose_body() -> Any:
            return lay.pose(x, hy, 1, rot=-lean, px=self.hip_body[0], py=self.hip_body[1])

        if self.arms.ok:
            self.arms.draw(frame, self, x, hy, lean, p, far=True)
        lay.put(frame, self.under, pose_body())
        for u, img, o in ((p + 1, self.leg_far, 8), (p, self.leg, 0)):
            th, ps, ph = self.solve(u, hh)
            lay.put(
                frame,
                self.pose(img, th, ps, ph),
                lay.pose(x + o, hy - o * 0.5, 1, rot=math.degrees(th - self.t0), px=self.H[0], py=self.H[1]),
            )
        if self.cane is not None:
            t = math.radians(-lean)
            d = _rot(t) @ (self.pv - self.hip_body)
            wx, wy = x + d[0], hy + d[1]
            v = (p + 1) % 2
            dd = 1.25
            ca = math.asin(min(0.5, 0.5 * dd * self.S / self.cane_length))
            if v < dd:
                ac = math.asin(-math.sin(ca) * (2 * v / dd - 1))
                sc = (ground - wy) / (self.cane_length * math.cos(ac))
            else:
                q = (v - dd) / (2 - dd)
                ac = lerp(-ca, ca, smoother(q))
                sc = lerp((ground - wy) / (self.cane_length * math.cos(ac)), 0.9, math.sin(PI * q))
            lay.put(
                frame,
                self.cane,
                lay.pose(
                    wx, wy, 1, min(1.2, max(0.8, sc)), rot=math.degrees(ac - self.c0), px=self.pv[0], py=self.pv[1]
                ),
            )
        lay.put(frame, self.body, pose_body())
        if self.arms.ok:
            self.arms.draw(frame, self, x, hy, lean, p, far=False)


class Arms:
    """The two arms swing opposite the legs (±20°); fixed when a hand is busy or the hands are not found."""

    ok = False

    def __init__(self) -> None:
        self.body: Image = np.zeros((1, 1, 4), np.uint8)

    @classmethod
    def make(cls, sp: Split, parts: Parts, scale: float) -> Arms:
        arms = cls()
        arms.body = parts.body
        if sp.acc.any():
            return arms  # a hand holds something: the body stays still
        try:
            found = _cut_arms(sp, parts)
        except (ValueError, IndexError):
            return arms
        if found is None:
            return arms
        near, far, shoulders, wrists = found
        keep = np.clip(
            1 - cv2.GaussianBlur(cv2.dilate((near | far).astype(np.float32), np.ones((7, 7), np.uint8)), (3, 3), 0),
            0,
            1,
        )
        body = (parts.body * keep[..., None]).astype(np.uint8)
        # What the arm hid of the body is completed with the neighbouring texture and a closed outline.
        hole = (near | far) & (parts.body[..., 3] > 128) & (body[..., 3] < 128)
        if hole.any():
            filled = cv2.inpaint(
                np.ascontiguousarray(parts.body[..., :3]),
                (cv2.dilate(hole.astype(np.uint8), np.ones((5, 5), np.uint8)) * 255),
                5,
                cv2.INPAINT_TELEA,
            )
            body[..., :3] = np.where(hole[..., None], filled, body[..., :3])
            body[..., 3] = np.where(hole, 255, body[..., 3])
        m = sp.layer
        arms.body = body
        arms.n = lay.upscale((m * _soft(near)[..., None]).astype(np.uint8), scale, 0.2)
        arms.f = lay.tint(lay.upscale((m * _soft(far)[..., None]).astype(np.uint8), scale, 0.2), (0.86, 0.86, 0.86))
        arms.shoulder_near, arms.shoulder_far = shoulders[0] * scale, shoulders[1] * scale
        arms.angle_near = _angle(shoulders[0], wrists[0])
        arms.angle_far = _angle(shoulders[1], wrists[1])
        arms.ht = sp.rig.height * scale
        arms.ok = True
        return arms

    n: Image
    f: Image
    shoulder_near: Any
    shoulder_far: Any
    angle_near: float
    angle_far: float
    ht: float

    def draw(self, frame: Image, w: Walker, x: float, hy: float, lean: float, p: float, far: bool) -> None:
        img = self.f if far else self.n
        s = self.shoulder_far if far else self.shoulder_near
        drawn = self.angle_far if far else self.angle_near
        swing = ARM_SWING * math.cos(PI * (p - 0.08)) * (1 if far else -1)
        off = _rot(math.radians(-lean)) @ (s - w.hip_body)
        lay.put(frame, img, lay.pose(x + off[0], hy + off[1], 1, rot=swing + 4 - drawn, px=s[0], py=s[1]))


def _soft(mask: Any) -> Any:
    return cv2.GaussianBlur(cv2.dilate(mask.astype(np.float32), np.ones((3, 3), np.uint8)), (3, 3), 0)


def _angle(p: Any, q: Any) -> float:
    return math.degrees(math.atan2(p[0] - q[0], q[1] - p[1]))


def _hand_components(sp: Split) -> tuple[Any, Any] | None:
    """The two free hands: the colour of the face, at hip height, one each side of the hip."""
    m = sp.layer
    rig = sp.rig
    alpha = m[..., 3] > 128
    ht = rig.height
    top = int(np.where(alpha.any(1))[0].min())
    ycc = cv2.cvtColor(m[..., :3], cv2.COLOR_BGR2YCrCb)
    skin = (
        (ycc[..., 1] > 140)
        & (ycc[..., 1] < 180)
        & (ycc[..., 2] > 95)
        & (ycc[..., 2] < 128)
        & (ycc[..., 0] > 70)
        & (m[..., 3] > 200)
    ).astype(np.uint8)
    skin = np.asarray(
        cv2.morphologyEx(
            cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)),
            cv2.MORPH_CLOSE,
            np.ones((11, 11), np.uint8),
        ),
        dtype=np.uint8,
    )
    lab = cv2.cvtColor(m[..., :3], cv2.COLOR_BGR2LAB).astype(np.float32)
    head = skin.copy()
    head[int(top + 0.24 * ht) :] = 0
    if head.sum() < 50:
        return None
    face = np.median(lab[head > 0], 0)
    close = np.linalg.norm((cv2.GaussianBlur(lab, (0, 0), 3) - face) * np.array([0.6, 1, 1]), axis=2) < 19
    skin = np.asarray(
        cv2.morphologyEx((skin.astype(bool) & close).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8)),
        dtype=np.uint8,
    )
    count, labels, stats, cent = cv2.connectedComponentsWithStats(skin)
    found: list[tuple[Any, Any, Any]] = []
    for i in range(1, count):
        if (
            stats[i, 4] > 0.0008 * ht * ht
            and top + 0.45 * ht < cent[i][1] < top + 0.72 * ht
            and stats[i, 3] < 0.16 * ht
            and stats[i, 2] < 0.12 * ht
        ):
            found.append((labels == i, cent[i], stats[i]))
    found = sorted(found, key=lambda q: -int(q[2][4]))[:2]
    found.sort(key=lambda q: q[1][0])
    hx = rig.hip[0]
    if len(found) < 2 or not (found[0][1][0] < hx - 0.04 * ht and found[1][1][0] > hx + 0.04 * ht):
        return None
    return found[0], found[1]


def _seg_dist(x: Any, y: Any, a: Any, b: Any) -> tuple[Any, Any]:
    d = np.array(b) - np.array(a)
    t = np.clip(((x - a[0]) * d[0] + (y - a[1]) * d[1]) / (d @ d), 0, 1)
    return np.hypot(x - a[0] - t * d[0], y - a[1] - t * d[1]), t


def _cut_arms(sp: Split, parts: Parts) -> tuple[Any, Any, tuple[Any, Any], tuple[Any, Any]] | None:
    """Cut both arms out of the body by following the ink lines, from the hands (colour of the face)."""
    hands = _hand_components(sp)
    if hands is None:
        return None
    far, near = hands
    m = sp.layer
    rig = sp.rig
    alpha = m[..., 3] > 128
    h, w = alpha.shape
    ht = rig.height
    top = int(np.where(alpha.any(1))[0].min())
    sy = int(top + 0.255 * ht)
    rr = max(runs(alpha[sy]), key=lambda q: q[1] - q[0])
    shoulder = np.array([rr[1] - 0.062 * ht, sy], float)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    y0 = int(sy - 0.06 * ht)
    y1 = int(max(near[2][1] + near[2][3], far[2][1] + far[2][3]) + 6)
    cost = _ink_cost(m, alpha, 0, h)
    s = 2
    h2, w2 = (y1 - y0) // s, w // s
    cr = cv2.resize(cost[y0 : y0 + h2 * s, : w2 * s], (w2, h2), interpolation=cv2.INTER_AREA)
    cr[cr > 1e7] = 1e9
    ok = cr < 1e8

    def small(z: Any) -> Any:
        return cv2.resize(z[y0 : y0 + h2 * s, : w2 * s].astype(np.uint8), (w2, h2), interpolation=cv2.INTER_NEAREST) > 0

    def full(z: Any) -> Any:
        out = np.zeros((h, w), bool)
        out[y0 : y0 + h2 * s, : w2 * s] = (
            cv2.resize(cv2.medianBlur(z.astype(np.uint8) * 255, 5), (w2 * s, h2 * s), interpolation=cv2.INTER_LINEAR)
            > 127
        )
        return out

    result: dict[str, Any] = {}
    wrists: dict[str, Any] = {}
    shoulders: dict[str, Any] = {}
    for name, (mk, ce, st) in (("near", near), ("far", far)):
        wrist = np.array([ce[0], st[1] + st[3] * 0.25 - 0.026 * ht])
        s0 = shoulder if name == "near" else shoulder - [0.06 * ht, 0]
        dr = wrist - s0
        pe = np.array([dr[1], -dr[0]]) / np.hypot(*dr)
        pe = pe if pe[0] > 0 else -pe
        elbow = s0 + dr * 0.52 + pe * (0.022 * ht)
        d1, t1 = _seg_dist(xx, yy, s0, elbow)
        d2, t2 = _seg_dist(xx, yy, elbow, wrist)
        dist = np.minimum(d1, d2)
        tt = np.where(d1 < d2, 0.52 * t1, 0.52 + 0.48 * t2)
        zone = (
            (dist < np.interp(tt, [0, 0.3, 0.7, 1], [0.085, 0.075, 0.062, 0.058]) * ht)
            & alpha
            & (yy < st[1] + st[3] * 0.5)
        )
        core = (dist < 0.016 * ht) & alpha & (tt > (0.10 if name == "near" else 0.62))
        torso = (
            alpha & ~zone & ~(cv2.dilate(mk.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0) & (yy > sy - 0.05 * ht)
        )
        if name == "far":
            torso |= zone & (tt < 0.36)
        d_arm = geodesic(cr, small(mk | core) & ok)
        d_body = geodesic(cr, small(torso) & ok)
        z = full((d_arm < d_body) & ok) & zone | (
            (cv2.dilate(mk.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & alpha
        )
        z = cv2.morphologyEx(z.astype(np.uint8), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)) > 0
        z |= (
            (yy >= st[1])
            & (yy <= st[1] + st[3] + 6)
            & (xx >= st[0] - 5)
            & (xx <= st[0] + st[2] + 5)
            & alpha
            & (cv2.dilate(mk.astype(np.uint8), np.ones((13, 13), np.uint8)) > 0)
        )
        count, lab, stats, _ = cv2.connectedComponentsWithStats(z.astype(np.uint8))
        if count < 2:
            return None
        result[name] = lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        wrists[name] = wrist
        shoulders[name] = s0
    result["far"] &= ~result["near"]
    del parts
    return result["near"], result["far"], (shoulders["near"], shoulders["far"]), (wrists["near"], wrists["far"])


class Cycle:
    """Two steps make a cycle that repeats; the step lasts a whole number of frames, so a pose is computed once."""

    def __init__(self, walker: Walker, n: int, canvas: Canvas, phase: float = 0.2) -> None:
        self.w, self.n, self.phase, self.canvas = walker, n, phase, canvas
        self.k: dict[int, tuple[Image, int, int]] = {}

    def pose_at(self, j: int) -> tuple[Image, int, int]:
        j %= 2 * self.n
        if j not in self.k:
            c = self.canvas
            z = np.zeros((c.height, c.width, 4), np.uint8)
            self.w.draw(z, c.width // 2, c.height - 60, j / self.n + self.phase)
            ys, xs = np.where(z[..., 3] > 0)
            a, b, e, g = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
            self.k[j] = (z[a:b, e:g].copy(), e - c.width // 2, a - (c.height - 60))
        return self.k[j]

    def put(self, frame: Image, i: int, x: float, ground: float) -> None:
        sprite, dx, dy = self.pose_at(i % (2 * self.n))
        c = self.canvas
        x0, y0 = round(x) + dx, round(ground) + dy
        h, w = sprite.shape[:2]
        a, b, e, g = max(0, y0), min(c.height, y0 + h), max(0, x0), min(c.width, x0 + w)
        if g <= e or b <= a:
            return
        s = sprite[a - y0 : b - y0, e - x0 : g - x0]
        roi = frame[a:b, e:g]
        roi[:] = cv2.add(cv2.multiply(roi, cv2.merge([cv2.bitwise_not(s[..., 3])] * 3), scale=1 / 255.0), s[..., :3])


class PaperWalker:
    """A character whose legs cannot be separated: a paper cut-out that glides, hops at every step and leans."""

    def __init__(self, layer: Image, scale: float) -> None:
        alpha = layer[..., 3] > 128
        ys, xs = np.where(alpha)
        bottom = ys.max()
        feet = xs[ys > bottom - 60]
        self.pivot = ((feet.min() + feet.max()) / 2 * scale, bottom * scale)
        self.layer = lay.upscale(layer, scale, 0.2)
        self.scale = scale
        self.height = (bottom - ys.min()) * scale

    @staticmethod
    def gait(t: float, stride: float = 0.6, hop: float = 11.0, tilt: float = 1.7) -> tuple[float, float, float]:
        """A hop at each step, a lean one side then the other, a small squash on landing."""
        ph = t / stride
        k = ph % 1
        return (
            hop * math.sin(PI * k),
            tilt * math.cos(PI * ph),
            1 - 0.022 * max(0.0, 1 - k / 0.18) - 0.012 * max(0.0, (k - 0.88) / 0.12),
        )

    def draw(self, frame: Image, x: float, ground: float, t: float) -> None:
        hop, lean, sq = self.gait(t)
        lay.put(
            frame, self.layer, lay.pose(x, ground - hop, 2 - sq, sq, rot=lean - 1, px=self.pivot[0], py=self.pivot[1])
        )


def make_walker(
    layer: Image, scale: float, knee: tuple[float, float] | None = None, step: float | None = None
) -> Walker | PaperWalker:
    """The walker of a drawing, or its paper cut-out when the legs cannot be separated."""
    try:
        return Walker(layer, scale, knee, step)
    except WalkerError:
        return PaperWalker(layer, scale)
