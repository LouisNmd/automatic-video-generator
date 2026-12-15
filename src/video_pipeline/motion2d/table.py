"""The layout table (#180): one table, no value per frame; sizes come from the box around each drawing.

The numbers are the ones Louis validated on the prototype (15 December 2026, « table de mise en place »). Nothing
else in the engine decides where a character stands or how big it is.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from .layer import Canvas

__all__ = [
    "CANVAS",
    "CHILD",
    "FPS_DEFAULT",
    "FRAMINGS",
    "ROW_WIDTH",
    "Framing",
    "box",
    "cover",
    "ground_line",
    "subject_scale",
]

#: The video format (the whole engine draws 1080 × 1920 frames).
CANVAS = Canvas(1080, 1920)
FPS_DEFAULT = 30
#: A child is this share of an adult.
CHILD = 0.82
#: Width of one person in a row of a crowd, as a share of the width: far row, middle row, front row.
ROW_WIDTH = {"far": 0.162, "middle": 0.20, "near": 0.306}


@dataclass(frozen=True)
class Framing:
    """What a framing asks for: how much of the picture the subject fills and where the ground is."""

    #: Share of the width a subject fills when it is not a whole standing character.
    width: float
    #: Share of the height a whole standing character fills (``None``: never, the width decides).
    height: float | None
    #: Where the feet stand, as a share of the height.
    ground: float
    #: How much the decor is enlarged beyond the frame (room for the camera).
    background: float
    #: Blur of the decor (pixels), a close-up only.
    blur: float = 0.0


FRAMINGS: dict[str, Framing] = {
    "close_up": Framing(width=0.90, height=None, ground=0.88, background=1.42, blur=7.0),
    "medium": Framing(width=0.78, height=0.45, ground=0.88, background=1.03),
    "wide": Framing(width=0.45, height=0.30, ground=0.84, background=1.03),
}


def box(mask: NDArray[np.bool_]) -> tuple[int, int, int, int]:
    """Left, top, right, bottom (excluded) of the opaque part of a drawing."""
    ys = np.where(mask.any(1))[0]
    xs = np.where(mask.any(0))[0]
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def cover(image_shape: tuple[int, ...], zoom: float, canvas: Canvas = CANVAS) -> float:
    """The scale at which an image covers the whole canvas, times ``zoom``."""
    h, w = image_shape[:2]
    return max(canvas.width / w, canvas.height / h) * zoom


def subject_scale(
    mask: NDArray[np.bool_], framing: str, child: bool = False, canvas: Canvas = CANVAS, cut_by_bottom: bool = False
) -> float:
    """Scale of a drawing: a whole standing character fills a share of the height, any other subject of the width.

    A character is « whole and standing » when it is at least 1.4 times taller than wide and does not touch the
    bottom of its picture. A close-up always goes by the width. A child is 82 % of an adult.
    """
    table = FRAMINGS[framing]
    x0, y0, x1, y1 = box(mask)
    standing = (y1 - y0) >= 1.4 * (x1 - x0) and not cut_by_bottom
    if framing != "close_up" and table.height is not None and standing:
        return table.height * canvas.height / (y1 - y0) * (CHILD if child else 1.0)
    return table.width * canvas.width / (x1 - x0)


def ground_line(framing: str, canvas: Canvas = CANVAS) -> float:
    """Height, in pixels, of the line where the feet stand."""
    return FRAMINGS[framing].ground * canvas.height
