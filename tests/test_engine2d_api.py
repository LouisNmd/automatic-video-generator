"""The 2D engine in the app (#181): mode, plan type and trigger word per scene, marks, drawings. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np
from fastapi.testclient import TestClient

from video_pipeline import run_state as rs
from video_pipeline.app.server import AppContext
from video_pipeline.clips import ClipGenerator
from video_pipeline.config import Settings
from video_pipeline.layers import analysis
from video_pipeline.layers.generator import LayerGenerator, load_marks
from video_pipeline.motion2d.render import is_2d
from video_pipeline.scene2d_choices import load_choices
from video_pipeline.staging import RECIPE_LABELS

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
    assert view["available"] and view["mode"] == "2d" and view["recipe"] == "presence"
    assert "personnage" in view["reason"] and view["recipe_manual"] is False
    assert [w["text"] for w in view["words"]][:2] == ["Edward", "fixe"]
    assert {o["recipe"] for o in view["options"]} == {"entrance", "living_set", "living_scene", "presence"}
    assert next(o for o in view["options"] if o["current"])["recipe"] == "presence"
    kinds = {layer["kind"]: layer for layer in view["layers"]}
    assert set(kinds) == {"standing", "decor"}
    decor = kinds["decor"]
    assert decor["status"] == "accepted" and decor["reused_in"] == [2, 6], "the study decor serves scenes 3 and 7"
    assert decor["counted_at"] == 0 and decor["file"].startswith("visuals/layers/")
    assert any(m["name"] == "ground" for m in kinds["standing"]["marks"])


def test_an_old_script_without_a_description_keeps_the_old_screen(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    old = json.loads(json.dumps(EXAMPLE))
    for scene in old["scenes"]:
        scene.pop("staging", None)
    run = _drawn_run(workdir, old, draw=False)
    assert http.get(_url(run, 0)).json()["available"] is False
    refused = http.put(_url(run, 0), json={"trigger": "x"})
    assert refused.status_code == 422 and "mise en scène" in refused.json()["detail"]
    assert http.get(_url(run, 99)).status_code == 422


@pytest.mark.slow
def test_the_trigger_word_is_free_stored_outside_the_script_and_asks_for_no_drawing(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    script_before = (run / rs.SCRIPT).read_text(encoding="utf-8")
    bad = http.put(_url(run, 5), json={"trigger": "banane"})
    assert bad.status_code == 422
    ok = http.put(_url(run, 5), json={"trigger": "La"})
    assert ok.status_code == 200 and ok.json()["job"] is None
    assert ok.json()["view"]["trigger"] == "La" and ok.json()["view"]["trigger_manual"] is True
    assert load_choices(run / "visuals").scenes["5"].trigger == "La"
    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == script_before, "the script is untouched"
    gen, ai = make()
    ai.model = LayerGenerator(Settings()).ai.model
    assert gen.plan(json.loads(script_before), run / "visuals").new == [], "no drawing is asked again"
    back = http.put(_url(run, 5), json={"trigger": None})
    assert back.json()["view"]["trigger_manual"] is False
    assert load_choices(run / "visuals").scenes == {}, "following the engine leaves no trace"
    assert not ctx.jobs.running()


@pytest.mark.slow
def test_a_plan_type_only_saves_the_choice_and_never_draws_or_asks_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    done = http.put(_url(run, 6), json={"recipe": "entrance"})  # a character who arrives needs a new drawing
    assert done.status_code == 200, "free since #272: only « Lancer l'animation 2D » pays"
    assert done.json()["job"] is None and not ctx.jobs.running()
    assert load_choices(run / "visuals").scenes["6"].recipe == "entrance"
    options = done.json()["view"]["options"]
    assert next(o for o in options if o["recipe"] == "entrance")["new_drawings"] >= 1, "the cost is shown, not paid"


@pytest.mark.slow
def test_launching_the_2d_animation_asks_confirmation_then_runs_one_task_with_the_preview(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    http.put(_url(run, 6), json={"recipe": "entrance"})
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
def test_a_plan_type_with_all_its_drawings_is_free_and_automatic_can_come_back(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    free = http.put(_url(run, 6), json={"recipe": "living_set"})  # the decor is already drawn
    assert free.status_code == 200, free.text
    assert free.json()["view"]["recipe"] == "living_set"
    for job in ctx.jobs.running():  # the free drawing pass is over
        ctx.jobs.stop(job.id, grace=1)
    assert http.put(_url(run, 6), json={"recipe": "nope"}).status_code == 422
    auto = http.put(_url(run, 6), json={"recipe": None})
    assert auto.json()["view"]["recipe"] == "presence" and auto.json()["view"]["recipe_manual"] is False
    assert load_choices(run / "visuals").scenes == {}
    for job in ctx.jobs.running():
        ctx.jobs.stop(job.id, grace=1)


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
    layer = "standing:edward"
    url = f"/api/runs/{run.name}/layers/marks"
    for x, y in ((1.5, 0.5), (-0.1, 0.5), (0.5, 2)):
        assert http.put(url, json={"layer": layer, "name": "ground", "x": x, "y": y}).status_code == 422
    assert http.put(url, json={"layer": "nope", "name": "ground", "x": 0.5, "y": 0.5}).status_code == 422
    assert http.put(url, json={"layer": layer, "name": "banana", "x": 0.5, "y": 0.5}).status_code == 422
    ok = http.put(url, json={"layer": layer, "name": "ground", "x": 0.31, "y": 0.62})
    assert ok.status_code == 200, ok.text
    index = LayerGenerator.load_index(run / "visuals")
    marks = load_marks(run / "visuals" / "layers", index.layers[layer])
    assert marks is not None
    assert marks.points["ground"].source == "click" and marks.points["ground"].x == 0.31
    # A new calculation (the drawings are unchanged, then changed) never overwrites it.
    gen, ai = make()
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8")), run / "visuals", None, False)
    analysis.save_png(run / "visuals" / "layers" / index.layers[layer].file, d.standing(200))
    gen.generate(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8")), run / "visuals", None, False)
    kept = load_marks(run / "visuals" / "layers", LayerGenerator.load_index(run / "visuals").layers[layer])
    assert kept is not None and kept.points["ground"].source == "click" and kept.points["ground"].x == 0.31
    drawings = {v["id"]: v for v in http.get(_url(run, 0)).json()["layers"]}
    shown = next(m for m in drawings["standing:edward"]["marks"] if m["name"] == "ground")
    assert shown["source"] == "click" and shown["trusted"]
    # « Recalculer » is the only way to lose a click.
    again = http.post(f"{url}/recalculate", json={"layer": layer})
    assert again.status_code == 200, again.text
    fresh = load_marks(run / "visuals" / "layers", LayerGenerator.load_index(run / "visuals").layers[layer])
    assert fresh is not None and fresh.points["ground"].source == "computed"


@pytest.mark.slow
def test_a_mark_under_the_threshold_is_listed_to_check_with_its_french_name(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    layers_dir = run / "visuals" / "layers"
    index = LayerGenerator.load_index(run / "visuals")
    entry = index.layers["standing:edward"]
    marks = load_marks(layers_dir, entry)
    assert marks is not None
    marks.points["top"].confidence = 0.2
    (layers_dir / (Path(entry.file).stem + ".marks.json")).write_text(marks.model_dump_json(), encoding="utf-8")
    view = http.get(_url(run, 0)).json()
    assert ["standing:edward", "top", "le haut de la tête"] in view["to_check"] and view["threshold"] == 0.4


@pytest.mark.slow
def test_redrawing_a_shared_drawing_warns_and_asks_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = _drawn_run(workdir)
    url = f"/api/runs/{run.name}/layers/redraw"
    refused = http.post(url, json={"layers": ["decor:study"]})
    assert refused.status_code == 409
    notes = " ".join(refused.json()["plan"]["notes"])
    assert "scènes 1, 3, 7" in notes
    assert http.post(url, json={"layers": ["nope"]}).status_code == 422
    done = http.post(url, json={"layers": ["decor:study"], "confirmed": True})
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
    assert http.put(url, params={"layer": "profile:baldwin:arrives"}, content=b"not an image").status_code == 422
    res = http.put(url, params={"layer": "profile:baldwin:arrives"}, content=png.tobytes())
    assert res.status_code == 200 and res.json()["status"] == "manual"
    index = LayerGenerator.load_index(run / "visuals")
    assert index.layers["profile:baldwin:arrives"].origin == "manual"
    listing = http.get(f"/api/runs/{run.name}/layers").json()
    assert any(layer["id"] == "profile:baldwin:arrives" and layer["status"] == "manual" for layer in listing)
    assert np.asarray(png).size


@pytest.mark.slow
def test_the_choice_changes_only_the_image_state_of_its_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.scene_validation import _facts, _fingerprints

    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    settings = Settings()
    before = [_fingerprints(_facts(run, settings), settings, i) for i in range(7)]
    http.put(_url(run, 5), json={"trigger": "La"})
    after = [_fingerprints(_facts(run, settings), settings, i) for i in range(7)]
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

    from video_pipeline import scene_render
    from video_pipeline.scene2d_choices import Choices, SceneChoice, save_choices

    _http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    why = scene_render.undrawn_2d(run, 0, has_clip=False)
    assert why and "Dessiner les calques" in why and "scène 1" in why
    assert scene_render.undrawn_2d(run, 0, has_clip=True) is None, "a clip is drawn by the classic path"
    save_choices(run / rs.VISUALS_DIR, Choices(scenes={"0": SceneChoice(mode="still")}))
    assert scene_render.undrawn_2d(run, 0, has_clip=False) is None, "the still image was chosen on purpose"
    save_choices(run / rs.VISUALS_DIR, Choices(scenes={}))
    monkeypatch.setattr(scene_render, "load_inputs", lambda settings, run_dir: SimpleNamespace(clips=[None] * 8))
    rendered: list[int] = []
    monkeypatch.setattr(scene_render, "render_scene", lambda *a, **k: rendered.append(1))
    with pytest.raises(ValueError, match="calques ne sont pas encore dessinés"):
        scene_render.render_preview(Settings(), run, 0)
    assert not rendered


@pytest.mark.slow
def test_a_drawn_2d_scene_is_not_refused(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline import scene_render

    _http, _ctx, workdir = app
    assert scene_render.undrawn_2d(_drawn_run(workdir), 0, has_clip=False) is None


def _with_timeline(run: Path) -> Path:
    from video_pipeline.timeline import SceneTiming, Timeline

    count = len(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"])
    scenes = [SceneTiming(index=i, text="t", audio_path="", start=3.0 * i, duration=3.0) for i in range(count)]
    (run / rs.TIMELINE).write_text(Timeline(voice_engine="t", scenes=scenes).model_dump_json(), encoding="utf-8")
    return run


def test_the_montage_warns_about_2d_scenes_without_drawings_without_blocking(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.scene2d_choices import Choices, SceneChoice, save_choices

    http, _ctx, workdir = app
    run = _with_timeline(_drawn_run(workdir, draw=False))
    count = len(make_script()["scenes"])
    keep_still = {str(i): SceneChoice(mode="still") for i in range(2, count)}
    save_choices(run / rs.VISUALS_DIR, Choices(scenes=keep_still))
    warnings = http.get(f"/api/runs/{run.name}/assembly").json()["warnings"]
    found = [w for w in warnings if "sans calques" in w]
    assert found == [
        "scènes 1, 2 : mode Moteur 2D sans calques dessinés, la vidéo les montrera en image fixe. "
        "Dessinez les calques dans le bloc Moteur 2D, ou choisissez « Image fixe »."
    ]


@pytest.mark.slow
def test_the_montage_has_no_such_warning_once_drawn(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _with_timeline(_drawn_run(workdir))
    warnings = http.get(f"/api/runs/{run.name}/assembly").json()["warnings"]
    assert not [w for w in warnings if "sans calques" in w]


# --------------------------------------------------------------------------- « tout dessiner » (#216)


def _modes(run: Path, **modes: str) -> None:
    """Choose the mode of scenes (keys « s3 » = index 3)."""
    from video_pipeline.scene2d_choices import SceneChoice, load_choices, save_choices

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


def test_a_shared_decor_is_counted_once(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    planned = LayerGenerator(Settings()).plan(raw, run / "visuals")
    assert summary["drawings"] == len(planned.new) == len(set(planned.new)), "the decor of 3 scenes: one drawing"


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
    gen, ai = make(bad={"profile": 9})
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(script, run / "visuals")
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert summary["refused_scenes"] == [3, 4] and summary["drawings"] == 0
    assert any("à vérifier" in n for n in summary["notes"])
    assert {item["id"] for item in summary["review"]} == {"profile:baldwin:arrives", "profile:wallis:arrives"}


@pytest.mark.slow
def test_a_validated_image_is_announced_as_to_revalidate(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.scene_validation import validate_part

    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    from video_pipeline.run_state import RunState
    from video_pipeline.validation import Validation

    state = RunState.load(run)
    state.validations["cast"] = Validation(fingerprint="x")
    state.save(run)
    validate_part(run, Settings(), 0, "image")
    visuals = run / "visuals"
    index = LayerGenerator.load_index(visuals)
    (visuals / "layers" / index.layers["decor:study"].file).unlink()
    del index.layers["decor:study"]  # scene 1 has a drawing to make again
    LayerGenerator.save_index(visuals, index)
    summary = http.get(f"/api/runs/{run.name}/layers/summary").json()
    assert 1 in summary["scenes_to_draw"]
    assert any("Scène 1 : image déjà validée" in n for n in summary["notes"])


# --------------------------------------------------------------------------- a still kept by hand (#218)


def _dropped_run(workdir: Path) -> Path:
    """A fully drawn run whose scene 4 (index 3) got an image dropped by hand before the drawings."""
    run = _drawn_run(workdir, draw=False)
    visuals = run / "visuals"
    analysis.save_png(visuals / "scene_03.png", d.decor(5))
    gen, ai = make()
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(make_script(), visuals, None, False)
    return run


@pytest.mark.slow
def test_a_scene_with_an_image_dropped_by_hand_says_so_and_still_animates(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _dropped_run(workdir)
    view = http.get(_url(run, 3)).json()
    assert view["drawn"] is True and "déposée à la main" in view["still_kept"]
    assert http.get(_url(run, 0)).json()["still_kept"] is None
    assert is_2d(run, 3, False), "the video animates from the layers"
    assert http.put(_url(run, 3), json={"mode": "still"}).status_code == 200
    assert not is_2d(run, 3, False), "« Image fixe » shows the dropped image"


@pytest.mark.slow
def test_using_the_composed_image_needs_a_confirmation_and_moves_the_file_aside(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _dropped_run(workdir)
    visuals = run / "visuals"
    mine = (visuals / "scene_03.png").read_bytes()
    others = {i: (visuals / f"scene_{i:02d}.png").read_bytes() for i in range(7) if i != 3}
    refused = http.post(f"{_url(run, 3)}/use-composed", json={})
    assert refused.status_code == 409 and (visuals / "scene_03.png").read_bytes() == mine
    done = http.post(f"{_url(run, 3)}/use-composed", json={"confirmed": True})
    assert done.status_code == 200 and done.json()["view"]["still_kept"] is None
    assert (visuals / "_remplacées" / "scene_03.png").read_bytes() == mine
    assert (visuals / "scene_03.png").read_bytes() != mine
    from video_pipeline.visuals import KeyframeGenerator

    assert KeyframeGenerator.load_index(visuals).scenes["3"].kind == "composed"
    assert {i: (visuals / f"scene_{i:02d}.png").read_bytes() for i in others} == others


def test_using_the_composed_image_of_an_undrawn_scene_is_refused_in_french(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _drawn_run(workdir, draw=False)
    answer = http.post(f"{_url(run, 3)}/use-composed", json={"confirmed": True})
    assert answer.status_code == 422 and "calques" in answer.json()["detail"]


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
    _refuse(run, "standing:edward", "dessin coupé par le bord (haut)")
    view = http.get(_url(run, 0)).json()
    assert view["drawn"] is False
    layers = {layer["id"]: layer for layer in view["layers"]}
    assert layers["standing:edward"]["status"] == "refused" and layers["standing:edward"]["file"]
    assert layers["standing:edward"]["reasons"] == ["dessin coupé par le bord (haut)"]
    kept = http.put(f"/api/runs/{run.name}/layers/keep", json={"layer": "standing:edward"})
    assert kept.status_code == 200
    after = {layer["id"]: layer for layer in http.get(_url(run, 0)).json()["layers"]}
    assert after["standing:edward"]["status"] == "kept"


def test_a_scene_of_the_removed_gesture_plan_is_a_fixed_image_with_its_message(
    app: Any,  # noqa: F811
) -> None:
    """#279: an object scene has no plan type: Image fixe, and an old « gesture » choice says it was removed."""
    http, _ctx, workdir = app
    script = make_script()
    script["scenes"][1]["staging"].update(subject="object", object="a folded paper ballot")
    run = _drawn_run(workdir, script, draw=False)
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "still" and view["recipe"] is None and view["notice"] is None
    choices = run / "visuals" / "layers" / "choices.json"
    choices.parent.mkdir(parents=True, exist_ok=True)
    choices.write_text(json.dumps({"scenes": {"1": {"mode": "2d", "recipe": "gesture"}}}), encoding="utf-8")
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "still" and "a été retiré" in view["notice"] and "Clip IA" in view["notice"]


