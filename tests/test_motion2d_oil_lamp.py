"""The flame of an oil lamp is animated like a candle's; other glasses and glints are left alone (#472)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d.candles import find_flames
from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import Decor

#: The lamp cut out of the drawing of the ticket, not rescaled.
CROP = Path(__file__).parent / "fixtures" / "lampe_petrole.jpg"
INK, HOT, WARM = (12, 14, 18), (190, 255, 255), (130, 200, 245)


def _drawing(scale: float = 1.0) -> Image:
    """The lamp back in a picture of the size of its drawing (756×1344): the flame sizes depend on the width."""
    crop = cv2.imread(str(CROP))
    out = np.full((1344, 756, 3), (110, 115, 120), np.uint8)
    out[600 : 600 + crop.shape[0], 200 : 200 + crop.shape[1]] = crop
    return np.asarray(cv2.resize(out, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), np.uint8)


@pytest.mark.parametrize("scale", [0.5, 1.0, 1.5])
def test_the_flame_of_the_lamp_is_found_once(scale: float) -> None:
    [flame] = find_flames(_drawing(scale))
    assert flame.glass
    assert (
        abs(flame.x + flame.w / 2 - 312 * scale) <= 8 * scale and abs(flame.y + flame.h / 2 - 852 * scale) <= 20 * scale
    )


def _room() -> Image:
    return np.full((1920, 1080, 3), (60, 70, 80), np.uint8)


def _heart(out: Image, x: int = 540, y: int = 900) -> None:
    cv2.ellipse(out, (x, y), (6, 15), 0, 0, 360, HOT, -1)


def _negatives() -> dict[str, Image]:
    eye, loupe, vial, bulb, glint, window = (_room() for _ in range(6))
    cv2.ellipse(eye, (540, 900), (60, 30), 0, 0, 360, (240, 240, 240), -1)
    cv2.circle(eye, (540, 900), 22, (40, 60, 90), -1)
    _heart(eye)
    cv2.circle(loupe, (540, 900), 90, (230, 225, 215), -1)  # a cold glass
    cv2.circle(loupe, (540, 900), 90, INK, 8)
    _heart(loupe)
    cv2.rectangle(vial, (500, 760), (580, 1000), (225, 235, 205), -1)  # clear glass, no flame in it
    cv2.rectangle(vial, (500, 760), (580, 1000), INK, 6)
    cv2.line(vial, (515, 780), (515, 960), (255, 255, 255), 6)
    cv2.circle(bulb, (540, 900), 70, WARM, -1)  # lit, but with no burner under its filament
    cv2.circle(bulb, (540, 900), 70, INK, 6)
    _heart(bulb)
    cv2.rectangle(glint, (400, 700), (700, 1100), (90, 60, 40), -1)
    _heart(glint)
    cv2.rectangle(window, (400, 700), (700, 1100), WARM, -1)
    cv2.rectangle(window, (400, 700), (700, 1100), INK, 8)
    cv2.line(window, (550, 700), (550, 1100), INK, 8)
    cv2.line(window, (400, 900), (700, 900), INK, 8)
    return {"eye": eye, "loupe": loupe, "vial": vial, "bulb": bulb, "glint": glint, "window": window}


def test_what_is_not_a_lamp_is_left_alone() -> None:
    for name, picture in _negatives().items():
        assert find_flames(picture) == [], name


@pytest.mark.parametrize("lit", [True, False])
def test_the_lamp_plays_by_itself_and_only_around_its_flame(lit: bool) -> None:
    picture = _drawing()
    decor = Decor(picture, "an oil lamp on a desk at night", lit=lit, calm=True, duration=4.0, survey=True)
    assert decor.seen is not None and "candles" in decor.seen[0]
    decor = Decor(picture, "an oil lamp on a desk at night", lit=lit, calm=True, duration=4.0, chosen=("candles",))
    frames = [decor.frame(t / 7).astype(int) for t in range(8)]
    moved = np.max([np.abs(f - frames[0]).max(axis=2) for f in frames[1:]], axis=0)
    assert moved.max() > 10
    [flame] = find_flames(decor.base)
    ys, xs = np.nonzero(moved > 3)
    reach = 8 * flame.h
    assert np.abs(xs - flame.x).max() < reach and np.abs(ys - flame.y).max() < reach
