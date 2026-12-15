"""Small image helpers shared by the checks and the marks of the layer drawings (#179). Pure functions."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

Image = NDArray[np.uint8]
Mask = NDArray[np.bool_]


def load_bgr(path: Path) -> Image:
    """Read an image file as BGR 8 bits (any extension, any path).

    Raises:
        ValueError: if the file is not an image.
    """
    data = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if data is None:
        raise ValueError(f"{path.name} n'est pas une image lisible")
    return np.asarray(data, dtype=np.uint8)


def save_png(path: Path, img: Image) -> None:
    """Write ``img`` (BGR or BGRA) as PNG, whatever the characters of the path."""
    ok, encoded = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise ValueError(f"{path.name} : encodage PNG impossible")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded.tobytes())


def runs(row: Mask) -> list[tuple[int, int]]:
    """Start and end (inclusive) of every run of True in a 1-D mask."""
    edges = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
    return list(zip(np.where(edges == 1)[0].tolist(), (np.where(edges == -1)[0] - 1).tolist(), strict=True))


def alpha_mask(matted: Image) -> Mask:
    """Where a matted layer (BGRA) is opaque enough to be part of the drawing."""
    return np.asarray(matted[..., 3] > 128, dtype=np.bool_)


def bbox(mask: Mask) -> tuple[int, int, int, int]:
    """Left, top, right (excluded) and bottom (excluded) of a non-empty mask."""
    ys, xs = np.where(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def largest(mask: Mask) -> Mask:
    """The biggest connected component of ``mask`` (empty stays empty)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count < 2:
        return mask
    return np.asarray(labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA])), dtype=np.bool_)


def components(mask: Mask) -> list[tuple[Mask, int]]:
    """Connected components of ``mask`` with their area, biggest first."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    order = sorted(range(1, count), key=lambda i: -int(stats[i, cv2.CC_STAT_AREA]))
    return [(np.asarray(labels == i, dtype=np.bool_), int(stats[i, cv2.CC_STAT_AREA])) for i in order]


def difference(a: Image, b: Image, threshold: float = 22) -> Mask:
    """Pixels that differ between two same-size BGR images, after a light blur against the noise."""
    diff = cv2.GaussianBlur(cv2.absdiff(a, b).max(2), (5, 5), 0)
    return np.asarray(diff > threshold, dtype=np.bool_)


def flat_on_mask(img: Image, matted: Image) -> Image:
    """The BGR colours of a premultiplied layer laid on a flat light grey (to compare two drawings)."""
    alpha = matted[..., 3:].astype(np.float32) / 255
    out = matted[..., :3].astype(np.float32) + 200 * (1 - alpha)
    return np.asarray(np.clip(out, 0, 255), dtype=np.uint8)
