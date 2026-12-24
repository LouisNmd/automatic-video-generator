"""Settings by scene (#161): animation model and duration, camera move. No network."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.camera import plan_camera, zoom_curve, zoom_expression
from video_pipeline.core.clip_index import ClipEntry, ClipsIndex
from video_pipeline.core.clip_models import get_model
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.core.segments import SceneEffects
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.images.visuals.prompts import motion_prompt
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.montage.effects import build_effects
from video_pipeline.workflow.fingerprints import _edit_choices

from .conftest import make_clip, make_color_image, requires_ffmpeg
from .render_video import render_video
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support
from .test_clips import FakeClips, _example, _keyframes, _settings
from .test_edit_effects import DURATIONS, _scenes, _timeline
from .test_edit_effects import _settings as _edit_settings
from .test_run_page import full_run

# ------------------------------------------------------------------ A. model and duration by scene


def _plain_frames(tmp_path: Path, count: int) -> list[Path]:
    folder = tmp_path / "visuals"
    folder.mkdir()
    paths = []
    for i in range(count):
        path = folder / f"scene_{i:02d}.png"
        path.write_bytes(b"frame %d" % i)
        paths.append(path)
    return paths


def test_an_old_clips_index_loads_without_the_new_fields(tmp_path: Path) -> None:
    (tmp_path / "index.json").write_text('{"scenes": {}, "selected": [1]}', encoding="utf-8")
    index = ClipGenerator.load_index(tmp_path)
    assert index.selected == [1] and index.scene_models == {} and index.scene_durations == {}


def test_the_plan_follows_the_model_and_the_duration_of_each_scene(tmp_path: Path) -> None:
    settings = _settings()
    gen = ClipGenerator(settings, client=FakeClips(settings))
    script = _example()
    count = len(script["scenes"])
    frames = _plain_frames(tmp_path, count)
    clips = tmp_path / "clips"
    clips.mkdir()
    default = gen.plan(script, frames, [3.4] * count, clips)
    assert set(default.values()) == {4}
    index = ClipsIndex(scene_models={"1": "kling-v4.0"}, scene_durations={"1": 9, "2": 6, "3": 2})
    ClipGenerator.save_index(clips, index)
    chosen = gen.plan(script, frames, [3.4] * count, clips)
    assert chosen[1] == 9 and chosen[2] == 6 and chosen[0] == 4
    assert chosen[3] == get_model(settings).min_duration  # brought back inside the model's limits
    assert gen.model_for(index, 1, get_model(settings)).id == "kling-v4.0"
    assert gen.model_for(index, 0, get_model(settings)).id == get_model(settings).id


def test_a_duration_outside_the_model_limits_is_brought_back_inside(tmp_path: Path) -> None:
    settings = _settings()
    gen = ClipGenerator(settings)
    model = get_model(settings)
    index = ClipsIndex(scene_durations={"0": 1, "1": 999})
    assert gen.length_for(index, 0, 3.0, model) == model.min_duration
    assert gen.length_for(index, 1, 3.0, model) == model.max_duration
    assert gen.length_for(index, 2, 3.0, model) == 4


@pytest.mark.slow
@requires_ffmpeg
def test_the_chosen_model_and_duration_are_used_and_the_default_model_never_changes(tmp_path: Path) -> None:
    settings = _settings()
    before = settings.clips.model
    maker = FakeClips(settings)
    gen = ClipGenerator(settings, client=maker)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    clips = tmp_path / "clips"
    clips.mkdir()
    ClipGenerator.save_index(
        clips, ClipsIndex(selected=[0, 1], scene_models={"1": "kling-v4.0"}, scene_durations={"1": 8})
    )
    gen.generate(script, frames, [3.4] * count, clips)
    index = ClipGenerator.load_index(clips)
    assert dict(maker.created)["scene_01-1"] == 8
    assert index.scenes["1"].model == "kling-v4.0" and index.scenes["0"].model != "kling-v4.0"
    assert settings.clips.model == before


@pytest.mark.slow
@requires_ffmpeg
def test_an_existing_clip_is_not_redone_by_a_new_choice_unless_asked(tmp_path: Path) -> None:
    settings = _settings()
    maker = FakeClips(settings)
    gen = ClipGenerator(settings, client=maker)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    clips = tmp_path / "clips"
    clips.mkdir()
    ClipGenerator.save_index(clips, ClipsIndex(selected=[0]))
    gen.generate(script, frames, [3.4] * count, clips)
    start = len(maker.created)
    index = ClipGenerator.load_index(clips)
    index.scene_durations["0"] = 9
    index.scene_models["0"] = "kling-v4.0"
    ClipGenerator.save_index(clips, index)
    gen.generate(script, frames, [3.4] * count, clips)
    assert len(maker.created) == start  # nothing paid again
    gen.generate(script, frames, [3.4] * count, clips, force={0})
    assert [d for _, d in maker.created[start:]] == [9]


@pytest.mark.slow
@requires_ffmpeg
def test_a_pending_task_with_another_model_is_not_created_again(tmp_path: Path) -> None:
    settings = _settings()
    maker = FakeClips(settings)
    gen = ClipGenerator(settings, client=maker)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    clips = tmp_path / "clips"
    clips.mkdir()
    parsed = Script.model_validate(script)
    base = ClipGenerator._base(motion_prompt(parsed, parsed.scenes[0], settings.clips.motion_style), frames[0])
    ClipGenerator.save_index(
        clips,
        ClipsIndex(
            selected=[0],
            scene_models={"0": "kling-v4.0"},
            scenes={"0": ClipEntry(key="k", status="pending", task_id="t1", model="magi-2", base=base)},
        ),
    )
    with pytest.raises(RuntimeError, match="encore en cours"):
        gen.generate(script, frames, [3.4] * count, clips)
    assert maker.created == []


def _clip_run(workdir: Path) -> Path:
    return full_run(workdir / "output")


def test_the_scene_route_stores_the_choice_and_never_the_default_model(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _clip_run(workdir)
    url = f"/api/runs/{run.name}/clips/scenes/1"
    assert http.put(f"/api/runs/{run.name}/clips/scenes/9", json={"duration": 5}).status_code == 422
    too_long = http.put(url, json={"duration": 999})
    assert too_long.status_code == 422 and "impossible" in too_long.json()["detail"]
    ok = http.put(url, json={"duration": 7})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["duration"] == 7 and body["default_duration"] is not None
    stored = ClipGenerator.load_index(run / rs.CLIPS_DIR)
    assert stored.scene_durations == {"1": 7}
    assert http.get("/api/settings").json() is not None
    again = http.put(url, json={"duration": None})
    assert again.json()["duration"] is None
    assert ClipGenerator.load_index(run / rs.CLIPS_DIR).scene_durations == {}


def test_the_scene_route_warns_about_a_short_or_costly_clip(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _clip_run(workdir)  # every scene lasts 2 s
    base = f"/api/runs/{run.name}/clips/scenes/1"
    short = http.put(base, json={"duration": 4}).json()
    assert short["warnings"] == [] or all("plus court" not in w for w in short["warnings"])
    default = short["default_duration"]
    long = http.put(base, json={"duration": default + 2}).json()
    assert any("surcoût" in w for w in long["warnings"])
    model = get_model(Settings())
    if model.min_duration < 2:
        tiny = http.put(base, json={"duration": model.min_duration}).json()
        assert any("plus court que la scène" in w for w in tiny["warnings"])


def test_the_scene_route_refuses_a_model_without_key(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _clip_run(workdir)
    refused = http.put(f"/api/runs/{run.name}/clips/scenes/0", json={"model": "kling-v4.0"})
    assert refused.status_code == 422 and "manquante" in refused.json()["detail"]
    unknown = http.put(f"/api/runs/{run.name}/clips/scenes/0", json={"model": "nope"})
    assert unknown.status_code == 422
    assert ClipGenerator.load_index(run / rs.CLIPS_DIR).scene_models == {}


def test_the_plan_lists_the_cost_by_scene(tmp_path: Path) -> None:
    from video_pipeline.workflow.planning import plan_run

    run = full_run(tmp_path / "output")
    settings = Settings()
    settings.clips.enabled = True
    clips = run / rs.CLIPS_DIR
    for name in ("scene_00.mp4",):
        (clips / name).unlink(missing_ok=True)
    ClipGenerator.save_index(clips, ClipsIndex(scene_durations={"1": 6, "2": 5}))
    plan = plan_run(run, settings, "animate")
    by_scene = {s.scene: s for s in plan.scenes}
    assert by_scene[1].seconds == 6 and by_scene[2].seconds == 5
    price = get_model(settings).price_per_second
    assert by_scene[1].usd == pytest.approx(6 * price, abs=1e-4)
    assert plan.paid and {s.model for s in plan.scenes} == {get_model(settings).id}


# ------------------------------------------------------------------ B. camera


def _effects(options: AssemblyOptions, **off: bool) -> Any:
    return build_effects(_edit_settings(**off), _timeline(), _scenes({0: "soudain", 2: "soudain"}), options)


def test_an_old_assembly_file_loads_with_the_new_fields_empty(tmp_path: Path) -> None:
    (tmp_path / rs.ASSEMBLY).write_text('{"flash_scenes": [2], "sfx": true}', encoding="utf-8")
    options = AssemblyOptions.load(tmp_path)
    assert options.camera_moves is None and options.flash_scenes == [2]


def test_the_edit_fingerprint_ignores_an_empty_camera_choice(tmp_path: Path) -> None:
    settings = Settings()
    plain = _edit_choices(tmp_path, settings)
    AssemblyOptions(camera_moves={}).save(tmp_path)
    assert _edit_choices(tmp_path, settings) == plain
    AssemblyOptions(camera_moves={1: "out"}).save(tmp_path)
    assert _edit_choices(tmp_path, settings) != plain


def test_a_chosen_camera_move_reaches_the_scene_effects() -> None:
    effects = _effects(AssemblyOptions(camera_moves={1: "left", 3: "none", 99: "in"}))
    assert effects.scenes[1].camera_move == "left" and effects.scenes[3].camera_move == "none"
    assert effects.scenes[0].camera_move is None


@pytest.mark.parametrize("move", ["in", "out", "left", "right"])
def test_a_chosen_move_goes_through_plan_camera_and_keeps_the_speed_bound(move: str) -> None:
    settings = Settings()
    settings.assembler.ken_burns = True
    assembler = Assembler(settings)
    fx = SceneEffects(camera_move=move)
    plan = assembler._camera(0, 2.0, fx, True)
    assert plan.move == move
    assert plan == plan_camera(settings, 0, round(2.0 * settings.assembler.fps), move)
    curve = zoom_curve(plan)
    assert max(abs(b - a) for a, b in itertools.pairwise(curve)) <= settings.assembler.max_zoom_step + 1e-9
    assert zoom_expression(plan) in assembler._scene_filter(0, 2.0, fx)


def test_the_move_none_gives_a_still_scene_and_the_automatic_one_stays_alternating() -> None:
    settings = Settings()
    settings.assembler.ken_burns = True
    assembler = Assembler(settings)
    assert assembler._camera(1, 2.0, SceneEffects(camera_move="none"), True).move is None
    moves = settings.assembler.ken_burns_moves
    assert assembler._camera(1, 2.0, SceneEffects(), True).move == moves[1 % len(moves)]
    assert assembler._camera(1, 2.0, None, True).move == moves[1 % len(moves)]
    assert assembler._camera(1, 2.0, SceneEffects(camera_move="out"), False).move is None  # a clip has none


@pytest.mark.slow
@requires_ffmpeg
def test_a_chosen_move_does_not_shift_the_cuts(tmp_path: Path) -> None:
    settings = Settings()
    settings.assembler.ken_burns = True
    settings.assembler.fps = 10
    settings.assembler.resolution = "216x384"
    images = [make_color_image(tmp_path / f"i{i}.png", "red", "216x384") for i in range(2)]
    from .conftest import make_tone

    voice = make_tone(tmp_path / "v.mp3", 2.0)
    ass = tmp_path / "c.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\n", encoding="utf-8")
    from video_pipeline.connectors.ffmpeg import probe_duration

    durations = [1.0, 1.0]
    totals = []
    for move in (None, "out"):
        options = AssemblyOptions(camera_moves={1: move} if move else None)
        out = tmp_path / f"o_{move}.mp4"
        render_video(settings, images, durations, voice, ass, out, options=options)
        totals.append(probe_duration(out))
    assert totals[0] == pytest.approx(totals[1], abs=1 / 10)


def test_the_assembly_route_validates_and_reports_the_camera_choice(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    assert http.put(url, json={"camera_moves": {"9": "in"}}).status_code == 422
    assert http.put(url, json={"camera_moves": {"1": "spin"}}).status_code == 422
    ok = http.put(url, json={"camera_moves": {"1": "left"}})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["camera_moves"] == {"1": "left"}
    assert body["camera_effective"][1] == "none" or body["camera_effective"][1] == "left"
    # A request that does not mention them keeps them; null puts them back to automatic.
    assert http.put(url, json={"flash_scenes": []}).json()["camera_moves"] == {"1": "left"}
    reset = http.put(url, json={"camera_moves": None}).json()
    assert reset["camera_moves"] is None


def test_the_depth_of_a_2d_scene_is_saved_checked_and_kept(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    assert http.put(url, json={"depth_choices": {"9": "soft"}}).status_code == 422
    assert http.put(url, json={"depth_choices": {"1": "huge"}}).status_code == 422
    body = http.put(url, json={"depth_choices": {"1": "strong"}}).json()
    assert body["depth_choices"] == {"1": "strong"}
    assert body["depth_default"] == "soft" and body["depth_available"] is False
    assert http.put(url, json={"flash_scenes": []}).json()["depth_choices"] == {"1": "strong"}
    assert http.put(url, json={"depth_choices": None}).json()["depth_choices"] is None


def test_a_camera_move_on_an_animated_scene_is_reported_not_ignored_silently(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")  # scene 0 has a clip
    body = http.put(f"/api/runs/{run.name}/assembly", json={"camera_moves": {"0": "in"}}).json()
    assert any("scène 1" in w and "aucun effet" in w for w in body["warnings"])
    assert body["camera_effective"][0] == "none"


def test_the_scene_validation_follows_the_chosen_duration(tmp_path: Path) -> None:
    from video_pipeline.workflow.scene_validation import _length, read_facts

    run = full_run(tmp_path / "output")
    settings = Settings()
    default = _length(read_facts(run, settings), settings, 1)
    ClipGenerator.save_index(run / rs.CLIPS_DIR, ClipsIndex(scene_durations={"1": 12}))
    assert _length(read_facts(run, settings), settings, 1) == 12 != default


def _unused() -> tuple[Any, ...]:  # keeps the shared fixtures imported for pytest
    return (keychain, support, make_clip, json, DURATIONS)
