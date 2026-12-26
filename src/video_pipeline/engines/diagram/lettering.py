"""Inked text: titles, labels and signs, in Titan One."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import cache

import cv2
import numpy as np

from ...core.config import resource_path
from .arrays import Colour, Image
from .ink import fill, rounded_rect, stroke
from .palette import CREAM, INK, RED, YELLOW, bgr
from .sprite import Sprite, disc, over, solid

FONT = "assets/fonts/TitanOne-Regular.ttf"
#: A label that is the name of a colour takes that colour.
WORD_COLOURS = {
    "ROUGE": "#e8412c",
    "ORANGE": "#f58a1f",
    "JAUNE": "#ffd21f",
    "VERT": "#3fb556",
    "BLEU": "#2f7de8",
    "VIOLET": "#8a45d8",
    "BLANC": "#ffffff",
    "NOIR": "#1b1720",
    "ROSE": "#f27aa8",
    "BRUN": "#8a5a35",
    "GRIS": "#9a96a0",
    "OR": "#e0a92a",
}
#: Margins, corner radius, outline width and offset of the hard shadow of a label.
_PAD_X, _PAD_Y, _CORNER, _OUTLINE, _SHADOW = 34, 22, 16, 7, 9


class FontMissingError(RuntimeError):
    """The font of the labels is not there: OpenCV would silently write with another one."""


@cache
def font(path: str = FONT) -> cv2.FontFace:
    found = resource_path(path)
    if not found.is_file():
        raise FontMissingError(f"Police introuvable : {found}. Réinstallez l'application.")
    return cv2.FontFace(str(found))


def _mask(text: str, size: int) -> Image:
    """The text in white on black, with a margin around it."""
    x, y, width, height = cv2.getTextSize((10, 10), text, (0, 0), font(), size)
    pad = int(size * 0.35) + 8
    image = np.zeros((height + 2 * pad, width + 2 * pad, 3), np.uint8)
    written = cv2.putText(image, text, (pad - x, pad - y), (255, 255, 255), font(), size)[1]
    return np.asarray(written[..., 0], dtype=np.uint8)


def text_sprite(
    text: str,
    size: int,
    colour: Colour = CREAM,
    outline: int = 0,
    outline_colour: Colour = INK,
) -> Sprite:
    """Bare text, outlined when ``outline`` is a width."""
    alpha = _mask(text, size)
    if not outline:
        return Sprite(solid(alpha, colour))
    alpha = np.asarray(cv2.copyMakeBorder(alpha, *(outline,) * 4, cv2.BORDER_CONSTANT, value=(0,)), dtype=np.uint8)
    around = np.asarray(cv2.dilate(alpha, disc(outline)), dtype=np.uint8)
    return Sprite(over(solid(around, outline_colour), solid(alpha, colour)))


def _width(text: str, size: int) -> int:
    """The width of a label holding ``text`` on one line."""
    return int(cv2.getTextSize((9, 9), text, (0, 0), font(), size)[2]) + 86


def _fit(text: str, size: int, max_width: float, min_size: int) -> tuple[list[str], int]:
    """One or two lines, then as small as needed (never under ``min_size``)."""
    lines = [text]
    words = text.split()
    if _width(text, size) > max_width and len(words) > 1:
        cut = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
        lines = [" ".join(words[:cut]), " ".join(words[cut:])]
    while max(_width(line, size) for line in lines) > max_width and size > min_size:
        size -= 2
    return lines, size


def _inked(line: str, size: int) -> Image:
    """The mask of a line cut to the ink."""
    alpha = _mask(line, size)
    rows = np.where(alpha.max(1) > 40)[0]
    columns = np.where(alpha.max(0) > 40)[0]
    return alpha[rows.min() : rows.max() + 1, columns.min() : columns.max() + 1]


def label(
    text: str,
    size: int = 72,
    background: Colour | None = None,
    max_width: float = 900,
    colour: Colour | None = None,
    min_size: int = 46,
) -> Sprite:
    """An inked label. The name of a colour takes it; the text goes on two lines, then shrinks, until it fits."""
    if background is None:
        background = bgr(WORD_COLOURS[text]) if text in WORD_COLOURS else YELLOW
    luminance = 0.114 * background[0] + 0.587 * background[1] + 0.299 * background[2]
    ink = colour or (INK if luminance > 120 else CREAM)
    lines, size = _fit(text, size, max_width, min_size)
    masks = [_inked(line, size) for line in lines]
    gap = int(size * 0.24)
    widest = max(mask.shape[1] for mask in masks)
    tall = sum(mask.shape[0] for mask in masks) + gap * (len(masks) - 1)
    margin = _OUTLINE + 4
    width, height = widest + 2 * _PAD_X, tall + 2 * _PAD_Y
    image = np.zeros((height + 2 * margin + _SHADOW, width + 2 * margin + _SHADOW, 4), np.uint8)
    edge = (*INK, 255)
    shadow = rounded_rect(margin + _SHADOW, margin + _SHADOW, width, height, _CORNER)
    fill(image, shadow, edge, edge, _OUTLINE)
    fill(image, rounded_rect(margin, margin, width, height, _CORNER), (*background, 255), edge, _OUTLINE)
    y = margin + _PAD_Y
    for mask in masks:
        x = margin + (width - mask.shape[1]) // 2
        window = image[y : y + mask.shape[0], x : x + mask.shape[1]]
        window[:] = over(window, solid(mask, ink))
        y += mask.shape[0] + gap
    sprite = Sprite(image, ((width + 2 * margin) / 2, (height + 2 * margin) / 2))
    top = _PAD_Y - height / 2
    for mask in masks:
        sprite.lines.append((top + mask.shape[0] / 2, mask.shape[1] / 2))
        top += mask.shape[0] + gap
    return sprite


def matching_labels(
    texts: Sequence[str],
    size: int,
    max_width: float,
    min_size: int,
    background: Callable[[str], Colour | None],
) -> list[Sprite]:
    """Labels of one same text size, small enough for the longest."""
    while size > min_size and any(
        label(text, size, background(text), max_width=9999).width > max_width + 20 for text in texts
    ):
        size -= 2
    return [label(text, size, background(text), max_width=max(max_width, 120), min_size=min_size) for text in texts]


def sign(operator: str, on_paper: bool) -> Sprite:
    """The big « = » or « ≠ » between two things."""
    if operator != "≠":
        return text_sprite("=", 150, INK if on_paper else YELLOW, 12, CREAM if on_paper else INK)
    alpha = np.asarray(cv2.copyMakeBorder(_mask("=", 150), 34, 34, 26, 26, cv2.BORDER_CONSTANT, value=(0,)), np.uint8)
    rows, columns = np.where(alpha > 60)
    x, y = (columns.min() + columns.max()) / 2, (rows.min() + rows.max()) / 2
    stroke(alpha, np.array([(x - 26, y + 66), (x + 26, y - 66)]), 255, 24)
    around = np.asarray(cv2.dilate(alpha, disc(12)), dtype=np.uint8)
    return Sprite(over(solid(around, CREAM), solid(alpha, RED)), (float(x), float(y)))
