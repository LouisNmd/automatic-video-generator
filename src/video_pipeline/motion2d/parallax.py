"""Parallax from one drawing (#422): a depth map computed on the Mac, and the **finished picture** bent along it.

Nothing is cut out and no layer is made (the refused attempts of #166 and #174 did): every pixel moves a little
more when it is near than when it is far, so there is neither ghost nor hole. If a defect shows, the amplitude is
lowered; no plane is ever added.

The map is computed once per drawing, in the worker, and kept in ``visuals/layers/depth/``. Before use, the near
zones are widened (the stretch falls on the decor beside a character) and its slope is bounded, so that the
picture can never fold onto itself.
"""

from __future__ import annotations

import gc
import hashlib
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ..camera import CameraPlan, _smooth
from .layer import Image
from .model import DEPTH_VERSION, model_path

__all__ = ["STRENGTHS", "Parallax", "depth_of", "prepare"]

Depth = NDArray[np.float32]


class Strength(NamedTuple):
    #: Left / right: difference of travel between the nearest and the farthest point, in pixels at 1080 wide.
    side: float
    #: In / out: extra zoom of the camera, shared by depth.
    zoom: float


STRENGTHS = {"soft": Strength(60.0, 0.12), "strong": Strength(110.0, 0.22)}
#: The depth that does not move in a left / right travel.
PIVOT = 0.45
SIDE_ZOOM = 1.07
BASE_ZOOM = 1.02
#: Near things gain ``NEAR`` times more zoom than the constant share ``FAR``.
FAR, NEAR = 0.25, 1.25
#: The map and the displacement are computed at this fraction of the picture.
SCALE = 4
#: Largest change of position per pixel due to the depth (below 1: no fold). Seen on real drawings: at 0.6 a window
#: sill and a table beside a near object bend visibly; at this value and with the blur below they stay readable.
MAX_SLOPE = 0.22
#: Blur of the quarter-size map (so four times as many pixels of the picture).
SMOOTH = 12
ITERATIONS = 5
_INPUT = 256
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


def _predict(picture: Image) -> Depth:
    """MiDaS on ``picture``: 256×256, large = near, between 0 (percentile 2) and 1 (percentile 98)."""
    net = cv2.dnn.readNet(str(model_path()))
    small = cv2.resize(picture, (_INPUT, _INPUT), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32) / 255
    blob = np.ascontiguousarray(((small - _MEAN) / _STD).transpose(2, 0, 1)[None], np.float32)
    net.setInput(blob)
    found = np.asarray(np.squeeze(net.forward()), np.float32)
    del net  # 200 MB: given back before the frames are drawn
    gc.collect()
    if found.shape != (_INPUT, _INPUT) or not np.isfinite(found).all():
        raise ValueError(f"réponse inattendue du modèle de profondeur ({found.shape})")
    low, high = np.percentile(found, (2, 98))
    return np.asarray(np.clip((found - low) / max(float(high - low), 1e-6), 0, 1), np.float32)


def depth_of(picture: Image, cache: Path) -> Depth:
    """The map of ``picture``, read from ``cache`` when this drawing was already measured with this model.

    Raises:
        Exception: whatever OpenCV raises for a missing or unreadable model (the caller falls back to the flat camera).
    """
    name = hashlib.sha256(picture.tobytes()).hexdigest()[:20]
    path = cache / f"{name}-{DEPTH_VERSION}.png"
    stored = cv2.imread(str(path), cv2.IMREAD_UNCHANGED) if path.is_file() else None
    if stored is not None and stored.dtype == np.uint16 and stored.shape == (_INPUT, _INPUT):
        return np.asarray(np.asarray(stored, np.float32) / 65535, np.float32)
    depth = np.rint(_predict(picture) * 65535).astype(np.uint16)
    cache.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.stem}.new.png")
    cv2.imwrite(str(partial), depth)
    partial.replace(path)
    return np.asarray(np.asarray(depth, np.float32) / 65535, np.float32)


def _bounded(depth: Depth, step_x: float, step_y: float) -> Depth:
    """Raise the surroundings of near things until no two neighbours differ by more than the step."""
    out = depth.copy()
    for _ in range(2):
        for x, before in pairwise(range(out.shape[1])):
            np.maximum(out[:, before], out[:, x] - step_x, out=out[:, before])
        for x, before in pairwise(range(out.shape[1] - 1, -1, -1)):
            np.maximum(out[:, before], out[:, x] - step_x, out=out[:, before])
        for y, before in pairwise(range(out.shape[0])):
            np.maximum(out[before], out[y] - step_y, out=out[before])
        for y, before in pairwise(range(out.shape[0] - 1, -1, -1)):
            np.maximum(out[before], out[y] - step_y, out=out[before])
    return out


