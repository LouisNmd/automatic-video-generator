"""A sky seen through a window and a drawn smoke (#394). Pictures drawn by code, no network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.images.layers.models import LayersIndex, SceneLayers
from video_pipeline.engines.motion2d import scene2d_effects
from video_pipeline.engines.motion2d.recipes import Decor
from video_pipeline.engines.motion2d.skyfind import find_sky

H, W = 1920, 1080
INK = (25, 20, 20)
ROOM = "a study with an open window on a blue sky, a village chimney smoking"
#: The window, the smoke column inside it and a strip of wall above it.
WINDOW = (slice(360, 1040), slice(560, 1000))
SMOKE_TOP, SMOKE_FOOT = slice(600, 700), slice(905, 930)
WALL = slice(0, 330)


def _cloud(img: np.ndarray, x: int, y: int, r: int) -> None:
    for dx, dy, k in ((0, 0, 1.0), (-0.9, 0.2, 0.75), (0.9, 0.25, 0.7)):
        cv2.circle(img, (int(x + dx * r), int(y + dy * r)), int(k * r), (245, 245, 250), -1, cv2.LINE_AA)


def _room(window: bool = True, clouds: bool = True, smoke: bool = True, cut: bool = False) -> np.ndarray:
    """A brown room with, in its upper right, a window on a blue sky: clouds, a chimney and its smoke."""
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (45, 70, 105)  # the wall reaches the top edge
    cv2.line(img, (0, 340), (W, 340), INK, 8)
    if not window:
        return img
    cv2.rectangle(img, (560, 360), (1000, 1040), (225, 180, 120), -1)
    if clouds:
        _cloud(img, 570 if cut else 690, 450, 55)
        _cloud(img, 880, 560, 45)
    cv2.rectangle(img, (770, 930), (830, 1040), (50, 60, 120), -1)  # the chimney
    if smoke:
        column = np.array([[785, 928], [815, 928], [835, 800], [855, 620], [800, 610], [790, 760]], np.int32)
        cv2.fillPoly(img, [column], (178, 178, 180), cv2.LINE_AA)
        cv2.polylines(img, [column], True, INK, 4, cv2.LINE_AA)  # the ink line of the drawing style
    cv2.rectangle(img, (560, 360), (1000, 1040), INK, 8)
    return img


#: A warm day sky (#402): pale blue at the top fading to cream, in BGR.
TOP, BOTTOM = (222, 228, 209), (211, 239, 250)


def _gradient_room(smoke: bool = True) -> np.ndarray:
    """:func:`_room` with three clouds on the warm gradient sky that was refused as a wall."""
    img = _room(smoke=smoke)
    sky = (np.abs(img.astype(int) - (225, 180, 120)).max(2) < 3).astype(bool)
    ramp = np.clip((np.arange(H) - 520) / 250, 0, 1)[:, None, None]  # the blue holds at the top, then fades
    gradient = np.broadcast_to(np.array(TOP) * (1 - ramp) + np.array(BOTTOM) * ramp, img.shape)
    img[sky] = gradient[sky].astype(np.uint8)
    _cloud(img, 660, 690, 40)
    cv2.rectangle(img, (560, 360), (1000, 1040), INK, 8)
    return img


def _changed(a: np.ndarray, b: np.ndarray) -> Any:
    return np.abs(a.astype(int) - b.astype(int)).max(2) > 20


def _lit(img: np.ndarray, **kw: Any) -> Decor:
    """As « Personnage éclairé » builds it: not enlarged, calm."""
    return Decor(img, ROOM, lit=True, calm=True, **kw)


def test_the_sky_is_found_in_the_window_and_not_on_the_wall() -> None:
    sky = find_sky(_room(), ROOM)
    assert sky is not None and sky.window
    assert sky.mask[WALL].sum() == 0
    assert sky.mask[WINDOW].mean() > 0.7
    assert sky.clouds is not None and sky.smoke is not None


def test_clouds_and_smoke_move_and_the_wall_does_not_change_by_one_pixel() -> None:
    decor = _lit(_room(), chosen=("clouds", "smoke"))
    assert decor.clouds is not None and decor.smoke is not None
    first, later = decor.frame(0.0), decor.frame(1.3)
    moved = _changed(first, later)
    assert moved[WINDOW].sum() > 2000
    outside = np.ones((H, W), bool)
    outside[WINDOW] = False
    assert np.array_equal(first[outside], later[outside]) and np.array_equal(first[outside], _room()[outside])


def test_a_room_without_a_window_has_no_sky_no_cloud_and_no_bird() -> None:
    img = _room(window=False)
    assert find_sky(img, ROOM) is None
    decor = Decor(img, ROOM + " with birds", chosen=("clouds", "birds", "smoke"), survey=True)
    assert decor.clouds is None and decor.birds is None and decor.smoke is None
    assert decor.seen is not None
    assert decor.seen[1]["smoke"] == "Aucune fumée trouvée dans le dessin."
    assert decor.seen[1]["clouds"] == "Pas de ciel trouvé dans le dessin."


def test_a_blue_patch_with_no_cloud_needs_words_that_name_an_opening() -> None:
    img = _room(clouds=False, smoke=False)
    assert find_sky(img, "a study with a blue banner") is None
    assert find_sky(img, "a study with an open window") is not None


def test_the_smoke_keeps_its_foot_and_waves_at_the_top_and_there_is_only_one() -> None:
    decor = _lit(_room(clouds=False), chosen=("smoke",))
    grey = lambda f: (np.abs(f.astype(int) - (178, 178, 180)).max(2) < 14)[WINDOW]  # noqa: E731
    frames = [decor.frame(t) for t in (0.0, 0.6, 1.2)]
    foot = [_changed(frames[0], f)[SMOKE_FOOT, 770:840].mean() for f in frames[1:]]
    top = [_changed(frames[0], f)[SMOKE_TOP, 760:900].mean() for f in frames[1:]]
    assert max(foot) < 0.05 < max(top)
    for frame in frames:
        count, _, stats, _ = cv2.connectedComponentsWithStats(grey(frame).astype(np.uint8))
        assert sum(stats[i, cv2.CC_STAT_AREA] > 800 for i in range(1, count)) == 1


def test_a_drawn_smoke_is_played_on_a_lit_character_when_the_script_speaks_of_it() -> None:
    decor = _lit(_room(), survey=True)
    assert decor.smoke is not None and decor.seen is not None
    assert "smoke" in decor.seen[0] and "smoke" not in decor.seen[1]


def test_a_cloud_cut_by_the_frame_slides_in_without_a_straight_edge() -> None:
    decor = _lit(_room(cut=True, smoke=False), chosen=("clouds",))
    late = decor.frame(4.0)
    # Just inside the left jamb, at the height of the cloud: still cloud, not a vertical step back to the blue sky.
    assert (late[440:470, 568:590].min(axis=2) > 225).mean() > 0.8


def test_the_protected_zone_is_left_to_the_pixel() -> None:
    keep = np.zeros((H, W), np.uint8)
    keep[380:540, 620:780] = 255
    decor = Decor(_room(), ROOM, lit=True, keep=keep, chosen=("clouds", "smoke"))
    assert np.array_equal(decor.frame(2.0)[380:540, 620:780], decor.base[380:540, 620:780])


def test_the_ink_line_of_the_smoke_leaves_with_it() -> None:
    decor = _lit(_room(clouds=False), chosen=("smoke",))

    def dark(frame: Any) -> int:
        return int((frame.max(2) < 60)[620:900, 760:900].sum())

    drawn = dark(decor.base)
    assert abs(dark(decor.frame(1.0)) - drawn) < 0.35 * drawn, "no second, still outline"


@pytest.mark.parametrize(
    "colour",
    [(235, 190, 110), (70, 35, 20), (90, 165, 245), (200, 195, 190)],
    ids=["day", "night", "sunset", "overcast"],
)
def test_a_sky_of_the_top_edge_is_still_found(colour: tuple[int, int, int]) -> None:
    img = np.zeros((H, W, 3), np.uint8)
    img[:1000] = colour
    cv2.line(img, (0, 1000), (W, 1000), INK, 8)
    sky = find_sky(img)
    assert sky is not None and not sky.window
    assert sky.mask[:980].mean() > 0.9 and sky.mask[1020:].sum() == 0


@pytest.mark.parametrize("colour", [(45, 70, 105), (150, 180, 200), (50, 50, 55), (60, 130, 80)])
def test_a_wall_at_the_top_is_not_a_sky(colour: tuple[int, int, int]) -> None:
    img = np.zeros((H, W, 3), np.uint8)
    img[:1000] = colour
    cv2.line(img, (0, 1000), (W, 1000), INK, 8)
    sky = find_sky(img, "a room")
    assert sky is None or sky.mask[:980].sum() == 0


def test_what_an_older_engine_found_is_forgotten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "layers").mkdir()
    index = LayersIndex(scenes={"0": SceneLayers(recipe="living_set", layers=[])})
    (tmp_path / "layers" / "index.json").write_text(index.model_dump_json(), encoding="utf-8")
    scene2d_effects.write_seen(tmp_path, 0, ["clouds"], {})
    assert scene2d_effects.read_seen(tmp_path, 0) is not None
    monkeypatch.setattr(scene2d_effects, "ENGINE_VERSION", scene2d_effects.ENGINE_VERSION + 1)
    assert scene2d_effects.read_seen(tmp_path, 0) is None


@pytest.mark.parametrize("light", ["flicker", "vignette"])
def test_a_light_leaves_no_ghost_of_the_clouds_that_moved(light: str) -> None:
    alone = Decor(_gradient_room(), "a study", lit=True, calm=True, duration=5.0, chosen=("clouds",))
    both = Decor(_gradient_room(), "a study", lit=True, calm=True, duration=5.0, chosen=("clouds", light))
    moved = _changed(alone.frame(4.0), alone.base)
    assert moved.any()
    # Where the clouds were or are, the light changes the sky as it does its neighbours, never by the old outline.
    gap = both.frame(4.0).astype(int) - alone.frame(4.0).astype(int)
    assert np.abs(np.diff(gap[moved], axis=0)).mean() < 3


def test_a_warm_gradient_sky_is_found_with_its_clouds_and_smoke() -> None:
    sky = find_sky(_gradient_room(), ROOM)
    assert sky is not None and sky.window and sky.mask[WALL].sum() == 0 and sky.mask[WINDOW].mean() > 0.7
    assert sky.clouds is not None and sky.clouds[WINDOW].sum() > 5000 and sky.smoke is not None


@pytest.mark.parametrize("colour", [(200, 225, 240), (190, 215, 225)], ids=["cream", "parchment"])
def test_a_cream_opening_with_a_bluish_reflection_is_not_a_sky(colour: tuple[int, int, int]) -> None:
    img = _room(window=False)
    cv2.rectangle(img, (560, 360), (1000, 1040), colour, -1)
    cv2.ellipse(img, (700, 520), (90, 50), 30, 0, 360, (235, 225, 205), -1, cv2.LINE_AA)
    img = cv2.GaussianBlur(img, (0, 0), 6)
    cv2.rectangle(img, (560, 360), (1000, 1040), INK, 8)
    assert find_sky(img, "a study with a window") is None


@pytest.mark.parametrize("lit", [True, False], ids=["lit character", "living set"])
def test_a_window_sky_plays_its_clouds_and_smoke_without_any_tick_or_word(lit: bool) -> None:
    decor = Decor(_gradient_room(), "a study at night", lit=lit, calm=lit)
    assert decor.clouds is not None and decor.smoke is not None
    by_hand = Decor(_gradient_room(), "a study", lit=lit, calm=lit, chosen=("dust",))
    assert by_hand.clouds is None and by_hand.smoke is None
