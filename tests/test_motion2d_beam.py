"""A shaft of light is found and lives, the script's ambience is read, a still decor is said (#380)."""

from __future__ import annotations

import math
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.motion2d.beam import find_beams
from video_pipeline.motion2d.layer import Image
from video_pipeline.motion2d.recipes import (
    NO_CHIMNEY_NOTE,
    STILL_NOTE,
    Decor,
    SceneInputs,
    renderer,
)

W, H = 1080, 1920


def room(level: int = 0) -> Image:
    """A dark room drawn with ink lines: a floor and a chest."""
    out = np.full((H, W, 3), (48, 52, 60), np.uint8)
    cv2.rectangle(out, (0, 1450), (W, H), (40, 55, 80), -1)
    cv2.line(out, (0, 1450), (W, 1450), (15, 15, 20), 6)
    cv2.rectangle(out, (120, 1150), (520, 1450), (45, 70, 105), -1)
    cv2.rectangle(out, (120, 1150), (520, 1450), (15, 15, 20), 6)
    noise = np.random.default_rng(1).normal(0, 4, (H, W, 1))
    return np.clip(out + noise + level, 0, 255).astype(np.uint8)


def ray(image: Image, x: int = 616, y: int = 776, angle: float = 45, half: int = 60, gain: int = 70) -> Image:
    a = math.radians(angle)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    along = (xx - x) * math.cos(a) - (yy - y) * math.sin(a)
    across = (xx - x) * math.sin(a) + (yy - y) * math.cos(a)
    mask = np.clip((half - np.abs(across)) / 18 + 0.5, 0, 1) * np.clip((500 - np.abs(along)) / 80, 0, 1)
    return np.clip(image + mask[..., None] * gain * np.array([0.8, 0.95, 1.0]), 0, 255).astype(np.uint8)


def box(image: Image, centre: tuple[int, int], size: tuple[int, int], angle: float, colour: Any) -> Image:
    out = image.copy()
    points = cv2.boxPoints((centre, size, -angle)).astype(np.int32)
    cv2.fillPoly(out, [points], colour)
    cv2.polylines(out, [points], True, (15, 15, 20), 8)
    return out


@pytest.mark.parametrize("angle", [45, 90, 125])
def test_a_ray_is_found_at_its_angle(angle: int) -> None:
    found = find_beams(ray(room(), angle=angle))
    assert len(found) == 1 and abs(found[0].angle - angle) <= 5


def test_two_rays_and_a_ray_in_a_bright_scene_are_found() -> None:
    two = ray(ray(room(), 450, 700, 55, 45), 800, 900, 75, 45)
    assert sorted(round(b.angle) for b in find_beams(two)) == [55, 75]
    assert [round(b.angle) for b in find_beams(ray(room(110), gain=50))] == [45]


def test_objects_that_look_bright_are_not_light() -> None:
    wall = room()
    cv2.rectangle(wall, (540, 0), (W, 1450), (110, 130, 150), -1)
    frame = room()
    cv2.rectangle(frame, (10, 10), (W - 10, H - 10), (235, 235, 235), 24)
    road = room()
    cv2.rectangle(road, (0, 1600), (W, 1720), (160, 170, 180), -1)
    for name, picture in {
        "plain": room(),
        "plank": box(room(), (540, 900), (900, 120), 40, (90, 160, 210)),
        "curtain": box(room(), (480, 800), (160, 1200), 0, (180, 190, 200)),
        "wall": wall,
        "frame": frame,
        "road": road,
    }.items():
        assert find_beams(picture) == [], name


def _inputs(image: Image, text: str, ambience: str = "none", recipe: str = "living_set", **more: Any) -> SceneInputs:
    role = "scene" if recipe == "living_scene" else "decor"
    return SceneInputs(recipe, "medium", 90, 30, 1.0, {role: image}, decor_text=text, ambience=ambience, **more)


def _changed(a: Image, b: Image) -> Any:
    return np.abs(a.astype(int) - b.astype(int)).max(2) > 8


@pytest.mark.parametrize(
    ("text", "ambience"),
    [("a dark room, a narrow beam of light", "none"), ("a shaft of light", "none"), ("a dark room", "dust")],
)
def test_the_beam_moves_and_only_the_beam(text: str, ambience: str) -> None:
    picture = ray(room())
    inputs = _inputs(picture, text, ambience)
    frame = renderer(inputs)
    still = Decor(picture, "a dark room", True, "medium").base
    first, later = frame(0), frame(40)
    lit = _changed(first, still) | _changed(later, still)
    ys, _ = np.nonzero(_changed(first, later))
    assert len(ys) > 3000 and inputs.notes == []
    assert lit[1500:].sum() == 0 and lit[:, :150].sum() == 0  # nothing far from the ray
    # A pure function of the time, without any jump from one image to the next.
    assert np.array_equal(renderer(_inputs(picture, text, ambience))(40), later)
    steps = [
        np.abs(frame(i + 1).astype(int) - frame(i).astype(int))[~_grains(frame(i), frame(i + 1))] for i in range(20)
    ]
    assert max(int(s.max()) for s in steps) <= 12


def _grains(a: Image, b: Image) -> Any:
    """Where a speck is, in one of the two images: a speck may move from one to the other."""
    bright = (a.min(2) > 225) | (b.min(2) > 225)
    moved = np.abs(a.astype(int) - b.astype(int)).max(2) > 12
    return cv2.dilate((bright | moved).astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)


def test_a_protected_zone_is_untouched() -> None:
    picture = ray(room())
    frame = renderer(_inputs(picture, "a beam of light", recipe="living_scene", protect=[(0.57, 0.40, 0.05)]))
    plain = Decor(picture, "", True, "medium").base
    y, x = int(0.40 * H), int(0.57 * W)
    area = (slice(y - 60, y + 60), slice(x - 60, x + 60))
    assert np.array_equal(frame(30)[area], plain[area])


def test_the_character_in_front_is_not_lit() -> None:
    green = np.full((H, W, 3), (0, 255, 0), np.uint8)
    cv2.rectangle(green, (340, 500), (740, 1700), (60, 60, 140), -1)
    inputs = _inputs(ray(room()), "a beam of light", recipe="presence")
    inputs.images["standing"] = green
    frame = renderer(inputs)
    assert np.abs(frame(0)[1100, 540].astype(int) - frame(40)[1100, 540]).max() <= 2


@pytest.mark.parametrize("recipe", ["living_set", "presence"])
@pytest.mark.parametrize("ambience", ["snow", "dust"])
def test_the_ambience_of_the_script_is_shown_without_the_word(recipe: str, ambience: str) -> None:
    picture = room()
    cv2.circle(picture, (700, 600), 160, (120, 125, 135), -1)  # something lit, for the dust to show in
    decor = Decor(picture, "a room", recipe == "living_set", "medium", ambience=ambience)
    assert decor.moves and (decor.snow if ambience == "snow" else decor.dust is not None)


def test_rain_and_water_over_the_head_keep_the_ambience_out() -> None:
    for text in ("a rainy street", "the seabed, underwater"):
        decor = Decor(ray(room()), text, True, "medium", ambience="dust")
        assert decor.dust is None and decor.beams == [], text
    assert not Decor(room(), "a rainy street", True, "medium", ambience="snow").snow


def test_a_decor_with_nothing_to_animate_says_so_and_still_renders() -> None:
    inputs = _inputs(room(), "a room", "smoke")
    assert renderer(inputs)(10).shape == (H, W, 3)
    assert inputs.notes == [STILL_NOTE, NO_CHIMNEY_NOTE]
