"""API of the validation stages: stepper data, validation with the next stage, refusals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from video_pipeline import run_state as rs
from video_pipeline.app.server import AppContext

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

ORDER = ["script", "factcheck", "voice", "cast", "keyframes", "clips", "assemble", "publish"]


def test_run_detail_lists_the_stages_in_order(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    detail = http.get(f"/api/runs/{run.name}").json()
    assert [stage["stage"] for stage in detail["stages"]] == ORDER
    assert detail["stages"][0]["status"] == "to_validate", "the script exists and nothing is validated yet"
    assert detail["stages"][1]["status"] == "locked", "the fact-check waits for the script's validation"


def test_validating_a_stage_out_of_order_is_refused(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    response = http.post(f"/api/runs/{run.name}/stages/cast/validate", json={})
    assert response.status_code == 409
    assert "Validez d'abord « Script »" in response.json()["detail"]
    assert http.post(f"/api/runs/{run.name}/stages/publish/validate", json={}).status_code == 422


def test_validate_and_continue_starts_the_next_stage_in_a_worker(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    response = http.post(f"/api/runs/{run.name}/stages/script/validate", json={"continue": True})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    assert body["stages"][0]["status"] == "validated"
    assert body["job"]["command"] == ["resume", str(run), "--until", "factcheck"]
    assert body["job"]["label"] == "Lancer : Vérification"
    assert wait(ctx, body["job"]["id"]).status == "done"

    # The validation is on disk, so the manifest knows it and the stepper reads it back.
    assert "script" in rs.RunState.load(run).validations
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["stages"][0]["status"] == "validated"


def test_running_a_stage_needs_the_earlier_ones_validated(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    response = http.post(f"/api/runs/{run.name}/stages/voice/run", json={})
    assert response.status_code == 409
    assert "Validez d'abord « Script »" in response.json()["detail"]
    assert http.post(f"/api/runs/{run.name}/stages/publish/run", json={}).status_code == 422


def test_the_plan_of_one_stage(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    plan = http.get(f"/api/runs/{run.name}/plan", params={"stage": "assemble"}).json()
    assert plan["paid"] is False and plan["items"] == []
