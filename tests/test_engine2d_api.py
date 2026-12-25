"""The 2D engine in the app (#181): mode, plan type and effects per scene, marks, drawings. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.drawings import load_marks
from video_pipeline.core.run_state import RunState
from video_pipeline.core.scene2d_choices import load_choices
from video_pipeline.core.staging import RECIPE_LABELS
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.images.layers import analysis
from video_pipeline.engines.images.layers.generator import LayerGenerator
from video_pipeline.engines.motion2d.render import is_2d
from video_pipeline.engines.motion2d.scene2d_effects import drawing_signature
from video_pipeline.workflow.fingerprints import fingerprint
from video_pipeline.workflow.validation import Validation

from . import test_layers_drawings as d
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_layers import EXAMPLE, make, make_script


def _drawn_run(workdir: Path, script: dict[str, Any] | None = None, draw: bool = True) -> Path:
    run = workdir / "output" / "20261215_100000_test"
    visuals = run / "visuals"
    for character in EXAMPLE["cast"]:
        analysis.save_png(visuals / "cast" / f"{character['id']}.png", d.standing())
    rs.RunState(topic="Test").save(run)
    script = script or make_script()
    (run / rs.SCRIPT).write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    if draw:
        gen, ai = make()
        ai.model = LayerGenerator(Settings()).ai.model  # the key holds the model: the app's own
        gen.generate(script, visuals, None, False)
    return run


def _url(run: Path, index: int) -> str:
    return f"/api/runs/{run.name}/scenes/{index}/engine2d"


@pytest.mark.slow
def test_the_panel_shows_the_plan_with_its_reason_the_words_and_the_drawings(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    view = http.get(_url(run, 0)).json()
    assert view["available"] and view["mode"] == "2d" and view["recipe"] == "lit_character"
    assert "personnage" in view["reason"] and view["recipe_manual"] is False
    assert {o["recipe"] for o in view["options"]} == {"living_set", "living_scene", "lit_character"}
    assert next(o for o in view["options"] if o["current"])["recipe"] == "lit_character"
    (layer,) = view["layers"]
    assert layer["kind"] == "lit_character" and layer["status"] == "accepted" and layer["scenes"] == [0]
    assert layer["file"] == "visuals/scene_00.png" and [m["name"] for m in layer["marks"]] == ["light"]


def test_an_old_script_without_a_description_keeps_the_old_screen(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    old = json.loads(json.dumps(EXAMPLE))
    for scene in old["scenes"]:
        scene.pop("staging", None)
    run = _drawn_run(workdir, old, draw=False)
    assert http.get(_url(run, 0)).json()["available"] is False
    refused = http.put(_url(run, 0), json={"mode": "still"})
    assert refused.status_code == 422 and "mise en scène" in refused.json()["detail"]
    assert http.get(_url(run, 99)).status_code == 422


@pytest.mark.slow
def test_a_plan_type_only_saves_the_choice_and_never_draws_or_asks_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    done = http.put(_url(run, 6), json={"recipe": "lit_character"})  # another plan needs a new drawing
    assert done.status_code == 200, "free since #272: only « Lancer l'animation 2D » pays"
    assert done.json()["job"] is None and not ctx.jobs.running()
    assert load_choices(run / "visuals").scenes["6"].recipe == "lit_character"
    options = done.json()["view"]["options"]
    assert next(o for o in options if o["recipe"] == "lit_character")["new_drawings"] == 0, "the image is kept (#475)"
    assert done.json()["view"]["drawn"] is True


@pytest.mark.slow
def test_launching_the_2d_animation_asks_confirmation_then_runs_one_task_with_the_preview(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    (run / "visuals" / "scene_06.png").unlink()  # a scene without an image has one to draw
    refused = http.post(f"/api/runs/{run.name}/layers/draw", json={"scenes": [6], "then_preview": True})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]
    assert not ctx.jobs.running()
    started = http.post(
        f"/api/runs/{run.name}/layers/draw", json={"scenes": [6], "then_preview": True, "confirmed": True}
    )
    assert started.status_code == 200
    command = started.json()["command"]
    assert "--then-preview" in command and _scene_args(command) == [6]
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


@pytest.mark.slow
def test_nothing_to_draw_launches_the_preview_only_without_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    started = http.post(f"/api/runs/{run.name}/layers/draw", json={"scenes": [0], "then_preview": True})
    assert started.status_code == 200 and "--then-preview" in started.json()["command"]
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


@pytest.mark.slow
def test_automatic_can_come_back_for_free(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    chosen = http.put(_url(run, 6), json={"recipe": "lit_character"})
    assert chosen.status_code == 200 and chosen.json()["view"]["recipe"] == "lit_character"
    assert http.put(_url(run, 6), json={"recipe": "nope"}).status_code == 422
    auto = http.put(_url(run, 6), json={"recipe": None})
    assert auto.json()["view"]["recipe"] == "living_scene" and auto.json()["view"]["recipe_manual"] is False
    assert auto.json()["view"]["drawn"] is True, "the drawing of the automatic plan is still there"
    assert load_choices(run / "visuals").scenes == {} and not ctx.jobs.running()


@pytest.mark.slow
def test_the_mode_never_deletes_a_clip_and_never_starts_one(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    clips = run / rs.CLIPS_DIR
    clips.mkdir()
    (clips / "scene_03.mp4").write_bytes(b"a clip that was paid")
    ClipGenerator.set_selection(clips, [3], 7)
    assert is_2d(run, 3, False)
    still = http.put(_url(run, 3), json={"mode": "still"})
    assert still.status_code == 200 and still.json()["view"]["mode"] == "still"
    assert (clips / "scene_03.mp4").read_bytes() == b"a clip that was paid"
    assert ClipGenerator.selection(clips) == []
    assert not is_2d(run, 3, False), "a still scene is not drawn by the engine"
    clip = http.put(_url(run, 3), json={"mode": "clip"})
    assert clip.json()["view"]["mode"] == "clip" and ClipGenerator.selection(clips) == [3]
    assert clip.json()["job"] is None and not ctx.jobs.running(), "choosing a clip never starts it"
    again = http.put(_url(run, 3), json={"mode": "2d"})
    assert again.json()["view"]["mode"] == "2d" and ClipGenerator.selection(clips) == []
    assert is_2d(run, 3, False)
    assert (clips / "scene_03.mp4").exists()


@pytest.mark.slow
def test_a_mark_outside_the_drawing_is_refused_and_a_hand_placed_mark_is_kept(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    layer = "lit:0"
    url = f"/api/runs/{run.name}/layers/marks"
    for x, y in ((1.5, 0.5), (-0.1, 0.5), (0.5, 2)):
        assert http.put(url, json={"layer": layer, "name": "light", "x": x, "y": y}).status_code == 422
    assert http.put(url, json={"layer": "nope", "name": "light", "x": 0.5, "y": 0.5}).status_code == 422
    assert http.put(url, json={"layer": layer, "name": "banana", "x": 0.5, "y": 0.5}).status_code == 422
    ok = http.put(url, json={"layer": layer, "name": "light", "x": 0.31, "y": 0.62})
    assert ok.status_code == 200, ok.text
    visuals = run / "visuals"
    # A new calculation never overwrites it; another picture has its own marks, and the first gets it back.
    gen, ai = make()
    ai.model = LayerGenerator(Settings()).ai.model
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    gen.generate(script, visuals, None, False)
    image = visuals / "scene_00.png"
    first = image.read_bytes()
    analysis.save_png(image, d.decor(4))  # another picture: the click says nothing about it
    gen.generate(script, visuals, None, False)
    other = load_marks(visuals / "layers", LayerGenerator.load_index(visuals).layers[layer])
    assert other is not None and other.points["light"].source == "computed"
    image.write_bytes(first)
    gen.generate(script, visuals, None, False)
    kept = load_marks(visuals / "layers", LayerGenerator.load_index(visuals).layers[layer])
    assert kept is not None and kept.points["light"].source == "click" and kept.points["light"].x == 0.31
    (shown,) = http.get(_url(run, 0)).json()["layers"][0]["marks"]
    assert shown["source"] == "click" and shown["trusted"]
    # « Recalculer » is the only way to lose a click.
    again = http.post(f"{url}/recalculate", json={"layer": layer})
    assert again.status_code == 200, again.text
    fresh = load_marks(visuals / "layers", LayerGenerator.load_index(visuals).layers[layer])
    assert fresh is not None and fresh.points["light"].source == "computed"


@pytest.mark.slow
def test_a_mark_under_the_threshold_is_listed_to_check_with_its_french_name(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    layers_dir = run / "visuals" / "layers"
    index = LayerGenerator.load_index(run / "visuals")
    entry = index.layers["lit:0"]
    marks = load_marks(layers_dir, entry)
    assert marks is not None
    marks.points["light"].confidence = 0.2
    (layers_dir / (Path(entry.file).stem + ".marks.json")).write_text(marks.model_dump_json(), encoding="utf-8")
    view = http.get(_url(run, 0)).json()
    assert ["lit:0", "light", "la source de lumière"] in view["to_check"] and view["threshold"] == 0.4


@pytest.mark.slow
def test_redrawing_a_drawing_asks_confirmation_for_that_drawing_alone(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    url = f"/api/runs/{run.name}/layers/redraw"
    refused = http.post(url, json={"layers": ["decor:1"]})
    assert refused.status_code == 409 and "scènes" not in " ".join(refused.json()["plan"]["notes"])
    assert http.post(url, json={"layers": ["nope"]}).status_code == 422
    done = http.post(url, json={"layers": ["decor:1"], "confirmed": True})
    assert done.status_code == 200
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


def test_missing_drawings_are_drawn_only_once_the_plan_is_confirmed(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    url = f"/api/runs/{run.name}/layers/draw"
    refused = http.post(url, json={})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]
    assert http.post(url, json={"confirmed": True}).status_code == 200
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


@pytest.mark.slow
def test_a_dropped_image_replaces_a_drawing_and_is_marked_as_the_users(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    ok, png = cv2.imencode(".png", d.standing())
    assert ok
    url = f"/api/runs/{run.name}/layers/image"
    assert http.put(url, params={"layer": "nope"}, content=png.tobytes()).status_code == 422
    assert http.put(url, params={"layer": "lit:5"}, content=b"not an image").status_code == 422
    res = http.put(url, params={"layer": "lit:5"}, content=png.tobytes())
    assert res.status_code == 200 and res.json()["status"] == "manual"
    index = LayerGenerator.load_index(run / "visuals")
    assert index.layers["lit:5"].origin == "manual"
    listing = http.get(f"/api/runs/{run.name}/layers").json()
    assert any(layer["id"] == "lit:5" and layer["status"] == "manual" for layer in listing)
    assert np.asarray(png).size


@pytest.mark.slow
def test_the_choice_changes_only_the_image_state_of_its_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.workflow.scene_validation import part_fingerprints, read_facts

    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    settings = Settings()
    before = [part_fingerprints(read_facts(run, settings), settings, i) for i in range(7)]
    http.put(_url(run, 5), json={"intensity": 150})
    after = [part_fingerprints(read_facts(run, settings), settings, i) for i in range(7)]
    changed = [i for i in range(7) if before[i] != after[i]]
    assert changed == [5] and before[5]["animation"] == after[5]["animation"]


def _shown(http: TestClient, run: Path) -> list[bool]:
    return [s["animation_shown"] for s in http.get(f"/api/runs/{run.name}").json()["scenes"]]


def test_the_animation_block_is_shown_only_for_the_clip_mode(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    assert not any(_shown(http, run)), "a scene of the 2D engine has nothing to do with a paid clip"
    assert http.put(_url(run, 1), json={"mode": "clip"}).status_code == 200
    shown = _shown(http, run)
    assert shown[1] and not shown[0] and not shown[2]
    assert http.put(_url(run, 1), json={"mode": "still"}).status_code == 200
    assert not _shown(http, run)[1]


def test_an_existing_chosen_clip_keeps_its_block_since_it_wins_over_the_drawing(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    clips = run / rs.CLIPS_DIR
    clips.mkdir()
    (clips / "scene_02.mp4").write_bytes(b"\x00")
    ClipGenerator.set_selection(clips, [2], len(make_script()["scenes"]))
    shown = _shown(http, run)
    assert shown[2] and not shown[3]


def test_a_script_made_before_the_2d_engine_keeps_the_animation_block(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    script = make_script()
    for scene in script["scenes"]:
        scene.pop("staging", None)
    run = _drawn_run(workdir, script=script, draw=False)
    assert all(_shown(http, run))


def test_the_view_says_when_the_drawings_of_the_scene_are_not_made_and_what_they_cost(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    undrawn = http.get(_url(_drawn_run(workdir, draw=False), 0)).json()
    assert undrawn["mode"] == "2d" and undrawn["drawn"] is False
    assert undrawn["missing_drawings"] > 0 and undrawn["draw_usd"] > 0


@pytest.mark.slow
def test_the_view_says_when_the_scene_is_drawn(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    drawn = http.get(_url(_drawn_run(workdir), 0)).json()
    assert drawn["drawn"] is True and drawn["missing_drawings"] == 0


def test_a_2d_scene_without_drawings_is_not_previewed_as_a_still(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from video_pipeline.core.scene2d_choices import Choices, SceneChoice, save_choices
    from video_pipeline.engines.montage import scene_render

    _http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    why = scene_render.undrawn_2d(run, 0, has_clip=False)
    assert why and "Lancer l'animation 2D" in why and "scène 1" in why
    assert scene_render.undrawn_2d(run, 0, has_clip=True) is None, "a clip is drawn by the classic path"
    save_choices(run / rs.VISUALS_DIR, Choices(scenes={"0": SceneChoice(mode="still")}))
    assert scene_render.undrawn_2d(run, 0, has_clip=False) is None, "the still image was chosen on purpose"
    save_choices(run / rs.VISUALS_DIR, Choices(scenes={}))
    monkeypatch.setattr(scene_render, "load_inputs", lambda settings, run_dir: SimpleNamespace(clips=[None] * 8))
    rendered: list[int] = []
    monkeypatch.setattr(scene_render, "render_scene", lambda *a, **k: rendered.append(1))
    with pytest.raises(ValueError, match="son image n'est pas encore prête"):
        scene_render.render_preview(Settings(), run, 0)
    assert not rendered


@pytest.mark.slow
def test_a_drawn_2d_scene_is_not_refused(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.engines.montage import scene_render

    _http, _ctx, workdir = app
    assert scene_render.undrawn_2d(_drawn_run(workdir), 0, has_clip=False) is None


def _with_timeline(run: Path) -> Path:
    from video_pipeline.core.timeline import SceneTiming, Timeline

    count = len(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"])
    scenes = [SceneTiming(index=i, text="t", audio_path="", start=3.0 * i, duration=3.0) for i in range(count)]
    (run / rs.TIMELINE).write_text(Timeline(voice_engine="t", scenes=scenes).model_dump_json(), encoding="utf-8")
    return run


def test_the_montage_warns_about_2d_scenes_without_drawings_without_blocking(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.core.scene2d_choices import Choices, SceneChoice, save_choices

    http, _ctx, workdir = app
    run = _with_timeline(_drawn_run(workdir, draw=False))
    count = len(make_script()["scenes"])
    keep_still = {str(i): SceneChoice(mode="still") for i in range(2, count)}
    save_choices(run / rs.VISUALS_DIR, Choices(scenes=keep_still))
    warnings = http.get(f"/api/runs/{run.name}/assembly").json()["warnings"]
    found = [w for w in warnings if "sans image prête" in w]
    assert found == [
        "scènes 1, 2 : mode Moteur 2D sans image prête, la vidéo les montrera en image fixe. "
        "Lancez l'animation 2D dans le bloc Moteur 2D, ou choisissez « Image fixe »."
    ]


@pytest.mark.slow
def test_the_montage_has_no_such_warning_once_drawn(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _with_timeline(_drawn_run(workdir))
    warnings = http.get(f"/api/runs/{run.name}/assembly").json()["warnings"]
    assert not [w for w in warnings if "sans image prête" in w]


# --------------------------------------------------------------------------- « tout dessiner » (#216)


def _modes(run: Path, **modes: str) -> None:
    """Choose the mode of scenes (keys « s3 » = index 3)."""
    from video_pipeline.core.scene2d_choices import SceneChoice, load_choices, save_choices

    visuals = run / "visuals"
    choices = load_choices(visuals)
    for key, mode in modes.items():
        choices.scenes[key[1:]] = SceneChoice(mode=mode)  # type: ignore[arg-type]
    save_choices(visuals, choices)


def _scene_args(command: list[str]) -> list[int]:
    return [int(command[i + 1]) for i, word in enumerate(command) if word == "--scene"]


def test_the_summary_counts_only_the_scenes_in_2d_mode_and_costs_what_the_plan_costs(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    _modes(run, s1="clip", s4="still")
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["scenes_2d"] == [1, 3, 4, 6, 7], "scenes 2 (clip) and 5 (still) are neither counted nor drawn"
    assert summary["drawings"] > 0 and summary["usd_high"] >= summary["usd_low"] > 0
    assert set(summary["scenes_to_draw"]) <= set(summary["scenes_2d"])
    free = http.get(f"/api/runs/{run.name}/layers/summary")
    assert free.status_code == 200, "free and without network"


def test_one_drawing_is_counted_per_scene(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["drawings"] == len(summary["scenes_to_draw"]) == 7


@pytest.mark.slow
def test_nothing_is_left_to_draw_after_a_full_drawing(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["drawings"] == 0 and summary["scenes_to_draw"] == [] and summary["usd_high"] == 0


def test_draw_all_asks_for_confirmation_then_launches_exactly_the_scenes_of_the_plan(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    _modes(run, s1="clip", s4="still")
    url = f"/api/runs/{run.name}/layers/draw"
    refused = http.post(url, json={})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]
    assert not ctx.jobs.running(), "nothing starts before the confirmation"
    started = http.post(url, json={"confirmed": True})
    assert started.status_code == 200
    assert _scene_args(started.json()["command"]) == [0, 2, 3, 5, 6], "exactly the 2D scenes, never the clip or still"
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


def test_no_scene_in_2d_mode_is_refused_in_french(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    _modes(run, **{f"s{i}": "still" for i in range(7)})
    res = http.post(f"/api/runs/{run.name}/layers/draw", json={"confirmed": True})
    assert res.status_code == 422 and "Aucune scène n'est en moteur 2D" in res.json()["detail"]
    assert not ctx.jobs.running()


def test_the_per_scene_button_still_draws_the_scenes_it_names(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    _modes(run, s1="clip")
    started = http.post(f"/api/runs/{run.name}/layers/draw", json={"scenes": [1], "confirmed": True})
    assert started.status_code == 200 and _scene_args(started.json()["command"]) == [1]
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


def test_a_character_without_reference_is_named_in_the_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    (run / "visuals" / "cast" / "edward.png").unlink()
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["blocked_scenes"] and any("edward" in n and "référence" in n for n in summary["notes"])
    refused = http.post(f"/api/runs/{run.name}/layers/draw", json={})
    assert any("edward" in n for n in refused.json()["plan"]["notes"])


@pytest.mark.slow
def test_a_flagged_drawing_is_not_asked_again_by_the_button_and_is_named(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    script = make_script()
    run = _drawn_run(workdir, script, draw=False)
    gen, ai = make(bad={"scene": 9})
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(script, run / "visuals")
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["refused_scenes"] == [4, 7] and summary["drawings"] == 0
    assert any("à vérifier" in n for n in summary["notes"])
    assert {item["id"] for item in summary["review"]} == {"scene:3", "scene:6"}


@pytest.mark.slow
def test_a_validated_image_is_announced_as_to_revalidate(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.workflow.scene_actions import validate_part

    http, _ctx, workdir = app
    run = _drawn_run(workdir)

    state = RunState.load(run)
    state.validations["cast"] = Validation(fingerprint="x")
    state.save(run)
    validate_part(run, Settings(), 0, "image")
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][0]["staging"]["decor"] = "a burning harbour"  # scene 1 has a drawing to make again
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert 1 in summary["scenes_to_draw"]
    assert any("Scène 1 : image déjà validée" in n for n in summary["notes"])


# --------------------------------------------------------------------------- one image per scene (#475)


def _drop(run: Path, scene: int, variant: int) -> bytes:
    target = run.parent / "dropped.png"
    analysis.save_png(target, d.decor(variant))
    return target.read_bytes()


@pytest.mark.slow
def test_a_dropped_image_is_the_one_of_the_panel_the_thumbnail_and_the_video(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    mine = _drop(run, 3, 5)
    assert http.put(f"/api/runs/{run.name}/images/scene/3", content=mine).status_code == 200
    view = http.get(_url(run, 3)).json()
    (layer,) = view["layers"]
    assert layer["file"] == "visuals/scene_03.png" and view["drawn"] is True and "still_kept" not in view
    assert (run / "visuals" / "scene_03.png").read_bytes() == mine and is_2d(run, 3, False)
    detail = http.get(f"/api/runs/{run.name}").json()["scenes"][3]
    assert detail["image"]["path"] == "visuals/scene_03.png" and len(detail["versions"]) == 1
    back = http.post(f"/api/runs/{run.name}/images/scene/3/restore", json={"version": detail["versions"][0]["id"]})
    assert back.status_code == 200, back.text
    assert (run / "visuals" / "scene_03.png").read_bytes() != mine and is_2d(run, 3, False)


@pytest.mark.slow
def test_a_drawing_dropped_in_the_panel_is_the_image_of_its_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    mine = _drop(run, 0, 6)
    layer = http.get(_url(run, 0)).json()["layers"][0]["id"]
    done = http.put(f"/api/runs/{run.name}/layers/image?layer={layer}", content=mine)
    assert done.status_code == 200, done.text
    assert (run / "visuals" / "scene_00.png").read_bytes() == mine


def _refuse(run: Path, layer: str, reason: str, *, forget: str | None = None) -> None:
    """The state Louis had (16 Dec 2026): a refused drawing, so its scene was never registered (#218)."""
    visuals = run / rs.VISUALS_DIR
    index = LayerGenerator.load_index(visuals)
    index.layers[layer] = index.layers[layer].model_copy(update={"refusals": [reason]})
    if forget:
        del index.layers[forget]
    for number, scene in list(index.scenes.items()):
        if layer in scene.layers:
            del index.scenes[number]
    (visuals / "layers" / "index.json").write_text(index.model_dump_json(indent=2), encoding="utf-8")


@pytest.mark.slow
def test_a_refused_drawing_of_an_unregistered_scene_is_listed_and_can_be_kept(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    _refuse(run, "lit:0", "dessin coupé par le bord (haut)")
    view = http.get(_url(run, 0)).json()
    assert view["drawn"] is False
    layers = {layer["id"]: layer for layer in view["layers"]}
    assert layers["lit:0"]["status"] == "refused" and layers["lit:0"]["file"]
    assert layers["lit:0"]["reasons"] == ["dessin coupé par le bord (haut)"]
    kept = http.put(f"/api/runs/{run.name}/layers/keep", json={"layer": "lit:0"})
    assert kept.status_code == 200
    after = {layer["id"]: layer for layer in http.get(_url(run, 0)).json()["layers"]}
    assert after["lit:0"]["status"] == "kept"


@pytest.mark.parametrize(
    ("retired", "fallback"), [("crowd", "lit_character"), ("presence", "lit_character"), ("gesture", "lit_character")]
)
def test_a_stored_choice_of_a_removed_plan_shows_the_table_one_and_says_so(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    retired: str,
    fallback: str,
) -> None:
    """#296, #382: the plan of the table is read on the fly, the person's choices file is never rewritten."""
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    choices = run / "visuals" / "layers" / "choices.json"
    choices.parent.mkdir(parents=True, exist_ok=True)
    stored = json.dumps({"scenes": {"0": {"recipe": retired}}})
    choices.write_text(stored, encoding="utf-8")
    view = http.get(_url(run, 0)).json()
    assert view["recipe"] == fallback and "n'existe plus" in view["notice"]
    assert choices.read_text(encoding="utf-8") == stored


def test_the_zones_that_protect_a_character_are_placed_by_hand_only_on_a_whole_picture(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    """#290: the panel says what stays still until a zone is placed; « Recalculer » removes the zones."""
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    view = http.get(_url(run, 3)).json()
    assert view["recipe"] == "living_scene" and "Aucune zone protégée" in view["notice"]
    url = f"/api/runs/{run.name}/layers/marks"
    zone = {"layer": "scene:3", "name": "person_1", "x": 0.5, "y": 0.7}
    assert http.put(url, json={**zone, "radius": 0.9}).status_code == 422
    assert http.put(url, json={**zone, "name": "ground"}).status_code == 422
    assert http.put(url, json={**zone, "layer": "lit:0"}).status_code == 422
    assert http.put(url, json=zone).status_code == 200
    assert http.put(url, json={**zone, "x": 0.4}).status_code == 200
    view = http.get(_url(run, 3)).json()
    marks = next(v for v in view["layers"] if v["id"] == "scene:3")["marks"]
    assert [(m["name"], m["x"], m["radius"]) for m in marks] == [("person_1", 0.4, 0.15)]
    assert view["notice"] is None
    assert http.post(f"{url}/recalculate", json={"layer": "scene:3"}).status_code == 200
    assert "Aucune zone protégée" in http.get(_url(run, 3)).json()["notice"]


def _object_script() -> dict[str, Any]:
    script = make_script()
    script["scenes"][1]["staging"].update(subject="object", object="a folded paper ballot")
    return script


def test_an_object_scene_is_a_lit_object_unless_another_plan_is_picked(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    """#382: an object shown large is drawn by the engine; a plan picked by hand is kept and can be undone."""
    http, _ctx, workdir = app
    run = _drawn_run(workdir, _object_script(), draw=False)
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "2d" and view["recipe"] == "lit_object" and view["notice"] is None
    assert {o["recipe"] for o in view["options"]} == set(RECIPE_LABELS) and all(o["playable"] for o in view["options"])
    assert http.put(_url(run, 1), json={"recipe": "living_set"}).status_code == 200
    view = http.get(_url(run, 1)).json()
    assert view["recipe"] == "living_set" and view["recipe_manual"] is True and view["missing_drawings"] == 1
    assert http.put(_url(run, 1), json={"recipe": None}).status_code == 200
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "2d" and view["recipe"] == "lit_object" and view["recipe_manual"] is False


def test_a_scene_keeps_its_image_when_it_is_animated_and_back(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.core.hashing import sha256_file
    from video_pipeline.engines.images.visuals import KeyframeGenerator
    from video_pipeline.engines.images.visuals.models import GENERATED, ImageEntry

    http, _ctx, workdir = app
    script = _object_script()
    run = _drawn_run(workdir, script, draw=False)
    visuals = run / "visuals"
    frame = visuals / "scene_01.png"
    analysis.save_png(frame, d.decor(5))
    shown = KeyframeGenerator.load_index(visuals)
    shown.scenes["1"] = ImageEntry(key="k", file=frame.name, kind=GENERATED, sha256=sha256_file(frame), prompt="p")
    KeyframeGenerator.save_index(visuals, shown)
    before = frame.read_bytes()
    assert http.put(_url(run, 1), json={"recipe": "living_set"}).status_code == 200
    assert frame.read_bytes() == before and is_2d(run, 1, False), "animated at once, nothing drawn"
    assert http.get(_url(run, 1)).json()["missing_drawings"] == 0
    assert http.put(_url(run, 1), json={"mode": "still"}).status_code == 200
    assert frame.read_bytes() == before


@pytest.mark.slow
def test_the_effects_are_chosen_for_free_and_taken_back_in_one_call(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    view = http.get(_url(run, 0)).json()
    assert view["effects_known"] is False and view["effects_manual"] is False and view["intensity"] == 100
    assert http.put(_url(run, 0), json={"intensity": 110}).status_code == 422
    chosen = ["vignette", "unknown", "dust", "beam", "flicker"]
    done = http.put(_url(run, 0), json={"effects": chosen, "intensity": 150}).json()
    assert done["job"] is None and done["view"]["effects_manual"] is True
    ticked = [e["id"] for e in done["view"]["effects"] if e["checked"]]
    assert ticked == ["dust", "vignette", "beam"]  # an old « flicker » choice is read and ignored (#468)
    assert done["view"]["effects_warning"] is None  # three effects once « flicker » is gone
    assert load_choices(run / "visuals").scenes["0"].intensity == 150
    back = http.put(_url(run, 0), json={"effects": None, "intensity": None}).json()
    assert back["view"]["effects_manual"] is False and load_choices(run / "visuals").scenes == {}
    assert not ctx.jobs.running()


@pytest.mark.slow
def test_a_beam_placed_by_hand_is_kept_with_its_drawing_and_only_changes_its_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    visuals = run / "visuals"
    before = http.get(_url(run, 0)).json()
    assert before["beam"]["source"] == "unknown" and before["beam"]["shapes"] == []

    def signatures() -> list[str]:
        return [drawing_signature(visuals, i) for i in (0, 1)]

    keys = signatures()
    http.put(_url(run, 0), json={"effects": ["dust"]})
    place = {"x1": 0.7, "y1": 0.2, "x2": 0.1, "y2": 0.4, "half": 0.04}
    assert http.put(f"{_url(run, 0)}/beam", json={**place, "x1": 1.2}).status_code == 422
    assert http.put(f"{_url(run, 0)}/beam", json={**place, "x2": 0.7, "y2": 0.21}).status_code == 422
    view = http.put(f"{_url(run, 0)}/beam", json=place).json()["view"]
    assert view["beam"]["source"] == "placed" and view["beam"]["shapes"] == [place]
    beam = next(e for e in view["effects"] if e["id"] == "beam")
    assert beam["available"] and beam["checked"] and beam["automatic"]
    assert load_choices(visuals).scenes["0"].effects == ["dust", "beam"]
    changed = signatures()
    assert changed[0] != keys[0] and changed[1] == keys[1]

    # A new drawing goes back to the detection; the old one finds its placement again.
    (layer,) = view["layers"]
    drawing = run / layer["file"]
    old = drawing.read_bytes()
    cv2.imwrite(str(drawing), np.full((192, 108, 3), 90, np.uint8))
    assert http.get(_url(run, 0)).json()["beam"]["source"] != "placed"
    drawing.write_bytes(old)
    assert http.get(_url(run, 0)).json()["beam"]["source"] == "placed"

    view = http.delete(f"{_url(run, 0)}/beam").json()["view"]
    assert view["beam"]["source"] == "unknown" and signatures() == keys


@pytest.mark.slow
def test_a_beam_cannot_be_placed_before_the_scene_is_drawn(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    place = {"x1": 0.7, "y1": 0.2, "x2": 0.1, "y2": 0.4, "half": 0.04}
    assert http.put(f"{_url(run, 0)}/beam", json=place).status_code == 422
    assert http.get(_url(run, 0)).json()["beam"] is None


@pytest.mark.slow
def test_putting_two_pictures_together_leaves_what_was_validated_validated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    """#475, a video made before: a change of mode moves the drawing into place without undoing anything."""
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    visuals = run / "visuals"
    index = LayerGenerator.load_index(visuals)
    (visuals / "scene_03.png").replace(visuals / "layers" / "scene_3.png")
    index.layers["scene:3"].file = "scene_3.png"
    LayerGenerator.save_index(visuals, index)
    analysis.save_png(visuals / "scene_03.png", d.decor(5))  # the dropped image the video did not use
    used = (visuals / "layers" / "scene_3.png").read_bytes()
    state = RunState.load(run)
    state.validations["keyframes"] = Validation(fingerprint=fingerprint(run, Settings(), "keyframes") or "")
    state.save(run)

    assert http.put(_url(run, 3), json={"mode": "still"}).status_code == 200
    assert (visuals / "scene_03.png").read_bytes() == used, "the image the video used stays the image"
    found = RunState.load(run).validations["keyframes"]
    assert found.fingerprint == fingerprint(run, Settings(), "keyframes")
