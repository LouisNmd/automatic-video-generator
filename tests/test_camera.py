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


# --------------------------------------------------------------------------- exact values and edges (#215)


def _plan(**changes: object) -> CameraPlan:
    values: dict[str, object] = {
        "frames": 30,
        "move": None,
        "punch": 0.0,
        "amplitude": 0.0,
        "push": 0.0,
        "impact_frame": None,
        "impact_frames": 1,
        "pause": 0,
        "step_limit": 0.006,
    }
    values.update(changes)
    return CameraPlan(**values)  # type: ignore[arg-type]


def test_a_scene_moves_when_any_one_of_its_three_movements_is_there() -> None:
    from video_pipeline.camera import CameraPlan as Plan

    assert _plan().moves is False
    assert _plan(amplitude=0.1).moves is True
    assert _plan(push=0.1, impact_frame=5).moves is True
    assert _plan(pause=3, impact_frame=5).moves is True
    assert Plan.moves.fget(_plan(amplitude=0.0, push=0.0, pause=0)) is False  # type: ignore[attr-defined]


def test_the_still_framing_is_the_punch_in_capped_at_the_maximum_zoom() -> None:
    assert _plan(punch=0.08).static_zoom == pytest.approx(1.08)
    assert _plan(punch=0.0).static_zoom == 1.0
    assert _plan(punch=2.0).static_zoom == MAX_ZOOM


def test_a_pause_or_a_push_without_an_impact_frame_changes_nothing() -> None:
    from video_pipeline.camera import _clock, _ramp

    assert _clock(_plan(pause=3, impact_frame=None), 7) == 7
    assert _ramp(_plan(push=0.1, impact_frame=None), 7) == 0.0
    assert _ramp(_plan(push=0.0, impact_frame=5, impact_frames=4), 8) == 0.0, "no push, no ramp"
    assert _ramp(_plan(push=0.1, impact_frame=5, impact_frames=4), 7) == pytest.approx(0.5)


def test_the_moves_use_the_configured_zoom_when_the_speed_bound_is_not_reached() -> None:
    settings = Settings()
    zoom = settings.assembler.ken_burns_zoom
    long = 300  # slow enough that the bound does not shrink anything
    assert plan_camera(settings, 0, long, "in").amplitude == pytest.approx(zoom)
    assert plan_camera(settings, 0, long, "out").amplitude == pytest.approx(zoom)
    assert plan_camera(settings, 0, long, "left").amplitude == pytest.approx(zoom * 0.6)
    assert plan_camera(settings, 0, long, None).amplitude == 0.0


def test_a_move_too_fast_for_the_bound_is_shrunk_and_stops_shrinking_once_it_fits() -> None:
    settings = Settings()
    fast = plan_camera(settings, 0, 12, "in")
    assert 0 < fast.amplitude < settings.assembler.ken_burns_zoom
    assert (
        max(abs(b - a) for a, b in itertools.pairwise(zoom_curve(fast)))
        <= settings.assembler.max_zoom_step * 0.6 + 1e-9
    )
    # Shrunk no more than needed: one 8 % step less shrinking would no longer fit under the bound.
    from dataclasses import replace

    bigger = replace(fast, amplitude=fast.amplitude / 0.92)
    assert max(abs(b - a) for a, b in itertools.pairwise(zoom_curve(bigger))) > settings.assembler.max_zoom_step * 0.6


def test_the_pause_of_a_scene_moving_out_lasts_the_configured_frames_or_what_is_left() -> None:
    settings = Settings()
    frames_wanted = settings.assembler.impact.frames
    assert plan_camera(settings, 0, 100, "out", 20).pause == frames_wanted
    assert plan_camera(settings, 0, 100, "out", 97).pause == 2, "frames - 1 - impact_frame, what is left"
    assert plan_camera(settings, 0, 100, "out", 98).pause == 1


def test_a_push_is_slowed_down_inside_the_room_the_scene_has_left() -> None:
    settings = Settings()
    settings.assembler.impact.zoom = 0.4  # far too big a push for the few frames that are left
    settings.assembler.impact.frames = 2  # it can be slowed down to the room, no further
    frames, impact = 12, 6
    plan = plan_camera(settings, 0, frames, "in", impact)
    room = frames - impact
    assert plan.impact_frames == room - 1, "slowed down as much as the room allows, then the push is reduced"
    assert plan.impact_frame + plan.impact_frames <= frames
    assert 0 < plan.push < 0.4
    assert max(abs(b - a) for a, b in itertools.pairwise(zoom_curve(plan))) <= settings.assembler.max_zoom_step + 1e-9


def test_the_expression_has_a_clock_with_a_pause_only_when_there_is_an_impact_frame() -> None:
    assert "lt(on," in zoom_expression(_plan(move="out", amplitude=0.1, pause=3, impact_frame=5))
    assert "lt(on," not in zoom_expression(_plan(move="out", amplitude=0.1, pause=3, impact_frame=None))
    assert "lt(on," not in zoom_expression(_plan(move="out", amplitude=0.1, pause=0, impact_frame=5))
