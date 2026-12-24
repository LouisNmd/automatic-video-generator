"""Parallax from one drawing (#422): rigid characters, a decor row by row, the fallback, the cache and the keys."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
import pytest

from tests.conftest import requires_ffmpeg
from tests.test_motion2d_render import _frame_count, drawn, run  # noqa: F401
from video_pipeline.core import local_models as model
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.camera import plan_camera_2d, scene_depth
from video_pipeline.core.config import Settings
from video_pipeline.engines.montage.inputs import load_inputs
from video_pipeline.engines.montage.preview_state import PreviewState
from video_pipeline.engines.motion2d import parallax
from video_pipeline.engines.motion2d.render import render_2d, scene_setup, segment_key_2d
from video_pipeline.workflow.fingerprints import edit_fingerprint

W, H = 540, 960
MOVES = ("in", "out", "left", "right")
#: Two dots painted on each character, and one on the floor at its feet.
DOTS = ((150, 420), (190, 640))


def depth_map() -> parallax.Floats:
    """A far wall on top, a floor coming nearer downwards."""
    return np.asarray(np.repeat(np.linspace(0, 1, 240, dtype=np.float32)[:, None] ** 2, 135, axis=1), np.float32)


def measured(*boxes: tuple[int, int, int, int]) -> parallax.Measured:
    mask = np.zeros((H, W), np.uint8)
    for left, top, right, bottom in boxes:
        mask[top:bottom, left:right] = 1
    return parallax.Measured(mask, depth_map(), np.full((H, W, 3), 90, np.uint8))


def picture(data: parallax.Measured) -> parallax.Image:
    out = np.full((H, W, 3), 90, np.uint8)
    out[data.mask > 0] = (40, 40, 160)
    for x, y in DOTS:
        cv2.circle(out, (x, y), 5, (0, 255, 0), -1, cv2.LINE_AA)
    return out


def dots(frame: parallax.Image) -> list[tuple[float, float]]:
    green = np.asarray((frame[..., 1] > 170) & (frame[..., 2] < 90), np.uint8)
    count, _, _, centres = cv2.connectedComponentsWithStats(green)
    return sorted(((float(x), float(y)) for x, y in centres[1:count]), key=lambda p: p[1])


def ready(data: parallax.Measured, move: str, strength: str = "soft", frames: int = 90) -> parallax.Parallax:
    return parallax.prepare(data, strength, plan_camera_2d(Settings(), frames, move))


ONE = measured((100, 360, 240, 760))


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("strength", ["soft", "strong"])
def test_a_character_is_never_bent_nor_doubled(move: str, strength: str) -> None:
    scene = ready(ONE, move, strength)
    source = picture(ONE)
    distances = []
    for on in (0, 45, 89):
        found = dots(scene.bend(source, on))
        assert len(found) == 2, "no double, no hole"
        zoom = float(np.asarray(scene.placement(on, scene.blocks[0].depth)[0]))
        distances.append(np.subtract(found[1], found[0]) / zoom)
    for gap in distances:
        assert np.abs(gap - (DOTS[1][0] - DOTS[0][0], DOTS[1][1] - DOTS[0][1])).max() < 0.8


@pytest.mark.parametrize("move", MOVES)
def test_feet_do_not_slide_on_the_floor(move: str) -> None:
    scene = ready(ONE, move, "strong")
    feet = scene.blocks[0].box[3] - 24 - 1
    for on in (0, 89):
        floor = scene.placement(on, float(scene.profile[feet]))
        block = scene.placement(on, scene.blocks[0].depth)
        assert np.allclose([float(np.asarray(v)) for v in floor], [float(np.asarray(v)) for v in block], atol=0.6)


@pytest.mark.parametrize("move", MOVES)
def test_what_touches_a_character_from_below_moves_with_its_bottom_edge(move: str) -> None:
    """A table in front of a character, much nearer a little further down: no hole may open between them."""
    depth = np.full((240, 135), 0.2, np.float32)
    depth[150:] = 1.0
    data = measured((100, 260, 240, 580))._replace(depth=depth)
    scene = ready(data, move, "strong")
    block = scene.blocks[0]
    bottom = block.box[3] - 24 - 1
    for on in (0, 45, 89):
        zoom, shift = (float(np.asarray(v)) for v in scene.placement(on, block.depth))
        landed = (bottom - scene.aim[1]) * zoom + scene.aim[1]
        source, zooms, shifts = scene.rows(on)
        row = min(H - 1, round(landed))
        assert abs(float(source[row]) - bottom) < 1.5
        assert abs(float(zooms[row]) - zoom) < 0.005 and abs(float(shifts[row]) - shift) < 0.6


def test_the_decor_keeps_its_horizontals_and_the_near_moves_more() -> None:
    scene = ready(measured(), "left", "strong")
    assert not scene.blocks and (np.diff(scene.profile) >= -1e-6).all()
    source = np.full((H, W, 3), 90, np.uint8)
    source[800:806] = 255
    for on in (0, 89):
        frame = scene.bend(source, on)
        lines = np.flatnonzero(frame[:, 10, 0] > 170)
        assert lines.size and (frame[lines, :, 0] > 170).all(), "the line stays straight across the picture"
    first, last = (np.asarray(scene.placement(on, scene.profile)[1]) for on in (0, 89))
    travel = np.abs(last - first)
    assert travel.max() <= scene.amount + 1e-3 and travel[-1] > travel[H // 2]


def test_several_characters_and_one_at_the_edge() -> None:
    data = measured((0, 200, 90, 500), (300, 500, 420, 960))
    scene = ready(data, "right", "strong")
    assert len(scene.blocks) == 2 and scene.blocks[0].depth < scene.blocks[1].depth == 1.0
    for on in (0, 89):
        assert scene.bend(picture(data), on).shape == (H, W, 3)


@pytest.mark.parametrize("move", MOVES)
def test_speed_is_bounded_and_strong_is_stronger(move: str) -> None:
    step = Settings().assembler.max_zoom_step
    for frames in (30, 120):
        scene = ready(ONE, move, "strong", frames)
        for depth in (0.0, scene.blocks[0].depth, 1.0):
            places = [np.array(scene.placement(on, depth), np.float64) for on in range(frames)]
            worst = max(abs(b[0] - a[0]) * H * 0.6 + abs(b[1] - a[1]) for a, b in pairwise(places))
            assert worst <= step * H * 0.75
    assert ready(ONE, move, "strong").amount > ready(ONE, move, "soft").amount


def test_the_silhouette_reaches_what_touches_it_and_keeps_the_gap_under_an_arm() -> None:
    sure = np.zeros((1024, 1024), np.float32)
    sure[200:600, 300:500] = 0.99
    sure[600:700, 380:400] = 0.2  # a foot the model is not sure of
    sure[100:160, 800:860] = 0.2  # not touching anything sure
    sure[300:360, 320:360] = 0.0  # a pinhole
    mask = parallax._silhouette(sure, (1080, 1920))
    assert mask[1250, 410] == 1 and mask[240, 880] == 0 and mask[620, 357] == 1


@pytest.fixture
def fake_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Two « models » that are there and answer drawn maps; lists the calls."""
    fakes = (model.Model("a.onnx", "", "", 4), model.Model("b.onnx", "", "", 4))
    monkeypatch.setattr(model, "MODELS", fakes)
    model.models_dir().mkdir(parents=True, exist_ok=True)
    for fake in fakes:
        model.model_path(fake).write_bytes(b"fake")
    calls: list[str] = []

    def depth(_: object) -> parallax.Floats:
        calls.append("depth")
        return np.asarray(cv2.resize(depth_map(), (256, 256)), np.float32)

    def figures(_: object) -> parallax.Floats:
        calls.append("figures")
        sure = np.zeros((1024, 1024), np.float32)
        sure[300:900, 400:600] = 1
        return sure

    monkeypatch.setattr(parallax, "_predict_depth", depth)
    monkeypatch.setattr(parallax, "_predict_figures", figures)
    yield calls


