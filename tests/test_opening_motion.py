"""The first scene of a video starts with the action already under way (#191). No network."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("cv2")

import numpy as np

from video_pipeline.layers import marks as layer_marks
from video_pipeline.motion2d.recipes import SceneInputs, blink, renderer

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
    images = {"decor": d.decor(), "profile": d.walker()}
    plain = renderer(_inputs("entrance", False, **images))
    opening = renderer(_inputs("entrance", True, **images))
    assert _gap(plain(0), plain(1)) < 0.01, "an ordinary arrival starts on an empty decor"
    assert _gap(opening(0), plain(0)) > 1, "the subject is already in the picture on the first frame"
    assert _movement(opening) > 0.3, "and it moves"
    on_word = opening(36)
    assert _gap(on_word, renderer(_inputs("entrance", False, **images))(36)) < 1.5, "still in place on the word"


@pytest.mark.slow
def test_the_walker_is_already_in_the_frame_and_walking_from_the_first_frame() -> None:
    images = {"decor": d.decor(), "walker": d.walker()}
    plain = renderer(_inputs("crossing", False, **images))
    opening = renderer(_inputs("crossing", True, **images))
    assert _gap(opening(0), plain(0)) > 0.5
    assert _movement(opening, 0, 8) > 0.3


@pytest.mark.slow
def test_the_crowd_is_clearly_agitated_from_the_start() -> None:
    images = {"decor": d.decor(), "crowd_far": d.crowd_row(), "crowd_near": d.crowd_row(), "standing": d.standing()}
    plain = renderer(_inputs("crowd", False, trigger=2.0, frames=90, **images))
    opening = renderer(_inputs("crowd", True, trigger=2.0, frames=90, **images))
    assert _movement(opening, 0, 20) > 1.5 * _movement(plain, 0, 20)


@pytest.mark.slow
def test_a_standing_character_breathes_more_visibly_from_the_start() -> None:
    images = {"decor": d.decor(), "standing": d.standing()}
    plain = renderer(_inputs("presence", False, **images))
    opening = renderer(_inputs("presence", True, **images))
    assert _movement(opening, 0, 20) > _movement(plain, 0, 20)


def test_the_eyes_open_at_once_and_the_head_does_not_turn() -> None:
    assert blink(0.0, True) == 1.0 and blink(0.1, True) == 0.5 and blink(0.3, True) == 0.0
    assert blink(0.0) == 0.0, "an ordinary scene does not start with closed eyes"
    images = {"decor": d.decor(), "face": d.face(), "face_closed": d.face(False)}
    opening = _inputs("closeup", True, frames=60, **images)
    opening.framing = "close_up"
    opening.marks["face"] = layer_marks.face_marks(d.face(), d.face(False), False)
    frame = renderer(opening)
    white = lambda img: int((np.abs(img.astype(int) - np.array([250, 250, 250])).sum(2) < 20).sum())  # noqa: E731
    assert white(frame(0)) < 0.2 * white(frame(12)), "closed on the first frame, open a few frames later"
    assert white(frame(12)) > 500


@pytest.mark.slow
def test_the_hand_is_already_moving_on_the_first_frame_and_lets_go_on_the_word() -> None:
    held, opened = d.hand(True), d.hand(False)
    marks = layer_marks.gesture_marks(held, opened, d.decor(), d.decor_with())

    def make(opening: bool) -> Any:
        inputs = _inputs(
            "gesture", opening, trigger=2.5, frames=120, decor=d.decor(), decor_object=d.decor_with(),
            hand=held, hand_open=opened,
        )  # fmt: skip
        inputs.marks["hand"] = marks
        return renderer(inputs)

    plain, opening = make(False), make(True)
    assert _gap(plain(0), plain(3)) < 0.01, "an ordinary gesture starts on a still decor"
    assert _gap(opening(0), plain(0)) > 1, "the hand is already in the picture"
    assert _movement(opening) > 0.3
    release = int(2.5 * 30) + 12
    assert _gap(opening(release), plain(release)) < 0.5, "the object lands on the same frame as before"


@pytest.mark.slow
def test_the_living_set_moves_from_the_first_frame() -> None:
    inputs = _inputs("living_set", True, decor=d.decor())
    inputs.decor_text = "a snowy village street with roofs"
    assert _movement(renderer(inputs), 0, 6) > 0
