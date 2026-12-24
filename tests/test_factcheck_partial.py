"""Fact-check of the changed scenes only, and the correction of a contested scene from the app (ticket #74).

No network: Claude is replaced by a fake that records what it was asked.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.run_lock import run_lock
from video_pipeline.engines.factcheck.fact_checker import (
    ClaimCheck,
    FactChecker,
    FactCheckReport,
    FactCheckResult,
    changed_scenes,
    script_hash,
)
from video_pipeline.workflow import editing
from video_pipeline.workflow.planning import plan_run
from video_pipeline.workflow.validation import revalidate_after_edit, stage_states

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run


def _script(*texts: str) -> dict[str, Any]:
    return {"scenes": [{"text": text, "claims": [f"{text} (claim)"]} for text in texts]}


class FakeLLM:
    """Answers every claim it is sent: confirmed, with one source named after the call."""

    def __init__(self, verdicts: dict[int, str] | None = None) -> None:
        self.verdicts = verdicts or {}
        self.asked: list[str] = []

    def research(self, system: str, user: str, **kwargs: Any) -> tuple[str, list[dict[str, str]]]:
        self.asked.append(user)
        n = len(self.asked)
        # A source shared by every call (same URL) and one that is new each time.
        return "research", [
            {"title": "Commune", "url": "https://example.org/commune"},
            {"title": f"Nouvelle {n}", "url": f"https://example.org/{n}"},
        ]

    def parse(self, system: str, user: str, schema: type[BaseModel], **kwargs: Any) -> Any:
        import re

        scenes = [int(n) for n in re.findall(r"^Scène (\d+) ", user.split("Recherche")[0], re.M)]
        return FactCheckResult(
            checks=[
                ClaimCheck(
                    scene=i,
                    claim=f"claim {i}",
                    verdict=self.verdicts.get(i, "confirmed"),  # type: ignore[arg-type]
                    explanation="",
                    correction="",
                    source_numbers=[1, 2],
                )
                for i in scenes
            ]
        )


def _checker(llm: FakeLLM) -> FactChecker:
    return FactChecker(Settings(), llm=llm)  # type: ignore[arg-type]


def test_first_check_records_a_hash_per_scene() -> None:
    script = _script("Un.", "Deux.", "Trois.")
    report = _checker(FakeLLM()).check(script)
    assert sorted(report.scene_hashes) == [0, 1, 2]
    assert changed_scenes(script, report) == []


def test_only_changed_scenes_are_sent_with_their_original_number() -> None:
    script = _script("Un.", "Deux.", "Trois.", "Quatre.", "Cinq.")
    llm = FakeLLM(verdicts={1: "false"})
    first = _checker(llm).check(script)
    llm.asked.clear()

    edited = json.loads(json.dumps(script))
    edited["scenes"][3]["text"] = "Quatre, corrigée."
    edited["scenes"][3]["claims"] = ["Quatre est corrigée"]
    assert changed_scenes(edited, first) == [3]

    report = _checker(llm).check(edited, previous=first)
    assert len(llm.asked) == 1
    assert "Scène 3 " in llm.asked[0] and "Quatre est corrigée" in llm.asked[0]
    for other in ("Scène 0 ", "Scène 1 ", "Scène 2 ", "Scène 4 "):
        assert other not in llm.asked[0]
    # The verdicts of the other scenes are kept as they were, in scene order.
    assert [c.scene for c in report.checks] == [0, 1, 2, 3, 4]
    assert [c.verdict for c in report.checks if c.scene == 1] == ["false"]
    assert report.script_hash == script_hash(edited)
    assert changed_scenes(edited, report) == []


def test_sources_are_merged_deduplicated_and_renumbered() -> None:
    script = _script("Un.", "Deux.")
    llm = FakeLLM()
    first = _checker(llm).check(script)
    assert [s["url"] for s in first.sources] == ["https://example.org/commune", "https://example.org/1"]

    edited = json.loads(json.dumps(script))
    edited["scenes"][1]["claims"] = ["Autre"]
    report = _checker(llm).check(edited, previous=first)
    urls = [s["url"] for s in report.sources]
    assert urls == ["https://example.org/commune", "https://example.org/1", "https://example.org/2"]
    by_scene = {c.scene: c for c in report.checks}
    assert by_scene[0].source_numbers == [1, 2]
    assert by_scene[1].source_numbers == [1, 3], "the shared source keeps one number, the new one is appended"


def test_a_new_check_withdraws_the_acceptance() -> None:
    script = _script("Un.", "Deux.")
    llm = FakeLLM(verdicts={0: "false"})
    first = _checker(llm).check(script)
    first.accepted_by_user = True
    edited = json.loads(json.dumps(script))
    edited["scenes"][1]["text"] = "Deux autrement."
    assert _checker(llm).check(edited, previous=first).accepted_by_user is False


def test_nothing_changed_means_no_call_and_a_removed_scene_is_dropped() -> None:
    script = _script("Un.", "Deux.", "Trois.")
    llm = FakeLLM()
    first = _checker(llm).check(script)
    llm.asked.clear()
    assert _checker(llm).check(script, previous=first) == first

    shorter = {"scenes": script["scenes"][:2]}
    report = _checker(llm).check(shorter, previous=first)
    assert llm.asked == [], "no scene to check again: no call, so nothing to pay"
    assert [c.scene for c in report.checks] == [0, 1]
    assert report.script_hash == script_hash(shorter)


def test_a_report_without_scene_hashes_is_checked_again_entirely() -> None:
    script = _script("Un.", "Deux.")
    old = FactCheckReport(script_hash="old", checks=[], sources=[])
    llm = FakeLLM()
    report = _checker(llm).check(script, previous=old)
    assert "Scène 0 " in llm.asked[0] and "Scène 1 " in llm.asked[0]
    assert sorted(report.scene_hashes) == [0, 1]


def test_scene_claims_are_checked_by_the_patch() -> None:
    assert editing.check_claims([" a ", "b"]) == ["a", "b"]
    assert editing.check_claims([]) == []
    with pytest.raises(ValueError, match="5 affirmations au plus"):
        editing.check_claims(["x"] * 6)
    with pytest.raises(ValueError, match="ne peut pas être vide"):
        editing.check_claims(["x", "  "])
    with pytest.raises(ValueError, match="plus de 300 caractères"):
        editing.check_claims(["x" * 301])
    raw = _script("Un.")
    patched = editing.apply_patch(raw, editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, claims=["Nouvelle"])]))
    assert patched["scenes"][0]["claims"] == ["Nouvelle"] and raw["scenes"][0]["claims"] == ["Un. (claim)"]
    same = editing.apply_patch(raw, editing.ScriptPatch(scenes=[editing.ScenePatch(index=0, text="Autre.")]))
    assert same["scenes"][0]["claims"] == ["Un. (claim)"], "None means unchanged"


# ------------------------------------------------------------------ app


def _contested_run(http: TestClient, workdir: Path, verdict: str = "false") -> Path:
    """A run whose report was made on its script: scene 0 contested, scene 1 confirmed."""
    assert http.put("/api/settings", json={"values": {"factcheck": {"enabled": True}}}).status_code == 200
    run = full_run(workdir / "output")
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    checks = [
        ClaimCheck(scene=0, claim="c0", verdict=verdict, explanation="e", correction="Mieux", source_numbers=[1]),  # type: ignore[arg-type]
        ClaimCheck(scene=1, claim="c1", verdict="confirmed", explanation="", correction="", source_numbers=[1]),
    ]
    from video_pipeline.engines.factcheck.fact_checker import scene_hashes

    FactCheckReport(
        script_hash=script_hash(raw),
        checks=checks,
        sources=[{"title": "S", "url": "https://example.org/s"}],
        scene_hashes=scene_hashes(raw),
    ).save(run / rs.FACTCHECK)
    return run


def _validate(http: TestClient, run: Path, *stages: str) -> None:
    for stage in stages:
        response = http.post(f"/api/runs/{run.name}/stages/{stage}/validate", json={"accept_factcheck": True})
        assert response.status_code == 200, response.text


def _fix(http: TestClient, run: Path, index: int, text: str, claims: list[str]) -> Any:
    return http.put(f"/api/runs/{run.name}/scenes/{index}/factcheck-fix", json={"text": text, "claims": claims})


def test_fix_saves_the_scene_and_keeps_the_script_validated(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = _contested_run(http, workdir)
    _validate(http, run, "script", "factcheck")
    before = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))

    response = _fix(http, run, 0, "Le roi mange un sandwich.", ["Le roi a mangé un sandwich"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["warnings"] == []

    saved = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert saved["scenes"][0]["text"] == "Le roi mange un sandwich."
    assert saved["scenes"][0]["claims"] == ["Le roi a mangé un sandwich"]
    assert saved["scenes"][1] == before["scenes"][1]
    original = json.loads((run / editing.ORIGINAL_SCRIPT).read_text(encoding="utf-8"))
    assert original == before, "the generated script is kept for « revenir au texte d'origine »"

    states = {s["stage"]: s for s in body["stages"]}
    assert states["script"]["status"] == "validated", "no need to validate the script again"
    assert states["factcheck"]["status"] == "stale"
    assert states["factcheck"]["stale_reason"] == "scène 1 modifiée : à revérifier"

    detail = http.get(f"/api/runs/{run.name}").json()["factcheck"]
    assert detail["changed_scenes"] == [0] and detail["editable_scenes"] == [0]


def test_fix_does_not_validate_a_script_that_was_not_validated(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = _contested_run(http, workdir)
    assert _fix(http, run, 0, "Texte.", ["Affirmation"]).status_code == 200
    assert rs.RunState.load(run).validations == {}


def test_fix_is_refused_on_a_scene_without_contested_claim(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = _contested_run(http, workdir)
    before = (run / rs.SCRIPT).read_text(encoding="utf-8")
    response = _fix(http, run, 1, "Autre texte.", ["x"])
    assert response.status_code == 422
    assert "aucune affirmation fausse" in response.json()["detail"]
    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == before
    assert not (run / editing.ORIGINAL_SCRIPT).exists()


def test_fix_validates_the_claims(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = _contested_run(http, workdir)
    assert _fix(http, run, 0, "Texte.", ["a", " "]).status_code == 422
    assert _fix(http, run, 0, "Texte.", ["x"] * 6).status_code == 422
    assert _fix(http, run, 0, "  ", ["x"]).status_code == 422


def test_fix_warns_when_only_the_text_changes(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = _contested_run(http, workdir)
    claims = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"][0].get("claims") or []
    response = _fix(http, run, 0, "Un texte tout autre.", claims)
    assert response.status_code == 200
    assert response.json()["warnings"] == [
        "Le texte a changé mais pas les affirmations : la vérification portera sur les anciennes affirmations."
    ]


def test_fix_respects_the_run_lock(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    import threading

    http, _, workdir = app
    run = _contested_run(http, workdir)
    held, release = threading.Event(), threading.Event()

    def hold() -> None:
        with run_lock(run, "other"):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert held.wait(5)
        assert _fix(http, run, 0, "Texte.", ["x"]).status_code == 409
    finally:
        release.set()
        thread.join()


def test_recheck_after_a_fix_is_not_refused_and_is_confirmed(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = _contested_run(http, workdir)
    _validate(http, run, "script", "factcheck")
    assert _fix(http, run, 0, "Le roi mange.", ["Le roi mange"]).status_code == 200
    unconfirmed = http.post(f"/api/runs/{run.name}/stages/factcheck/run", json={})
    assert unconfirmed.status_code == 409, "a paid check always asks for confirmation first"
    plan = unconfirmed.json()["plan"]
    assert plan["paid"] is True and plan["items"][0]["count"] == 1


def test_the_estimate_follows_the_number_of_scenes_to_check(tmp_path: Path) -> None:
    from video_pipeline.engines.factcheck.fact_checker import scene_hashes

    settings = Settings()
    run = tmp_path / "run"
    run.mkdir()
    raw = _script("Un.", "Deux.", "Trois.", "Quatre.")
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    rs.RunState(topic="t").save(run)
    report = FactChecker(settings, llm=FakeLLM()).check(raw)  # type: ignore[arg-type]
    report.save(run / rs.FACTCHECK)
    item = lambda: next(i for i in plan_run(run, settings, "resume").items if i.step == "factcheck")  # noqa: E731

    raw2 = json.loads(json.dumps(raw))
    (run / rs.SCRIPT).write_text(json.dumps(raw2), encoding="utf-8")
    assert not [i for i in plan_run(run, settings, "resume").items if i.step == "factcheck"], "nothing changed: free"

    raw2["scenes"][2]["text"] = "Changée."
    (run / rs.SCRIPT).write_text(json.dumps(raw2), encoding="utf-8")
    one = item()
    raw2["scenes"][0]["text"] = "Changée aussi."
    raw2["scenes"][1]["text"] = "Et celle-ci."
    raw2["scenes"][3]["text"] = "Et la dernière."
    (run / rs.SCRIPT).write_text(json.dumps(raw2), encoding="utf-8")
    all_four = item()
    assert one.count == 1 and all_four.count == 4
    assert one.usd_high == pytest.approx(all_four.usd_high / 4, rel=0.05)
    assert scene_hashes(raw2)  # sanity


def test_revalidate_after_edit_only_touches_a_validated_stage(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = _contested_run(http, workdir)
    settings = Settings()
    revalidate_after_edit(run, settings, "script")
    assert rs.RunState.load(run).validations == {}
    _validate(http, run, "script")
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["title"] = "Un autre titre"
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    assert {s.stage: s.status for s in stage_states(run, settings)}["script"] == "stale"
    revalidate_after_edit(run, settings, "script")
    assert {s.stage: s.status for s in stage_states(run, settings)}["script"] == "validated"


def test_the_fact_check_announces_its_search_then_its_report() -> None:
    from video_pipeline.core import events

    class Llm:
        def research(self, *_: Any, **__: Any) -> tuple[str, list[dict[str, str]]]:
            return "recherche", []

        def parse(self, system: str, user: str, schema: type[BaseModel], **_: Any) -> Any:
            return FactCheckResult(checks=[])

    seen: list[str] = []
    with events.listening(lambda e: seen.append(str(e["phase"])) if "phase" in e else None):
        FactChecker(Settings(), llm=Llm())._ask(_script("Un fait."), [0])  # type: ignore[arg-type]
    assert seen == ["search", "report"]
