"""Parallax from one drawing (#422): each character moves as one rigid block, the decor row by row.

Nothing is drawn or paid for. Inside the render, the finished picture is split with two local models: the silhouette
of the characters (and whatever touches them) and a depth map.

* a **block** has one single depth, so it is only shifted and scaled, never bent; with its feet on the floor it takes
  the depth of the floor there, so that it does not slide;
* the **decor** has one depth per row (growing downwards), so that horizontal lines stay straight; behind each block
  it is filled once, so that no double shows.

Everything measured on a drawing is computed once, in the worker, and kept in ``visuals/layers/depth/``.
"""

from __future__ import annotations

import gc
import hashlib
from pathlib import Path
from typing import Any, NamedTuple, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ...core import local_models as models
from ...core.camera import CameraPlan, smooth
from .layer import Image

__all__ = ["STRENGTHS", "Block", "Measured", "Parallax", "measure", "prepare"]

Floats = NDArray[np.float32]
Mask = NDArray[np.uint8]


class Strength(NamedTuple):
    #: Left / right: difference of travel between the nearest and the farthest point, in pixels at 1080 wide.
    side: float
    #: In / out: extra zoom of the camera, shared by depth.
    zoom: float


STRENGTHS = {"soft": Strength(60.0, 0.12), "strong": Strength(110.0, 0.22)}
SIDE_ZOOM = 1.07
BASE_ZOOM = 1.02
#: Near things gain ``NEAR`` times more zoom than the constant share ``FAR``.
FAR, NEAR = 0.25, 1.25
#: Height of the point the camera zooms towards (share of the picture).
AIM = 0.42
#: Silhouette: sure above ``SURE``, extended to all that touches it above ``WEAK``.
SURE, WEAK = 0.9, 0.08
#: Smallest block kept (share of the picture) and largest pinhole filled (pixels at 1080×1920).
SMALLEST, PINHOLE = 0.01, 12000
#: Widening of the silhouette where the decor is repainted behind it (the block itself takes 2 px more).
HIDDEN = 7
#: A block stands at least this much in front of the wall.
IN_FRONT = 0.35
_DEPTH_INPUT, _FIGURE_INPUT = 256, 1024
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


def _run(model: models.Model, picture: Image, side: int, std: NDArray[np.float32] | float) -> Floats:
    """One model on ``picture`` (RGB, ImageNet mean), loaded for this call only: one at a time on 8 GB."""
    net = cv2.dnn.readNet(str(models.checked_path(model)))
    small = cv2.resize(picture, (side, side), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32) / 255
    blob = np.ascontiguousarray(((small - _MEAN) / std).transpose(2, 0, 1)[None], np.float32)
    net.setInput(blob)
    found = np.array(np.squeeze(net.forward()), np.float32)
    del net
    gc.collect()
    if found.shape != (side, side) or not np.isfinite(found).all():
        raise ValueError(f"réponse inattendue du modèle {model.file} ({found.shape})")
    return found


def _predict_depth(picture: Image) -> Floats:
    """Large = near, between 0 (percentile 2) and 1 (percentile 98)."""
    found = _run(models.DEPTH, picture, _DEPTH_INPUT, _STD)
    low, high = np.percentile(found, (2, 98))
    return np.asarray(np.clip((found - low) / max(float(high - low), 1e-6), 0, 1), np.float32)


def _predict_figures(picture: Image) -> Floats:
    """How sure the model is that each pixel belongs to a character, 0 to 1."""
    return np.asarray(np.clip(_run(models.FIGURES, picture, _FIGURE_INPUT, 1.0), 0, 1), np.float32)


def _ellipse(size: int) -> Mask:
    return cast("Mask", cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))


def _silhouette(sure: Floats, size: tuple[int, int]) -> Mask:
    """The characters as a clean mask of ``size`` (width, height), 0 or 1."""
    width, height = size
    found = cv2.resize(sure, size, interpolation=cv2.INTER_CUBIC)
    weak = np.asarray(found > WEAK, np.uint8)
    _, labels = cv2.connectedComponents(cv2.morphologyEx(weak, cv2.MORPH_CLOSE, _ellipse(9)))
    kept = np.unique(labels[found > SURE])
    mask = np.asarray(np.isin(labels, kept[kept > 0]) & (weak > 0), np.uint8)
    mask = np.asarray(cv2.morphologyEx(mask, cv2.MORPH_OPEN, _ellipse(9)), np.uint8)
    mask = np.asarray(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, _ellipse(15)), np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    big = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] > SMALLEST * width * height]
    mask = np.asarray(np.isin(labels, big), np.uint8)
    # Pinholes are filled, not the gap under an arm.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(1 - mask)
    holes = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] < PINHOLE * width * height / (1080 * 1920)]
    mask[np.isin(labels, holes)] = 1
    return mask


