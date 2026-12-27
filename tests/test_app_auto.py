"""« Tout faire d'une traite » in the app (#528): one confirmation, the state of the chain and « À revoir »."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.auto_view import auto_view, finish_label, list_label
from video_pipeline.app.server import AppContext
from video_pipeline.core import costs
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import load_settings
from video_pipeline.core.run_lock import run_lock
from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport
from video_pipeline.workflow.auto_state import AutoState
from video_pipeline.workflow.validation import StageState

from .test_app_actions import app, wait  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401

SCRIPT: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


@pytest.fixture
def run(tmp_path: Path) -> Path:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(SCRIPT), encoding="utf-8")
    rs.RunState(topic="x").save(tmp_path)
    return tmp_path


def _state(run_dir: Path, **changes: Any) -> None:
    values: dict[str, Any] = {
        "step": "voice",
        "step_label": "Voix",
        "step_number": 4,
        "steps": 10,
        "quote_low": 1.7,
        "quote_high": 3.2,
    }
    AutoState(**(values | changes)).save(run_dir)


def _spend(run_dir: Path, usd: float) -> None:
    entry = {"at": "2026-12-01T10:00:00", "service": "claude", "step": "script", "usd": usd, "source": "tarif"}
    (run_dir / costs.COSTS).write_text(json.dumps(entry) + "\n", encoding="utf-8")


def test_a_video_never_done_in_one_go_says_nothing(run: Path) -> None:
    assert auto_view(run, []) is None and list_label(run) is None
    assert finish_label(run) == "Terminer d'une traite"


def test_while_it_runs_the_step_and_the_cost_are_said(run: Path) -> None:
    _state(run)
    _spend(run, 1.12)
    with run_lock(run, "auto"):
        view = auto_view(run, [])
        assert finish_label(run) is None and list_label(run) is None
    assert view is not None and view.state == "running" and view.title == "Étape 4 sur 10 : Voix"
    assert view.cost == "1,12 $ dépensés sur 1,70 à 3,20 $ prévus" and not view.over_budget


def test_over_the_maximum_says_by_how_much(run: Path) -> None:
    _state(run)
    _spend(run, 3.45)
    view = auto_view(run, [])
    assert view is not None and view.over_budget
    assert view.cost == "3,45 $ dépensés : 0,25 $ de plus que le maximum prévu"


def test_a_chain_stopped_by_hand_or_a_crash_can_be_taken_up_again(run: Path) -> None:
    _state(run)
    view = auto_view(run, [])
    assert view is not None and view.state == "stopped" and view.title == "Arrêtée"
    assert view.message is not None and "Tout ce qui est fait est gardé" in view.message
    assert finish_label(run) == "Reprendre d'une traite"
    assert list_label(run) == "D'une traite : arrêtée"


def test_a_stop_on_a_false_claim_leads_to_the_check_and_says_nothing_was_paid(run: Path) -> None:
    claim = ClaimCheck(scene=0, claim="Une date", verdict="false", explanation="", correction="", source_numbers=[])
    FactCheckReport(script_hash="x", checks=[claim], sources=[]).save(run / rs.FACTCHECK)
    _state(
        run,
        state="stopped",
        step="factcheck",
        step_label="Vérification",
        stop_step="factcheck",
        stop_reason="Le sujet ne tient plus.",
    )
    view = auto_view(run, [])
    assert view is not None and view.stop_stage == "factcheck" and view.claims == ["Scène 1 : « Une date »"]
    assert view.message is not None and "Rien n'a été payé pour la voix ni les images" in view.message
    # Settled by hand since: the old reason is not repeated.
    done = [StageState(stage="factcheck", label="Vérification", status="validated")]
    later = auto_view(run, done)
    assert later is not None and later.stop_stage is None and not later.claims


def test_done_is_to_review_until_the_person_validates_the_video(run: Path) -> None:
    (run / rs.FINAL).write_bytes(b"v")
    state = AutoState(state="done")
    state.add("titles", "Aucun titre.", "titres")
    state.add("factcheck", "Avant : « a » Après : « b »", "fait corrigé", 2)
    state.save(run)
    manifest = rs.RunState.load(run)
    manifest.validations["assemble"] = rs.Validation(fingerprint="f", auto=True)
    manifest.save(run)
    view = auto_view(run, [])
    assert view is not None and view.title == "Vidéo non relue" and list_label(run) == "Non relue"
    assert [(line.stage, line.where) for line in view.review] == [
        ("publish", "Titres"),
        ("factcheck", "Scène 3 · Vérification"),
    ]
    manifest.validations["assemble"] = rs.Validation(fingerprint="f")
    manifest.save(run)
    assert auto_view(run, []) is None and list_label(run) is None and finish_label(run) is None


def test_both_entries_ask_once_before_anything_starts(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, _ = app
    plain = http.post("/api/runs", json={"topic": "Le roi"}).json()["plan"]
    refused = http.post("/api/runs", json={"topic": "Le roi", "all_in_one": True})
    assert refused.status_code == 409 and not ctx.jobs.all()
    plan = refused.json()["plan"]
    assert plan["usd_high"] > plain["usd_high"] and plan["usd_low"] < plan["usd_high"]
    assert plan["notes"][1:3] == ["Aucun clip animé. Rien n'est publié.", "Gardez le Mac ouvert et branché."]
    job = http.post("/api/runs", json={"topic": "Le roi", "all_in_one": True, "confirmed": True}).json()
    assert job["command"][:3] == ["generate", "Le roi", "--auto"] and "--until" not in job["command"]
    wait(ctx, job["id"])

    folder = load_settings().output_dir / "20261201_100000_x"
    folder.mkdir(parents=True)
    (folder / rs.SCRIPT).write_text(json.dumps(SCRIPT), encoding="utf-8")
    rs.RunState(topic="x").save(folder)
    before = len(ctx.jobs.all())
    asked = http.post(f"/api/runs/{folder.name}/auto", json={})
    assert asked.status_code == 409 and len(ctx.jobs.all()) == before
    assert http.get(f"/api/runs/{folder.name}").json()["finish_label"] == "Terminer d'une traite"
    started = http.post(f"/api/runs/{folder.name}/auto", json={"confirmed": True}).json()
    assert started["command"] == ["auto", str(folder)]
    wait(ctx, started["id"])
