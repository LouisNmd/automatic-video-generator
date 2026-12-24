"""API of the validation stages: stepper data, validation with the next stage, refusals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.run_lock import run_lock
from video_pipeline.workflow.planning import Plan, PlanItem

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

ORDER = ["script", "factcheck", "hook", "voice", "mood", "cast", "keyframes", "clips", "assemble", "publish"]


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


def _paid_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stage looks paid, so the confirmation rule is what the tests look at."""

    def plan(run_dir: Path, settings: Any, stage: str, clip_model: str | None = None) -> Plan:
        result = Plan(action=f"stage {stage}")
        result.items.append(PlanItem(step=stage, label="Étape", count=1, usd_low=0.05, usd_high=0.05))
        result.usd_low = result.usd_high = 0.05
        return result

    monkeypatch.setattr("video_pipeline.app.routes.stages.plan_stage", plan)


def test_a_paid_next_stage_asks_for_confirmation_and_validates_nothing(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    _paid_plan(monkeypatch)
    refused = http.post(f"/api/runs/{run.name}/stages/script/validate", json={"continue": True})
    assert refused.status_code == 409
    assert refused.json()["plan"]["paid"] is True
    assert rs.RunState.load(run).validations == {}, "a refusal never leaves the stage half validated"
    assert ctx.jobs.running_for(run.name) is None

    accepted = http.post(f"/api/runs/{run.name}/stages/script/validate", json={"continue": True, "confirmed": True})
    assert accepted.status_code == 200, accepted.text
    assert "script" in rs.RunState.load(run).validations
    assert accepted.json()["job"]["command"] == ["resume", str(run), "--until", "factcheck"]
    assert wait(ctx, accepted.json()["job"]["id"]).status == "done"


def test_validating_without_continuing_is_free(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    _paid_plan(monkeypatch)
    response = http.post(f"/api/runs/{run.name}/stages/script/validate", json={})
    assert response.status_code == 200
    assert response.json()["job"] is None


def test_a_paid_stage_run_needs_confirmation(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    http.post(f"/api/runs/{run.name}/stages/script/validate", json={})
    _paid_plan(monkeypatch)
    assert http.post(f"/api/runs/{run.name}/stages/factcheck/run", json={}).status_code == 409
    assert ctx.jobs.running_for(run.name) is None
    ok = http.post(f"/api/runs/{run.name}/stages/factcheck/run", json={"confirmed": True})
    assert ok.status_code == 200, ok.text
    assert wait(ctx, ok.json()["id"]).status == "done"


def test_a_run_already_busy_refuses_validation(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    with run_lock(run, "assemble"):
        # The server runs in another thread than this one, so it is refused like another process.
        response = http.post(f"/api/runs/{run.name}/stages/script/validate", json={"continue": True})
        assert response.status_code == 409
        assert "déjà en cours" in response.json()["detail"]
        assert http.post(f"/api/runs/{run.name}/stages/script/run", json={}).status_code == 409
    assert rs.RunState.load(run).validations == {}
