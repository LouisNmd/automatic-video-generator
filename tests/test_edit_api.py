"""The choices of the Montage stage, the key word of a scene and what changes the stage « Montage » (ticket #82)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline import __version__
from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Scene, Script
from video_pipeline.workflow import editing
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.review import validation_checklist
from video_pipeline.workflow.validation import stage_states, validate_stage

from .conftest import requires_ffmpeg
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run
from .test_validation import pipe, statuses  # noqa: F401

ALL = ["script", "factcheck", "voice", "cast", "keyframes", "clips"]


# ------------------------------------------------------------------ the key word of a scene


def test_emphasis_is_in_the_schema_given_to_claude() -> None:
    assert "emphasis" in Scene.model_json_schema()["properties"]
    assert "emphasis" in Scene.model_fields
    assert Scene.model_validate({**_scene(), "emphasis": "soudain"}).emphasis == "soudain"


def _scene() -> dict[str, Any]:
    script = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
    return dict(script["scenes"][0])


def test_the_key_word_is_set_and_removed_by_a_patch() -> None:
    raw = {"scenes": [{"text": "Il perd tout, soudain.", "shot": {}}]}
    patch = editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, emphasis=" Soudain ")])
    assert editing.apply_patch(raw, patch)["scenes"][0]["emphasis"] == "Soudain"
    removed = editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, emphasis="")])
    assert editing.apply_patch(editing.apply_patch(raw, patch), removed)["scenes"][0]["emphasis"] is None
    assert "emphasis" not in raw["scenes"][0], "the original is never changed"


def test_a_key_word_that_is_not_in_the_text_is_refused_in_french() -> None:
    raw = {"scenes": [{"text": "Il perd tout.", "shot": {}}]}
    with pytest.raises(ValueError, match="Scène 1 : le mot clé « soudain » n'est pas dans le texte de la scène"):
        editing.apply_patch(raw, editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, emphasis="soudain")]))
    with pytest.raises(ValueError, match="au plus"):
        editing.apply_patch(raw, editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, emphasis="a b c d")]))


def test_the_api_refuses_a_missing_key_word_and_shows_the_saved_one(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    refused = http.put(f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "emphasis": "introuvable"}]})
    assert refused.status_code == 422 and "n'est pas dans le texte" in refused.json()["detail"]
    saved = http.put(f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "emphasis": "scène"}]})
    assert saved.status_code == 200, saved.text
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["scenes"][0]["emphasis"] == "scène" and detail["scenes"][1]["emphasis"] is None


def test_a_script_with_a_key_word_still_loads_and_old_ones_have_none() -> None:
    data = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
    assert Script.model_validate(data).scenes[0].emphasis == "plume"
    for scene in data["scenes"]:
        scene.pop("emphasis", None)  # a script saved before the key word existed
    assert Script.model_validate(data).scenes[0].emphasis is None


def test_the_checklist_warns_about_a_key_word_the_voice_does_not_say(tmp_path: Path) -> None:
    from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming

    run = tmp_path / "run"
    run.mkdir()
    rs.RunState(topic="t").save(run)
    scenes = [{"text": "Il perd tout.", "emphasis": "demain"}, {"text": "Il rit.", "emphasis": "rit"}]
    (run / rs.SCRIPT).write_text(json.dumps({"scenes": scenes}), encoding="utf-8")
    words = [WordTiming(text="Il", start=0, end=0.2), WordTiming(text="rit.", start=0.2, end=0.5)]
    timeline = Timeline(
        voice_engine="t",
        scenes=[
            SceneTiming(index=0, text="Il perd tout.", audio_path="", start=0, duration=1, words=[]),
            SceneTiming(index=1, text="Il rit.", audio_path="", start=1, duration=1, words=words),
        ],
    )
    timeline.save(run / rs.TIMELINE)
    items = [item for item in validation_checklist(run, Settings()) if item.id.startswith("emphasis")]
    assert [item.label for item in items] == ["scène 1 : mot clé « demain » introuvable dans le texte lu"]


# ------------------------------------------------------------------ the Montage options


def test_assembly_options_default_to_no_flash(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    view = http.get(f"/api/runs/{run.name}/assembly").json()
    assert view["flash_scenes"] == []


def test_assembly_options_are_saved_for_the_video_only(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    saved = http.put(f"/api/runs/{run.name}/assembly", json={"flash_scenes": [1, 0, 1]})
    assert saved.status_code == 200 and saved.json()["flash_scenes"] == [0, 1]
    assert AssemblyOptions.load(run) == AssemblyOptions(flash_scenes=[0, 1])
    assert http.get(f"/api/runs/{run.name}/assembly").json()["flash_scenes"] == [0, 1]


def test_the_view_warns_about_flashes_that_would_be_removed(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/assembly"
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"] = [script["scenes"][i % 3] for i in range(6)]
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    count = http.get(url).json()["scenes"]
    assert count == 6 and http.get(url).json()["warnings"] == []
    timeline = json.loads((run / rs.TIMELINE).read_text(encoding="utf-8"))
    timeline["scenes"] = [{**timeline["scenes"][i % 3], "index": i, "duration": 0.3} for i in range(6)]
    (run / rs.TIMELINE).write_text(json.dumps(timeline), encoding="utf-8")
    saved = http.put(url, json={"flash_scenes": list(range(count))})
    assert saved.status_code == 200
    warnings = http.get(url).json()["warnings"]
    assert warnings and "pas plus de 3 flashs par seconde" in warnings[0]


def test_assembly_scene_numbers_are_checked(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    response = http.put(f"/api/runs/{run.name}/assembly", json={"flash_scenes": [7]})
    assert response.status_code == 422 and "Scène(s) inconnue(s) pour le flash : 7" in response.json()["detail"]
    assert not (run / rs.ASSEMBLY).exists()


def test_assembly_options_wait_for_a_task_on_the_video(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    from video_pipeline.core.run_lock import run_lock

    http, _, workdir = app
    run = full_run(workdir / "output")
    with run_lock(run, "other"):
        response = http.put(f"/api/runs/{run.name}/assembly", json={"flash_scenes": [0]})
    assert response.status_code == 409


# ------------------------------------------------------------------ the stage « Montage »


@pytest.mark.slow
@requires_ffmpeg
def test_changing_the_choices_makes_the_montage_to_redo(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:  # noqa: F811
    pipeline, _ = pipe
    settings = pipeline.settings
    run_dir = pipeline.generate_assets("sujet")
    pipeline.assemble(run_dir)  # also records the (disabled) animation as done
    for stage in ALL:
        validate_stage(run_dir, settings, stage)
    validate_stage(run_dir, settings, "assemble")
    assert statuses(run_dir, settings)["assemble"] == "validated"
    AssemblyOptions(flash_scenes=[1]).save(run_dir)
    assert statuses(run_dir, settings)["assemble"] == "stale"
    pipeline.assemble(run_dir)
    assert (run_dir / rs.FINAL).exists()
    assert statuses(run_dir, settings)["assemble"] == "stale", "the new video is to be validated again"
    validate_stage(run_dir, settings, "assemble")
    assert statuses(run_dir, settings)["assemble"] == "validated"


@pytest.mark.slow
@requires_ffmpeg
def test_changing_an_edit_setting_makes_the_montage_to_redo(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:  # noqa: F811
    pipeline, _ = pipe
    settings = pipeline.settings
    run_dir = pipeline.generate_assets("sujet")
    pipeline.assemble(run_dir)  # also records the (disabled) animation as done
    for stage in ALL:
        validate_stage(run_dir, settings, stage)
    validate_stage(run_dir, settings, "assemble")
    settings.assembler.punch_in.zoom = 0.12
    assert statuses(run_dir, settings)["assemble"] == "stale"
    settings.assembler.punch_in.zoom = 0.08
    assert statuses(run_dir, settings)["assemble"] == "validated"
    assert stage_states(run_dir, settings)[0].stage == "script"


@pytest.mark.slow
@requires_ffmpeg
def test_the_whole_pipeline_assembles_with_the_new_edit(pipe: tuple[Pipeline, dict[str, list[Any]]]) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    script["scenes"][1]["emphasis"] = "Deuxième"
    (run_dir / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    AssemblyOptions(flash_scenes=[2]).save(run_dir)
    pipeline.assemble(run_dir)
    assert (run_dir / rs.FINAL).stat().st_size > 0
    assert "DEUXIÈME" in (run_dir / rs.CAPTIONS).read_text(encoding="utf-8").upper()
    assert pipeline.settings.captions.emphasis_font in (run_dir / rs.CAPTIONS).read_text(encoding="utf-8")


@pytest.mark.slow
@requires_ffmpeg
def test_an_old_manifest_with_variants_loads_and_the_assembly_keeps_its_two_marks(
    pipe: tuple[Pipeline, dict[str, list[Any]]],  # noqa: F811
) -> None:
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    manifest = run_dir / rs.MANIFEST
    old = {**json.loads(manifest.read_text(encoding="utf-8")), "variants": {"music": "yes"}}
    manifest.write_text(json.dumps(old), encoding="utf-8")
    pipeline.assemble(run_dir)
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    assert "variants" not in saved
    assert saved["app_version"] == __version__ and saved["edit_fingerprint"]
    for stage in [*ALL, "assemble"]:
        validate_stage(run_dir, pipeline.settings, stage)
    assert statuses(run_dir, pipeline.settings)["assemble"] == "validated", "the video is not « to reassemble »"