@pytest.mark.parametrize(
    ("retired", "fallback"), [("crowd", "living_scene"), ("crossing", "entrance"), ("closeup", "presence")]
)
def test_a_stored_choice_of_a_removed_plan_shows_its_fallback_and_says_so(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    retired: str,
    fallback: str,
) -> None:
    """#296: the fallback is read on the fly, the person's choices file is never rewritten."""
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
    view = http.get(_url(run, 5)).json()
    assert view["recipe"] == "living_scene" and "Aucune zone protégée" in view["notice"]
    url = f"/api/runs/{run.name}/layers/marks"
    zone = {"layer": "scene:5", "name": "person_1", "x": 0.5, "y": 0.7}
    assert http.put(url, json={**zone, "radius": 0.9}).status_code == 422
    assert http.put(url, json={**zone, "name": "ground"}).status_code == 422
    assert http.put(url, json={**zone, "layer": "standing:edward"}).status_code == 422
    assert http.put(url, json=zone).status_code == 200
    assert http.put(url, json={**zone, "x": 0.4}).status_code == 200
    view = http.get(_url(run, 5)).json()
    marks = next(v for v in view["layers"] if v["id"] == "scene:5")["marks"]
    assert [(m["name"], m["x"], m["radius"]) for m in marks] == [("person_1", 0.4, 0.15)]
    assert view["notice"] is None
    assert http.post(f"{url}/recalculate", json={"layer": "scene:5"}).status_code == 200
    assert "Aucune zone protégée" in http.get(_url(run, 5)).json()["notice"]


