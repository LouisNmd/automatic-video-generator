"""Synthetic drawings for the layers tests (#179): flat green backgrounds, ink outlines, no network."""

from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray

Image = NDArray[np.uint8]

W, H = 540, 960
GREEN = (0, 255, 0)
INK = (14, 14, 16)
CLOTH = (150, 110, 70)
SKIN = (140, 170, 225)


def green() -> Image:
    return np.full((H, W, 3), GREEN, np.uint8)


def _poly(img: Image, points: list[tuple[int, int]], color: tuple[int, int, int]) -> None:
    pts = np.array(points, np.int32)
    cv2.fillPoly(img, [pts], color)
    cv2.polylines(img, [pts], True, INK, 4, cv2.LINE_AA)


#: Where the legs of the synthetic walker part (found by hand from the polygons below).
WALKER_GROUND = 899
WALKER_TOP = 150
WALKER_CROTCH_Y = 580  # the two legs touch at the bottom of the torso, then spread apart


def walker(dress: bool = False, shift: int = 0) -> Image:
    """A person in strict side profile, facing left, mid-stride: one leg forward, one back, green between."""
    img = green()
    _poly(img, [(250 + shift, 270), (340 + shift, 270), (350 + shift, 580), (240 + shift, 580)], CLOTH)  # torso
    cv2.circle(img, (290 + shift, 220), 70, SKIN, -1, cv2.LINE_AA)
    cv2.circle(img, (290 + shift, 220), 70, INK, 4, cv2.LINE_AA)
    if dress:
        _poly(img, [(240 + shift, 570), (350 + shift, 570), (400 + shift, 899), (190 + shift, 899)], CLOTH)
    else:
        _poly(img, [(260 + shift, 580), (300 + shift, 580), (240 + shift, 899), (180 + shift, 899)], (90, 60, 40))
        _poly(img, [(300 + shift, 580), (340 + shift, 580), (430 + shift, 899), (370 + shift, 899)], (90, 60, 40))
    return img


def standing(width: int = 160) -> Image:
    img = green()
    _poly(
        img, [(270 - width // 2, 270), (270 + width // 2, 270), (270 + width // 2, 880), (270 - width // 2, 880)], CLOTH
    )
    cv2.circle(img, (270, 220), 70, SKIN, -1, cv2.LINE_AA)
    cv2.circle(img, (270, 220), 70, INK, 4, cv2.LINE_AA)
    return img


def crowd_row() -> Image:
    """Seven people side by side, cut by the bottom of the picture."""
    img = green()
    for i in range(7):
        x = 40 + i * 72
        cv2.circle(img, (x + 30, 760), 28, SKIN, -1, cv2.LINE_AA)
        cv2.rectangle(img, (x, 790), (x + 60, H - 1), CLOTH, -1)
    return img


def face(eyes_open: bool = True, shift: int = 0) -> Image:
    """A bust seen from the front, cut by the bottom of the picture, with two eyes."""
    img = green()
    cv2.ellipse(img, (270, 800), (230, 330), 0, 0, 360, SKIN, -1, cv2.LINE_AA)
    cv2.ellipse(img, (270, 800), (230, 330), 0, 0, 360, INK, 4, cv2.LINE_AA)
    for x in (200, 340):
        if eyes_open:
            cv2.ellipse(img, (x, 640 + shift), (40, 24), 0, 0, 360, (250, 250, 250), -1, cv2.LINE_AA)
            cv2.circle(img, (x, 640 + shift), 10, INK, -1, cv2.LINE_AA)
        else:
            cv2.line(img, (x - 40, 640 + shift), (x + 40, 640 + shift), INK, 5, cv2.LINE_AA)
    return img


def cat_bust() -> Image:
    """A bust with two pointed ears: the ears, head and neck are found from the silhouette alone."""
    img = green()
    cv2.ellipse(img, (270, 820), (210, 300), 0, 0, 360, (90, 130, 190), -1, cv2.LINE_AA)
    for x in (140, 400):
        _poly(img, [(x - 50, 560), (x, 400), (x + 50, 560)], (90, 130, 190))
    return img


def hand(holding: bool, thumb_shift: int = 0) -> Image:
    """A sleeve from the top, a hand and its thumb; holding a paper, or open with the fingers spread."""
    img = green()
    cv2.rectangle(img, (230, 0), (310, 260), CLOTH, -1)
    cv2.ellipse(img, (270, 320), (70, 60), 0, 0, 360, SKIN, -1, cv2.LINE_AA)
    cv2.ellipse(img, (330 + thumb_shift, 350 + thumb_shift), (22, 40), 20, 0, 360, SKIN, -1, cv2.LINE_AA)
    if holding:
        cv2.rectangle(img, (240, 360), (360, 470), (235, 235, 240), -1)
        cv2.rectangle(img, (240, 360), (360, 470), INK, 3)
    else:
        for k in range(3):
            cv2.rectangle(img, (215 + k * 22, 380), (235 + k * 22, 450), SKIN, -1)
    return img


def decor(seed: int = 0) -> Image:
    """A place with no character and no green: a sky, a floor, a few blocks."""
    img = np.zeros((H, W, 3), np.uint8)
    img[:, :] = (200 - seed * 10, 170, 130)
    img[620:, :] = (90, 110 + seed * 10, 150)
    cv2.rectangle(img, (40, 200), (200, 560), (60, 70, 110), -1)
    cv2.rectangle(img, (340, 260), (500, 560), (110, 90, 70), -1)
    return img


def decor_with(box: tuple[int, int, int, int] = (230, 760, 330, 820)) -> Image:
    """The same place with a red object on the floor."""
    img = decor()
    cv2.rectangle(img, (box[0], box[1]), (box[2], box[3]), (40, 40, 220), -1)
    cv2.rectangle(img, (box[0], box[1]), (box[2], box[3]), INK, 3)
    return img
