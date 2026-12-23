"""Editing mood and publication texts must not send « Script » back to « to redo » (#407)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run


def _status(http: TestClient, run: Path) -> dict[str, str]:
    return {s["stage"]: s["status"] for s in http.get(f"/api/runs/{run.name}").json()["stages"]}


def _put(http: TestClient, run: Path, **patch: object) -> None:
    response = http.put(f"/api/runs/{run.name}/script", json=patch)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("patch", [{"palette": "cold"}, {"hashtags": ["neuf"]}, {"title": "Autre titre 👑"}])
def test_a_change_from_another_stage_keeps_the_script_validated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    patch: dict[str, object],
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.post(f"/api/runs/{run.name}/stages/script/validate", json={}).status_code == 200
    _put(http, run, **patch)
    assert _status(http, run)["script"] == "validated"


def test_a_script_already_stale_stays_so(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.post(f"/api/runs/{run.name}/stages/script/validate", json={}).status_code == 200
    raw = json.loads((run / "script.json").read_text("utf-8"))
    (run / "script.json").write_text(json.dumps(raw | {"title": "Changé à la main"}), "utf-8")
    assert _status(http, run)["script"] == "stale"
    _put(http, run, hashtags=["neuf"])
    assert _status(http, run)["script"] == "stale"


def test_the_redraw_plan_saves_nothing(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    before = (run / "script.json").read_text("utf-8")
    response = http.post(f"/api/runs/{run.name}/script/redraw-plan", json={"palette": "cold"})
    assert response.status_code == 200, response.text
    assert (run / "script.json").read_text("utf-8") == before