def _object_script() -> dict[str, Any]:
    script = make_script()
    script["scenes"][1]["staging"].update(subject="object", object="a folded paper ballot")
    return script


def test_an_object_scene_is_a_still_image_until_a_plan_is_picked_by_hand(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    """#289: still by default, no notice; a plan picked by hand is kept, drawn and can be undone."""
    http, _ctx, workdir = app
    run = _drawn_run(workdir, _object_script(), draw=False)
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "still" and view["recipe"] is None and view["notice"] is None
    assert {o["recipe"] for o in view["options"]} == set(RECIPE_LABELS) and all(o["playable"] for o in view["options"])
    assert any(o["why_not"] == "Cette scène n'a pas de personnage pour ce plan" for o in view["options"])
    assert http.put(_url(run, 1), json={"mode": "still"}).status_code == 200
    assert http.put(_url(run, 1), json={"recipe": "living_set"}).status_code == 200
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "2d" and view["recipe"] == "living_set" and view["recipe_manual"] is True
    assert view["missing_drawings"] == 1
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    specs, used, unplayable = LayerGenerator(Settings()).specs(raw, {1}, run / "visuals")
    assert used == [1] and [s.kind for s in specs] == ["decor"] and not unplayable
    # A character plan is not forbidden: it is said, and nothing raises.
    assert http.put(_url(run, 1), json={"recipe": "presence"}).status_code == 200
    view = http.get(_url(run, 1)).json()
    assert view["recipe"] == "presence" and "pas de personnage" in view["notice"]
    assert http.put(_url(run, 1), json={"recipe": None}).status_code == 200
    view = http.get(_url(run, 1)).json()
    assert view["mode"] == "still" and view["recipe"] is None


def test_an_object_scene_keeps_its_key_frame_when_it_is_animated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.visuals import KeyframeGenerator
    from video_pipeline.visuals.images import sha256
    from video_pipeline.visuals.models import GENERATED, ImageEntry

    http, _ctx, workdir = app
    script = _object_script()
    run = _drawn_run(workdir, script, draw=False)
    visuals = run / "visuals"
    frame = visuals / "scene_01.png"
    analysis.save_png(frame, d.decor(5))
    shown = KeyframeGenerator.load_index(visuals)
    shown.scenes["1"] = ImageEntry(key="k", file=frame.name, kind=GENERATED, sha256=sha256(frame), prompt="p")
    KeyframeGenerator.save_index(visuals, shown)
    before = frame.read_bytes()
    assert http.put(_url(run, 1), json={"recipe": "living_set"}).status_code == 200
    gen, ai = make()
    ai.model = LayerGenerator(Settings()).ai.model
    gen.generate(script, visuals, {1})
    assert frame.read_bytes() == before and is_2d(run, 1, False)
    assert http.put(_url(run, 1), json={"recipe": None}).status_code == 200
    assert not is_2d(run, 1, False) and (visuals / "layers" / "decor_square.png").exists()


def test_the_character_size_is_free_shows_its_share_and_can_be_compared(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    from video_pipeline.scene_validation import _facts, _fingerprints

    http, _ctx, workdir = app
    run = _drawn_run(workdir)
    script = json.loads((run / "script.json").read_text(encoding="utf-8"))
    views = {i: http.get(_url(run, i)).json() for i in range(len(script["scenes"]))}
    index = next(i for i, view in views.items() if view["size_percent"] is not None)
    settings = Settings()
    before = _fingerprints(_facts(run, settings), settings, index)

    large = http.put(_url(run, index), json={"size": "large"})
    assert large.status_code == 200, large.text
    view = large.json()["view"]
    assert view["size"] == "large" and view["size_percent"] > views[index]["size_percent"]
    assert _fingerprints(_facts(run, settings), settings, index) != before
    back = http.put(_url(run, index), json={"size": "normal"}).json()["view"]
    assert back["size_percent"] == views[index]["size_percent"]

    silent = http.post(f"{_url(run, index)}/size-sheet")
    assert silent.status_code == 422 and "voix" in silent.json()["detail"]
    _with_timeline(run)
    sheet = http.post(f"{_url(run, index)}/size-sheet")
    assert sheet.status_code == 200, sheet.text
    assert (run / sheet.json()["image"]["path"]).is_file()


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
    assert ticked == ["dust", "flicker", "vignette", "beam"]
    assert done["view"]["effects_warning"].startswith("4 effets")
    assert load_choices(run / "visuals").scenes["0"].intensity == 150
    back = http.put(_url(run, 0), json={"effects": None, "intensity": None}).json()
    assert back["view"]["effects_manual"] is False and load_choices(run / "visuals").scenes == {}
    assert not ctx.jobs.running()
