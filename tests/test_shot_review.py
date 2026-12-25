"""Stronger images (#434): shared rules, drawings kept up to date, review, accept and go back. No network."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings, resource_path
from video_pipeline.core.hashing import sha256_file
from video_pipeline.core.prompt_files import load_system_prompt
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.layers import prompts
from video_pipeline.engines.images.layers.generator import LayerEntry, LayerGenerator, LayersIndex
from video_pipeline.engines.images.shot_review import ShotReview, ShotReviewer, exclusions
from video_pipeline.workflow import estimates
from video_pipeline.workflow.validation import stage_states, validate_stage

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401

PROMPTS = ("script_system.txt", "plan_system.txt", "shot_review_system.txt")

GROUP = {"subject": "group", "action": "reacts", "framing": "wide", "decor": "a study"}
OBJECT = {"subject": "object", "action": "manipulates", "framing": "close_up", "decor": "a study", "object": "a prism"}


def script_data() -> dict[str, Any]:
    def scene(i: int, beat: str) -> dict[str, Any]:
        return {
            "text": f"Phrase numéro {i}.",
            "beat": beat,
            "shot": {
                "frame": f"Wide shot: scholars look at a table {i}",
                "motion": "",
                "characters": ["sage"],
                "camera": "static",
                "light": "day",
            },
            "claims": [],
            "staging": GROUP,
        }

    return {
        "title": "T",
        "hook": "Phrase",
        "description": "D",
        "hashtags": [],
        "setting": "1666",
        "palette": "warm",
        "cast": [{"id": "sage", "name": "Sage", "look": "an old scholar", "real_person": False}],
        "scenes": [scene(0, "hook"), scene(1, "stakes"), scene(2, "stakes"), scene(3, "payoff")],
    }


def verdict(i: int, strong: bool = False, **changes: Any) -> dict[str, Any]:
    shot = {
        "frame": f"Close-up: a prism bursts out of a tilted crate, straw flying, scene {i}",
        "motion": "the prism flies out of the crate and light scatters across the whole wall",
        "characters": [],
        "camera": "slow_push_in",
        "light": "day",
    }
    base = {"index": i, "idea": "idée", "verdict": "forte" if strong else "faible", "reason": "rien ne se passe"}
    if strong:
        return base | {"before_fr": "", "after_fr": "", "shot": None, "staging": None}
    return base | {"before_fr": "avant", "after_fr": f"après {i}", "shot": shot, "staging": OBJECT} | changes


class FakeLLM:
    def __init__(self, *answers: list[dict[str, Any]]) -> None:
        self.answers, self.calls = list(answers), []

    def parse(self, system: str, user: str, schema: Any, **kwargs: Any) -> Any:
        self.calls.append((system, user, kwargs))
        return schema.model_validate({"scenes": self.answers.pop(0)})


def make_run(output: Path) -> Path:
    run = output / "20261224_010000_images"
    run.mkdir(parents=True)
    (run / rs.SCRIPT).write_text(json.dumps(script_data(), ensure_ascii=False), encoding="utf-8")
    rs.RunState(topic="x").save(run)
    return run


def test_the_three_prompts_share_the_rules_and_hold_no_judged_example() -> None:
    rules = resource_path("prompts/image_rules.txt").read_text(encoding="utf-8")
    first = "Test sans le son"
    for name in PROMPTS:
        sent = load_system_prompt(name)
        assert first in sent and "{image_rules}" not in sent and "R26" not in sent
        for judged in ("prisme", "Newton", "trois savants", "lumière blanche", "verre teinté", "mains dans les poches"):
            assert judged.lower() not in sent.lower(), (name, judged)
    assert "photo figée" not in load_system_prompt("script_system.txt")
    assert first in rules
    assert "calm" not in prompts.MOVABLE_RULE and "apart from the moving elements" in prompts.MOVABLE_RULE


def test_a_drawing_made_with_the_former_prompt_stays_up_to_date(tmp_path: Path) -> None:
    generator = LayerGenerator(Settings())
    data = script_data()
    visuals = tmp_path / "visuals"
    (visuals / "cast").mkdir(parents=True)
    (visuals / "cast" / "sage.png").write_bytes(b"sage")
    specs, _, _ = generator.specs(data, None, visuals)
    index = LayersIndex()
    layers = visuals / "layers"
    layers.mkdir()
    changed = 0
    for spec in specs:
        (layers / spec.file).write_bytes(b"drawn")
        key = generator._key(spec, visuals, layers, index, spec.former[-1] if spec.former else None)
        assert key is not None
        changed += key != generator._key(spec, visuals, layers, index)
        index.layers[spec.id] = LayerEntry(
            key=key, kind=spec.kind, file=spec.file, sha256=sha256_file(layers / spec.file)
        )
    assert changed  # the request did change, and yet nothing is to be drawn again
    (layers / "index.json").write_text(index.model_dump_json(), encoding="utf-8")
    assert generator.plan(data, visuals).new == []


def test_review_keeps_strong_images_refuses_broken_plans_and_asks_again_once(tmp_path: Path) -> None:
    run = make_run(tmp_path)
    broken = verdict(
        1,
        shot={
            "frame": "a sign reading OPEN",
            "motion": "x",
            "characters": ["nobody"],
            "camera": "static",
            "light": "day",
        },
    )
    llm = FakeLLM([verdict(0), broken, verdict(2, strong=True), verdict(3)], [broken])
    result = ShotReviewer(Settings(), llm).review(run, Script.model_validate(script_data()))  # type: ignore[arg-type]
    assert len(llm.calls) == 2 and llm.calls[0][2]["max_tokens"] >= 9_000
    first, second, third, _ = result.scenes
    assert first.shot and first.staging == OBJECT and first.shot["characters"] == []
    assert second.shot is None and "nobody" in second.refused and "texte lisible" in second.refused
    assert third.strong and third.shot is None
    assert ShotReview.load(run) == result
    assert (run / rs.SCRIPT).read_text("utf-8") == json.dumps(script_data(), ensure_ascii=False)


def test_the_pictures_of_the_person_are_left_alone(tmp_path: Path) -> None:
    run = make_run(tmp_path)
    data = script_data()
    data["scenes"][0]["image_prompt"] = "mine"
    (run / "clips").mkdir()
    (run / "clips" / "scene_01.mp4").write_bytes(b"clip")
    (run / "visuals").mkdir()
    (run / "visuals" / "scene_02.jpg").write_bytes(b"dropped")
    data["scenes"][2].pop("staging")
    found = exclusions(run, Script.model_validate(data))
    assert set(found) == {0, 1, 2}


def test_accept_keep_go_back_and_outdated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    run = make_run(workdir / "output")
    validate_stage(run, Settings(), "script")
    base = f"/api/runs/{run.name}/shots"

    view: Any = http.get(base).json()
    assert view["total"] == 4 and view["scenes"] == [] and view["usd_high"] > 0
    refused = http.post(f"{base}/review", json={})
    assert refused.status_code == 409 and refused.json()["plan"]["paid"]

    llm = FakeLLM([verdict(0), verdict(1), verdict(2), verdict(3)])
    ShotReviewer(Settings(), llm).review(run, Script.model_validate(script_data()))  # type: ignore[arg-type]
    assert http.post(f"{base}/2/keep", json={}).json()["scenes"][2]["status"] == "kept"

    view = http.post(f"{base}/accept", json={"scenes": [0]}).json()
    assert view["scenes"][0]["revertible"] and view["scenes"][1]["ready"]
    saved = json.loads((run / rs.SCRIPT).read_text("utf-8"))["scenes"][0]
    assert saved["staging"] == OBJECT and saved["shot"]["characters"] == []
    assert saved["text"] == "Phrase numéro 0."
    assert (run / "script.original.json").exists()
    assert {s.stage: s.status for s in stage_states(run, Settings())}["script"] == "validated"

    # A text changed since the proposal: it can no longer be accepted.
    script = json.loads((run / rs.SCRIPT).read_text("utf-8"))
    script["scenes"][1]["text"] = "Autre phrase."
    (run / rs.SCRIPT).write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    assert http.get(base).json()["scenes"][1]["outdated"]
    assert http.post(f"{base}/accept", json={"scenes": [1]}).status_code == 409

    view = http.post(f"{base}/accept", json={}).json()  # all that still can be: the fourth
    assert [c["status"] for c in view["scenes"]] == ["accepted", "pending", "kept", "accepted"]

    view = http.post(f"{base}/0/revert", json={}).json()
    assert view["scenes"][0]["ready"]
    back = json.loads((run / rs.SCRIPT).read_text("utf-8"))["scenes"][0]
    assert back["staging"] == GROUP and back["shot"]["characters"] == ["sage"]


def test_the_cost_is_estimated() -> None:
    estimate = estimates.estimate_shot_review(Settings(), 18)
    assert 0.03 < estimate.usd_low < estimate.usd_high < 0.4
    print(estimate.usd_low, estimate.usd_high)


def test_the_eval_script_builds_a_valid_script_and_its_cases_stay_out_of_the_prompts() -> None:
    from scripts.eval_images import CASES, judged_script

    assert len(judged_script().scenes) == len(CASES)
    sent = " ".join(load_system_prompt(name) for name in PROMPTS)
    for case in CASES:
        assert not any(text in sent for text in case)
