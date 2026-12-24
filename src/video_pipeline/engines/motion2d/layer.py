"""The two types every module of the engine shares: an image and the size of a frame."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

__all__ = ["Canvas", "Image"]

Image = NDArray[np.uint8]


@dataclass(frozen=True)
class Canvas:
    """Size of the rendered picture, in pixels."""

    width: int
    height: int


def load_bgr(path: Path) -> Image:
    """Read an image file as BGR 8 bits (any extension, any path).

    Raises:
        ValueError: if the file is not an image.
    """
    data = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if data is None:
        raise ValueError(f"{path.name} n'est pas une image lisible")
    return np.asarray(data, dtype=np.uint8)
