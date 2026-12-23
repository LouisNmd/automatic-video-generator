"""Parallax from one drawing (#422): the warp on drawn pictures and maps, the fallback, the cache and the keys."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import requires_ffmpeg
from tests.test_motion2d_render import _frame_count, drawn, run  # noqa: F401
from video_pipeline.camera import plan_camera_2d, scene_depth
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions
from video_pipeline.motion2d import parallax
from video_pipeline.motion2d.render import render_2d, scene_setup, segment_key_2d
from video_pipeline.preview_state import PreviewState
from video_pipeline.scene_render import load_inputs
from video_pipeline.validation import edit_fingerprint

SIZE = (1080, 1920)
MOVES = ("in", "out", "left", "right")


def uniform(value: float = 0.5) -> parallax.Depth:
    return np.full((256, 256), value, np.float32)


def stairs() -> parallax.Depth:
    """Far on the left, near on the right: the sharpest step there can be."""
    depth = uniform(0.0)
    depth[:, 128:] = 1.0
    return depth


def ready(depth: parallax.Depth, move: str, strength: str = "soft", frames: int = 90) -> parallax.Parallax:
    return parallax.prepare(depth, strength, plan_camera_2d(Settings(), frames, move), SIZE)


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("strength", ["soft", "strong"])
def test_never_outside_the_picture_nor_folded(move: str, strength: str) -> None:
    bending = ready(stairs(), move, strength)
    for on in (0, 45, 89):
        x, y = bending.maps(on)
        assert x.min() >= -0.5 and x.max() <= SIZE[0] - 0.5 and y.min() >= -0.5 and y.max() <= SIZE[1] - 0.5
        assert (np.diff(x, axis=1) > 0).all() and (np.diff(y, axis=0) > 0).all()


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("strength", ["soft", "strong"])
def test_no_point_goes_faster_than_the_camera_bound(move: str, strength: str) -> None:
    for frames in (30, 120):
        bending = ready(stairs(), move, strength, frames)
        maps = [np.stack(bending.maps(on))[:, ::64, ::64] for on in range(frames)]
        worst = max(float(np.abs(b - a).max()) for a, b in pairwise(maps))
        assert worst <= Settings().assembler.max_zoom_step * SIZE[1] * 0.6


def test_a_flat_map_is_a_plain_crop_and_a_step_moves_the_near_more() -> None:
    x, _ = ready(uniform(), "left").maps(0)
    assert np.allclose(np.diff(x, axis=1)[:, 4:-4], 1 / parallax.SIDE_ZOOM, atol=1e-3)
    bending = ready(stairs(), "left")
    travel = bending.maps(89)[0] - bending.maps(0)[0]
    # Left / right: near and far go opposite ways around the pivot, and far apart.
    assert float(travel[960, 900]) * float(travel[960, 100]) < 0
    assert abs(float(travel[960, 900] - travel[960, 100])) >= bending.amount * 0.9
    zoom = ready(stairs(), "in")
    moved = zoom.maps(89)[0] - zoom.maps(0)[0]
    assert abs(float(moved[960, 1000])) > abs(float(moved[960, 80])) * 2


def test_strong_is_stronger_than_soft() -> None:
    for move in MOVES:
        assert ready(stairs(), move, "strong").amount > ready(stairs(), move, "soft").amount


@pytest.fixture
def model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """A « model » that is there and answers a drawn map; counts its calls."""
    path = tmp_path / "model.onnx"
    path.write_bytes(b"fake")
    monkeypatch.setenv("VIDEO_GEN_DEPTH_MODEL", str(path))
    calls: list[int] = []

    def predict(picture: object) -> parallax.Depth:
        calls.append(1)
        return stairs()

    monkeypatch.setattr(parallax, "_predict", predict)
    yield calls


def test_the_choice_of_the_scene_wins_and_without_model_everything_is_flat(model: list[int]) -> None:
    settings = Settings()
    assert scene_depth(settings, None, "in") == "soft" and scene_depth(settings, "strong", "in") == "strong"
    assert scene_depth(settings, "flat", "in") is None and scene_depth(settings, "strong", None) is None
    settings.assembler.motion2d_depth = "flat"
    assert scene_depth(settings, None, "in") is None


def test_the_map_is_computed_once_per_drawing(model: list[int], tmp_path: Path) -> None:
    picture = np.zeros((64, 36, 3), np.uint8)
    first = parallax.depth_of(picture, tmp_path / "depth")
    assert np.allclose(parallax.depth_of(picture, tmp_path / "depth"), first) and len(model) == 1
    parallax.depth_of(picture + 1, tmp_path / "depth")
    assert len(model) == 2


@requires_ffmpeg
def test_a_scene_with_depth_and_the_fallback(
    drawn: tuple[Settings, Path],  # noqa: F811
    model: list[int],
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
    assert _frame_count(tmp_path / "a.mp4") == inputs.frames[2] and len(model) == 1 and not setup.degraded

    def broken(*_: object) -> None:
        raise RuntimeError("unreadable")

    monkeypatch.setattr("video_pipeline.motion2d.render.depth_of", broken)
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
    model: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings, run_dir = drawn
    deep = _state(settings, run_dir)
    settings.assembler.motion2d_depth = "flat"
    flat = _state(settings, run_dir)
    monkeypatch.setenv("VIDEO_GEN_DEPTH_MODEL", "/nonexistent")
    settings.assembler.motion2d_depth = "soft"
    assert _state(settings, run_dir) == flat  # no model: exactly the flat camera of before
    assert flat[0] != deep[0] and flat[2] != deep[2]
    monkeypatch.setenv("VIDEO_GEN_DEPTH_MODEL", str(run_dir / "script.json"))
    AssemblyOptions(depth_choices={2: "strong"}).save(run_dir)
    keys, prints, edit = _state(settings, run_dir)
    assert [a == b for a, b in zip(deep[0], keys, strict=True)] == [True, True, False, True]
    assert [a == b for a, b in zip(deep[1], prints, strict=True)] == [True, True, False, True]
    assert edit != deep[2]
    assert not model  # keys never compute a map
