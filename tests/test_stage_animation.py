"""« Valider et continuer » never starts the animation; the scenes are chosen first (ticket #77)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.clip_index import ClipsIndex
from video_pipeline.core.config import Settings
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.workflow.validation import MANUAL_START, stage_states

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .render_video import render_video
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

BEFORE_KEYFRAMES = ["script", "factcheck", "voice", "cast"]


@pytest.fixture(autouse=True)
def _no_redo(monkeypatch: pytest.MonkeyPatch) -> None:
    """The hand-made run has placeholder images: ignore the cache rules (they are tested in test_validation)."""
    monkeypatch.setattr("video_pipeline.workflow.validation._redo_reasons", lambda *a, **k: {})


def _validated_until_keyframes(http: TestClient, run: Path) -> None:
    state = rs.RunState.load(run)
    state.mark("factcheck", "done")  # the fact-check is switched off in these tests: the engine records it as done
    state.save(run)
    scenes = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"]
    for i in range(len(scenes)):  # every scene has an image, so the key frames count as made
        if not list((run / rs.VISUALS_DIR).glob(f"scene_{i:02d}.*")):
            (run / rs.VISUALS_DIR / f"scene_{i:02d}.png").write_bytes(b"png")
    for stage in BEFORE_KEYFRAMES:
        response = http.post(f"/api/runs/{run.name}/stages/{stage}/validate", json={"accept_factcheck": True})
        assert response.status_code == 200, response.text


def _clips_dir(run: Path) -> Path:
    return run / rs.CLIPS_DIR


def test_the_animation_is_a_manual_start_stage() -> None:
    assert {"clips", "assemble"} <= MANUAL_START


def test_validating_the_key_frames_starts_nothing_and_chooses_no_scene(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    assert ClipGenerator.selection(_clips_dir(run)) is None

    response = http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={"continue": True})
    assert response.status_code == 200, response.text  # no 409: nothing is paid
    body = response.json()
    assert body["job"] is None
    assert {s["stage"]: s["status"] for s in body["stages"]}["keyframes"] == "validated"
    assert ctx.jobs.running_for(run.name) is None
    assert ClipGenerator.selection(_clips_dir(run)) == [], "the app starts with no scene chosen"


def test_a_choice_already_made_is_kept(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    assert http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": [1]}).status_code == 200
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={"continue": True})
    assert ClipGenerator.selection(_clips_dir(run)) == [1]


def test_the_engine_still_animates_every_scene_without_a_selection(tmp_path: Path) -> None:
    assert ClipGenerator.selection(tmp_path) is None
    assert ClipGenerator._chosen(ClipsIndex(), 3, tmp_path) == {0, 1, 2}
    assert ClipGenerator._chosen(ClipsIndex(selected=[]), 3, tmp_path) == set()


def test_an_empty_selection_cannot_be_paid(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={})
    http.put("/api/keys/WAVESPEED_API_KEY", json={"value": "ws"})
    response = http.post(f"/api/runs/{run.name}/stages/clips/run", json={"confirmed": True})
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Aucune scène à animer : cochez au moins une scène, ou validez l'étape sans animation."
    )
    assert ctx.jobs.running_for(run.name) is None


def test_zero_scene_is_a_valid_choice_and_the_stage_validates_without_clip(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    (run / "final.mp4").unlink(missing_ok=True)  # the video is not assembled yet
    _validated_until_keyframes(http, run)
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={})
    status = {s["stage"]: s["status"] for s in http.get(f"/api/runs/{run.name}").json()["stages"]}
    assert status["clips"] == "validated", "nothing to make: nothing is asked of the person (#481)"

    response = http.post(f"/api/runs/{run.name}/stages/clips/validate", json={"continue": True})
    assert response.status_code == 200, response.text
    assert {s["stage"]: s["status"] for s in response.json()["stages"]}["clips"] == "validated"
    assert response.json()["job"] is None, "the montage has choices to make first: nothing starts (#157)"
    assert {s["stage"]: s["status"] for s in response.json()["stages"]}["assemble"] == "ready"
    assert ctx.jobs.running_for(run.name) is None and not (run / "final.mp4").exists()

    started = http.post(f"/api/runs/{run.name}/stages/assemble/run", json={})
    assert started.status_code == 200, started.text  # free: no confirmation
    assert started.json()["command"] == ["assemble", str(run), "--existing"]
    ctx.jobs.wait(started.json()["id"], timeout=20)


def test_the_montage_choices_are_saved_before_any_assembly_and_are_the_ones_used(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    (run / "final.mp4").unlink(missing_ok=True)  # nothing assembled yet
    url = f"/api/runs/{run.name}/assembly"
    before = http.get(url)
    assert before.status_code == 200 and before.json()["music"] is None and "music_default" in before.json()
    saved = http.put(
        url, json={"flash_scenes": [1], "music": "none", "title": True}
    )  # an old client still sends it: ignored
    assert saved.status_code == 200, saved.text
    again = http.get(url).json()
    assert again["flash_scenes"] == [1] and again["music"] == "none"
    assert "title" not in again
    options = AssemblyOptions.load(run)  # the file the assembly reads
    assert options.flash_scenes == [1] and options.music == "none"


def test_revalidating_the_animation_never_starts_the_assembly(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={})
    for _ in range(2):
        response = http.post(f"/api/runs/{run.name}/stages/clips/validate", json={"continue": True})
        assert response.status_code == 200 and response.json()["job"] is None
    assert ctx.jobs.running_for(run.name) is None


def test_ticked_scenes_need_their_clip_before_the_stage_can_be_validated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={})
    assert http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": [0, 1]}).status_code == 200
    status = {s["stage"]: s["status"] for s in http.get(f"/api/runs/{run.name}").json()["stages"]}
    assert status["clips"] == "ready", "two scenes are still to animate"
    refused = http.post(f"/api/runs/{run.name}/stages/clips/validate", json={})
    assert refused.status_code == 409 and "pas encore faite" in refused.json()["detail"]


def test_running_the_animation_asks_for_the_cost_then_starts_with_the_chosen_model(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _validated_until_keyframes(http, run)
    http.post(f"/api/runs/{run.name}/stages/keyframes/validate", json={"continue": True})
    http.put("/api/keys/WAVESPEED_API_KEY", json={"value": "ws"})
    plan = http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": [0, 1]}).json()
    assert [i["count"] for i in plan["items"] if i["step"] == "clips"] == [2]

    unconfirmed = http.post(f"/api/runs/{run.name}/stages/clips/run", json={"model": "wan-3.0"})
    assert unconfirmed.status_code == 409
    assert [i["count"] for i in unconfirmed.json()["plan"]["items"]] == [2]
    assert ctx.jobs.running_for(run.name) is None

    started = http.post(f"/api/runs/{run.name}/stages/clips/run", json={"model": "wan-3.0", "confirmed": True})
    assert started.status_code == 200, started.text
    assert started.json()["command"][:2] == ["animate", str(run)]
    assert "wan-3.0" in started.json()["command"]
    assert ctx.jobs.wait(started.json()["id"], timeout=20).status == "done"


def test_the_clips_stage_state_follows_the_selection(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    rs.RunState(topic="t").save(run)
    (run / rs.SCRIPT).write_text(json.dumps({"scenes": [{"text": "a"}, {"text": "b"}]}), encoding="utf-8")
    clips = run / rs.CLIPS_DIR
    ClipGenerator.set_selection(clips, [], 2)
    settings = Settings()
    assert {s.stage: s for s in stage_states(run, settings)}["clips"].status in ("validated", "locked")


@pytest.mark.slow
@requires_ffmpeg
def test_the_video_is_assembled_with_no_clip_at_all(tmp_path: Path) -> None:
    red = make_color_image(tmp_path / "red.png", "red")
    blue = make_color_image(tmp_path / "blue.png", "blue")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    captions = tmp_path / "captions.ass"
    captions.write_text(Path("examples/captions_example.ass").read_text(encoding="utf-8"), encoding="utf-8")
    out = render_video(Settings(), [red, blue], [2.0, 2.0], voice, captions, tmp_path / "out.mp4")
    assert out.exists() and out.stat().st_size > 0


def test_a_generation_with_no_chosen_scene_pays_nothing(tmp_path: Path) -> None:
    from .test_clips import FakeClips, _example, _keyframes, _settings

    settings = _settings()
    maker = FakeClips(settings)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    ClipGenerator.set_selection(tmp_path / "clips", [], count)
    clips = ClipGenerator(settings, client=maker).generate(script, frames, [3.0] * count, tmp_path / "clips")
    assert clips == [None] * count and maker.created == []
