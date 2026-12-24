"""Actions from the app: tasks in worker subprocesses, one per run, paid actions confirmed, simple corrections."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.jobs import JobRegistry
from video_pipeline.app.server import AppContext, create_app
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.run_lock import run_lock
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.planning import plan_run

from .conftest import make_color_image, requires_ffmpeg
from .test_app_api import TOKEN_HEADER, keychain, support  # noqa: F401
from .test_run_page import full_run
from .test_worker import fakes  # noqa: F401

FAKE = Path(__file__).parent / "fixtures" / "fake_worker.py"


def fake_registry() -> JobRegistry:
    return JobRegistry(argv=lambda args: [sys.executable, str(FAKE), *args], env=lambda: os.environ.copy())


@pytest.fixture
def app(support: Path, keychain: Any, tmp_path: Path) -> Iterator[tuple[TestClient, AppContext, Path]]:  # noqa: F811
    ctx = AppContext(token="t", jobs=fake_registry(), frontend=tmp_path / "dist")
    workdir = tmp_path / "work"
    with TestClient(create_app(ctx), base_url="http://127.0.0.1:8765") as http:
        http.headers[TOKEN_HEADER] = "t"
        http.put("/api/app/workdir", json={"path": str(workdir)})
        http.put("/api/settings", json={"values": {"use_elevenlabs": False, "factcheck": {"enabled": False}}})
        yield http, ctx, workdir
        for job in ctx.jobs.running():
            ctx.jobs.stop(job.id, grace=1)


def wait(ctx: AppContext, job_id: str) -> Any:
    return ctx.jobs.wait(job_id, timeout=20).view()


def test_new_video_needs_confirmation_then_runs_in_a_worker(app: tuple[TestClient, AppContext, Path]) -> None:
    http, ctx, _ = app
    refused = http.post("/api/runs", json={"topic": "Le roi et le sandwich"})
    assert refused.status_code == 409
    plan = refused.json()["plan"]
    assert plan["paid"] and plan["usd_high"] > 0 and next(i["step"] for i in plan["items"]) == "script"
    assert http.get("/api/plan/new").json()["usd_high"] == plan["usd_high"]

    job = http.post("/api/runs", json={"topic": "Le roi et le sandwich", "confirmed": True}).json()
    assert job["status"] == "running" and job["label"] == "Nouvelle vidéo : Le roi et le sandwich"
    done = wait(ctx, job["id"])
    assert done.status == "done" and done.run == "20261208_120000_nouveau"
    assert [e.type for e in done.events] == ["run", "step", "step", "result"]
    events = http.get(f"/api/jobs/{job['id']}/events").text
    assert events.count("data: {") == 4 and events.rstrip().endswith("data: done")


def test_suggestions_are_a_task_with_a_result(app: tuple[TestClient, AppContext, Path]) -> None:
    http, ctx, _ = app
    asked = {"count": 3, "seed": "rois"}
    assert http.post("/api/suggest", json=asked).status_code == 409
    job = http.post("/api/suggest", json={**asked, "confirmed": True}).json()
    assert job["command"] == ["suggest", "--count", "3", "--json", "--seed", "rois"]
    assert wait(ctx, job["id"]).result == {"themes": [{"title": "Le roi", "hook": "h", "angle": "a"}]}


def test_a_double_click_never_starts_two_paid_tasks(
    app: tuple[TestClient, AppContext, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_WORKER_SLOW", "1")  # the first task must still be running at the second click
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    http.put("/api/settings", json={"values": {"use_elevenlabs": False, "factcheck": {"enabled": False}}})
    http.put("/api/keys/WAVESPEED_API_KEY", json={"value": "ws"})

    unconfirmed = http.post(f"/api/runs/{run.name}/jobs", json={"action": "animate"})
    assert unconfirmed.status_code == 409 and unconfirmed.json()["plan"]["paid"]
    first = http.post(f"/api/runs/{run.name}/jobs", json={"action": "animate", "confirmed": True})
    second = http.post(f"/api/runs/{run.name}/jobs", json={"action": "animate", "confirmed": True})
    assert first.status_code == 200 and second.status_code == 409
    assert "déjà en cours" in second.json()["detail"]
    assert len(ctx.jobs.running()) == 1
    assert http.put(f"/api/runs/{run.name}/script", json={"title": "x"}).status_code == 409, "no edit during a task"

    stopped = http.post(f"/api/jobs/{first.json()['id']}/stop").json()
    assert stopped["status"] == "stopped"
    assert http.get("/api/jobs", params={"run": run.name}).json()[0]["status"] == "stopped"


def test_stopping_a_task_always_answers_stopped_even_under_load(
    app: tuple[TestClient, AppContext, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answer of a stop never says « running » (the reading thread is awaited), 20 times in a row (#214)."""
    _, ctx, _ = app
    monkeypatch.setenv("FAKE_WORKER_SLOW", "1")
    for _ in range(20):
        job = ctx.jobs.start(["resume", "x"], "Reprendre")
        assert ctx.jobs.stop(job.id, grace=5).status == "stopped"
        assert job.ended_at is not None