class Parallax(NamedTuple):
    """One scene ready to be bent: the prepared map at a quarter of the size and the travel of the camera."""

    depth: Depth
    move: str
    frames: int
    #: Pixels (left / right) or zoom (in / out), already shrunk to respect ``max_zoom_step``.
    amount: float
    #: Output pixel positions of the quarter-size grid.
    grid: tuple[Depth, Depth]
    size: tuple[int, int]

    def maps(self, on: int) -> tuple[Depth, Depth]:
        """Where each pixel of frame ``on`` comes from in the finished picture."""
        width, height = self.size
        progress = _smooth(on / max(1, self.frames - 1))
        gx, gy = self.grid

        def near(x: Depth, y: Depth) -> Depth:
            u, v = (x + 0.5) / SCALE - 0.5, (y + 0.5) / SCALE - 0.5
            found = cv2.remap(self.depth, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            return np.asarray(found, np.float32)

        if self.move in ("left", "right"):
            shift = (progress - 0.5) * self.amount * (1 if self.move == "left" else -1)
            x = np.asarray((gx - width / 2) / SIDE_ZOOM + width / 2, np.float32)
            sy = np.asarray((gy - height / 2) / SIDE_ZOOM + height / 2, np.float32)
            sx = x
            for _ in range(ITERATIONS):
                sx = np.asarray(x - shift * (near(sx, sy) - PIVOT), np.float32)
        else:
            t = progress if self.move == "in" else 1 - progress
            cx, cy = width / 2, height * 0.42
            sx, sy = gx, gy
            for _ in range(ITERATIONS):
                zoom = BASE_ZOOM + self.amount * t * (FAR + NEAR * near(sx, sy))
                sx = np.asarray((gx - cx) / zoom + cx, np.float32)
                sy = np.asarray((gy - cy) / zoom + cy, np.float32)
        # The grid has one cell of margin all round, cut off here: without it the upscale would repeat the edges.
        padded = (width + 2 * SCALE, height + 2 * SCALE)
        full = [cv2.resize(m, padded, interpolation=cv2.INTER_LINEAR)[SCALE:-SCALE, SCALE:-SCALE] for m in (sx, sy)]
        return np.asarray(full[0], np.float32), np.asarray(full[1], np.float32)

    def bend(self, picture: Image, on: int) -> Image:
        """Frame ``on``: same size, never anything outside ``picture``."""
        x, y = self.maps(on)
        bent = cv2.remap(picture, x, y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        return cast("Image", bent)


def prepare(depth: Depth, strength: str, camera: CameraPlan, size: tuple[int, int]) -> Parallax:
    """Widen, smooth and bound the raw map for one scene (``camera`` gives the move, the length and the speed bound)."""
    width, height = size
    small = cv2.resize(depth, (width // SCALE, height // SCALE), interpolation=cv2.INTER_CUBIC)
    small = cv2.dilate(small, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    small = np.clip(np.asarray(cv2.GaussianBlur(small, (0, 0), SMOOTH), np.float32), 0, 1)
    move, frames = str(camera.move), camera.frames
    # A smoothstep travels at most 1.5 times its mean speed; nothing may grow faster than ``step_limit`` per frame.
    reach = camera.step_limit * max(1, frames - 1) / 1.5
    wanted = STRENGTHS[strength]
    if move in ("left", "right"):
        amount = min(wanted.side, reach * width / 2)
        step_x = step_y = MAX_SLOPE * SCALE / (amount / 2)
    else:
        amount = min(wanted.zoom, reach / (FAR + NEAR))
        farthest = amount * NEAR
        step_x = MAX_SLOPE * SCALE / (farthest * width / 2)
        step_y = MAX_SLOPE * SCALE / (farthest * height * 0.58)
    gx, gy = np.meshgrid(
        (np.arange(-1, width // SCALE + 1, dtype=np.float32) + 0.5) * SCALE - 0.5,
        (np.arange(-1, height // SCALE + 1, dtype=np.float32) + 0.5) * SCALE - 0.5,
    )
    grid = (np.asarray(gx, np.float32), np.asarray(gy, np.float32))
    ready: Any = _bounded(small, float(step_x), float(step_y))
    return Parallax(ready, move, frames, float(amount), grid, size)
