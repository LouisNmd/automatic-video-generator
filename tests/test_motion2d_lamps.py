"""Lit plans without the old halo over the whole picture (#468). Synthetic drawings, no network."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("cv2")

import cv2

from tests.test_motion2d_candles import candle, room
from video_pipeline.engines.motion2d.recipes import Decor

LAMP, SLEEVE = (750, 700), (300, 1200)


def _orange(out: np.ndarray, x: int, y: int) -> None:
    colour = cv2.cvtColor(np.uint8([[[15, 200, 250]]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
    cv2.rectangle(out, (x - 30, y - 40), (x + 30, y + 40), colour, -1)


def _dark_room() -> np.ndarray:
    return np.full((1920, 1080, 3), (48, 52, 60), np.uint8)


def _moved(picture: np.ndarray, text: str) -> tuple[set[str], np.ndarray]:
    """The effects a lit plan plays by itself, and the pixels that change once the dust is left out."""
    auto = Decor(picture, text, lit=True)._automatic("")
    decor = Decor(picture, text, lit=True, chosen=tuple(auto - {"dust"}))
    frames = [decor.frame(t).astype(int) for t in (0.0, 0.37, 1.9)]
    return auto, np.max([np.abs(f - frames[0]).max(axis=2) for f in frames[1:]], axis=0)


@pytest.mark.parametrize("text", ["a study at night", "a study by the light of a lamp at night"])
def test_a_night_scene_with_nothing_drawn_that_shines_does_not_pulse(text: str) -> None:
    auto, moved = _moved(_dark_room(), text)
    assert auto == {"dust"} and moved.max() == 0


def test_only_the_named_and_drawn_lamp_moves() -> None:
    picture = _dark_room()
    _orange(picture, *LAMP)
    auto, moved = _moved(picture, "a study at night, an oil lamp on the desk")
    assert auto == {"dust", "windows"}
    ys, xs = np.nonzero(moved)
    assert len(ys) and abs(xs.mean() - LAMP[0]) < 30 and abs(ys.mean() - LAMP[1]) < 30
    assert moved[SLEEVE[1], SLEEVE[0]] == 0


def test_an_orange_sleeve_with_no_lamp_named_stays_still() -> None:
    picture = _dark_room()
    _orange(picture, *SLEEVE)
    auto, moved = _moved(picture, "a man in an orange coat at night")
    assert auto == {"dust"} and moved.max() == 0


def test_a_candle_is_not_played_a_second_time_as_a_lamp() -> None:
    picture = candle(room((48, 52, 60)), 500, 800)
    auto, moved = _moved(picture, "a candle and a lamp at night")
    assert "candles" in auto and "windows" not in auto
    assert moved.max() > 0
