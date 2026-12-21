"""The first scene of a video starts with the action already under way (#191). No network."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("cv2")

import numpy as np

from video_pipeline.motion2d.recipes import SceneInputs, renderer

from . import test_layers_drawings as d


def _inputs(recipe: str, opening: bool, trigger: float = 1.2, frames: int = 60, **images: Any) -> SceneInputs:
    return SceneInputs(
        recipe=recipe, framing="medium", frames=frames, fps=30, trigger=trigger, images=images, opening=opening
    )


def _gap(a: Any, b: Any) -> float:
    return float(np.abs(a.astype(int) - b.astype(int)).mean())


def _movement(frame: Any, first: int = 0, last: int = 6) -> float:
    return float(np.mean([_gap(frame(i + 1), frame(i)) for i in range(first, last)]))


@pytest.mark.slow
def test_the_arrival_is_already_in_view_and_moving_on_the_first_frame() -> None:
    images = {"decor": d.decor(), "profile": d.standing()}
    plain = renderer(_inputs("entrance", False, **images))
    opening = renderer(_inputs("entrance", True, **images))
    assert _gap(plain(0), plain(1)) < 0.01, "an ordinary arrival starts on an empty decor"
    assert _gap(opening(0), plain(0)) > 1, "the subject is already in the picture on the first frame"
    assert _movement(opening) > 0.3, "and it moves"
    on_word = opening(36)
    assert _gap(on_word, renderer(_inputs("entrance", False, **images))(36)) < 1.5, "still in place on the word"


@pytest.mark.slow
def test_a_standing_character_breathes_more_visibly_from_the_start() -> None:
    images = {"decor": d.decor(), "standing": d.standing()}
    plain = renderer(_inputs("presence", False, **images))
    opening = renderer(_inputs("presence", True, **images))
    assert _movement(opening, 0, 20) > _movement(plain, 0, 20)


@pytest.mark.slow
def test_the_living_set_moves_from_the_first_frame() -> None:
    inputs = _inputs("living_set", True, decor=d.decor())
    inputs.decor_text = "a snowy village street with roofs"
    assert _movement(renderer(inputs), 0, 6) > 0
