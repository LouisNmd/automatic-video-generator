"""The camera of the 2D scenes (#409): curves, choice of the move, what it does and does not make stale."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.conftest import requires_ffmpeg
from tests.test_motion2d_render import _decode, _frame_count, drawn, run  # noqa: F401
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.engines.montage.camera import framing, plan_camera_2d, scene_move
from video_pipeline.engines.montage.preview_state import PreviewState
from video_pipeline.engines.montage.scene_render import load_inputs
from video_pipeline.engines.motion2d.camera import reframe
from video_pipeline.engines.motion2d.render import scene_setup, segment_key_2d
from video_pipeline.workflow.validation import edit_fingerprint

pytestmark = requires_ffmpeg


@pytest.mark.parametrize("move", ["in", "out", "left", "right"])
def test_each_move_goes_one_way_and_stays_inside_the_picture(move: str) -> None:
    plan = plan_camera_2d(Settings(), 120, move)
    frames = [framing(plan, i) for i in range(plan.frames)]
    zooms = np.array([zoom for zoom, _ in frames])
    xs = np.array([x for _, x in frames])
    assert zooms.min() >= 1.0 and zooms.max() <= 1.1 + 1e-9 and ((xs >= 0) & (xs <= 1)).all()
    assert plan.punch == 0
    steps = np.diff(zooms if move in ("in", "out") else xs)
    assert (steps >= 0).all() if move in ("in", "right") else (steps <= 0).all()
    if move in ("left", "right"):
        assert np.allclose(zooms, 1.1)  # the whole 10 %, not the share of the still images
        assert xs.max() - xs.min() > 0.99
    else:
        assert zooms.max() - zooms.min() > 0.099 and np.allclose(xs, 0.5)


def test_the_moves_take_turns_and_the_choice_of_the_scene_wins() -> None:
    settings = Settings()
    assert [scene_move(settings, i, None) for i in range(5)] == ["in", "out", "left", "right", "in"]
    assert scene_move(settings, 0, "right") == "right"
    assert scene_move(settings, 0, "none") is None
    settings.assembler.ken_burns = False
    assert scene_move(settings, 1, None) is None


def test_a_slow_zoom_moves_a_fine_pattern_without_jumps() -> None:
    """Rounded crop positions would make the edge go back and forth; below the pixel it only moves one way."""
    image = np.zeros((384, 216, 3), np.uint8)
    image[:, 180:] = 255
    plan = plan_camera_2d(Settings(), 120, "in")
    edges = [255 * 216 - reframe(image, plan, i)[192, :, 0].astype(float).sum() for i in range(plan.frames)]
    assert np.all(np.diff(edges) >= -40)  # the edge only moves outwards (the pixel count left of it grows)
    assert edges[-1] - edges[0] > 1000


def _state(settings: Settings, run_dir: Path) -> tuple[list[str], list[str]]:
    inputs = load_inputs(settings, run_dir)
    keys = [segment_key_2d(scene_setup(settings, run_dir, i, inputs), "") for i in range(4)]
    state = PreviewState(settings, run_dir)
    return keys, [state.fingerprint(i) for i in range(4)]


def test_the_camera_of_one_scene_makes_only_that_scene_stale(drawn: tuple[Settings, Path]) -> None:  # noqa: F811
    settings, run_dir = drawn
    keys, prints = _state(settings, run_dir)
    edit = edit_fingerprint(run_dir, settings)
    AssemblyOptions(camera_moves={2: "none"}).save(run_dir)
    new_keys, new_prints = _state(settings, run_dir)
    assert [a == b for a, b in zip(keys, new_keys, strict=True)] == [True, True, False, True]
    assert [a == b for a, b in zip(prints, new_prints, strict=True)] == [True, True, False, True]
    assert edit_fingerprint(run_dir, settings) != edit


def test_without_a_2d_scene_the_edit_does_not_see_the_setting(drawn: tuple[Settings, Path]) -> None:  # noqa: F811
    settings, run_dir = drawn
    with_drawings = edit_fingerprint(run_dir, settings)
    settings.assembler.motion2d_zoom = 0.2
    assert edit_fingerprint(run_dir, settings) != with_drawings
    (run_dir / rs.VISUALS_DIR / "layers" / "index.json").unlink()
    without = edit_fingerprint(run_dir, settings)
    settings.assembler.motion2d_zoom = 0.1
    assert edit_fingerprint(run_dir, settings) == without


def test_a_moving_scene_renders_its_exact_frames_twice_the_same(drawn: tuple[Settings, Path], tmp_path: Path) -> None:  # noqa: F811
    from video_pipeline.engines.motion2d.render import render_2d

    settings, run_dir = drawn
    inputs = load_inputs(settings, run_dir)
    for number in range(4):  # in, out, left, right
        setup = scene_setup(settings, run_dir, number, inputs)
        assert setup.camera is not None
        first, second = tmp_path / f"a{number}.mp4", tmp_path / f"b{number}.mp4"
        render_2d(setup, first, number, "setsar=1,format=yuv420p")
        render_2d(setup, second, number, "setsar=1,format=yuv420p")
        assert first.read_bytes() == second.read_bytes()
        assert _frame_count(first) == setup.inputs.frames == len(_decode(first))
