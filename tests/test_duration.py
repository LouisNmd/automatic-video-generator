"""A duration per video (ticket #81): the settings' default, a video's own one, the scene count that follows it."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.cli import build_parser
from video_pipeline.app.run_detail import build_detail
from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import (
    Settings,
    check_duration,
    parse_duration,
    round_duration,
    scene_count_for,
    with_duration,
)
from video_pipeline.core.script_models import DurationFit, Script
from video_pipeline.core.script_rules import validate_script
from video_pipeline.engines.script.script_generator import ScriptGenerator
from video_pipeline.engines.themes.theme_suggester import ThemeSuggester
from video_pipeline.workflow import editing
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.planning import plan_run

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run
from .test_script_review import Review as _Review  # noqa: F401
from .test_script_review import _generated

EXAMPLE = _generated()


def _script(**changes: Any) -> Script:
    data = copy.deepcopy(EXAMPLE)
    data.update(changes)
    return Script.model_validate(data)


def _words(script: dict[str, Any], total: int) -> Script:
    """The example, with exactly ``total`` spoken words spread over its scenes (a fixed number of scenes)."""
    data = copy.deepcopy(script)
    count = len(data["scenes"])
    base, extra = divmod(total, count)
    for i, scene in enumerate(data["scenes"]):
        scene["text"] = " ".join(["mot"] * (base + (1 if i < extra else 0)))
    return Script.model_validate(data)


# ------------------------------------------------------------------ effective duration


def test_effective_duration_is_the_settings_unless_the_run_has_its_own() -> None:
    settings = Settings()
    assert rs.effective_duration(None, settings) == (35, 50)
    assert rs.effective_duration(rs.RunState(topic="t"), settings) == (35, 50)
    assert rs.effective_duration(rs.RunState(topic="t", target_duration=(50, 70)), settings) == (50, 70)


def test_an_old_manifest_loads_without_the_field(tmp_path: Path) -> None:
    (tmp_path / rs.MANIFEST).write_text(json.dumps({"topic": "t"}), encoding="utf-8")
    assert rs.RunState.load(tmp_path).target_duration is None


def test_the_run_duration_round_trips_in_the_manifest(tmp_path: Path) -> None:
    rs.RunState(topic="t", target_duration=(50, 70)).save(tmp_path)
    assert rs.RunState.load(tmp_path).target_duration == (50, 70)


def test_scene_count_follows_the_duration_only_for_a_run_with_its_own() -> None:
    assert scene_count_for((35, 50)) == [9, 17]
    assert scene_count_for((60, 80)) == [15, 27]
    settings = Settings()
    assert rs.run_settings(rs.RunState(topic="t"), settings).project.scene_count == [10, 16]
    own = rs.run_settings(rs.RunState(topic="t", target_duration=(60, 80)), settings)
    assert own.project.scene_count == [15, 27] and own.project.target_duration_seconds == [60, 80]
    assert settings.project.scene_count == [10, 16], "the settings themselves are never changed"


@pytest.mark.parametrize("low, high", [(15, 30), (30, 95), (20, 70), (50, 40)])
def test_durations_outside_the_bounds_are_refused_in_french(low: int, high: int) -> None:
    with pytest.raises(ValueError, match="Durée visée"):
        check_duration(low, high)


def test_allowed_durations() -> None:
    assert check_duration(20, 60) == (20, 60)
    assert parse_duration("50-70") == (50, 70)
    with pytest.raises(ValueError, match="illisible"):
        parse_duration("beaucoup")


def test_a_suggested_duration_is_rounded_to_five_seconds_inside_the_bounds() -> None:
    assert round_duration((68, 82)) == (70, 80)
    assert round_duration((10, 14)) == (20, 20 + 5)
    assert round_duration((60, 120))[1] <= 90


# ------------------------------------------------------------------ validation


def test_validate_script_uses_the_duration_of_the_video() -> None:
    long = _words(EXAMPLE, 287)  # the « chien brun » case: ~100 s
    settings = Settings()
    assert any("mots au total" in p for p in validate_script(long, settings, require_motion=True))
    own = validate_script(long, settings, require_motion=True, duration=(90, 100))
    assert not any("mots au total" in p for p in own)
    assert validate_script(long, with_duration(settings, (90, 100)), require_motion=True) == own


def test_a_287_word_script_for_35_50_s_is_refused_and_flagged_strongly() -> None:
    long = _words(EXAMPLE, 287)
    check = editing.check_script(long.model_dump(), Settings())
    assert check.valid and check.duration_off == "too_long"
    short = _words(EXAMPLE, 40)
    assert editing.check_script(short.model_dump(), Settings()).duration_off == "too_short"
    right = _words(EXAMPLE, 130)
    assert editing.check_script(right.model_dump(), Settings()).duration_off is None


def test_fit_comes_first_in_the_schema_given_to_claude() -> None:
    fields = list(Script.model_json_schema()["properties"])
    assert fields.index("fit") == 0
    assert fields.index("fit") < fields.index("essentials") < fields.index("scenes")
    assert DurationFit.model_json_schema()["properties"]["verdict"]["enum"] == ["ok", "too_long", "too_short"]


# ------------------------------------------------------------------ generation


class Recorder:
    def __init__(self, script: Script) -> None:
        self.script = script
        self.prompts: list[str] = []

    def parse(self, system: str, user: Any, schema: type, **_: Any) -> Any:
        if schema is Script:
            self.prompts.append(str(user))
            return self.script
        from video_pipeline.engines.script.script_review import Review

        return Review(summary="Clair.", issues=[], clear=True)


def test_the_user_prompt_carries_the_duration_and_the_scene_count_of_the_video(tmp_path: Path) -> None:
    script = _words(_generated_with_scenes(20), 200)
    llm = Recorder(script)
    ScriptGenerator(Settings(), llm=llm, attempts=1).generate(  # type: ignore[arg-type]
        "Sujet", tmp_path / "script.json", duration=(60, 80)
    )
    prompt = llm.prompts[0]
    assert "de 60 à 80 secondes" in prompt and "15 à 27 scènes" in prompt


def test_without_a_duration_the_settings_are_used(tmp_path: Path) -> None:
    llm = Recorder(_words(EXAMPLE, 130))
    ScriptGenerator(Settings(), llm=llm, attempts=1).generate("Sujet", tmp_path / "script.json")  # type: ignore[arg-type]
    assert "de 35 à 50 secondes" in llm.prompts[0] and "10 à 16 scènes" in llm.prompts[0]


def _generated_with_scenes(count: int) -> dict[str, Any]:
    data = copy.deepcopy(EXAMPLE)
    scenes = data["scenes"]
    while len(scenes) < count:
        scenes.append(copy.deepcopy(scenes[-2]))
    data["scenes"] = scenes[:count]
    return data


def test_the_script_keeps_its_judgement(tmp_path: Path) -> None:
    fit = {"needed_seconds": [70, 80], "verdict": "too_long", "reason": "Trois affaires s'enchaînent."}
    data = ScriptGenerator(Settings(), llm=Recorder(_script(fit=fit)), attempts=1).generate(  # type: ignore[arg-type]
        "Sujet", tmp_path / "script.json"
    )
    assert data["fit"]["verdict"] == "too_long" and next(iter(data)) == "fit"


# ------------------------------------------------------------------ theme suggestions


def test_the_suggester_asks_for_an_estimate_and_knows_the_duration() -> None:
    from video_pipeline.engines.themes.theme_suggester import Theme

    assert "estimated_seconds" in Theme.model_json_schema()["properties"]
    prompt = ThemeSuggester(Settings(), llm=Recorder(_script()))._user_prompt(5, None)  # type: ignore[arg-type]
    assert "35 à 50" in prompt


# ------------------------------------------------------------------ CLI and pipeline


def test_the_cli_reads_and_checks_duration() -> None:
    parser = build_parser()
    assert parser.parse_args(["generate", "Sujet", "--duration", "50-70"]).duration == (50, 70)
    assert parser.parse_args(["regenerate", "run", "script", "--duration", "60-80"]).duration == (60, 80)
    assert parser.parse_args(["generate", "Sujet"]).duration is None
    with pytest.raises(SystemExit):
        parser.parse_args(["generate", "Sujet", "--duration", "15-30"])


def test_a_new_duration_needs_a_rewritten_script(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    rs.RunState(topic="t").save(run)
    with pytest.raises(ValueError, match="script"):
        Pipeline(Settings()).resume(run, duration=(50, 70))


def test_regenerate_script_with_a_duration_stores_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = tmp_path / "run"
    run.mkdir()
    rs.RunState(topic="t").save(run)
    pipeline = Pipeline(Settings())
    seen: list[Any] = []
    monkeypatch.setattr(Pipeline, "_resume", lambda self, *a, **k: seen.append(rs.RunState.load(run).target_duration))
    pipeline.resume(run, force={"script": None}, duration=(50, 70))
    assert seen == [(50, 70)] and rs.RunState.load(run).target_duration == (50, 70)


# ------------------------------------------------------------------ API


def test_new_video_duration_is_validated_and_passed_to_the_worker(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, _ = app
    bad = http.post("/api/runs", json={"topic": "Sujet", "duration": [15, 30], "confirmed": True})
    assert bad.status_code == 422 and "Durée visée" in bad.json()["detail"]
    usual = http.post("/api/runs", json={"topic": "Sujet", "duration": [35, 50], "confirmed": True})
    assert "--duration" not in usual.json()["command"]
    ctx.jobs.wait(usual.json()["id"], timeout=20)
    own = http.post("/api/runs", json={"topic": "Sujet bis", "duration": [50, 70], "confirmed": True})
    assert own.json()["command"][-2:] == ["--duration", "50-70"]
    ctx.jobs.wait(own.json()["id"], timeout=20)


def test_run_detail_exposes_the_duration_and_the_judgement(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    state = rs.RunState.load(run)
    state.target_duration = (60, 80)
    state.save(run)
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    script["fit"] = {"needed_seconds": [68, 82], "verdict": "too_long", "reason": "Trop riche."}
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["target_duration"] == [60, 80] and detail["own_duration"] is True
    assert detail["fit"]["suggested"] == [70, 80] and detail["fit"]["verdict"] == "too_long"
    assert build_detail(run, Settings()).fit is not None


def test_run_detail_without_own_duration_uses_the_settings(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["target_duration"] == [35, 50] and detail["own_duration"] is False and detail["fit"] is None


def test_rewrite_for_a_duration_shows_the_plan_then_runs_the_command(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    body = {"action": "regenerate", "step": "script", "duration": [70, 80]}
    first = http.post(f"/api/runs/{run.name}/jobs", json=body)
    assert first.status_code == 409
    notes = " ".join(first.json()["plan"]["notes"])
    assert "Durée 70-80 s" in notes and "scènes" in notes and "clips" in notes
    started = http.post(f"/api/runs/{run.name}/jobs", json={**body, "confirmed": True})
    assert started.status_code == 200, started.text
    command = started.json()["command"]
    assert command[:3] == ["regenerate", str(run), "script"] and command[-2:] == ["--duration", "70-80"]
    ctx.jobs.wait(started.json()["id"], timeout=20)


def test_a_duration_only_applies_to_a_new_script(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    response = http.post(
        f"/api/runs/{run.name}/jobs",
        json={"action": "regenerate", "step": "voice", "duration": [50, 70], "confirmed": True},
    )
    assert response.status_code == 422
    bad = http.post(f"/api/runs/{run.name}/jobs", json={"action": "regenerate", "step": "script", "duration": [10, 20]})
    assert bad.status_code == 422 and "Durée visée" in bad.json()["detail"]


def test_the_plan_of_a_longer_video_costs_more_images(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    rs.RunState(topic="t").save(run)
    (run / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    short = plan_run(run, Settings(), "regenerate", "script", duration=(30, 40))
    long = plan_run(run, Settings(), "regenerate", "script", duration=(70, 90))
    assert long.usd_high > short.usd_high
