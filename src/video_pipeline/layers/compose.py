"""A free still image of a scene composed from its layer drawings (#179).

The tableau de scènes, the contact sheet, the cover and the validation need an image for every scene: this one is
composed from the layers, at the moment of the action, without any paid call. The real placement of the animated
render belongs to the render engine (#180); this is the same idea reduced to one frame, with fixed fractions.
"""

from __future__ import annotations

import cv2
import numpy as np

from ..motion2d import layer as lay
from ..staging import Recipe
from .analysis import Image, alpha_mask, bbox
from .checks import matte_of

__all__ = ["CANVAS", "compose_still"]

#: Size of the composed image (the video format).
CANVAS = lay.Canvas(1080, 1920)

#: Where the feet stand, as a share of the height, and how tall a standing character is.
GROUND = {"medium": 0.88, "wide": 0.84, "close_up": 0.88}
HEIGHT = {"medium": 0.45, "wide": 0.30, "close_up": 0.55}
#: Width of a person in a row of a crowd, as a share of the width (far row, near row).
ROW_WIDTH = {"far": 0.162, "near": 0.306}
#: A closeup fills this share of the width, over a decor blurred by this much.
CLOSEUP_WIDTH = 0.90
CLOSEUP_BLUR = 7


def _cover(decor: Image, blur: int = 0) -> Image:
    """The decor scaled to cover the canvas, cropped in the middle (and blurred for a close-up)."""
    h, w = decor.shape[:2]
    scale = max(CANVAS.width / w, CANVAS.height / h)
    big = cv2.resize(decor, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LANCZOS4)
    x0 = (big.shape[1] - CANVAS.width) // 2
    y0 = (big.shape[0] - CANVAS.height) // 2
    out = np.ascontiguousarray(big[y0 : y0 + CANVAS.height, x0 : x0 + CANVAS.width])
    return np.asarray(cv2.GaussianBlur(out, (0, 0), blur) if blur else out, dtype=np.uint8)


def _put_standing(frame: Image, layer: Image, height_share: float, ground_share: float, x_share: float = 0.5) -> None:
    """Stand a cut-out so that its feet touch the ground line, scaled to a share of the canvas height."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    scale = height_share * CANVAS.height / max(1, bottom - top)
    cut = layer[top:bottom, left:right]
    cut = lay.upscale(cut, scale, 0.15)
    x = x_share * CANVAS.width - cut.shape[1] / 2
    y = ground_share * CANVAS.height - cut.shape[0]
    lay.put(frame, cut, lay.pose(x, y))


def _put_row(frame: Image, layer: Image, per_person: float, count: int, bottom_share: float) -> None:
    """A row of people, as wide as ``count`` people, cut by the bottom of its line."""
    left, top, right, bottom = bbox(alpha_mask(layer))
    cut = layer[top:bottom, left:right]
    scale = min(1.4, per_person * CANVAS.width * count / max(1, cut.shape[1]))
    cut = lay.upscale(cut, scale, 0.15)
    x = (CANVAS.width - cut.shape[1]) / 2
    y = bottom_share * CANVAS.height - cut.shape[0]
    lay.put(frame, cut, lay.pose(x, y))


def compose_still(
    recipe: Recipe, framing: str, drawings: dict[str, Image], *, counts: tuple[int, int] = (7, 4)
) -> Image:
    """Compose the image of a scene at the moment of its action.

    Args:
        recipe: the plan type of the scene.
        framing: ``close_up``, ``medium`` or ``wide``.
        drawings: the BGR drawings by role: ``decor`` always; ``walker``, ``profile``, ``standing`` or ``face``
            for the subject; ``crowd_far`` / ``crowd_near`` for a crowd; ``decor_object`` for a gesture.
        counts: people in the far and near rows of a crowd.

    Returns:
        a BGR image of ``CANVAS`` size.

    Raises:
        KeyError: if a drawing the recipe needs is missing.
    """
    if recipe == "gesture":
        return _cover(drawings["decor_object"])
    if recipe == "closeup":
        frame = _cover(drawings["decor"], CLOSEUP_BLUR)
        left, top, right, bottom = bbox(alpha_mask(matte_of(drawings["face"])))
        layer = matte_of(drawings["face"])[top:bottom, left:right]
        layer = lay.upscale(layer, CLOSEUP_WIDTH * CANVAS.width / max(1, right - left), 0.15)
        lay.put(frame, layer, lay.pose((CANVAS.width - layer.shape[1]) / 2, CANVAS.height - layer.shape[0] + 30))
        return frame
    frame = _cover(drawings["decor"])
    ground = GROUND.get(framing, 0.88)
    height = HEIGHT.get(framing, 0.45)
    if recipe == "crowd":
        _put_row(frame, matte_of(drawings["crowd_far"]), ROW_WIDTH["far"], counts[0], 0.69)
        if "standing" in drawings:
            _put_standing(frame, matte_of(drawings["standing"]), height, ground + 0.15)
        _put_row(frame, matte_of(drawings["crowd_near"]), ROW_WIDTH["near"], counts[1], 1.10)
        return frame
    for role in ("walker", "profile", "standing"):
        if role in drawings:
            _put_standing(frame, matte_of(drawings[role]), height, ground)
            break
    return frame
