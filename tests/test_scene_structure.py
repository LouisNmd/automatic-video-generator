"""Adding, removing and moving scenes before any image exists (#300). No network."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.engines.factcheck.fact_checker import (
    ClaimCheck,
    FactCheckReport,
    changed_scenes,
    scene_hashes,
    script_hash,
)
from video_pipeline.engines.script.scene_structure import (
    delete_scene,
    insert_scene,
    move_factcheck,
    move_scene,
    scene_edit_allowed,
)

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run


def _scene(text: str, beat: str) -> dict[str, Any]:
    shot = {"frame": "a king", "motion": "he stands up", "characters": [], "camera": "static", "light": "soft"}
    return {"text": text, "beat": beat, "shot": shot, "claims": [f"{text} claim"]}


def _raw() -> dict[str, Any]:
    beats = ["hook", "context", "stakes", "stakes", "turn", "payoff"]
    return {
        "scenes": [_scene(f"S{i}.", beat) for i, beat in enumerate(beats)],
        "essentials": [{"fact": "A", "scenes": [1, 4]}, {"fact": "B", "scenes": [3]}],
    }


def _report(raw: dict[str, Any]) -> FactCheckReport:
    checks = [
        ClaimCheck(scene=i, claim="c", verdict="confirmed", explanation="", correction="", source_numbers=[])
        for i in range(len(raw["scenes"]))
    ]
    return FactCheckReport(script_hash=script_hash(raw), checks=checks, sources=[], scene_hashes=scene_hashes(raw))


def test_insert_delete_and_move_renumber_essentials_and_verdicts(tmp_path: Path) -> None:
    raw = _raw()
    added, mapping = insert_scene(raw, 2, "context")
    assert [s["text"] for s in added["scenes"]][:4] == ["S0.", "S1.", "", "S2."]
    assert added["essentials"][0]["scenes"] == [1, 5]

    _report(raw).save(tmp_path / rs.FACTCHECK)
    move_factcheck(tmp_path, mapping)
    report = FactCheckReport.load(tmp_path / rs.FACTCHECK)
    assert changed_scenes(added, report) == [2]  # only the new scene would be checked

    removed, mapping, warnings = delete_scene(raw, 3, 3)
    assert len(removed["scenes"]) == 5 and warnings == ["Plus aucune scène ne dit : B"]
    _report(raw).save(tmp_path / rs.FACTCHECK)
    move_factcheck(tmp_path, mapping)
    assert changed_scenes(removed, FactCheckReport.load(tmp_path / rs.FACTCHECK)) == []

    moved, mapping = move_scene(raw, 2, "down")
    _report(raw).save(tmp_path / rs.FACTCHECK)
    move_factcheck(tmp_path, mapping)
    assert [s["text"] for s in moved["scenes"]][2:4] == ["S3.", "S2."]
    assert changed_scenes(moved, FactCheckReport.load(tmp_path / rs.FACTCHECK)) == []


def test_the_order_of_the_story_is_kept() -> None:
    raw = _raw()
    for wrong in (
        lambda: insert_scene(raw, 0, "hook"),
        lambda: insert_scene(raw, 2, "turn"),
        lambda: delete_scene(raw, 0, 3),
        lambda: delete_scene(raw, 1, 3),  # the only « context » scene
        lambda: delete_scene(raw, 2, 6),  # already at the minimum
        lambda: move_scene(raw, 1, "down"),  # another beat
    ):
        try:
            wrong()
        except ValueError:
            continue
        raise AssertionError("refused change accepted")


def _textual_run(output: Path) -> Path:
    """A written and voiced script, without any image yet."""
    run = full_run(output)
    shutil.rmtree(run / "visuals")
    for path in (run / "clips", run / "segments"):
        shutil.rmtree(path, ignore_errors=True)
    (run / rs.FINAL).unlink(missing_ok=True)
    return run


def test_the_app_adds_fills_and_removes_a_scene(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = _textual_run(workdir / "output")
    base = f"/api/runs/{run.name}"
    detail = http.get(base).json()
    assert detail["structure"]["allowed"]
    count = len(detail["scenes"])
    beat = detail["structure"]["beats"][-1][-1]

    added = http.post(f"{base}/script/scenes", json={"index": count, "beat": beat})
    assert added.status_code == 200, added.text
    assert len(http.get(base).json()["scenes"]) == count + 1
    refused = http.post(f"{base}/stages/script/validate", json={})
    assert refused.status_code != 200 and "pas de texte" in refused.text

    empty = http.post(f"{base}/script/scenes/{count}/plan", json={})
    assert empty.status_code == 422
    assert http.put(base + "/script", json={"scenes": [{"index": count, "text": "La fin."}]}).status_code == 200
    priced = http.post(f"{base}/script/scenes/{count}/plan", json={})
    assert priced.status_code == 409 and priced.json()["plan"]["usd_high"] > 0

    shot = {"frame": "Wide shot: an empty throne", "motion": "", "characters": [], "camera": "static", "light": "dusk"}
    assert http.put(f"{base}/script/scenes/{count}/plan", json={"shot": shot}).status_code == 200
    assert json.loads((run / rs.SCRIPT).read_text())["scenes"][count]["shot"]["frame"].startswith("Wide")

    assert http.delete(f"{base}/script/scenes/{count}").status_code == 422
    removed = http.delete(f"{base}/script/scenes/{count}?confirmed=true")
    assert removed.status_code == 422, removed.text  # already at the minimum number of scenes


def test_nothing_moves_once_an_image_exists(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert scene_edit_allowed(run)[0] is False
    detail = http.get(f"/api/runs/{run.name}").json()
    assert not detail["structure"]["allowed"] and "Des images existent déjà" in detail["structure"]["reason"]
    refused = http.post(f"/api/runs/{run.name}/script/scenes", json={"index": 1, "beat": "hook"})
    assert refused.status_code == 409 and "Des images existent déjà" in refused.text
