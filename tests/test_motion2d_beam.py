"""A shaft of light is found and lives, the script's ambience is read, a still decor is said (#380)."""

from __future__ import annotations

import math
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from video_pipeline.engines.motion2d import beam
from video_pipeline.engines.motion2d.beam import Beam, find_beams
from video_pipeline.engines.motion2d.layer import Image
from video_pipeline.engines.motion2d.recipes import NO_SMOKE_NOTE, STILL_NOTE, Decor, SceneInputs, renderer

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
    return SceneInputs(recipe, 90, 30, {role: image}, decor_text=text, ambience=ambience, **more)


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
    still = Decor(picture, "a dark room").base
    first, later = frame(0), frame(40)
    lit = _changed(first, still) | _changed(later, still)
    ys, _ = np.nonzero(_changed(first, later))
    assert len(ys) > 3000 and inputs.notes == []
    assert lit[1500:].sum() == 0 and lit[:, :100].sum() == 0  # nothing far from the ray and the fall of its specks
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
    plain = Decor(picture, "").base
    y, x = int(0.40 * H), int(0.57 * W)
    area = (slice(y - 60, y + 60), slice(x - 60, x + 60))
    assert np.array_equal(frame(30)[area], plain[area])


@pytest.mark.parametrize("ambience", ["snow", "dust"])
def test_the_ambience_of_the_script_is_shown_without_the_word(ambience: str) -> None:
    picture = room()
    cv2.circle(picture, (700, 600), 160, (120, 125, 135), -1)  # something lit, for the dust to show in
    decor = Decor(picture, "a room", ambience=ambience)
    assert decor.moves and (decor.snow if ambience == "snow" else decor.dust is not None)


def test_rain_and_water_over_the_head_keep_the_ambience_out() -> None:
    for text in ("a rainy street", "the seabed, underwater"):
        decor = Decor(ray(room()), text, ambience="dust")
        assert decor.dust is None and decor.beams == [], text
    assert not Decor(room(), "a rainy street", ambience="snow").snow


def test_a_decor_with_nothing_to_animate_says_so_and_still_renders() -> None:
    inputs = _inputs(room(), "a room", "smoke")
    assert renderer(inputs)(10).shape == (H, W, 3)
    assert inputs.notes == [STILL_NOTE, NO_SMOKE_NOTE]


def _drawn_specks(image: Image) -> tuple[Image, list[tuple[int, int]]]:
    """The dots an image model draws in a ray."""
    out = image.copy()
    a = math.radians(45)
    spots = []
    for along, across in np.random.default_rng(3).uniform((-380, -45), (380, 45), (40, 2)):
        x = int(616 + along * math.cos(a) + across * math.sin(a))
        y = int(776 - along * math.sin(a) + across * math.cos(a))
        cv2.circle(out, (x, y), 5, (235, 245, 250), -1, cv2.LINE_AA)
        spots.append((x, y))
    return out, spots


