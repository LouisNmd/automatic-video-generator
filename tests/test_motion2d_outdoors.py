"""Clouds, trees, birds and the seabed (#277): each effect is chosen by the words and found in the picture."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from video_pipeline.motion2d import ENGINE_VERSION
from video_pipeline.motion2d.foliage import has_foliage
from video_pipeline.motion2d.recipes import Decor
from video_pipeline.motion2d.sky import cloud_mask, has_birds, has_clouds, sky_mask
from video_pipeline.motion2d.underwater import has_underwater

H, W = 960, 540
HORIZON = 560
#: The decor is drawn on a 1080 x 1920 canvas: every coordinate of the test picture is doubled (the "wide" framing
#: crops a little, hence the margins of the checks below).
K = 2
SKY_END = (HORIZON - 60) * K
GROUND = (HORIZON + 30) * K
SKY_TEXT = "green hills under a blue sky with clouds"


def _landscape(clouds: bool = True, tree: bool = False) -> np.ndarray:
    """A blue sky (with white puffs and a sun disc), ink-edged hills and, optionally, a green tree (BGR)."""
    img = np.zeros((H, W, 3), np.uint8)
    for y in range(HORIZON):
        img[y] = (235 - y // 20, 190 - y // 30, 110)
    img[HORIZON - 20 :] = (50, 120, 80)
    cv2.line(img, (0, HORIZON - 20), (W, HORIZON - 20), (20, 20, 20), 4)
    if clouds:
        for cx, cy, r in ((150, 150, 55), (400, 240, 45), (270, 380, 65)):
            for dx, dy, k in ((0, 0, 1.0), (-0.9, 0.2, 0.8), (0.9, 0.25, 0.75), (0.3, -0.5, 0.8)):
                cv2.circle(img, (int(cx + dx * r), int(cy + dy * r)), int(k * r), (250, 250, 252), -1, cv2.LINE_AA)
    cv2.circle(img, (450, 80), 28, (150, 230, 255), -1, cv2.LINE_AA)  # the sun
    if tree:
        cv2.rectangle(img, (95, 640), (115, 760), (40, 70, 110), -1)
        cv2.circle(img, (105, 600), 60, (40, 150, 60), -1, cv2.LINE_AA)
        cv2.circle(img, (105, 600), 60, (20, 20, 20), 3, cv2.LINE_AA)
    return img


def _changed(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs(a.astype(int) - b.astype(int)).sum(axis=2) > 30


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("an underwater seabed with coral", True),
        ("a coral reef, submerged ruins", True),
        ("a calm sea at sunset", False),
        ("a seabed of sand", True),
        ("a snowy village", False),
    ],
)
def test_underwater_words(text: str, expected: bool) -> None:
    assert has_underwater(text) is expected


def test_words_choose_the_effects() -> None:
    assert has_clouds("a village under a blue sky")
    assert has_clouds("an island with a calm sea")
    assert not has_clouds("a candle-lit cellar")
    assert has_foliage("an olive grove on a hill")
    assert not has_foliage("a stone cellar")
    assert has_birds("seagulls over the harbour")
    assert has_birds("a calm sea under a pale sky")
    assert not has_birds("a calm sea under a starry sky at night")
    assert not has_birds("a stone cellar")


def test_the_sky_is_found_and_the_hills_are_not() -> None:
    sky = sky_mask(_landscape())
    assert sky is not None
    assert sky[: HORIZON - 40].mean() > 0.9
    assert sky[HORIZON:].sum() == 0


def test_clouds_drift_and_the_sun_and_the_hills_stay() -> None:
    decor = Decor(_landscape(), SKY_TEXT, True, "wide")
    assert decor.clouds is not None and decor.moves
    first, later = decor.frame(0.0), decor.frame(4.0)
    moved = _changed(first, later)
    assert moved[:SKY_END].sum() > 500, "the clouds drift"
    assert moved[GROUND:].sum() == 0, "the hills never move"
    assert moved[130:190, 850:950].sum() == 0, "the sun is a disc, not a cloud"


def test_nothing_is_invented_in_a_sky_without_clouds() -> None:
    img = _landscape(clouds=False)
    sky = sky_mask(img)
    assert sky is not None
    assert cloud_mask(img, sky) is None
    assert Decor(img, "green hills under a blue sky", True, "wide").clouds is None


def test_birds_fly_in_the_sky_only() -> None:
    decor = Decor(_landscape(clouds=False), "seagulls over green hills under a blue sky", True, "wide")
    assert decor.birds is not None
    moved = _changed(decor.frame(0.0), decor.frame(1.7))
    assert moved[:SKY_END].sum() > 50
    assert moved[GROUND:].sum() == 0, "a bird is hidden by the hills"


def test_a_tree_sways_and_the_trunk_foot_and_the_sky_stay() -> None:
    decor = Decor(_landscape(clouds=False, tree=True), "a lone green tree on a hill", True, "wide")
    assert decor.foliage is not None
    moved = _changed(decor.frame(0.0), decor.frame(1.0))
    assert moved[1080:1320, 60:360].sum() > 30, "the leaves sway"
    assert moved[:900].sum() == 0
    assert moved[1560:].sum() == 0, "the foot of the trunk stays planted"


def test_no_tree_in_the_words_means_no_swaying() -> None:
    assert Decor(_landscape(tree=True), "a stone cellar", True, "wide").foliage is None


def test_the_seabed_ripples_everywhere_and_skips_the_surface_effects() -> None:
    decor = Decor(_landscape(), "an underwater seabed with coral under blue water", True, "wide")
    assert decor.under is not None
    assert decor.water is None and decor.birds is None and decor.clouds is None and decor.foliage is None
    moved = _changed(decor.frame(0.0), decor.frame(1.5))
    assert moved.mean() > 0.02, "the whole picture ripples"
    drift = np.abs(decor.frame(1.5).astype(int) - decor.frame(0.0).astype(int)).mean()
    assert drift < 25, "gently: the picture stays readable"


@pytest.mark.parametrize(
    "text",
    [SKY_TEXT, "seagulls over green hills under a blue sky", "a lone green tree", "an underwater seabed"],
)
def test_every_effect_is_a_pure_function_of_the_time(text: str) -> None:
    a = Decor(_landscape(tree=True), text, True, "wide")
    b = Decor(_landscape(tree=True), text, True, "wide")
    assert np.array_equal(a.frame(2.3), b.frame(2.3))
    assert np.array_equal(a.frame(2.3), a.frame(2.3))


def test_the_engine_version_was_raised() -> None:
    assert ENGINE_VERSION >= 6, "scenes rendered before the sky, trees and seabed moved are redone (cost 0)"
