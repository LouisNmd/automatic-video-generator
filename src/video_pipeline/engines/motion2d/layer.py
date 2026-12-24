"""The two types every module of the engine shares: an image and the size of a frame."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

__all__ = ["Canvas", "Image"]

Image = NDArray[np.uint8]


@dataclass(frozen=True)
class Canvas:
    """Size of the rendered picture, in pixels."""

    width: int
    height: int
