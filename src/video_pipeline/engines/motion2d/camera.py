"""The camera of a 2D scene (#409): the finished picture is reframed, so every effect follows without a shift.

The curves are those of ``engines.montage.camera``. The crop is **below the pixel** (``warpAffine``): rounded
positions make a slow zoom shake, which is why this does not go through ``zoompan``. Marks, protected zones and
the beam are placed on the drawing, before this.
"""

from __future__ import annotations

from typing import cast

import cv2
import numpy as np

from ..montage.camera import CameraPlan, framing
from .layer import Image

__all__ = ["reframe"]


def reframe(image: Image, plan: CameraPlan, on: int) -> Image:
    """Frame ``on`` of the scene seen through its camera: same size, never anything outside ``image``."""
    zoom, x = framing(plan, on)
    height, width = image.shape[:2]
    matrix = np.array(
        [[1 / zoom, 0, (width - width / zoom) * x], [0, 1 / zoom, (height - height / zoom) * 0.5]], np.float32
    )
    framed = cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return cast("Image", framed)
