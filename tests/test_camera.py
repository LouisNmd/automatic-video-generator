"""The camera of a scene (ticket #89): the zoom never turns back and never moves faster than the bound."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from video_pipeline.assembler import Assembler
from video_pipeline.camera import (
    MAX_ZOOM,
    CameraPlan,
    evaluate,
    plan_camera,
    x_curve,
    x_expression,
    zoom_at,
    zoom_curve,
    zoom_expression,
)
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions, build_effects
from video_pipeline.utils import probe_duration

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_edit_effects import _scenes, _timeline

MOVES = ["in", "out", "left", "right", None]
SCENES = [(0, 30), (0, 180), (2, 30), (2, 96), (3, 180)]


def _impacts(frames: int) -> list[int | None]:
    return [None, 3, frames // 2, frames - 2]


def _plans(settings: Settings | None = None) -> list[tuple[str, CameraPlan]]:
    settings = settings or Settings()
    cases = []
    for move, (index, frames) in itertools.product(MOVES, SCENES):
        for impact in _impacts(frames):
            plan = plan_camera(settings, index, frames, move, impact)
            cases.append((f"{move} scene={index} frames={frames} impact={impact}", plan))
    return cases


@pytest.mark.parametrize(("label", "plan"), _plans())
def test_the_zoom_moves_one_way_only_at_a_bounded_speed_inside_the_image(label: str, plan: CameraPlan) -> None:
    curve = zoom_curve(plan)
    steps = [b - a for a, b in itertools.pairwise(curve)]
    if plan.move == "out":
        assert all(step <= 1e-12 for step in steps), f"{label}: the zoom of an out scene never grows"
    else:
        assert all(step >= -1e-12 for step in steps), f"{label}: the zoom never goes back"
    assert max((abs(step) for step in steps), default=0) <= Settings().assembler.max_zoom_step + 1e-9, label
    assert all(1.0 <= z <= MAX_ZOOM for z in curve), label
    xs = x_curve(plan)
    if xs is not None:
        for z, x in zip(curve, xs, strict=True):
            assert 0 <= x <= 1 - 1 / z + 1e-9, f"{label}: the pan stays inside the image"
        diffs = [b - a for a, b in itertools.pairwise(xs)]
        if plan.move == "right":
            assert all(d >= -1e-12 for d in diffs), label
        else:
            assert all(d <= 1e-12 for d in diffs), label


@pytest.mark.parametrize(("label", "plan"), _plans())
def test_the_ffmpeg_expression_gives_the_same_curve_as_the_python_one(label: str, plan: CameraPlan) -> None:
    expression = zoom_expression(plan)
    for on in range(plan.frames):
        assert evaluate(expression, on) == pytest.approx(zoom_at(plan, on), abs=1e-5), f"{label} frame {on}"
    xs = x_curve(plan)
    if xs is not None:
        x_expr = x_expression(plan)
        for on in (0, plan.frames // 2, plan.frames - 1):
            assert evaluate(x_expr, on, zoom=zoom_at(plan, on), iw=1.0) == pytest.approx(xs[on], abs=1e-5), label


def test_the_old_impact_that_zoomed_in_then_out_is_gone() -> None:
    plan = plan_camera(Settings(), 2, 96, "in", 45)
    curve = zoom_curve(plan)
    assert curve[-1] > curve[44] + 0.03, "the push stays: the last frame is closer than before the key word"
    assert min(curve[45:]) >= curve[44]


def test_the_key_word_pauses_the_recoil_of_an_out_scene() -> None:
    settings = Settings()
    plain = zoom_curve(plan_camera(settings, 2, 96, "out", None))
    paused = plan_camera(settings, 2, 96, "out", 40)
    curve = zoom_curve(paused)
    assert paused.pause > 0 and paused.push == 0
    assert curve[40 + paused.pause - 1] == pytest.approx(curve[40]), "the camera stands still on the key word"
    assert curve[-1] > plain[-1], "it recedes less in total, never forward"
    assert all(b <= a + 1e-12 for a, b in itertools.pairwise(curve))


def test_the_cut_is_a_tighter_framing_from_the_first_frame_without_turning_back() -> None:
    settings = Settings()
    first = zoom_curve(plan_camera(settings, 0, 96, "in"))
    later = zoom_curve(plan_camera(settings, 2, 96, "in"))
    assert later[0] == pytest.approx(first[0] * (1 + settings.assembler.punch_in.zoom))
    assert all(b >= a for a, b in itertools.pairwise(later)), "no recoil after the cut"
    assert later[1] - later[0] <= settings.assembler.max_zoom_step


def test_an_out_scene_no_longer_adds_two_recoils() -> None:
    curve = zoom_curve(plan_camera(Settings(), 2, 96, "out"))
    assert curve[0] - curve[5] < 0.05, "the old version lost 9 % in 5 frames"


def test_a_short_scene_or_a_big_setting_is_slowed_down_not_jerked() -> None:
    settings = Settings()
    settings.assembler.ken_burns_zoom = 0.4
    settings.assembler.impact.zoom = 0.2
    settings.assembler.impact.frames = 2
    for plan in (plan_camera(settings, 2, 24, "in", 6), plan_camera(settings, 2, 24, "out", 6)):
        steps = [abs(b - a) for a, b in itertools.pairwise(zoom_curve(plan))]
        assert max(steps) <= settings.assembler.max_zoom_step + 1e-9


def test_a_tighter_bound_gives_a_slower_camera() -> None:
    settings = Settings()
    settings.assembler.max_zoom_step = 0.002
    plan = plan_camera(settings, 2, 96, "in", 40)
    assert max(abs(b - a) for a, b in itertools.pairwise(zoom_curve(plan))) <= 0.002 + 1e-9


def test_an_old_settings_file_with_the_removed_keys_still_loads() -> None:
    settings = Settings.model_validate(
        {
            "assembler": {
                "punch_in": {"zoom": 0.1, "frames": 5},
                "impact": {"zoom": 0.05, "frames_in": 4, "frames_out": 6},
            }
        }
    )
    assert settings.assembler.punch_in.zoom == 0.1 and settings.assembler.impact.frames == 12


def test_the_scene_without_ken_burns_gets_only_the_framing_and_the_push() -> None:
    plan = plan_camera(Settings(), 2, 60, None, 20)
    curve = zoom_curve(plan)
    assert curve[0] == pytest.approx(1.08) and curve[-1] > curve[19]
    assert x_curve(plan) is None


# ------------------------------------------------------------------ real renders


@pytest.mark.slow
@requires_ffmpeg
def test_the_cuts_and_the_duration_do_not_move_with_the_new_camera(tmp_path: Path) -> None:
    durations = [1.0, 1.2, 1.1, 1.3, 1.0]
    images = [
        make_color_image(tmp_path / f"s{i}.png", c, "270x480")
        for i, c in enumerate(["red", "blue", "green", "yellow", "magenta"])
    ]
    voice = make_tone(tmp_path / "v.mp3", sum(durations))
    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n", encoding="utf-8")
    lengths = []
    for effects_on in (False, True):
        settings = Settings()
        settings.assembler.fps = 30
        settings.assembler.resolution = "270x480"  # same 9:16 ratio (#214)
        settings.assembler.punch_in.enabled = effects_on
        settings.assembler.impact.enabled = effects_on
        effects = (
            build_effects(settings, _timeline(), _scenes({1: "soudain", 3: "soudain"}), AssemblyOptions())
            if effects_on
            else None
        )
        out = tmp_path / f"out{effects_on}.mp4"
        Assembler(settings).assemble(images, durations, voice, ass, out, effects=effects)
        lengths.append(probe_duration(out))
    assert lengths[0] == pytest.approx(lengths[1], abs=0.04)
    assert lengths[0] == pytest.approx(sum(durations), abs=0.1)
