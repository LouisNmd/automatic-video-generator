"""The living sea (#273): the water of a decor is found in the picture and moves; nothing else does."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from video_pipeline.motion2d import ENGINE_VERSION
from video_pipeline.motion2d.nature import NEAR_SLIDE, Water, has_water, water_mask
from video_pipeline.motion2d.recipes import Decor, SceneInputs, living_set

SEA_TEXT = "a rocky Greek island with pale cliffs and a calm blue Mediterranean sea at sunset"
H, W = 960, 540
SEA_TOP, SEA_BOTTOM = 400, 760


def _scene(sky: tuple[int, int, int] = (60, 150, 235)) -> np.ndarray:
    """Sky, a thin ink horizon, a teal sea with wave marks, then ochre sand (BGR, 540 x 960)."""
    img = np.zeros((H, W, 3), np.uint8)
    img[:SEA_TOP] = sky
    img[SEA_TOP:SEA_BOTTOM] = (150, 150, 40)
    img[SEA_BOTTOM:] = (90, 150, 200)
    cv2.line(img, (0, SEA_TOP), (W, SEA_TOP), (20, 20, 20), 3)  # the horizon
    for y in range(SEA_TOP + 40, SEA_BOTTOM - 20, 45):  # wave marks, so the sea is not one flat colour
        cv2.line(img, (60, y), (200, y), (30, 40, 20), 2)
        cv2.line(img, (300, y + 12), (470, y + 12), (30, 40, 20), 2)
    return img


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (SEA_TEXT, True),
        ("a quiet river bend under willows", True),
        ("a harbour at dawn", True),
        ("a sandy seabed with an ancient shipwreck, murky blue water", True),
        ("an underwater cave", False),
        ("a sponge-fishing boat deck on a sunny sea, coiled ropes", True),
        ("a snowy village street at night", False),
        ("a portrait gallery in a museum", False),
        ("a dry desert with a seasonal market", False),
    ],
)
def test_has_water_reads_whole_words(text: str, expected: bool) -> None:
    assert has_water(text) is expected


def test_the_sea_is_found_and_the_sky_and_the_sand_are_not() -> None:
    mask = water_mask(_scene())
    assert mask is not None
    assert mask[SEA_TOP + 60 : SEA_BOTTOM - 60].mean() > 0.9
    assert mask[: SEA_TOP - 5].sum() == 0, "an orange sky is not water"
    assert mask[SEA_BOTTOM + 10 :].sum() == 0, "the sand below the shore is not water"


def test_a_blue_sky_is_never_water() -> None:
    mask = water_mask(_scene(sky=(190, 130, 60)))  # a clear blue sky above the ink horizon
    assert mask is not None
    assert mask[: SEA_TOP - 5].sum() == 0
    assert mask[SEA_TOP + 60 : SEA_BOTTOM - 60].mean() > 0.9


def test_a_picture_with_no_water_gives_no_mask() -> None:
    sand = np.zeros((H, W, 3), np.uint8)
    sand[:] = (90, 150, 200)
    assert water_mask(sand) is None


def test_a_puddle_is_not_a_sea() -> None:
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (90, 150, 200)
    img[600:640, 200:260] = (150, 150, 40)
    assert water_mask(img) is None


def test_a_boat_in_the_sea_stays_still() -> None:
    img = _scene()
    img[520:640, 180:360] = (40, 90, 130)  # a hull: brown, no water
    mask = water_mask(img)
    assert mask is not None
    assert mask[560:600, 220:320].sum() == 0


def _decor(text: str, img: np.ndarray | None = None) -> Decor:
    return Decor(_scene() if img is None else img, text, True, "wide")


def test_the_water_moves_and_only_the_water() -> None:
    # No sky word: the birds of #277 (a sea under a sky) would fly over the sky rows this test keeps still.
    decor = _decor("a calm blue Mediterranean lake with rocks")
    a, b = decor.frame(0.0), decor.frame(1.1)
    changed = np.abs(a.astype(int) - b.astype(int)).sum(axis=2) > 0
    assert changed.any(), "the sea must move between two instants"
    rows = np.where(changed.any(axis=1))[0]
    # The framing enlarges the decor by 3 %: the sea sits a little above and below its drawn rows, never in the sky.
    assert rows.min() > 0.30 * a.shape[0] and rows.max() < 0.85 * a.shape[0]
    assert changed[: int(0.30 * a.shape[0])].sum() == 0
    assert changed[int(0.85 * a.shape[0]) :].sum() == 0


def test_a_decor_without_a_water_word_does_not_move() -> None:
    decor = _decor("a dry hill under a pale evening sky")
    assert np.array_equal(decor.frame(0.0), decor.frame(2.3))
    assert not decor.moves


def test_a_decor_with_water_is_alive() -> None:
    assert _decor(SEA_TEXT).moves


def test_the_same_instant_gives_the_same_pixels() -> None:
    one, two = _decor(SEA_TEXT), _decor(SEA_TEXT)
    for t in (0.0, 0.37, 2.5):
        assert np.array_equal(one.frame(t), two.frame(t))
    assert np.array_equal(one.frame(1.0), one.frame(1.0)), "a frame does not depend on the ones drawn before"


def test_the_water_never_slides_further_than_the_limit() -> None:
    """A thick dark line drawn across the sea is moved by at most the near slide (a bound, not a target)."""
    img = _scene()
    img[SEA_TOP + 10 : SEA_BOTTOM - 10, 250:262] = (10, 10, 10)
    mask = water_mask(img)
    assert mask is not None
    water = Water(mask, (255, 255, 255))
    water.glints.items = []  # the glints are bright strokes that would hide the line
    row = 700
    positions = []
    for i in range(60):
        frame = img.copy()
        water.apply(frame, i / 30)
        dark = np.where(frame[row, :, :].sum(axis=1) < 90)[0]
        if len(dark):
            positions.append(float(dark.mean()))
    centre = 255.5
    assert positions, "the line is still there"
    assert max(abs(p - centre) for p in positions) <= NEAR_SLIDE + 1.5
    assert max(positions) - min(positions) > 1.0, "and it does move"


def test_a_one_scene_render_moves_the_water() -> None:
    inputs = SceneInputs(
        recipe="living_set",
        framing="wide",
        frames=30,
        fps=30,
        trigger=None,
        images={"decor": _scene()},
        decor_text=SEA_TEXT,
    )
    frame = living_set(inputs)
    assert not np.array_equal(frame(0), frame(20))


def test_the_engine_version_changes_the_cache_key() -> None:
    assert ENGINE_VERSION >= 5, "scenes rendered before the sea moved are redone (cost 0)"
