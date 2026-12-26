"""Pieces of a drawing ready to be laid on the diagram: in a frame, or cut out as a sticker."""

from __future__ import annotations

import math

import cv2
import numpy as np

from .arrays import Colour, Image, Points
from .ink import fill, rounded_rect
from .palette import CREAM, INK
from .sprite import Sprite, disc, over, solid

#: Pixels of a box in the drawing: x0, y0, x1, y1.
PixelBox = tuple[float, float, float, float]
#: Room left around a frame for its blurred shadow.
_MARGIN = 60


class Frame(Sprite):
    """A framed piece of a drawing, which can take another image of the same drawing."""

    def __init__(
        self,
        image: Image,
        blank: Image,
        window: Image,
        inset: int,
        box: PixelBox,
        inner: tuple[int, int],
        visible: tuple[int, int],
    ) -> None:
        super().__init__(image)
        #: The frame without its picture, the mask of the picture (3 channels) and where it goes.
        self.blank, self.window, self.inset = blank, window, inset
        #: The box of the drawing shown, and its size in the frame.
        self.box, self.inner = box, inner
        #: Width and height of the frame without its shadow margin.
        self.visible = visible


def _piece(image: Image, box: PixelBox, width: int, height: int) -> Image:
    """The box of the drawing at the size wanted, sharpened a little when it is enlarged."""
    x0, y0, x1, _ = box
    ratio = width / (x1 - x0)
    piece = cv2.warpAffine(
        image,
        np.array([[ratio, 0, -x0 * ratio], [0, ratio, -y0 * ratio]], float),
        (width, height),
        flags=cv2.INTER_AREA if ratio < 0.8 else cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if ratio > 1.35:
        piece = cv2.addWeighted(piece, 1.5, cv2.GaussianBlur(piece, (0, 0), 1.1 * ratio), -0.5, 0)
    return np.asarray(piece, dtype=np.uint8)


def _filled(blank: Image, piece: Image, window: Image, inset: int) -> Image:
    """``blank`` with ``piece`` in its window, written in place."""
    height, width = piece.shape[:2]
    region = blank[inset : inset + height, inset : inset + width]
    kept = cv2.multiply(region[..., :3], cv2.bitwise_not(window), scale=1 / 255.0)
    region[..., :3] = cv2.add(kept, cv2.multiply(piece, window, scale=1 / 255.0))
    return blank


def _outline(x: float, y: float, width: float, height: float, radius: float, circle: bool) -> Points:
    if not circle:
        return rounded_rect(x, y, width, height, radius)
    angles = np.linspace(0, 2 * math.pi, 140, endpoint=False)
    return np.array(
        [(x + width / 2 + width / 2 * math.cos(a), y + height / 2 + height / 2 * math.sin(a)) for a in angles]
    )


def framed(
    image: Image,
    box: PixelBox,
    width: int,
    height: int,
    colour: Colour = CREAM,
    border: int = 15,
    radius: float = 26,
    circle: bool = False,
    outline: int = 8,
) -> Frame:
    """The box of ``image`` at ``width`` × ``height`` in a light inked frame with its shadow."""
    wide, tall = width + 2 * border, height + 2 * border
    size = (wide + 2 * _MARGIN, tall + 2 * _MARGIN)
    card = np.zeros((size[1], size[0], 4), np.uint8)
    shadow = np.zeros((size[1] // 4, size[0] // 4), np.uint8)
    cast = _outline((_MARGIN + 10) / 4, (_MARGIN + 20) / 4, wide / 4, tall / 4, radius / 4, circle)
    fill(shadow, cast, (255,))
    card[..., 3] = cv2.convertScaleAbs(cv2.resize(cv2.GaussianBlur(shadow, (0, 0), 6), size), alpha=0.42)
    rim = _outline(_MARGIN, _MARGIN, wide, tall, radius + border * 0.6, circle)
    paper, edge = (*colour, 255), (*INK, 255)
    fill(card, rim, paper, edge, outline * 2)
    fill(card, rim, paper)
    fill(card, _outline(_MARGIN + border, _MARGIN + border, width, height, radius, circle), edge, edge, 6)
    mask = np.zeros((height, width), np.uint8)
    fill(mask, _outline(0, 0, width - 1, height - 1, radius, circle), (255,))
    window = np.asarray(cv2.merge([mask] * 3), dtype=np.uint8)
    blank, inset = card.copy(), _MARGIN + border
    filled = _filled(card, _piece(image, box, width, height), window, inset)
    return Frame(filled, blank, window, inset, box, (width, height), (wide, tall))


def framed_again(frame: Frame, image: Image) -> Frame:
    """The same frame around another image of the drawing: the same image gives the same pixels."""
    filled = _filled(frame.blank.copy(), _piece(image, frame.box, *frame.inner), frame.window, frame.inset)
    return Frame(filled, frame.blank, frame.window, frame.inset, frame.box, frame.inner, frame.visible)


def sticker(image: Image, mask: Image, origin: tuple[int, int], size: float, border: int = 11) -> Sprite:
    """An object cut out of the drawing, ringed in light then in ink, as on the thumbnails.

    Args:
        mask: where the object is, in the window of ``image`` whose top left corner is ``origin``.
        size: its longest side once laid.
    """
    left, top = origin
    rows, columns = np.where(mask > 60)
    y0, y1 = max(0, int(rows.min()) - 2), int(rows.max()) + 3
    x0, x1 = max(0, int(columns.min()) - 2), int(columns.max()) + 3
    mask = mask[y0:y1, x0:x1]
    cut = image[top + y0 : top + y0 + mask.shape[0], left + x0 : left + x0 + mask.shape[1]]
    ratio = size / max(cut.shape[:2])
    how = cv2.INTER_AREA if ratio < 1 else cv2.INTER_CUBIC
    piece = np.asarray(cv2.resize(cut, None, fx=ratio, fy=ratio, interpolation=how), dtype=np.uint8)
    mask = np.asarray(cv2.resize(mask, (piece.shape[1], piece.shape[0]), interpolation=how), dtype=np.uint8)
    pad = border + 14
    piece = np.asarray(cv2.copyMakeBorder(piece, pad, pad, pad, pad, cv2.BORDER_REPLICATE), dtype=np.uint8)
    mask = np.asarray(cv2.copyMakeBorder(mask, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0,)), dtype=np.uint8)
    light = np.asarray(cv2.dilate(mask, disc(border)), dtype=np.uint8)
    dark = np.asarray(cv2.dilate(light, disc(5)), dtype=np.uint8)
    share = mask[..., None] / 255.0
    premultiplied = np.dstack([piece * share, mask.astype(np.float32)]).astype(np.uint8)
    return Sprite(over(over(solid(dark, INK), solid(light, CREAM)), premultiplied))
