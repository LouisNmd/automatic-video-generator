"""Routes of the background sound (#276): nothing paid without confirmation, clear refusals."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core.run_state import RunState

from .test_ambience import _run
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401


def test_paid_generation_is_confirmed_and_refused_without_key_or_voice(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    keychain: object,  # noqa: F811
) -> None:
    http, _, workdir = app
    folder = workdir / "output" / "20261222_000000_mer"
    folder.mkdir(parents=True)
    RunState(topic="La mer").save(folder)
    route = f"/api/runs/{folder.name}/scenes/0/ambience"
    assert http.get(f"/api/runs/{folder.name}/ambience").json()["available"] is False
    assert http.post(route, json={"text": "vent"}).status_code == 422

    run = _run(folder.parent, (3.0, 2.0))  # a timeline, then moved into the run
    (run / "timeline.json").replace(folder / "timeline.json")
    assert http.post(route, json={"text": " "}).status_code == 422
    http.put("/api/keys/ELEVENLABS_API_KEY", json={"value": "cle-de-test"})
    refused = http.post(route, json={"text": "vent"})
    assert refused.status_code == 409 and refused.json()["plan"]["usd_high"] > 0

    kept = http.put(route, json={"text": "des  mouettes"}).json()
    assert kept["scenes"][0]["text"] == "des mouettes" and kept["missing"] == [0]
    assert http.post(f"/api/runs/{folder.name}/ambience/generate-missing", json={}).status_code == 409
    assert http.delete(route).json()["missing"] == []
