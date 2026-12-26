"""Reading and correcting the « schéma animé » from the app (#516). No network nor key."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.diagram_plan import load_plan, load_sightings

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_diagram_calls import TEXTS, _Claude, _picture, _run
from .test_diagram_calls import claude as claude_fixture

claude = claude_fixture
NAME = "20261208_120000_prisme"
BOX = [100, 200, 400, 600]


@pytest.fixture
def video(app: tuple[TestClient, AppContext, Path]) -> tuple[TestClient, Path]:  # noqa: F811
    http, _, workdir = app
    http.put("/api/settings", json={"values": {"assembler": {"montage": "diagram"}}})
    run_dir = _run(workdir / "output" / NAME)
    rs.RunState(topic="Le prisme").save(run_dir)
    return http, run_dir


def _prepare(http: TestClient, run_dir: Path) -> None:
    from video_pipeline.core.config import Settings
    from video_pipeline.workflow import diagram

    diagram.prepare(Settings(anthropic_api_key="k", assembler={"montage": "diagram"}), run_dir)


def _view(http: TestClient) -> dict[str, Any]:
    answer = http.get(f"/api/runs/{NAME}/diagram")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _save(http: TestClient, scene: int, **sheet: Any) -> dict[str, Any]:
    answer = http.put(f"/api/runs/{NAME}/diagram/{scene}", json=sheet)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_a_video_never_prepared_says_its_price_and_waits(video: tuple[TestClient, Path]) -> None:
    http, run_dir = video
    view = _view(http)
    assert view["active"] and view["state"] == "never" and view["usd_high"] > 0
    assert view["notice"] == "3 scènes resteront sans schéma : 1, 2 et 3."
    assert len(view["figures"]) == 13 and view["cast"] == [{"id": "newton", "name": "Isaac Newton"}]
    refused = http.post(f"/api/runs/{NAME}/diagram/prepare", json={})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]
    assert not (run_dir / "diagram").exists()
    started = http.post(f"/api/runs/{NAME}/diagram/prepare", json={"confirmed": True, "scenes": [1]})
    assert started.json()["command"][-3:] == ["--yes", "--scene", "1"]


def test_classic_videos_have_nothing(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    rs.RunState(topic="Le prisme").save(_run(workdir / "output" / NAME))
    view = _view(http)
    assert not view["active"] and view["scenes"] == []


def test_a_correction_is_free_kept_and_reversible(video: tuple[TestClient, Path], claude: _Claude) -> None:
    http, run_dir = video
    _prepare(http, run_dir)
    before = load_plan(run_dir).scenes["1"]
    calls = len(claude.calls)

    view = _save(http, 1, figure="label", text="MON VOLET", triggers=["volet"])
    scene = view["scenes"][1]
    assert scene["by"] == "hand" and scene["revertible"] and view["state"] == "ready"
    assert load_plan(run_dir).scenes["1"].proposed == before.sheet
    _save(http, 1, figure="label", text="LE VOLET", triggers=["volet"])
    assert load_plan(run_dir).scenes["1"].proposed == before.sheet

    _prepare(http, run_dir)
    assert load_plan(run_dir).scenes["1"].sheet.text == "LE VOLET" and len(claude.calls) == calls

    back = http.post(f"/api/runs/{NAME}/diagram/1/proposed")
    assert back.status_code == 200 and back.json()["scenes"][1]["by"] == "claude"
    assert load_plan(run_dir).scenes["1"] == before
    assert http.post(f"/api/runs/{NAME}/diagram/1/proposed").status_code == 422


def test_a_problem_is_said_but_the_sheet_is_saved(video: tuple[TestClient, Path], claude: _Claude) -> None:
    http, run_dir = video
    _prepare(http, run_dir)
    view = _save(http, 1, figure="magnifier", text="LE PRISME", triggers=["volet"], focus="licorne")
    assert view["scenes"][1]["problems"]
    assert load_plan(run_dir).scenes["1"].sheet.focus == "licorne"
    assert "2" in view["notice"]


def test_boxes_drawn_by_hand_survive_a_new_drawing(video: tuple[TestClient, Path], claude: _Claude) -> None:
    http, run_dir = video
    url = f"/api/runs/{NAME}/diagram/0/objects"
    objects = [{"name": "Lampe", "box": BOX, "by": "claude"}]
    saved = http.put(url, json={"objects": objects})
    assert saved.json()["scenes"][0]["objects"] == [{"name": "lampe", "box": BOX, "by": "hand"}]

    _prepare(http, run_dir)  # a hand box placed first does not stop the reading of the drawing
    assert "lampe" in [o.name for o in load_sightings(run_dir).scene(0).objects]

    _picture(run_dir / "visuals" / "scene_00.png", shade=200)
    scene = _view(http)["scenes"][0]
    assert scene["objects"] == [] and [o["name"] for o in scene["previous"]] == ["lampe"]
    assert any("image a changé" in text for text in scene["outdated"])
    assert "1" in _view(http)["notice"]  # the loupe of that scene has lost its box: said before assembling
    _prepare(http, run_dir)
    assert [o.name for o in load_sightings(run_dir).scene(0).previous] == ["lampe"]
    confirmed = http.put(url, json={"objects": objects, "previous": []}).json()["scenes"][0]
    assert confirmed["previous"] == [] and confirmed["outdated"] == []


def test_refusals(video: tuple[TestClient, Path]) -> None:
    http, run_dir = video
    sheet = {"figure": "label", "text": "X"}
    assert http.put(f"/api/runs/{NAME}/diagram/9", json=sheet).status_code == 422
    assert (
        http.put(
            f"/api/runs/{NAME}/diagram/0/objects", json={"objects": [{"name": "a", "box": [5, 5, 5, 9]}]}
        ).status_code
        == 422
    )
    (run_dir / "diagram").mkdir()
    (run_dir / "diagram" / "plan.json").write_text("{broken", "utf-8")
    assert http.get(f"/api/runs/{NAME}/diagram").status_code == 200


def test_a_run_without_a_voice_says_why(video: tuple[TestClient, Path]) -> None:
    http, run_dir = video
    (run_dir / "timeline.json").unlink()
    view = _view(http)
    assert view["state"] == "blocked" and "voix" in view["why"] and len(view["scenes"]) == len(TEXTS)
