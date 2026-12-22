"""A free still image of a scene composed from its layer drawings (#179).

The tableau de scènes, the contact sheet, the cover and the validation need an image for every scene: this one is
composed from the layers, at the moment of the action, without any paid call. The real placement of the animated
render belongs to the render engine (#180); this is the same idea reduced to one frame, with fixed fractions.
"""

from __future__ import annotations

import cv2
import numpy as np

from ..motion2d import layer as lay
from .analysis import Image, alpha_mask, bbox
from .checks import matte_of

__all__ = ["CANVAS", "compose_still"]

#: Size of the composed image (the video format).
CANVAS = lay.Canvas(1080, 1920)

#: Where the feet stand, as a share of the height, and how tall a standing character is.
GROUND = {"medium": 0.88, "wide": 0.84, "close_up": 0.88}
HEIGHT = {"medium": 0.45, "wide": 0.30, "close_up": 0.55}


def _cover(decor: Image) -> Image:
    """The decor scaled to cover the canvas, cropped in the middle."""
    h, w = decor.shape[:2]
    scale = max(CANVAS.width / w, CANVAS.height / h)
    big = cv2.resize(decor, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4)
    x0 = (big.shape[1] - CANVAS.width) // 2
    y0 = (big.shape[0] - CANVAS.height) // 2
    return np.asarray(np.ascontiguousarray(big[y0 : y0 + CANVAS.height, x0 : x0 + CANVAS.width]), dtype=np.uint8)


def _put_standing(frame: Image, layer: Image, height_share: float, ground_share: float) -> None:
    """Stand a cut-out so that its feet touch the ground line, scaled to a share of the canvas height."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    scale = height_share * CANVAS.height / max(1, bottom - top)
    cut = layer[top:bottom, left:right]
    cut = lay.upscale(cut, scale, 0.15)
    x = 0.5 * CANVAS.width - cut.shape[1] / 2
    y = ground_share * CANVAS.height - cut.shape[0]
    lay.put(frame, cut, lay.pose(x, y))


def compose_still(framing: str, drawings: dict[str, Image]) -> Image:
    """Compose the image of a scene at the moment of its action.

    Args:
        framing: ``close_up``, ``medium`` or ``wide``.
        drawings: the BGR drawings by role: ``scene`` alone (a whole picture), else ``decor``, with ``profile`` or
            ``standing`` for the subject.

    Returns:
        a BGR image of ``CANVAS`` size.

    Raises:
        KeyError: without a decor.
    """
    for whole in ("scene", "lit_object"):
        if whole in drawings:
            return _cover(drawings[whole])  # a whole picture: nothing to put on it (#290, #310)
    frame = _cover(drawings["decor"])
    for role in ("profile", "standing"):
        if role in drawings:
            _put_standing(frame, matte_of(drawings[role]), HEIGHT.get(framing, 0.45), GROUND.get(framing, 0.88))
            break
    return frame