def test_a_run_locked_by_another_command_is_refused(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    with run_lock(run, "assemble"):
        response = http.post(f"/api/runs/{run.name}/jobs", json={"action": "resume", "confirmed": True})
    assert response.status_code == 409


def test_errors_of_a_task_are_kept_in_french(app: tuple[TestClient, AppContext, Path]) -> None:
    _, ctx, _ = app
    blocked = ctx.jobs.start(["blocked"], "Reprendre")
    view = wait(ctx, blocked.id)
    assert view.status == "failed" and view.error and view.error.kind == "FactCheckBlocked"
    crashed = ctx.jobs.start(["crash"], "Reprendre")
    view = wait(ctx, crashed.id)
    assert view.status == "failed" and view.error and view.error.kind == "Crash" and "boom" in view.error.message


def test_regenerate_arguments(app: tuple[TestClient, AppContext, Path]) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    job = http.post(
        f"/api/runs/{run.name}/jobs",
        json={"action": "regenerate", "step": "visuals", "scenes": [2, 0], "confirmed": True},
    ).json()
    assert job["label"] == "Refaire les images (scènes 0, 2)"
    assert job["command"] == ["regenerate", str(run), "visuals", "--scene", "0", "--scene", "2"]
    wait(ctx, job["id"])
    accept = http.post(f"/api/runs/{run.name}/jobs", json={"action": "resume", "accept_factcheck": True})
    assert accept.status_code == 409, "keeping false claims is always confirmed"
    bad = http.post(f"/api/runs/{run.name}/jobs", json={"action": "regenerate", "step": "script", "scenes": [1]})
    assert bad.status_code in (409, 422)


def test_script_corrections_are_validated_and_written_atomically(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    before = json.loads((run / rs.SCRIPT).read_text())

    check = http.post(
        f"/api/runs/{run.name}/script/check", json={"scenes": [{"index": 1, "text": "Un texte corrigé."}]}
    )
    assert check.json()["valid"] and check.json()["duration"] > 0 and check.json()["problems"]
    assert json.loads((run / rs.SCRIPT).read_text()) == before, "checking writes nothing"

    bad_camera = http.put(f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "shot": {"camera": "drone"}}]})
    assert bad_camera.status_code == 422
    assert http.put(f"/api/runs/{run.name}/script", json={"scenes": [{"index": 9, "text": "x"}]}).status_code == 422
    unknown = http.put(
        f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "shot": {"characters": ["zorro"]}}]}
    )
    assert unknown.status_code == 422 and "zorro" in unknown.json()["detail"]
    assert json.loads((run / rs.SCRIPT).read_text()) == before

    saved = http.put(
        f"/api/runs/{run.name}/script",
        json={
            "title": "Nouveau titre 👑",
            "hashtags": ["#histoire", " roi "],
            "scenes": [{"index": 2, "shot": {"frame": "the king cries", "motion": "", "camera": "slow_push_in"}}],
            "cast": [{"id": "roi", "look": "young king, blue cloak"}],
        },
    )
    assert saved.status_code == 200
    after = json.loads((run / rs.SCRIPT).read_text())
    assert after["title"] == "Nouveau titre 👑" and after["hashtags"] == ["histoire", "roi"]
    # L'image de départ est écrite dans « frame », le mouvement dans « motion » ; l'ancienne clé disparaît.
    legacy = {k: v for k, v in before["scenes"][2]["shot"].items() if k != "action"}
    assert after["scenes"][2]["shot"] == legacy | {"frame": "the king cries", "motion": "", "camera": "slow_push_in"}
    assert "action" not in after["scenes"][2]["shot"]
    assert after["cast"][0]["look"] == "young king, blue cloak" and after["scenes"][0] == before["scenes"][0]
    assert not list(run.glob(".script.json.*.tmp")), "no temporary file left"
    plan = saved.json()["plan"]
    assert any(item["step"] == "visuals" for item in plan["items"]), "a new look redraws the character and its shots"


