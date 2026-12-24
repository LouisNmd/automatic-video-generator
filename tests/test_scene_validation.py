"""Validation scene by scene: states, staleness, locking, derived stages and costs (#160). No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import costs
from video_pipeline.core import run_state as rs
from video_pipeline.core.clip_index import ClipEntry
from video_pipeline.core.config import Settings
from video_pipeline.core.run_state import RunState, Validation
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.workflow.scene_actions import next_scene_to_validate, reopen_part, validate_part, validate_scene
from video_pipeline.workflow.scene_validation import costs_by_scene, scene_states
from video_pipeline.workflow.validation import stage_states, validate_stage

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run


@pytest.fixture(autouse=True)
def _no_redo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hand-made images: ignore the engine's cache rules (tested in test_validation)."""
    monkeypatch.setattr("video_pipeline.workflow.validation._redo_reasons", lambda *a, **k: {})
    monkeypatch.setattr("video_pipeline.workflow.scene_validation._cache_redo", lambda *a, **k: (set(), set()))


def _run(tmp_path: Path) -> Path:
    run = full_run(tmp_path / "output")
    count = len(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"])
    for i in range(count):
        if not list((run / rs.VISUALS_DIR).glob(f"scene_{i:02d}.*")):
            (run / rs.VISUALS_DIR / f"scene_{i:02d}.png").write_bytes(b"png %d" % i)
    state = RunState.load(run)
    for stage in ("cast", "voice"):
        state.validations[stage] = Validation(fingerprint="x")
    state.save(run)
    return run


def _validated_upstream(run: Path, settings: Settings) -> None:
    """Script, fact-check, voice and characters validated for real (the fact-check is switched off)."""
    state = RunState.load(run)
    state.mark("factcheck", "done")
    state.validations.clear()
    state.save(run)
    for stage in ("script", "factcheck", "voice", "cast"):
        validate_stage(run, settings, stage, accept_factcheck=True)


def _status(run: Path, i: int, part: str) -> str:
    return scene_states(run, Settings())[i][part].status


def _clip(run: Path, i: int, data: bytes = b"clip") -> None:
    (run / rs.CLIPS_DIR).mkdir(exist_ok=True)
    (run / rs.CLIPS_DIR / f"scene_{i:02d}.mp4").write_bytes(data)
    index = ClipGenerator.load_index(run / rs.CLIPS_DIR)
    index.scenes[str(i)] = ClipEntry(key="k", status="done", file=f"scene_{i:02d}.mp4")
    ClipGenerator.save_index(run / rs.CLIPS_DIR, index)


def test_a_run_without_scene_validations_loads_and_keeps_its_stages(tmp_path: Path) -> None:
    run = _run(tmp_path)
    manifest = json.loads((run / rs.MANIFEST).read_text(encoding="utf-8"))
    manifest.pop("scene_validations", None)
    (run / rs.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    assert RunState.load(run).scene_validations == {}
    assert _status(run, 0, "image") == "to_validate"


def test_the_image_waits_for_the_characters(tmp_path: Path) -> None:
    run = _run(tmp_path)
    state = RunState.load(run)
    del state.validations["cast"]
    state.save(run)
    assert _status(run, 0, "image") == "locked"
    with pytest.raises(ValueError, match="Personnages"):
        validate_part(run, Settings(), 0, "image")


def test_validating_the_image_makes_the_animation_ready(tmp_path: Path) -> None:
    run = _run(tmp_path)
    assert _status(run, 1, "animation") == "locked"
    validate_part(run, Settings(), 1, "image")
    assert _status(run, 1, "image") == "validated"
    assert _status(run, 1, "animation") == "ready"  # no clip yet
    assert _status(run, 2, "animation") == "locked"  # the other scene is not validated


def test_the_animation_also_waits_for_the_voice(tmp_path: Path) -> None:
    run = _run(tmp_path)
    validate_part(run, Settings(), 0, "image")
    state = RunState.load(run)
    del state.validations["voice"]
    state.save(run)
    assert _status(run, 0, "animation") == "locked"


def test_a_modified_image_makes_the_part_stale_with_a_french_reason(tmp_path: Path) -> None:
    run = _run(tmp_path)
    validate_part(run, Settings(), 0, "image")
    (run / rs.VISUALS_DIR / "scene_00.png").write_bytes(b"other drawing")
    view = scene_states(run, Settings())[0]["image"]
    assert view.status == "stale"
    assert view.stale_reason and "modifié" in view.stale_reason


def test_revalidating_and_reopening_change_nothing_else(tmp_path: Path) -> None:
    run = _run(tmp_path)
    validate_part(run, Settings(), 0, "image")
    validate_part(run, Settings(), 1, "image")
    before = scene_states(run, Settings())[1]
    validate_part(run, Settings(), 0, "image")
    reopen_part(run, Settings(), 0, "image")
    assert _status(run, 0, "image") == "to_validate"
    assert scene_states(run, Settings())[1] == before
    assert (run / rs.VISUALS_DIR / "scene_00.png").exists()


def test_the_animation_survives_a_voice_that_keeps_the_same_clip_length(tmp_path: Path) -> None:
    run = _run(tmp_path)
    validate_part(run, Settings(), 0, "image")
    _clip(run, 0)
    validate_part(run, Settings(), 0, "animation")
    timeline = json.loads((run / rs.TIMELINE).read_text(encoding="utf-8"))
    timeline["scenes"][0]["duration"] += 0.1  # same whole seconds asked to the model
    (run / rs.TIMELINE).write_text(json.dumps(timeline), encoding="utf-8")
    assert _status(run, 0, "image") == "validated"
    assert _status(run, 0, "animation") == "validated"


def test_a_longer_scene_makes_the_animation_and_the_montage_stale(tmp_path: Path) -> None:
    run = _run(tmp_path)
    validate_part(run, Settings(), 0, "image")
    _clip(run, 0)
    validate_part(run, Settings(), 0, "animation")
    validate_part(run, Settings(), 0, "montage")
    timeline = json.loads((run / rs.TIMELINE).read_text(encoding="utf-8"))
    timeline["scenes"][0]["duration"] += 5.0
    (run / rs.TIMELINE).write_text(json.dumps(timeline), encoding="utf-8")
    assert _status(run, 0, "image") == "validated"
    assert _status(run, 0, "animation") == "stale"
    assert _status(run, 0, "montage") == "stale"


def test_a_scene_outside_the_selection_is_skipped_and_the_montage_does_not_wait_for_a_clip(tmp_path: Path) -> None:
    run = _run(tmp_path)
    ClipGenerator.set_selection(_mk(run), [1], 3)
    assert _status(run, 0, "animation") == "skipped"
    validate_part(run, Settings(), 0, "image")
    assert _status(run, 0, "montage") == "to_validate"
    validate_part(run, Settings(), 0, "montage")
    assert _status(run, 0, "montage") == "validated"
    with pytest.raises(ValueError, match="rien à valider"):
        validate_part(run, Settings(), 0, "animation")


def _mk(run: Path) -> Path:
    (run / rs.CLIPS_DIR).mkdir(exist_ok=True)
    return run / rs.CLIPS_DIR


def test_the_montage_waits_for_the_image_and_the_animation(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _clip(run, 0)
    assert _status(run, 0, "montage") == "locked"
    validate_part(run, Settings(), 0, "image")
    assert _status(run, 0, "montage") == "locked"  # the animation is not validated
    validate_part(run, Settings(), 0, "animation")
    assert _status(run, 0, "montage") == "to_validate"


def test_a_montage_choice_makes_only_that_scene_stale(tmp_path: Path) -> None:
    run = _run(tmp_path)
    ClipGenerator.set_selection(_mk(run), [], 3)
    for i in range(3):
        validate_part(run, Settings(), i, "image")
        validate_part(run, Settings(), i, "montage")
    from video_pipeline.core.assembly_options import AssemblyOptions

    AssemblyOptions(flash_scenes=[1]).save(run)
    assert [_status(run, i, "montage") for i in range(3)] == ["validated", "stale", "validated"]


def _no_factcheck() -> Settings:
    settings = Settings()
    settings.factcheck.enabled = False
    return settings


def test_the_last_image_validated_validates_the_key_frames_stage(tmp_path: Path) -> None:
    run = _run(tmp_path)
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    for i in range(2):
        validate_part(run, settings, i, "image")
    assert {v.stage: v.status for v in stage_states(run, settings)}["keyframes"] == "to_validate"
    validate_part(run, settings, 2, "image")
    assert {v.stage: v.status for v in stage_states(run, settings)}["keyframes"] == "validated"


def test_scenes_validated_while_an_earlier_stage_was_stale_unlock_the_key_frames_once_it_is_revalidated(
    tmp_path: Path,
) -> None:
    """A script edited after its validation, scenes validated meanwhile, then the script revalidated (#283)."""
    run = _run(tmp_path)
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][0]["text"] += " Encore un mot."
    (run / rs.SCRIPT).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    assert {v.stage: v.status for v in stage_states(run, settings)}["script"] == "stale"
    for i in range(3):
        validate_part(run, settings, i, "image")
    states = {v.stage: v.status for v in stage_states(run, settings)}
    assert states["keyframes"] != "validated", "an earlier stage is stale: nothing can be validated yet"
    for stage in ("script", "factcheck", "voice", "cast"):
        validate_stage(run, settings, stage, accept_factcheck=True)
    states = {v.stage: v.status for v in stage_states(run, settings)}
    assert states["keyframes"] == "validated", "every scene already said yes: no second validation is asked"


def test_a_reopened_scene_downgrades_the_validated_global_stage(tmp_path: Path) -> None:
    run = _run(tmp_path)
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    for i in range(3):
        validate_part(run, settings, i, "image")
    assert {v.stage: v.status for v in stage_states(run, settings)}["keyframes"] == "validated"
    reopen_part(run, settings, 1, "image")
    assert {v.stage: v.status for v in stage_states(run, settings)}["keyframes"] == "to_validate"


def test_assemble_stays_locked_until_every_montage_is_validated(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    validate_part(run, settings, 0, "image")
    assert {v.stage: v.status for v in stage_states(run, settings)}["assemble"] == "locked"


def test_costs_are_summed_by_scene_and_step(tmp_path: Path) -> None:
    run = _run(tmp_path)
    with costs.context(run, "visuals"), costs.scene(0):
        costs.record("gemini", 0.067, model="m", quantity={"images": 1})
    with costs.context(run, "clips"), costs.scene(0):
        costs.record("wavespeed", 0.4, model="magi-2", quantity={"seconds": 5})
    with costs.context(run, "voice"):
        costs.record("elevenlabs", 0.008, model="v4", quantity={"characters": 100})
    by_scene = costs_by_scene(run)
    assert by_scene[0] == {"visuals": 0.067, "clips": 0.4}
    assert 1 not in by_scene


def test_the_run_page_lists_the_states_and_the_costs_of_each_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _run(workdir)
    detail = http.get(f"/api/runs/{run.name}").json()
    assert set(detail["scenes"][0]["states"]) == {"image", "animation", "montage"}
    assert detail["scenes"][0]["states"]["image"]["status"] == "to_validate"


def test_the_routes_validate_and_reopen_a_part(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _run(workdir)
    base = f"/api/runs/{run.name}/scenes"
    assert http.post(f"{base}/9/image/validate").status_code == 422
    assert http.post(f"{base}/0/dessin/validate").status_code == 422
    assert http.post(f"{base}/0/animation/validate").status_code == 409  # image not validated
    ok = http.post(f"{base}/0/image/validate")
    assert ok.status_code == 200
    assert ok.json()["scenes"][0]["image"]["status"] == "validated"
    reopened = http.post(f"{base}/0/image/reopen")
    assert reopened.json()["scenes"][0]["image"]["status"] == "to_validate"


def test_cost_of_scenes_plus_the_rest_is_the_run_total(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _run(workdir)
    with costs.context(run, "visuals"), costs.scene(1):
        costs.record("gemini", 0.067, model="m", quantity={"images": 1})
    with costs.context(run, "script"):
        costs.record("claude", 0.01, model="m", quantity={"input_tokens": 10})
    detail = http.get(f"/api/runs/{run.name}").json()
    scenes = sum(s["cost_usd"] or 0 for s in detail["scenes"])
    assert detail["scenes"][1]["cost_by_step"] == {"visuals": 0.067}
    assert round(scenes + 0.01, 4) == detail["cost_usd"]


# --- One gesture: a whole scene at once (#234) ---------------------------------------------------------------------


def _none_animated(run: Path, count: int = 3) -> None:
    ClipGenerator.set_selection(run / rs.CLIPS_DIR, [], count)


def _statuses(run: Path, i: int) -> dict[str, str]:
    return {part: view.status for part, view in scene_states(run, Settings())[i].items()}


def test_a_2d_scene_is_validated_in_one_gesture_and_names_the_next_one(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _none_animated(run)
    states, following = validate_scene(run, Settings(), 0)
    assert {part: view.status for part, view in states[0].items()} == {
        "image": "validated",
        "animation": "skipped",
        "montage": "validated",
    }
    assert following == 1


def test_a_scene_with_a_ready_clip_validates_its_three_parts(tmp_path: Path) -> None:
    run = _run(tmp_path)
    ClipGenerator.set_selection(run / rs.CLIPS_DIR, [1], 3)
    _clip(run, 1)
    states, _ = validate_scene(run, Settings(), 1)
    assert {part: view.status for part, view in states[1].items()} == {
        "image": "validated",
        "animation": "validated",
        "montage": "validated",
    }


def test_a_missing_clip_refuses_the_whole_scene_and_writes_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path)
    ClipGenerator.set_selection(run / rs.CLIPS_DIR, [1], 3)  # chosen, but no clip
    before = (run / rs.MANIFEST).read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="clip est choisi pour la scène 2"):
        validate_scene(run, Settings(), 1)
    assert (run / rs.MANIFEST).read_text(encoding="utf-8") == before
    assert _statuses(run, 1)["image"] == "to_validate"


def test_a_missing_image_refuses_the_scene(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _none_animated(run)
    for image in (run / rs.VISUALS_DIR).glob("scene_01.*"):
        image.unlink()
    with pytest.raises(ValueError, match="image de la scène 2 n'est pas encore faite"):
        validate_scene(run, Settings(), 1)
    assert RunState.load(run).scene_validations == {}


def test_a_stale_scene_is_validated_again(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _none_animated(run)
    validate_scene(run, Settings(), 0)
    (run / rs.VISUALS_DIR / "scene_00.png").write_bytes(b"another drawing")
    assert _statuses(run, 0)["image"] == "stale"
    validate_scene(run, Settings(), 0)
    assert set(_statuses(run, 0).values()) == {"validated", "skipped"}


def test_a_second_call_changes_nothing(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _none_animated(run)
    validate_scene(run, Settings(), 0)
    once = RunState.load(run).scene_validations
    validate_scene(run, Settings(), 0)
    assert RunState.load(run).scene_validations == once


def test_the_next_scene_is_the_one_after_then_the_first_left_then_none(tmp_path: Path) -> None:
    run = _run(tmp_path)
    _none_animated(run)
    settings = Settings()
    _, following = validate_scene(run, settings, 1)  # in the middle: the one after
    assert following == 2
    _, following = validate_scene(run, settings, 2)  # the last one, with a hole before: back to the first left
    assert following == 0
    states, following = validate_scene(run, settings, 0)  # everything done
    assert following is None
    assert next_scene_to_validate(states, 0) is None


def test_the_last_scene_validated_unlocks_the_assembly_even_without_any_clip(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    _none_animated(run)
    for i in range(3):
        validate_scene(run, settings, i)
    status = {v.stage: v.status for v in stage_states(run, settings)}
    assert status["keyframes"] == "validated"
    assert status["clips"] == "skipped"
    assert status["assemble"] in ("ready", "to_validate")


def test_the_route_validates_a_scene_and_names_the_next_one(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _run(workdir)
    base = f"/api/runs/{run.name}/scenes"
    assert http.post(f"{base}/9/validate").status_code == 422
    ok = http.post(f"{base}/0/validate")
    assert ok.status_code == 200
    body = ok.json()
    assert body["next_scene"] == 1
    assert body["scenes"][0]["image"]["status"] == "validated"
    assert body["scenes"][0]["montage"]["status"] == "validated"
    # the route is a gesture of its own: the one-part routes still exist
    assert http.post(f"{base}/0/image/reopen").status_code == 200


def test_the_route_refuses_a_scene_without_image_and_writes_nothing(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _ctx, workdir = app
    run = _run(workdir)
    for image in (run / rs.VISUALS_DIR).glob("scene_01.*"):
        image.unlink()
    refused = http.post(f"/api/runs/{run.name}/scenes/1/validate")
    assert refused.status_code == 409
    assert "image de la scène 2" in refused.json()["detail"]
    assert RunState.load(run).scene_validations == {}
    assert ClipGenerator.selection(run / rs.CLIPS_DIR) is None  # nothing written, not even the selection
