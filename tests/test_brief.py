"""The angle (brief) given with a topic: stored in the run, reused at every script generation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.cli import build_parser
from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.engines.script.script_generator import ScriptGenerator
from video_pipeline.workflow.pipeline import Pipeline

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_pipeline import SCRIPT


def generator() -> ScriptGenerator:
    return ScriptGenerator(Settings(), llm=object())  # type: ignore[arg-type]


def test_prompt_without_brief_is_the_usual_one() -> None:
    gen = generator()
    gen.settings.project.writing_style = ""
    prompt = gen._user_prompt("Le roi")
    assert prompt.startswith("Sujet : Le roi\n\nContraintes : ")
    assert gen._user_prompt("Le roi", "") == prompt
    assert gen._user_prompt("Le roi", "   \n") == prompt


def test_prompt_with_brief_gives_the_angle_as_an_idea_not_a_fact() -> None:
    prompt = generator()._user_prompt("Le roi", "Accroche proposée : Il a perdu\nAngle : le sandwich")
    assert "Accroche proposée : Il a perdu\nAngle : le sandwich" in prompt
    assert "pas un fait vérifié" in prompt and "inspiration" in prompt
    assert prompt.index("Sujet : Le roi") < prompt.index("pas un fait vérifié") < prompt.index("Contraintes")


class RecordingScriptGen:
    def __init__(self) -> None:
        self.briefs: list[str] = []

    def generate(self, topic: str, output_path: Path, brief: str = "") -> dict[str, Any]:
        self.briefs.append(brief)
        output_path.write_text(json.dumps(SCRIPT), encoding="utf-8")
        return json.loads(json.dumps(SCRIPT))


@pytest.fixture
def pipe(tmp_path: Path) -> Pipeline:
    settings = Settings()
    settings.factcheck.enabled = False
    settings.output_dir = tmp_path / "output"
    pipeline = Pipeline(settings)
    pipeline._script_gen = RecordingScriptGen()  # type: ignore[assignment]
    return pipeline


def test_brief_is_stored_and_reused_by_every_script_generation(pipe: Pipeline) -> None:
    run_dir = pipe.generate_assets("Le roi", until="script", brief="  Angle : le sandwich  ")
    assert rs.RunState.load(run_dir).brief == "Angle : le sandwich"
    assert json.loads((run_dir / rs.MANIFEST).read_text(encoding="utf-8"))["brief"] == "Angle : le sandwich"
    assert "sandwich" not in run_dir.name, "the folder is named from the topic only"
    gen: RecordingScriptGen = pipe._script_gen  # type: ignore[assignment]
    pipe.resume(run_dir, force={"script": set()}, until="script")
    assert gen.briefs == ["Angle : le sandwich", "Angle : le sandwich"]


def test_an_old_manifest_without_brief_loads(tmp_path: Path) -> None:
    (tmp_path / rs.MANIFEST).write_text(json.dumps({"topic": "Le roi"}), encoding="utf-8")
    assert rs.RunState.load(tmp_path).brief == ""


def test_a_too_long_brief_is_refused_in_french(pipe: Pipeline) -> None:
    with pytest.raises(ValueError, match="trop long"):
        pipe.generate_assets("Le roi", until="script", brief="x" * (rs.BRIEF_MAX_LENGTH + 1))
    assert not (pipe.settings.output_dir).exists() or not list(pipe.settings.output_dir.iterdir())


def test_status_shows_the_angle(pipe: Pipeline) -> None:
    run_dir = pipe.generate_assets("Le roi", until="script", brief="Angle : le sandwich")
    assert "Angle  : Angle : le sandwich" in pipe.status(run_dir)
    assert pipe.status_data(run_dir)["brief"] == "Angle : le sandwich"
    plain = pipe.generate_assets("Autre sujet", until="script")
    assert "Angle" not in pipe.status(plain)


def test_cli_passes_the_brief() -> None:
    args = build_parser().parse_args(["generate", "Le roi", "--brief", "Angle : x"])
    assert args.brief == "Angle : x"
    assert build_parser().parse_args(["generate", "Le roi"]).brief == ""


def test_api_sends_the_brief_to_the_worker_only_when_given(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, _ = app
    with_brief = http.post("/api/runs", json={"topic": "Le roi", "brief": "  Angle : x  ", "confirmed": True}).json()
    assert with_brief["command"] == ["generate", "Le roi", "--until", "script", "--brief", "Angle : x"]
    ctx.jobs.wait(with_brief["id"], timeout=20)
    for body in ({"topic": "Le roi"}, {"topic": "Le roi", "brief": "  "}):
        job = http.post("/api/runs", json={**body, "confirmed": True}).json()
        assert job["command"] == ["generate", "Le roi", "--until", "script"]
        ctx.jobs.wait(job["id"], timeout=20)


def test_api_refuses_a_too_long_brief(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, _ = app
    response = http.post("/api/runs", json={"topic": "Le roi", "brief": "x" * 1001, "confirmed": True})
    assert response.status_code == 422
    assert "trop long" in response.json()["detail"]
