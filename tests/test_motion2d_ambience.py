"""The living decor does not make a day sky flicker (#217). Synthetic drawings, no network."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from video_pipeline.engines.motion2d import ENGINE_VERSION
from video_pipeline.engines.motion2d.ambience import MIN_LIGHT_CONTRAST, glow, is_daytime, warm
from video_pipeline.engines.motion2d.recipes import Decor

H, W = 1920, 1080  # the canvas of the engine (portrait)
INSTANTS = (0.0, 0.37, 1.9)


def _hsv(h: int, s: int, v: int) -> tuple[int, int, int]:
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])  # type: ignore[return-value]


def _sky(color: tuple[int, int, int], ground: tuple[int, int, int] = (110, 150, 120)) -> np.ndarray:
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = ground
    img[: int(H * 0.5)] = color
    return img


def _window(img: np.ndarray, x: int, y: int) -> None:
    cv2.rectangle(img, (x - 20, y - 28), (x + 20, y + 28), _hsv(15, 200, 250), -1)


def _frames(img: np.ndarray, text: str) -> list[np.ndarray]:
    decor = Decor(img, text)
    return [decor.frame(t) for t in INSTANTS]


def _all_equal(frames: list[np.ndarray]) -> bool:
    return all(np.array_equal(frames[0], f) for f in frames[1:])


@pytest.mark.parametrize(
    "color", [_hsv(105, 120, 235), _hsv(25, 40, 245), _hsv(25, 150, 250), _hsv(10, 100, 250), _hsv(20, 83, 238)]
)
def test_a_day_sky_of_any_colour_never_flickers(color: tuple[int, int, int]) -> None:
    # No daylight word: the sky must be rejected by the contrast alone (the warm skies are the hard cases).
    core, _ = warm(_sky(color))
    assert core.max() == 0, "a big warm area with no contrast is not a light"


def test_a_warm_day_sky_is_identical_at_every_instant() -> None:
    img = _sky(_hsv(25, 150, 250))
    assert _all_equal(_frames(img, "a village street"))


def test_a_daylight_word_switches_the_flicker_off_even_for_a_small_window() -> None:
    img = _sky(_hsv(105, 120, 235))
    cv2.rectangle(img, (300, 900), (700, 1300), (45, 50, 55), -1)
    _window(img, 500, 1100)
    assert _all_equal(_frames(img, "a sunny village street in the morning"))
    assert not _all_equal(_frames(img, "a village street"))


def test_night_windows_flicker_and_the_rest_does_not_move() -> None:
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (40, 30, 25)
    for x in (200, 500, 800):
        _window(img, x, 1100)
    frames = _frames(img, "a village street at night")
    assert not _all_equal(frames)
    far = (slice(0, 200), slice(0, W))
    assert all(np.array_equal(frames[0][far], f[far]) for f in frames), "outside the zone nothing changes"


def test_a_yellow_sky_with_one_small_window_flickers_only_at_the_window() -> None:
    img = _sky(_hsv(25, 150, 250))
    cv2.rectangle(img, (300, 900), (700, 1300), (45, 50, 55), -1)  # a dark house in front of the sky
    _window(img, 500, 1100)
    frames = _frames(img, "a village street")
    assert not _all_equal(frames)
    sky = (slice(0, 300), slice(0, W))
    assert all(np.array_equal(frames[0][sky], f[sky]) for f in frames)


def test_a_synthetic_sunset_has_no_flickering_zone() -> None:
    img = np.zeros((H, W, 3), np.uint8)
    top = np.array(_hsv(20, 83, 238), np.float32)
    low = np.array(_hsv(24, 85, 254), np.float32)
    for y in range(1100):
        img[y] = (top + (low - top) * y / 1100).astype(np.uint8)
    img[1100:] = _hsv(97, 69, 92)
    cv2.rectangle(img, (700, 500), (W, 1500), _hsv(15, 132, 137), -1)
    cv2.rectangle(img, (760, 800), (800, 860), _hsv(15, 130, 197), -1)
    cv2.rectangle(img, (900, 900), (940, 960), _hsv(15, 130, 170), -1)
    cv2.circle(img, (600, 1500), 70, _hsv(12, 145, 104), -1)
    core, halo = warm(img)
    assert core.max() == 0 and halo.max() == 0
    # No water word: a decor that names the sea now has moving water (#273), which is not what this test looks at.
    assert _all_equal(_frames(img, "a sunset over the hills"))


def test_a_big_warm_zone_is_a_light_only_above_the_contrast_threshold() -> None:
    for gap, is_light in ((60, False), (100, False), (150, True), (200, True)):
        img = np.full((H, W, 3), 200, np.uint8)
        zone = _hsv(18, 160, 255)
        gray_zone = int(cv2.cvtColor(np.uint8([[zone]]), cv2.COLOR_BGR2GRAY)[0, 0])
        img[:] = max(0, gray_zone - gap)
        cv2.rectangle(img, (200, 300), (900, 1100), zone, -1)
        core, _ = warm(img)
        assert (core.max() > 0) == is_light, f"contrast {gap} (threshold {MIN_LIGHT_CONTRAST})"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a sunny street", True),
        ("Morning light on the harbour", True),
        ("a clear sky over the hills", True),
        ("a BLUE SKY and fields", True),
        ("sunlit courtyard", True),
        ("a birthday party", False),
        ("holiday market", False),
        ("a snowy street today", False),
        ("a village at night", False),
        ("a sunny day, a lit window and a lantern", False),
        ("a room with a fireplace in the afternoon", False),
        ("a quiet street", False),
        ("", False),
    ],
)
def test_is_daytime(text: str, expected: bool) -> None:
    assert is_daytime(text) is expected


def test_the_engine_version_changes_the_cache_key() -> None:
    assert ENGINE_VERSION >= 3, "scenes rendered before the fix are redone (cost 0)"


def test_glow_with_no_amplitude_does_not_look_for_zones() -> None:
    img = np.zeros((H, W, 3), np.uint8)
    _window(img, 500, 1100)
    g = glow(img, 0.0)
    assert g.box is None and np.array_equal(g(0.4), img)
