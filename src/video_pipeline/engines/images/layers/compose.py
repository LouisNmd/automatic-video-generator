"""The free still image of a scene: its drawing, at the size of the video (#179).

The tableau de scènes, the contact sheet, the cover and the validation need an image for every scene: this one is
made from the drawing of the engine, without any paid call.
"""

from __future__ import annotations

import cv2
import numpy as np

from ...motion2d.table import CANVAS
from .analysis import Image

__all__ = ["compose_still"]


def compose_still(drawing: Image) -> Image:
    """The drawing scaled to cover the canvas, cropped in the middle."""
    h, w = drawing.shape[:2]
    scale = max(CANVAS.width / w, CANVAS.height / h)
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4
    big = cv2.resize(drawing, None, fx=scale, fy=scale, interpolation=interpolation)
    x0 = (big.shape[1] - CANVAS.width) // 2
    y0 = (big.shape[0] - CANVAS.height) // 2
    return np.asarray(np.ascontiguousarray(big[y0 : y0 + CANVAS.height, x0 : x0 + CANVAS.width]), dtype=np.uint8)
