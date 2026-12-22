"""Rain on the 2D decors (#316)."""

from __future__ import annotations

import numpy as np
import pytest

from video_pipeline.motion2d.ambience import RAIN_PROFILES, Rain, rain_intensity
from video_pipeline.motion2d.recipes import Decor
from video_pipeline.motion2d.table import CANVAS

from . import test_layers_drawings as d


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a rainy street at night", "medium"),
        ("a port in the drizzle", "drizzle"),
        ("a field in a thunderstorm", "heavy"),
        ("a train under a rainbow, a man in a raincoat on rough terrain", None),
        ("a cosy room, rain on the window", None),
        ("a snowy road in the rain", None),
        ("a snowy road, sleet", "medium"),
    ],
)
def test_the_words_of_the_decor_decide(text: str, expected: str | None) -> None:
    assert rain_intensity(text) == expected


def test_the_streaks_are_the_same_at_the_same_instant_and_fall() -> None:
    rain = Rain(CANVAS, *RAIN_PROFILES["medium"][1], seed=3)
    frames = [np.full((CANVAS.height, CANVAS.width, 3), 60, np.uint8) for _ in range(3)]
    rain.draw(frames[0], 0.5)
    rain.draw(frames[1], 0.5)
    rain.draw(frames[2], 0.6)
    assert np.array_equal(frames[0], frames[1]) and not np.array_equal(frames[0], frames[2])


def test_a_decor_without_rain_is_unchanged_and_a_rainy_one_moves() -> None:
    dry = Decor(d.decor(), "a street", True, "medium")
    wet = Decor(d.decor(), "a rainy street", True, "medium")
    assert not dry.rain and wet.rain and wet.moves
    assert not np.array_equal(dry.frame(0.2), wet.frame(0.2))
    assert Decor(d.decor(), "a rainy street", False, "medium").rain, "behind a standing character too"
    assert not Decor(d.decor(), "a reef under the rain, underwater", True, "medium").rain
