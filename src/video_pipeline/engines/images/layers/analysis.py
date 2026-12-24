"""Small image helpers of the drawings of the 2D engine (#179). Pure functions."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray

Image = NDArray[np.uint8]


def save_png(path: Path, img: Image) -> None:
    """Write ``img`` (BGR or BGRA) as PNG, whatever the characters of the path."""
    ok, encoded = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise ValueError(f"{path.name} : encodage PNG impossible")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded.tobytes())