def test_dropping_an_image_replaces_the_other_extension(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    response = http.put(f"/api/runs/{run.name}/images/scene/1", content=png, headers={"content-type": "image/png"})
    assert response.status_code == 200
    assert (run / "visuals" / "scene_01.png").read_bytes() == png
    assert not (run / "visuals" / "scene_01.jpg").exists()
    jpeg = b"\xff\xd8\xff\xe0" + b"y" * 20
    assert http.put(f"/api/runs/{run.name}/images/cast/roi", content=jpeg).status_code == 200
    assert (run / "visuals" / "cast" / "roi.jpg").exists() and not (run / "visuals" / "cast" / "roi.png").exists()
    assert http.put(f"/api/runs/{run.name}/images/scene/1", content=b"not an image").status_code == 422
    assert http.put(f"/api/runs/{run.name}/images/cast/zorro", content=png).status_code == 422
    assert http.put(f"/api/runs/{run.name}/images/scene/../x", content=png).status_code in (404, 405, 422)


def _earlier_stages_validated(monkeypatch: pytest.MonkeyPatch, until: str = "cast") -> None:
    """The run of these tests has no fact-check: the earlier stages are said validated."""
    from video_pipeline.app.routes import images
    from video_pipeline.workflow.validation import StageState, stage_states

    def states(run_dir: Path, settings: Settings) -> list[StageState]:
        views = stage_states(run_dir, settings)
        order = [v.stage for v in views]
        return [
            v.model_copy(update={"status": "validated"}) if order.index(v.stage) < order.index(until) else v
            for v in views
        ]

    monkeypatch.setattr(images, "stage_states", states)


def test_redrawing_a_character_is_confirmed_then_starts_a_task_that_draws_it(
    app: tuple[TestClient, AppContext, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Louis, 16 Dec 2026: « Redessiner » never started anything (it only removed the image, for a « Reprendre »
    that the app no longer shows), so nothing was drawn and no loading was shown."""
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _earlier_stages_validated(monkeypatch)
    url = f"/api/runs/{run.name}/images/cast/roi/redraw"
    asked = http.post(url, json={})
    assert asked.status_code == 409
    plan = asked.json()["plan"]
    assert [i["label"] for i in plan["items"]] == ["Personnage roi"]
    assert plan["items"][0]["usd_high"] == pytest.approx(0.067)
    assert any("scènes 1, 2, 3" in note and "« Images »" in note for note in plan["notes"])
    assert (run / "visuals" / "cast" / "roi.png").exists(), "nothing changes before the confirmation"

    job = http.post(url, json={"confirmed": True})
    assert job.status_code == 200
    started = job.json()
    assert started["label"] == "Redessiner roi"
    assert wait(ctx, started["id"]).command[:4] == ["resume", str(run), "--until", "cast"]
    assert not (run / "visuals" / "cast" / "roi.png").exists(), "set aside in the history, to be drawn again"
    assert (run / "visuals" / "_remplacées").is_dir()


def test_a_character_is_not_redrawn_before_the_earlier_stages_are_validated(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    refused = http.post(f"/api/runs/{run.name}/images/cast/roi/redraw", json={"confirmed": True})
    assert refused.status_code == 409 and "Validez d'abord" in refused.json()["detail"]
    assert (run / "visuals" / "cast" / "roi.png").exists()


def test_an_unknown_character_cannot_be_redrawn(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.post(f"/api/runs/{run.name}/images/cast/zorro/redraw", json={}).status_code == 422


# ------------------------------------------------------------------ plans on a real run


@pytest.fixture
def real_run(fakes: None, tmp_path: Path) -> tuple[Path, Settings]:  # noqa: F811
    settings = Settings()
    settings.use_elevenlabs = False
    settings.factcheck.enabled = False
    settings.gemini_api_key = "k"
    settings.output_dir = tmp_path / "output"
    return Pipeline(settings).generate_assets("sujet"), settings


@requires_ffmpeg
def test_plans_follow_the_cache_rules(real_run: tuple[Path, Settings]) -> None:
    run, settings = real_run
    nothing = plan_run(run, settings, "resume")
    assert not nothing.paid and nothing.items == []

    images = plan_run(run, settings, "regenerate", "visuals", [1])
    assert [i.step for i in images.items] == ["visuals"] and images.items[0].count == 1
    assert images.usd_high == pytest.approx(0.067)

    clips = plan_run(run, settings, "animate")
    assert clips.items[0].step == "clips" and clips.items[0].count == 3
    seconds = sum(int(n) for n in clips.items[0].label.split("(")[1].split(" ")[0:1])
    assert clips.usd_high == pytest.approx(seconds * 0.08)
    one = plan_run(run, settings, "regenerate", "clips", [2])
    assert one.items[0].count == 1

    script = json.loads((run / rs.SCRIPT).read_text())
    script["scenes"][1]["shot"]["action"] = "the king juggles"
    (run / rs.SCRIPT).write_text(json.dumps(script))
    changed = plan_run(run, settings, "resume")
    assert changed.items[0].label == "Images : images des scènes 1"

    make_color_image(run / "visuals" / "cast" / "roi.png", "blue", "360x640")  # a character dropped by hand
    redrawn = plan_run(run, settings, "resume")
    assert redrawn.items[0].count == 3, "every shot of a replaced character is drawn again"

    settings.use_elevenlabs = True
    settings.elevenlabs_api_key = "k"
    voice = plan_run(run, settings, "resume")
    assert voice.items[0].step == "voice" and "toute la prise" in voice.items[0].label
    assert any("une seule prise" in note for note in voice.notes)


def test_clip_selection_is_saved_shown_and_cleared(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    count = len(http.get(f"/api/runs/{run.name}").json()["scenes"])
    assert count >= 3

    saved = http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": [0, 2]})
    assert saved.status_code == 200 and "items" in saved.json()
    scenes = http.get(f"/api/runs/{run.name}").json()["scenes"]
    assert [s["selected"] for s in scenes] == [i in (0, 2) for i in range(count)]

    assert http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": None}).status_code == 200
    assert all(s["selected"] for s in http.get(f"/api/runs/{run.name}").json()["scenes"])


def test_clip_selection_refuses_unknown_scenes(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.put(f"/api/runs/{run.name}/clips/selection", json={"scenes": [99]}).status_code == 422


def test_clip_models_show_their_key_state_and_the_default(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, _ = app
    models = {m["id"]: m for m in http.get("/api/clips/models").json()}
    assert list(models) == ["magi-2", "kling-v4.0", "wan-3.0", "minimax-h3", "seedance-2.0-mini"]
    assert models["magi-2"]["default"] and not models["kling-v4.0"]["default"]
    assert all(m["key"] == "WAVESPEED_API_KEY" and not m["key_set"] for m in models.values())
    assert models["kling-v4.0"]["price_per_second"] == 0.1413 and models["kling-v4.0"]["pricing_date"] == "2026-12-09"

    http.put("/api/keys/WAVESPEED_API_KEY", json={"value": "ws"})
    assert all(m["key_set"] for m in http.get("/api/clips/models").json())


def test_paid_animation_with_a_model_without_key_is_refused_before_confirmation(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    refused = http.post(f"/api/runs/{run.name}/jobs", json={"action": "animate", "model": "kling-v4.0"})
    assert refused.status_code == 422
    assert "WAVESPEED_API_KEY manquante pour Kling 4.0" in refused.json()["detail"]
    assert ctx.jobs.running() == []


def test_the_chosen_model_reaches_the_worker_and_the_default_can_change(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    http.put("/api/keys/WAVESPEED_API_KEY", json={"value": "ws"})
    job = http.post(
        f"/api/runs/{run.name}/jobs", json={"action": "animate", "model": "wan-3.0", "confirmed": True}
    ).json()
    assert job["command"][-2:] == ["--model", "wan-3.0"]
    assert wait(ctx, job["id"]).status == "done"

    assert http.put("/api/clips/default-model", json={"model": "nope"}).status_code == 422
    saved = http.put("/api/clips/default-model", json={"model": "wan-3.0"})
    assert saved.status_code == 200 and saved.json()["values"]["clips"]["model"] == "wan-3.0"
    default = [m["id"] for m in http.get("/api/clips/models").json() if m["default"]]
    assert default == ["wan-3.0"]


def test_a_model_is_only_for_clips(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    response = http.post(
        f"/api/runs/{run.name}/jobs", json={"action": "resume", "model": "kling-v4.0", "confirmed": True}
    )
    assert response.status_code == 422 and "clips" in response.json()["detail"]


def test_prompt_edits_are_saved_and_the_first_script_is_kept(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.get(f"/api/runs/{run.name}/script/original").status_code == 404
    before = http.get(f"/api/runs/{run.name}").json()["scenes"][0]
    assert before["image_prompt"] is None and before["image_prompt_default"]

    saved = http.put(
        f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "image_prompt": "Une cour royale."}]}
    )
    assert saved.status_code == 200
    after = http.get(f"/api/runs/{run.name}").json()["scenes"][0]
    assert after["image_prompt"] == "Une cour royale."
    assert after["image_prompt_default"] == before["image_prompt_default"], "the generated text is still offered"

    assert saved.json()["clip_plan"]["action"] == "animate", "the clips the next animation would make"
    original = http.get(f"/api/runs/{run.name}/script/original")
    assert original.status_code == 200
    assert original.json()["scenes"][0].get("image_prompt") is None

    http.put(f"/api/runs/{run.name}/script", json={"scenes": [{"index": 0, "image_prompt": ""}]})
    assert http.get(f"/api/runs/{run.name}").json()["scenes"][0]["image_prompt"] is None


@requires_ffmpeg
def test_an_edited_prompt_redraws_only_its_scene(real_run: tuple[Path, Settings]) -> None:
    run, settings = real_run
    assert not plan_run(run, settings, "resume").paid
    script = json.loads((run / rs.SCRIPT).read_text())
    script["scenes"][1]["image_prompt"] = "A quiet study at dawn."
    (run / rs.SCRIPT).write_text(json.dumps(script))
    changed = plan_run(run, settings, "resume")
    assert [i.label for i in changed.items] == ["Images : images des scènes 1"]


def test_rewriting_a_motion_is_confirmed_and_only_proposes(app: tuple[TestClient, AppContext, Path]) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    url = f"/api/runs/{run.name}/scenes/1/motion"
    before = (run / "script.json").read_text(encoding="utf-8")

    asked = http.post(url, json={"hint": "plus de foule"})
    assert asked.status_code == 409, "a paid call is confirmed first"
    assert asked.json()["plan"]["action"] == "motion"

    job = http.post(url, json={"hint": "  plus   de\nfoule  ", "confirmed": True}).json()
    assert job["label"] == "Réécrire le mouvement (scène 2)"
    assert job["command"] == ["regenerate", str(run), "motion", "--scene", "1", "--propose", "--hint=plus de foule"]
    wait(ctx, job["id"])
    assert (run / "script.json").read_text(encoding="utf-8") == before, "the app saves nothing itself"

    assert http.post(url, json={"confirmed": True, "hint": "x" * 301}).status_code == 422
    assert http.post(f"/api/runs/{run.name}/scenes/99/motion", json={"confirmed": True}).status_code == 422


def test_a_crashed_task_shows_its_whole_error_as_soon_as_it_is_failed(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    """« failed » is never visible before its error and the end of stderr (#214: seen under load)."""
    _, ctx, _ = app
    for _ in range(30):
        job = ctx.jobs.start(["crash"], "Reprendre")
        view = wait(ctx, job.id)
        assert view.status == "failed" and view.error is not None and "boom" in view.error.message


def test_going_back_to_an_older_image_is_free_and_listed_in_the_run(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    original = (run / "visuals" / "scene_01.jpg").read_bytes()  # dropped by hand in the fixture
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    assert http.put(f"/api/runs/{run.name}/images/scene/1", content=png).status_code == 200

    detail = http.get(f"/api/runs/{run.name}").json()
    versions = detail["scenes"][1]["versions"]
    assert len(versions) == 1 and versions[0]["kind"] in ("generated", "manuel")
    assert detail["scenes"][0]["versions"] == []  # nothing replaced there: no history, no error

    back = http.post(f"/api/runs/{run.name}/images/scene/1/restore", json={"version": versions[0]["id"]})
    assert back.status_code == 200 and back.json()["redrawn_scenes"] == []
    assert (run / "visuals" / "scene_01.jpg").read_bytes() == original
    after = http.get(f"/api/runs/{run.name}").json()["scenes"][1]["versions"]
    assert len(after) == 1  # the image put aside by the return is the one dropped by hand
    assert http.post(f"/api/runs/{run.name}/images/scene/1/restore", json={"version": "v9"}).status_code == 422

    # A character: the shots that show it are named, nothing is paid.
    assert http.put(f"/api/runs/{run.name}/images/cast/roi", content=png).status_code == 200
    (version,) = http.get(f"/api/runs/{run.name}").json()["cast"][0]["versions"]
    restored = http.post(f"/api/runs/{run.name}/images/cast/roi/restore", json={"version": version["id"]})
    assert restored.status_code == 200 and restored.json()["redrawn_scenes"] == [0, 1, 2]


def test_clearing_the_image_history_needs_a_confirmation_and_never_touches_the_current_images(
    app: tuple[TestClient, AppContext, Path],
) -> None:
    """#256: the size comes from the server, nothing is deleted without ``confirmed``, one image or all of them."""
    http, _, workdir = app
    run = full_run(workdir / "output")
    base = f"/api/runs/{run.name}"
    assert http.get(f"{base}/images/history").json()["versions"] == 0  # a run without history: no error
    assert http.delete(f"{base}/images/history", params={"confirmed": True}).json()["cleared"]["files"] == 0

    png = b"\x89PNG\r\n\x1a\n" + b"x" * 1000
    assert http.put(f"{base}/images/scene/1", content=png).status_code == 200
    assert http.put(f"{base}/images/cast/roi", content=png).status_code == 200
    summary = http.get(f"{base}/images/history").json()
    assert summary["versions"] == 2 and summary["bytes"] > 0
    assert {(p["kind"], p["name"]) for p in summary["places"]} == {("scene", "1"), ("cast", "roi")}

    refused = http.delete(f"{base}/images/history")
    assert refused.status_code == 409
    assert "anciennes images" in refused.json()["detail"] and "définitivement" in refused.json()["detail"]
    assert refused.json()["usage"]["versions"] == 2
    assert http.get(f"{base}/images/history").json()["versions"] == 2, "nothing is deleted without confirmed"

    # One image only.
    assert http.delete(f"{base}/images/scene/1/history").status_code == 409
    one = http.delete(f"{base}/images/scene/1/history", params={"confirmed": True})
    assert one.status_code == 200 and one.json()["cleared"]["files"] == 1 and one.json()["usage"]["versions"] == 1
    assert http.delete(f"{base}/images/scene/99/history", params={"confirmed": True}).status_code == 422

    current = (run / "visuals" / "scene_01.png").read_bytes()
    everything = http.delete(f"{base}/images/history", params={"confirmed": True}).json()
    assert everything["cleared"]["files"] == 1 and everything["usage"]["versions"] == 0
    assert (run / "visuals" / "scene_01.png").read_bytes() == current == png


def test_the_image_history_is_not_cleared_while_a_task_runs(app: tuple[TestClient, AppContext, Path]) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    with run_lock(run, "assemble"):
        assert http.delete(f"/api/runs/{run.name}/images/history", params={"confirmed": True}).status_code == 409
        assert (
            http.delete(f"/api/runs/{run.name}/images/scene/1/history", params={"confirmed": True}).status_code == 409
        )
