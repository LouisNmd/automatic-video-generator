"""The format of the frame of a picture, and which window of the drawing it shows. Boxes are pixels of the drawing."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import numpy as np

from .elements import Box

DRAWING_WIDTH, DRAWING_HEIGHT = 1080, 1920
#: « large »: the picture is the block. « beside »: it shares it with a schema. « narrow »: a column next to it.
Layout = Literal["large", "beside", "narrow"]
_LARGE_FORMATS = ((880, 1000), (760, 1020), (700, 1030), (610, 1030))
_BESIDE_FORMATS = ((880, 540), (740, 580), (600, 600), (440, 620))
_NARROW_FORMAT = (430, 960)


def pixels(box: Sequence[float]) -> Box:
    """A box in thousandths → pixels of a 1080 × 1920 drawing."""
    return box[0] * 1.08, box[1] * 1.92, box[2] * 1.08, box[3] * 1.92


def frame_format(layout: Layout, heads: Sequence[Box], focus: Box | None, asked: bool) -> tuple[int, int]:
    """Width and height of the frame: the first format where what matters fits.

    Args:
        heads: the heads of the drawing, the largest first.
        focus: the object to show, if any.
        asked: the sheet names that object (else it is only the first one seen).
    """
    if layout == "narrow":
        return _NARROW_FORMAT
    if layout == "large":
        if focus is None:
            return _LARGE_FORMATS[0]
        needed = focus[3] - focus[1]
        # The object and the face together (without the top of the head: hat, hair) when a format allows it.
        together = [focus] + [(b[0], b[1] + 0.2 * (b[3] - b[1]), b[2], b[3]) for b in heads[:1]]
        spread = max(b[3] for b in together) - min(b[1] for b in together)
        needed = spread if spread < 0.95 * DRAWING_WIDTH * 1030 / 610 else needed
        formats, share = _LARGE_FORMATS, 0.95
    else:
        shown = [focus] if focus is not None and (asked or not heads) else []
        shown += heads[:2]
        shown = shown or [(0, 600, 1080, 1200)]
        needed = max(b[3] for b in shown) - min(b[1] for b in shown)
        formats, share = _BESIDE_FORMATS, 0.86
    for width, height in formats:
        if needed < share * DRAWING_WIDTH * height / width:
            break
    return width, height


def picture_window(width: float, height: float, heads: Sequence[Box], focus: Box | None, focus_weight: float) -> Box:
    """The window of the drawing for a ``width`` × ``height`` frame: full width, placed to keep the object then the
    two largest heads, with some air above."""
    aspect = width / height
    wide: float = DRAWING_WIDTH
    tall = wide / aspect
    if tall > DRAWING_HEIGHT:
        tall = DRAWING_HEIGHT
        wide = tall * aspect
    wanted = [(box, 1.0) for box in heads[:2]]
    if focus is not None:
        wanted.append((focus, focus_weight))
    if not wanted:
        wanted = [((250.0, 650.0, 830.0, 1270.0), 1.0)]
    best_score, best_top = None, 0.0
    for top in np.linspace(0, DRAWING_HEIGHT - tall, 60):
        score = 0.0
        for box, weight in wanted:
            high = box[3] - box[1]
            inside = max(0, min(box[3], top + tall) - max(box[1] - 0.10 * high, top)) / (1.10 * high)
            centred = 1 - abs((box[1] + box[3]) / 2 - (top + 0.46 * tall)) / tall
            score += weight * (inside + 0.25 * centred)
        if best_score is None or score > best_score:
            best_score, best_top = score, float(top)
    left = (DRAWING_WIDTH - wide) / 2
    return left, best_top, left + wide, best_top + tall


def project(window: Box, width: float, height: float, box: Box) -> Box:
    """A box of the drawing seen in a frame centred on the origin."""
    ratio = width / (window[2] - window[0])
    return (
        (box[0] - window[0]) * ratio - width / 2,
        (box[1] - window[1]) * ratio - height / 2,
        (box[2] - window[0]) * ratio - width / 2,
        (box[3] - window[1]) * ratio - height / 2,
    )
