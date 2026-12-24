"""Candle flames are found and sway on their wick; what only looks like one is left alone (#404)."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d.ambience import warm
from video_pipeline.engines.motion2d.candles import find_flames
from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import Decor, _protection

W, H = 1080, 1920
INK = (12, 14, 18)
LIGHT_WALL, DARK_WALL = (135, 190, 240), (35, 42, 55)


def room(colour: tuple[int, int, int] = LIGHT_WALL) -> Image:
    return np.full((H, W, 3), colour, np.uint8)


def wax(out: Image, x: int, y: int) -> None:
    """A candle whose flame would stand at ``(x, y)``: a wick, then a pale column edged with ink."""
    cv2.line(out, (x, y + 11), (x, y + 17), INK, 3)
    cv2.rectangle(out, (x - 9, y + 16), (x + 9, y + 90), (190, 232, 250), -1)
    cv2.rectangle(out, (x - 9, y + 16), (x + 9, y + 90), INK, 3)


def candle(out: Image, x: int, y: int) -> Image:
    cv2.ellipse(out, (x, y - 2), (7, 16), 0, 0, 360, (60, 190, 250), -1)  # the orange edge
    cv2.ellipse(out, (x, y), (4, 10), 0, 0, 360, (190, 255, 255), -1)  # the hot heart
    wax(out, x, y)
    return out


def _changed(a: Image, b: Image) -> Any:
    return np.abs(a.astype(int) - b.astype(int)).max(2) > 25


@pytest.mark.parametrize("wall", [LIGHT_WALL, DARK_WALL])
def test_a_flame_is_found_moves_at_its_tip_and_keeps_its_foot(wall: tuple[int, int, int]) -> None:
    picture = candle(room(wall), 540, 900)
    [flame] = find_flames(picture)
    assert abs(flame.x + flame.w / 2 - 540) <= 2 and abs(flame.y - 890) <= 3
    decor = Decor(picture, "a room", lit=True, calm=True, duration=4.0, chosen=("candles",))
    frames = [decor.frame(t / 10) for t in range(12)]
    tip, foot = (slice(866, 892), slice(520, 561)), (slice(918, 990), slice(525, 556))
    assert any(_changed(frames[0][tip], f[tip]).sum() > 10 for f in frames)
    ink = cv2.cvtColor(picture[foot], cv2.COLOR_BGR2GRAY) < 100  # the halo lights the wax, it does not move it
    if wall == LIGHT_WALL:
        assert all(np.array_equal(cv2.cvtColor(f[foot], cv2.COLOR_BGR2GRAY) < 100, ink) for f in frames)
    far = (slice(0, 600), slice(0, W))
    assert all(np.array_equal(picture[far], f[far]) for f in frames)


def test_what_looks_like_a_flame_is_left_alone() -> None:
    wax_only = room(DARK_WALL)
    wax(wax_only, 540, 900)
    prism = room()
    cv2.fillPoly(prism, [np.array([[500, 1000], [540, 900], [580, 1000]])], (250, 250, 250))
    cv2.polylines(prism, [np.array([[500, 1000], [540, 900], [580, 1000]])], True, INK, 4)
    collar = room(DARK_WALL)
    cv2.rectangle(collar, (480, 900), (600, 960), (235, 250, 252), -1)
    button = room(DARK_WALL)
    cv2.circle(button, (540, 900), 9, (190, 255, 255), -1)
    glint = room(DARK_WALL)  # a teardrop with no candle under it
    cv2.ellipse(glint, (540, 900), (4, 10), 0, 0, 360, (190, 255, 255), -1)
    for name, picture in {"wax": wax_only, "prism": prism, "collar": collar, "button": button, "glint": glint}.items():
        assert find_flames(picture) == [], name


def test_the_candles_play_by_themselves_in_every_plan_and_protected_zones_stay() -> None:
    picture = candle(room(), 540, 900)
    for lit in (True, False):
        decor = Decor(picture, "a room", lit=lit, calm=True, duration=4.0, survey=True)
        assert decor.seen is not None and "candles" in decor.seen[0]
    keep = _protection(picture.shape, [(0.5, 0.47, 0.06)])
    decor = Decor(picture, "a room", keep=keep, duration=4.0, chosen=("candles",))
    inside = np.asarray(keep) == 255
    assert np.array_equal(decor.frame(0.4)[inside], decor.base[inside])


def test_unticked_candles_change_no_pixel_and_no_flame_says_why() -> None:
    picture = candle(room(), 540, 900)
    decor = Decor(picture, "a room", lit=True, calm=True, duration=4.0, chosen=())
    assert np.array_equal(decor.frame(0.7), picture)
    empty = Decor(room(), "a room", lit=True, duration=4.0, survey=True)
    assert empty.seen is not None and empty.seen[1]["candles"] == "Aucune flamme trouvée dans le dessin."


def _window(out: Image, x: int, y: int) -> None:
    cv2.rectangle(out, (x - 45, y - 60), (x + 45, y + 60), (60, 170, 250), -1)


def test_a_floor_seen_between_dark_shapes_is_not_a_window() -> None:
    picture = room((30, 30, 40))
    # The same orange paint covers a large wall (in a pale surround, so that it is no light itself).
    cv2.rectangle(picture, (0, 0), (W, 900), (200, 200, 200), -1)
    cv2.rectangle(picture, (100, 100), (980, 800), (115, 165, 222), -1)
    cv2.rectangle(picture, (0, 1500), (W, H), (115, 165, 222), -1)  # the lit floor
    for x in range(60, W, 190):  # legs and furniture cut it into small warm gaps
        cv2.rectangle(picture, (x, 1300), (x + 90, H), (20, 22, 30), -1)
    core, _ = warm(picture)
    assert core.max() == 0
    night = room((40, 30, 25))
    _window(night, 540, 1500)
    assert warm(night)[0].max() > 0, "a real window low in the picture is still one"