def test_the_choice_of_the_scene_wins_and_without_models_everything_is_flat(fake_models: list[str]) -> None:
    settings = Settings()
    assert scene_depth(settings, None, "in") == "soft" and scene_depth(settings, "strong", "in") == "strong"
    assert scene_depth(settings, "flat", "in") is None and scene_depth(settings, "strong", None) is None
    model.model_path(model.MODELS[1]).unlink()
    assert scene_depth(settings, "strong", "in") is None


def test_a_drawing_is_measured_once(fake_models: list[str], tmp_path: Path) -> None:
    source = np.zeros((960, 540, 3), np.uint8)
    first = parallax.measure(source, tmp_path / "depth")
    again = parallax.measure(source, tmp_path / "depth")
    assert np.array_equal(first.mask, again.mask) and np.array_equal(first.fill, again.fill)
    assert sorted(fake_models) == ["depth", "figures"]
    parallax.measure(source + 1, tmp_path / "depth")
    assert len(fake_models) == 4


def test_a_damaged_model_is_never_loaded(fake_models: list[str]) -> None:
    with pytest.raises(ValueError, match="abîmé"):
        model.checked_path(model.MODELS[0])


@requires_ffmpeg
def test_a_scene_with_depth_and_the_fallback(
    drawn: tuple[Settings, Path],  # noqa: F811
    fake_models: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    setup = scene_setup(settings, run_dir, 2, inputs)
    assert setup.depth == "soft"
    render_2d(setup, tmp_path / "a.mp4", 2, "setsar=1,format=yuv420p")
    render_2d(scene_setup(settings, run_dir, 2, inputs), tmp_path / "b.mp4", 2, "setsar=1,format=yuv420p")
    assert (tmp_path / "a.mp4").read_bytes() == (tmp_path / "b.mp4").read_bytes()
    assert _frame_count(tmp_path / "a.mp4") == inputs.frames[2] and len(fake_models) == 2 and not setup.degraded

    def broken(*_: object) -> None:
        raise RuntimeError("unreadable")

    monkeypatch.setattr("video_pipeline.engines.motion2d.render.measure", broken)
    setup = scene_setup(settings, run_dir, 2, inputs)
    render_2d(setup, tmp_path / "c.mp4", 2, "setsar=1,format=yuv420p")
    assert setup.degraded and "à plat" in setup.inputs.notes[-1]
    assert _frame_count(tmp_path / "c.mp4") == inputs.frames[2]


def _state(settings: Settings, run_dir: Path) -> tuple[list[str], list[str], str]:
    inputs = load_inputs(settings, run_dir)
    keys = [segment_key_2d(scene_setup(settings, run_dir, i, inputs), "") for i in range(4)]
    state = PreviewState(settings, run_dir)
    return keys, [state.fingerprint(i) for i in range(4)], edit_fingerprint(run_dir, settings)


@requires_ffmpeg
def test_keys_of_flat_are_those_of_before_and_one_scene_changes_alone(
    drawn: tuple[Settings, Path],  # noqa: F811
    fake_models: list[str],
) -> None:
    settings, run_dir = drawn
    deep = _state(settings, run_dir)
    settings.assembler.motion2d_depth = "flat"
    flat = _state(settings, run_dir)
    settings.assembler.motion2d_depth = "soft"
    last = model.model_path(model.MODELS[1])
    last.unlink()
    assert _state(settings, run_dir) == flat  # no models: exactly the flat camera of before
    assert flat[0] != deep[0] and flat[2] != deep[2]
    last.write_bytes(b"fake")  # their arrival makes the flat renders stale
    AssemblyOptions(depth_choices={2: "strong"}).save(run_dir)
    keys, prints, edit = _state(settings, run_dir)
    assert [a == b for a, b in zip(deep[0], keys, strict=True)] == [True, True, False, True]
    assert [a == b for a, b in zip(deep[1], prints, strict=True)] == [True, True, False, True]
    assert edit != deep[2]
    assert not fake_models  # keys never measure a drawing
