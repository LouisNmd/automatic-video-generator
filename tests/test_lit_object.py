"""« Personnage éclairé » and « Objet éclairé » (#310, #382): one picture lit from one side. No network."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("cv2")

import numpy as np

from video_pipeline.engines.images.layers.marks import light_marks
from video_pipeline.engines.motion2d.recipes import SceneInputs, renderer


def _picture() -> np.ndarray[Any, Any]:
    picture = np.full((960, 540, 3), 30, np.uint8)
    picture[300:700, 40:200] = (120, 170, 235)
    return picture


@pytest.mark.parametrize("recipe", ["lit_object", "lit_character"])
@pytest.mark.parametrize("decor", ["a dark oak desk lit by a candle at night", "a grassy hillside at midday"])
def test_the_light_moves_the_same_way_on_every_run(recipe: str, decor: str) -> None:
    mark = light_marks("left").points["light"]
    inputs = SceneInputs(
        recipe=recipe, frames=30, fps=30, images={recipe: _picture()}, decor_text=decor, light=(mark.x, mark.y)
    )
    first, second = renderer(inputs), renderer(inputs)
    assert first(0).shape == (1920, 1080, 3)
    assert np.array_equal(first(12), second(12))
    assert not np.array_equal(first(3), first(15))
