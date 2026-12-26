"""Settings by scene (#161): animation model and duration, choices of the old montage. No network."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.clip_index import ClipEntry, ClipsIndex
from video_pipeline.core.clip_models import get_model
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.images.visuals.prompts import motion_prompt
from video_pipeline.workflow.fingerprints import _edit_choices

from .conftest import requires_ffmpeg
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_clips import FakeClips, _example, _keyframes, _settings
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


# ------------------------------------------------------------------ B. choices of the removed montage


def test_the_choices_of_the_removed_montage_load_and_still_count(tmp_path: Path) -> None:
    """A video assembled with them must not become « à refaire » (#517): they are kept, and change no picture."""
    old = '{"flash_scenes": [2], "sfx": true, "camera_moves": {"1": "out"}, "depth_choices": {"1": "strong"}}'
    settings = Settings()
    plain = _edit_choices(tmp_path, settings)
    (tmp_path / rs.ASSEMBLY).write_text(old, encoding="utf-8")
    options = AssemblyOptions.load(tmp_path)
    assert options.flash_scenes == [2] and options.camera_moves == {1: "out"} and options.depth_choices == {1: "strong"}
    assert _edit_choices(tmp_path, settings) != plain
    AssemblyOptions(camera_moves={}).save(tmp_path)
    assert _edit_choices(tmp_path, settings) == plain


def test_saving_the_music_keeps_the_old_choices_and_the_screen_never_sees_them(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")
    AssemblyOptions(flash_scenes=[2], camera_moves={1: "left"}).save(run)
    body = http.put(f"/api/runs/{run.name}/assembly", json={"music": "none"}).json()
    assert not {"flash_scenes", "camera_moves", "depth_choices", "warnings"} & set(body)
    kept = AssemblyOptions.load(run)
    assert kept.flash_scenes == [2] and kept.camera_moves == {1: "left"}


def test_the_scene_validation_follows_the_chosen_duration(tmp_path: Path) -> None:
    from video_pipeline.workflow.scene_validation import _length, read_facts

    run = full_run(tmp_path / "output")
    settings = Settings()
    default = _length(read_facts(run, settings), settings, 1)
    ClipGenerator.save_index(run / rs.CLIPS_DIR, ClipsIndex(scene_durations={"1": 12}))
    assert _length(read_facts(run, settings), settings, 1) == 12 != default
