import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.workflow.validation import stage_states, validate_stage

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401

EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / "examples/script_example.json").read_text("utf-8"))


def test_search_is_confirmed_and_a_choice_keeps_the_script_validated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = workdir / "output" / "20261223_120000_titres"
    run.mkdir(parents=True)
    (run / rs.SCRIPT).write_text(json.dumps(EXAMPLE, ensure_ascii=False), encoding="utf-8")
    rs.RunState(topic="x").save(run)
    validate_stage(run, Settings(), "script")
    base = f"/api/runs/{run.name}/titles"

    view: Any = http.get(base).json()
    assert not view["searched"] and view["finalists"] == [] and view["usd_high"] > 0
    refused = http.post(f"{base}/search", json={})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]

    chosen = http.put(f"{base}/choice", json={"title": "Un titre tapé 😨", "thumbnail": " Un  texte "}).json()
    assert chosen["title"] == "Un titre tapé 😨" and chosen["chosen"]["thumbnail"] == "Un texte"
    assert (run / "script.original.json").exists()
    assert {s.stage: s.status for s in stage_states(run, Settings())}["script"] == "validated"
    assert http.put(f"{base}/choice", json={"title": "  "}).status_code == 422
