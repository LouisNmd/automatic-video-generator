"""What two local models find in one drawing (#422): the silhouette of the characters and a depth map.

Nothing is drawn or paid for. The silhouette serves the thumbnail (#424), the depth the light of a flame (#474).
The camera that moved a 2D scene by depth was removed with the old montage (#517).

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
from .layer import Image

__all__ = ["Measured", "depth_map", "measure"]

Floats = NDArray[np.float32]
Mask = NDArray[np.uint8]


#: Silhouette: sure above ``SURE``, extended to all that touches it above ``WEAK``.
SURE, WEAK = 0.9, 0.08
#: Smallest block kept (share of the picture) and largest pinhole filled (pixels at 1080×1920).
SMALLEST, PINHOLE = 0.01, 12000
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
    """What one drawing gives."""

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
        Exception: whatever a missing, damaged or unreadable model raises (the caller does without).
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