class Measured(NamedTuple):
    """What one drawing gives, whatever the move and the strength."""

    #: Silhouette of the characters, 0 or 1, at the size of the picture.
    mask: Mask
    #: The depth map, a quarter of the picture.
    depth: Floats
    #: The picture with the characters painted out (only used behind them).
    fill: Image


def _cached(path: Path) -> NDArray[np.generic] | None:
    stored = cv2.imread(str(path), cv2.IMREAD_UNCHANGED) if path.is_file() else None
    return None if stored is None else np.asarray(stored)


def _keep(path: Path, picture: NDArray[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.stem}.new.png")
    cv2.imwrite(str(partial), picture)
    partial.replace(path)


def _cache_name(picture: Image) -> str:
    return f"{hashlib.sha256(picture.tobytes()).hexdigest()[:20]}-{models.METHOD_VERSION}"


def depth_map(picture: Image, cache: Path, compute: bool) -> Floats | None:
    """The depth of ``picture`` (0 far, 1 near), from the cache of :func:`measure`; computed only with ``compute``."""
    kept = _cached(cache / f"{_cache_name(picture)}-depth.png")
    if kept is not None:
        return np.asarray(np.asarray(kept, np.float32) / 65535, np.float32)
    return measure(picture, cache).depth if compute else None


def measure(picture: Image, cache: Path) -> Measured:
    """Silhouette, depth and fill of ``picture``, read from ``cache`` when this drawing was already measured.

    Raises:
        Exception: whatever a missing, damaged or unreadable model raises (the caller falls back to the flat camera).
    """
    height, width = picture.shape[:2]
    name = _cache_name(picture)
    paths = [cache / f"{name}-{part}.png" for part in ("mask", "depth", "fill")]
    mask, depth, fill = (_cached(p) for p in paths)
    if mask is None or depth is None or fill is None:
        figures = _silhouette(_predict_figures(picture), (width, height))
        near = cv2.resize(_predict_depth(picture), (width // 4, height // 4), interpolation=cv2.INTER_LINEAR)
        half = cv2.resize(picture, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
        hole = cv2.resize(cv2.dilate(figures, _ellipse(25)), (width // 2, height // 2), interpolation=cv2.INTER_NEAREST)
        painted = cv2.inpaint(half, hole, 5, cv2.INPAINT_TELEA) if hole.any() else half
        mask = figures * 255
        depth = np.rint(np.clip(near, 0, 1) * 65535).astype(np.uint16)
        fill = cv2.resize(painted, (width, height), interpolation=cv2.INTER_CUBIC)
        parts: tuple[NDArray[Any], ...] = (mask, depth, fill)
        for path, part in zip(paths, parts, strict=True):
            _keep(path, part)
    return Measured(
        np.asarray(np.asarray(mask) > 127, np.uint8),
        np.asarray(np.asarray(depth, np.float32) / 65535, np.float32),
        cast("Image", np.asarray(fill, np.uint8)),
    )


def _profile(depth: Floats, mask: Mask, height: int) -> Floats:
    """One depth per row of the picture for the decor: the median outside the characters, growing downwards."""
    rows, cols = depth.shape
    hidden = cv2.dilate(cv2.resize(mask, (cols, rows), interpolation=cv2.INTER_NEAREST), _ellipse(9)) > 0
    values = np.array(
        [np.median(depth[y][~hidden[y]]) if (~hidden[y]).sum() > cols // 7 else np.nan for y in range(rows)],
        np.float64,
    )
    known = ~np.isnan(values)
    if not known.any():
        values, known = np.median(depth, axis=1).astype(np.float64), np.ones(rows, bool)
    values = np.maximum.accumulate(np.interp(np.arange(rows), np.flatnonzero(known), values[known]))
    smooth = cv2.GaussianBlur(values.astype(np.float32)[:, None], (1, 133), sigmaX=0, sigmaY=22)[:, 0]
    full = np.interp(np.arange(height) / (height / rows), np.arange(rows), smooth)
    # No fold in a zoom: the depth may not grow faster than this per row (the rows above a jump are raised).
    step = 0.5 * BASE_ZOOM / (max(s.zoom for s in STRENGTHS.values()) * NEAR * height * (1 - AIM))
    for y in range(height - 2, -1, -1):
        full[y] = max(full[y], full[y + 1] - step)
    return np.asarray(full, np.float32)


class Block(NamedTuple):
    """One character (and what touches it): a single depth, its rectangle and its soft edge."""

    depth: float
    #: Left, top, right, bottom in the finished picture, a margin included.
    box: tuple[int, int, int, int]
    #: Opacity of the block inside ``box``, 0 to 1.
    alpha: Floats


def _blocks(measured: Measured, profile: Floats) -> tuple[list[Block], float | None]:
    """The blocks, the farthest first, and the depth of the wall behind them."""
    mask, depth = measured.mask, measured.depth
    height, width = mask.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    blocks: list[Block] = []
    walls: list[float] = []
    for i in range(1, count):
        left, top, wide, high = (int(v) for v in stats[i, :4])
        own = np.asarray(labels == i, np.uint8)
        bottom = top + high - 1
        wall = float(np.median(profile[top : top + 200]))
        walls.append(wall)
        if bottom >= height - 20:  # cut by the bottom of the picture: the nearest thing there is
            value = 1.0
        else:
            small = cv2.resize(own, depth.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
            row = min(depth.shape[0] - 1, bottom * depth.shape[0] // height)
            strip = slice(max(0, row - 14), max(1, row - 2))
            feet = depth[strip][small[strip]]
            foot = float(np.median(feet)) if feet.size else float(profile[bottom])
            # Far nearer under the feet than the feet themselves: it stands behind that object, not on it.
            standing = float(profile[min(height - 1, bottom + 30)]) - foot < 0.2
            here = float(profile[bottom]) if standing or not small.any() else float(np.median(depth[small]))
            value = min(1.0, max(wall + IN_FRONT, here))
        pad = 24
        box = (max(0, left - pad), max(0, top - pad), min(width, left + wide + pad), min(height, top + high + pad))
        cut = own[box[1] : box[3], box[0] : box[2]]
        alpha = cv2.GaussianBlur(cv2.dilate(cut, _ellipse(5)).astype(np.float32), (0, 0), 1.2)
        blocks.append(Block(value, box, np.asarray(alpha, np.float32)))
    blocks.sort(key=lambda b: b.depth)
    return blocks, float(np.median(walls)) if walls else None


class Parallax(NamedTuple):
    """One scene ready to be filmed."""

    move: str
    frames: int
    #: Pixels (left / right) or zoom (in / out), already shrunk to respect ``max_zoom_step``.
    amount: float
    #: The depth that does not move in a left / right travel.
    pivot: float
    profile: Floats
    blocks: list[Block]
    #: The painted-out picture and where it replaces the finished one (opacity), inside ``hidden_box``.
    fill: Image
    hidden: Floats
    hidden_box: tuple[int, int, int, int]
    size: tuple[int, int]

    def placement(self, on: int, depth: Floats | float) -> tuple[Floats | float, Floats | float]:
        """Zoom and sideways shift, in frame ``on``, of what is at ``depth`` (a number or one per row)."""
        progress = smooth(on / max(1, self.frames - 1))
        if self.move in ("left", "right"):
            sign = 1 if self.move == "right" else -1
            return SIDE_ZOOM, (2 * progress - 1) * sign * self.amount / 2 * (depth - self.pivot)
        t = progress if self.move == "in" else 1 - progress
        # A cast, not a conversion: the pixels stay the same, whatever numpy's stubs say of this product.
        return cast("Floats | float", BASE_ZOOM + self.amount * t * (FAR + NEAR * depth)), 0.0

    @property
    def aim(self) -> tuple[float, float]:
        width, height = self.size
        return width / 2, height * (0.5 if self.move in ("left", "right") else AIM)

    def rows(self, on: int) -> tuple[Floats, Floats, Floats]:
        """Frame ``on``, row by row of the output: the row of the picture it shows, its zoom and its shift.

        The depth is that of the row **of the picture**, as for the blocks: taken from the row of the output, what
        touches a character would move more than it, and open a hole.
        """
        height = self.size[1]
        cy = self.aim[1]
        # Beyond both ends, so that every row of the output finds its source.
        source = np.arange(-height, 2 * height, dtype=np.float32)
        zoom, shift = self.placement(on, np.asarray(np.pad(self.profile, height, mode="edge"), np.float32))
        zooms = np.broadcast_to(np.asarray(zoom, np.float32), source.shape)
        shifts = np.broadcast_to(np.asarray(shift, np.float32), source.shape)
        landed = (source - cy) * zooms + cy  # growing: the slope of the profile is bounded
        output = np.arange(height, dtype=np.float32)
        found = np.asarray(np.interp(output, landed, source), np.float32)
        return (
            found,
            np.asarray(np.interp(found, source, zooms), np.float32),
            np.asarray(np.interp(found, source, shifts), np.float32),
        )

    def bend(self, picture: Image, on: int) -> Image:
        """Frame ``on``: same size, the decor first, then each block moved as a whole."""
        width, height = self.size
        cx, _ = self.aim
        base = picture
        if self.blocks:
            left, top, right, bottom = self.hidden_box
            base = picture.copy()
            here = picture[top:bottom, left:right]
            base[top:bottom, left:right] = cv2.blendLinear(
                self.fill[top:bottom, left:right], here, self.hidden, 1 - self.hidden
            )
        source, zooms, shifts = self.rows(on)
        columns = np.arange(width, dtype=np.float32)[None]
        map_x = np.asarray((columns - cx - shifts[:, None]) / zooms[:, None] + cx, np.float32)
        map_y = np.asarray(np.broadcast_to(source[:, None], (height, width)), np.float32)
        out = cast("Image", cv2.remap(base, map_x, map_y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
        for block in self.blocks:
            self._paste(out, picture, block, on)
        return out

    def _paste(self, out: Image, picture: Image, block: Block, on: int) -> None:
        width, height = self.size
        cx, cy = self.aim
        zoom, shift = (float(np.asarray(v)) for v in self.placement(on, block.depth))
        left, top, right, bottom = block.box
        # Where the rectangle of the block lands.
        x0 = max(0, int(np.floor((left - cx) * zoom + cx + shift)))
        x1 = min(width, int(np.ceil((right - cx) * zoom + cx + shift)))
        y0 = max(0, int(np.floor((top - cy) * zoom + cy)))
        y1 = min(height, int(np.ceil((bottom - cy) * zoom + cy)))
        if x1 <= x0 or y1 <= y0:
            return
        back = np.array(
            [[1 / zoom, 0, cx + (x0 - cx - shift) / zoom], [0, 1 / zoom, cy + (y0 - cy) / zoom]], np.float64
        )
        flags = cv2.WARP_INVERSE_MAP
        moved = cv2.warpAffine(
            picture, back, (x1 - x0, y1 - y0), flags=cv2.INTER_CUBIC | flags, borderMode=cv2.BORDER_REPLICATE
        )
        own = back.copy()
        own[0, 2] -= left
        own[1, 2] -= top
        alpha = cv2.warpAffine(block.alpha, own, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR | flags)
        under = out[y0:y1, x0:x1]
        out[y0:y1, x0:x1] = cv2.blendLinear(moved, under, alpha, 1 - alpha)


def prepare(measured: Measured, strength: str, camera: CameraPlan) -> Parallax:
    """One scene (``camera`` gives the move, the length and the speed bound) from what its drawing gave."""
    mask = measured.mask
    height, width = mask.shape
    profile = _profile(measured.depth, mask, height)
    blocks, wall = _blocks(measured, profile)
    depths = [b.depth for b in blocks]
    pivot = (float(np.mean(depths)) + wall) / 2 if wall is not None else float(np.median(profile))
    move, frames = str(camera.move), camera.frames
    # A smoothstep travels at most 1.5 times its mean speed; nothing may grow faster than ``step_limit`` per frame.
    reach = camera.step_limit * max(1, frames - 1) / 1.5
    wanted = STRENGTHS[strength]
    if move in ("left", "right"):
        everything = [float(profile.min()), float(profile.max()), *depths]
        spread = max(1e-6, max(abs(d - pivot) for d in everything))
        # The fixed zoom leaves this margin on each side: no shift may go beyond it.
        room = width / 2 * (SIDE_ZOOM - 1)
        amount = min(wanted.side, reach * width / 2, 2 * room / spread)
    else:
        amount = min(wanted.zoom, reach / (FAR + NEAR))
    hidden = np.zeros(mask.shape, np.float32)
    box = (0, 0, 0, 0)
    if blocks:
        # Barely wider than the block's own edge: a wider ring shows as a smear along whatever touches the character.
        soft = cv2.GaussianBlur(cv2.dilate(mask, _ellipse(HIDDEN)).astype(np.float32), (0, 0), 1.2)
        x, y, w, h = cv2.boundingRect(np.asarray(soft > 0.004, np.uint8))
        box = (x, y, x + w, y + h)
        hidden = np.asarray(soft[y : y + h, x : x + w], np.float32)
    return Parallax(move, frames, float(amount), pivot, profile, blocks, measured.fill, hidden, box, (width, height))