def _visibility(frame: Any, zone: Any) -> float:
    """Mean change of the luminance over 0.2 s where the effect is, after a blur of 2 px, over 3 s (#398)."""

    def soft(i: int) -> Any:
        return cv2.GaussianBlur(cv2.cvtColor(frame(i), cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 2)

    return float(np.mean([np.abs(soft(i + 6) - soft(i))[zone].mean() for i in range(0, 84, 6)]))


def _zone(picture: Image) -> Any:
    [band] = find_beams(picture)
    beam = Beam(picture, band)
    zone = np.zeros((H, W), bool)
    zone[beam.area] = beam.mask > 0.5
    return zone


def test_the_drawn_specks_are_painted_out_and_the_moving_ones_go_down() -> None:
    picture, spots = _drawn_specks(ray(room()))
    decor = Decor(picture, "a beam of light", duration=3.0, chosen=("beam",))
    [beam] = decor.beams
    cleaned = decor.base.copy()
    beam.clean(cleaned)
    left = [cleaned[y, x].min() for x, y in spots]
    assert sum(value > 200 for value in left) <= 2 and np.array_equal(cleaned[1500:], decor.base[1500:])
    # The specks only: the layer drawn at two instants has moved down.
    first, later = beam._dots(1.0), beam._dots(1.1)
    rows = np.arange(first.shape[0])
    moved = [(np.roll(first, shift, 0) * later).sum() for shift in range(-12, 25)]
    assert range(-12, 25)[int(np.argmax(moved))] > 3 and rows.size


@pytest.mark.parametrize("drawn", [False, True], ids=["plain ray", "drawn specks"])
def test_the_beam_is_seen_in_a_scene_of_three_seconds(drawn: bool) -> None:
    picture = _drawn_specks(ray(room()))[0] if drawn else ray(room())
    zone = _zone(picture)

    def at(strength: float) -> float:
        inputs = _inputs(picture, "a beam of light", strength=strength, chosen=("beam",))
        return _visibility(renderer(inputs), zone)

    full = at(1.0)
    assert full >= 9, full
    assert 2 < at(0.25) < full


def test_a_picture_without_a_beam_is_left_as_drawn() -> None:
    picture = _drawn_specks(room())[0]
    decor = Decor(picture, "a beam of light", duration=3.0, chosen=("beam",))
    assert not decor.beams and np.array_equal(decor.frame(1.0), decor.base)


def test_a_protected_zone_keeps_its_drawn_specks() -> None:
    picture, spots = _drawn_specks(ray(room()))
    x, y = spots[0]
    frame = renderer(_inputs(picture, "a beam of light", recipe="living_scene", protect=[(x / W, y / H, 0.03)]))
    plain = Decor(picture, "").base
    area = (slice(y - 8, y + 8), slice(x - 8, x + 8))
    assert np.array_equal(frame(30)[area], plain[area])


def test_a_long_highlight_in_the_ray_is_not_taken_for_a_speck() -> None:
    picture = ray(room())
    cv2.line(picture, (600, 780), (630, 776), (235, 245, 250), 6, cv2.LINE_AA)
    [band] = find_beams(picture)
    assert not Beam(picture, band).spots.any()


# --------------------------------------------------------------------------------------------- placed by hand (#401)

#: From the upper right of the drawing down to the left, where nothing is drawn.
PLACED = (0.75, 0.2, 0.1, 0.45, 0.04)


@pytest.mark.parametrize("recipe", ["living_set", "living_scene"])
def test_a_placed_beam_plays_from_the_first_click_to_the_second_even_without_any_word(recipe: str) -> None:
    inputs = _inputs(room(), "a dark room", recipe=recipe, beam=PLACED, survey=True)
    frame = renderer(inputs)
    assert inputs.seen is not None and "beam" in inputs.seen[0] and "beam" not in inputs.seen[1]
    [shape] = inputs.beam_shapes or []
    assert (shape.x1, shape.y1, shape.x2, shape.y2) == pytest.approx(PLACED[:4], abs=0.003)
    changed = _changed(frame(0), frame(3))
    ys, xs = np.nonzero(changed)
    assert changed.sum() > 500 and ys.min() > 0.1 * H and ys.max() < 0.62 * H and xs.max() < 0.86 * W


def test_the_specks_of_a_placed_beam_go_towards_the_second_click() -> None:
    # Clicked upwards: the specks climb, unlike those of a found beam.
    decor = Decor(room(), "", duration=3.0, chosen=("beam",))
    assert not decor.beams
    inputs = _inputs(room(), "", beam=(0.5, 0.7, 0.5, 0.3, 0.05), chosen=("beam",))
    frame = renderer(inputs)
    first, later = (cv2.cvtColor(frame(i), cv2.COLOR_BGR2GRAY).astype(np.float32) for i in (30, 33))
    base = cv2.cvtColor(Decor(room(), "").base, cv2.COLOR_BGR2GRAY).astype(np.float32)
    a, b = (np.clip(f - base - 90, 0, None) for f in (first, later))  # the specks, far brighter than the streaks
    shifts = range(-30, 31)
    best = max(shifts, key=lambda s: float((np.roll(a, s, 0) * b).sum()))
    assert a.any() and best < -3


def test_a_beam_placed_on_a_bare_wall_only_adds_light() -> None:
    frame = renderer(_inputs(room(), "", beam=PLACED, chosen=("beam",)))
    still = cv2.cvtColor(Decor(room(), "").base, cv2.COLOR_BGR2GRAY).astype(int)
    for i in (0, 20, 40):
        assert (cv2.cvtColor(frame(i), cv2.COLOR_BGR2GRAY).astype(int) - still).min() >= -3


def test_a_placed_beam_replaces_the_found_one_and_leaves_protected_zones_alone() -> None:
    picture = ray(room())
    inputs = _inputs(picture, "a beam of light", recipe="living_scene", beam=PLACED, survey=True)
    inputs.protect = [(0.45, 0.32, 0.05)]
    frame = renderer(inputs)
    [shape] = inputs.beam_shapes or []
    assert shape.x1 == pytest.approx(0.75, abs=0.003)
    still = Decor(picture, "").base
    y, x = int(0.32 * still.shape[0]), int(0.45 * still.shape[1])
    assert np.array_equal(frame(30)[y - 20 : y + 20, x - 20 : x + 20], still[y - 20 : y + 20, x - 20 : x + 20])


def test_a_found_beam_is_told_to_the_screen_going_down() -> None:
    inputs = _inputs(ray(room()), "a beam of light", survey=True)
    renderer(inputs)
    [shape] = inputs.beam_shapes or []
    assert shape.y1 < shape.y2 and shape.x1 > shape.x2


def shuttered(angle: int = 30) -> Image:
    """A widening ray from a hole in a shutter, ink lines behind it, ending behind an inked head (#401)."""
    out = room()
    for x in (430, 640, 850):
        cv2.line(out, (x, 100), (x, 1400), (15, 15, 20), 5)
    a = math.radians(angle)
    hole = np.array([900.0, 420.0])
    down = np.array([-math.cos(a), math.sin(a)])
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    along = (xx - hole[0]) * down[0] + (yy - hole[1]) * down[1]
    across = np.abs((xx - hole[0]) * down[1] - (yy - hole[1]) * down[0])
    half = 30 + np.clip(along, 0, None) * 0.04
    mask = np.clip((half - across) / 14 + 0.5, 0, 1) * np.clip(along / 40, 0, 1) * np.clip((1000 - along) / 80, 0, 1)
    out = np.clip(out + mask[..., None] * 80 * np.array([0.5, 0.8, 1.0]), 0, 255).astype(np.uint8)
    head = tuple(int(v) for v in hole + down * 600 + (20, 90))
    cv2.ellipse(out, head, (110, 130), 0, 0, 360, (30, 50, 80), -1)
    cv2.ellipse(out, head, (110, 130), 0, 0, 360, (10, 10, 12), 9)
    return out


def test_a_slanted_ray_that_passes_behind_a_head_is_found_at_its_angle() -> None:
    [band] = find_beams(shuttered())
    assert abs(band.angle - 30) <= 5


def test_a_faint_band_on_a_wall_is_not_light() -> None:
    assert find_beams(ray(room(), x=330, y=500, angle=100, gain=19)) == []
    assert len(find_beams(ray(room(), x=330, y=500, angle=100, gain=30))) == 1


@pytest.mark.parametrize(("length", "found"), [(160.0, [30.0]), (110.0, [])])
def test_ink_hides_a_shorter_reading_but_not_a_much_longer_clean_one(
    monkeypatch: pytest.MonkeyPatch, length: float, found: list[float]
) -> None:
    # What a ray passing behind a head reads as: a short bright reading edged with ink, then a long clean one.
    short = beam.Band(135.0, 100.0, 35.0, 15.0, -48.0, 49.0, 48.0)
    long = beam.Band(135.0, 100.0, 30.0, 11.0, -length / 2, length / 2, 46.0)
    monkeypatch.setattr(beam, "_candidates", lambda gray: [short, long])
    monkeypatch.setattr(beam, "_outlined", lambda turned, column, half, rows: half == 15)
    assert [b.angle for b in find_beams(room())] == found
