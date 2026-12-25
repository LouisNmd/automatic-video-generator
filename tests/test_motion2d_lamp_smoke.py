"""The smoke above an oil lamp waves; a pale thing above a lamp is not smoke (#473)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import Decor

#: The left part of the drawing of the ticket, not rescaled.
CROP = Path(__file__).parent / "fixtures" / "lampe_fumee.jpg"
TEXT, INK = "a study at night", (12, 14, 18)
#: The row of the drawing where the glass of the lamp ends.
MOUTH = 300 + 428


def _drawing() -> Image:
    """The crop back in a picture of the size of its drawing (756×1344)."""
    crop = cv2.imread(str(CROP))
    out = np.full((1344, 756, 3), (110, 115, 120), np.uint8)
    out[300 : 300 + crop.shape[0], : crop.shape[1]] = crop
    return out


def _bare() -> Image:
    """The same lamp under a plain wall: the smoke is gone."""
    out = _drawing()
    out[:MOUTH] = (60, 65, 75)
    return out


def _decor(picture: Image, **kw: object) -> Decor:
    return Decor(picture, TEXT, calm=True, duration=4.0, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize("lit", [True, False])
def test_the_smoke_waves_by_itself_and_nothing_else_of_the_room_moves(lit: bool) -> None:
    decor = _decor(_drawing(), lit=lit, survey=True)
    assert decor.seen is not None and "smoke" in decor.seen[0]
    [smoke] = decor.lamp_smokes
    a, b, c, d = smoke.box
    decor = _decor(_drawing(), lit=lit, chosen=("smoke",))
    frames = [decor.frame(t / 3) for t in range(6)]
    moved = np.max([np.abs(f.astype(int) - frames[0]).max(axis=2) for f in frames[1:]], axis=0)
    assert moved.max() > 30
    outside = moved.copy()
    outside[a:b, c:d] = 0
    assert outside.max() == 0
    assert moved[b - round(8 * decor.scale) :].max() == 0  # its foot and the rim of the glass stay
    covered = np.zeros(moved.shape, bool)
    covered[a:b, c:d] = smoke.alpha > 0
    far = cv2.dilate(covered.astype(np.uint8), np.ones((75, 75), np.uint8)) == 0
    assert np.array_equal(frames[3][far], decor.base[far])


def test_the_same_picture_twice_and_an_unticked_smoke_changes_no_pixel() -> None:
    one, two = (_decor(_drawing(), chosen=("smoke",)).frame(0.7) for _ in range(2))
    assert np.array_equal(one, two)
    still = _decor(_drawing(), chosen=())
    assert np.array_equal(still.frame(0.7), still.base)


def test_a_protected_zone_keeps_its_pixels() -> None:
    free = _decor(_drawing(), chosen=("smoke",))
    _, b, c, d = free.lamp_smokes[0].box
    keep = np.zeros(free.base.shape[:2], np.uint8)
    keep[b - 200 : b - 100, c:d] = 255
    decor = _decor(_drawing(), chosen=("smoke",), keep=keep)
    assert np.array_equal(decor.frame(0.9)[keep == 255], decor.base[keep == 255])


def _bottle(out: Image) -> None:
    cv2.rectangle(out, (100, 520), (160, 690), (215, 225, 215), -1)
    cv2.rectangle(out, (100, 520), (160, 690), INK, 4)
    cv2.rectangle(out, (118, 460), (142, 520), (215, 225, 215), -1)
    cv2.rectangle(out, (118, 460), (142, 520), INK, 4)


def _book(out: Image) -> None:
    cv2.rectangle(out, (60, 480), (220, 700), (235, 240, 242), -1)
    cv2.rectangle(out, (60, 480), (220, 700), INK, 4)


def _column(out: Image) -> None:
    cv2.rectangle(out, (118, 450), (140, 715), (175, 182, 185), -1)


def _ray(out: Image) -> None:
    cv2.line(out, (130, 715), (175, 450), (175, 182, 185), 16)


@pytest.mark.parametrize("paint", [None, _bottle, _book, _column, _ray])
def test_what_is_not_smoke_is_left_still(paint: object) -> None:
    picture = _bare()
    if callable(paint):
        paint(picture)
    decor = _decor(picture, survey=True)
    assert decor.seen is not None and "candles" in decor.seen[0]  # the lamp itself is there
    assert decor.lamp_smokes == []
    assert decor.seen[1]["smoke"] == "Aucune fumée trouvée dans le dessin."
