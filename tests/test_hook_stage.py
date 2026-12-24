"""The « Accroche » stage (#189): choosing, edits one by one, the facts of the changed scenes, runs made before it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Shot, Staging
from video_pipeline.engines.factcheck.fact_checker import (
    ClaimCheck,
    FactCheckReport,
    changed_scenes,
    scene_hashes,
    script_hash,
)
from video_pipeline.engines.hook import choice as hook_store
from video_pipeline.engines.hook.filters import text_digest
from video_pipeline.engines.hook.models import AuthorCheck, Edit, HookEntry, HookResult
from video_pipeline.workflow import hook_choice
from video_pipeline.workflow.validation import stage_states, validate_stage

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
NEW_HOOK = "Il garde la clé."


def _entry(entry_id: int, edits: list[Edit], claim: str = "Une clé existe.", text: str = NEW_HOOK) -> HookEntry:
    shot = Shot(
        frame="Close-up: a man holds a heavy iron key",
        motion="He lifts it.",
        characters=[],
        camera="static",
        light="dawn",
    )
    staging = Staging(subject="character", action="reacts", framing="close_up", decor="a harbour")
    return HookEntry(
        id=entry_id, text=text, family="mysterious_object", form="statement", claim=claim, claim_scene=1,
        shot=shot, staging=staging, edits=edits, status="finalist",
    )  # fmt: skip


def _checks(raw: dict[str, Any], verdicts: dict[int, str] | None = None) -> FactCheckReport:
    verdicts = verdicts or {}
    checks = [
        ClaimCheck(
            scene=i, claim=claim, verdict=verdicts.get(i, "confirmed"), explanation="ok", correction="",
            source_numbers=[],
        )  # type: ignore[arg-type]
        for i, scene in enumerate(raw["scenes"])
        for claim in scene.get("claims", [])
    ]  # fmt: skip
    return FactCheckReport(script_hash=script_hash(raw), checks=checks, sources=[], scene_hashes=scene_hashes(raw))


@pytest.fixture
def run(tmp_path: Path) -> Path:
    return make_run(tmp_path)


def make_run(tmp_path: Path) -> Path:
    raw = json.loads(json.dumps(EXAMPLE))
    for scene in raw["scenes"]:
        scene["claims"] = scene.get("claims") or []
    raw["scenes"][1]["claims"] = ["Une clé existe."]
    raw["scenes"][2]["text"] = "Il part. Personne ne comprend pourquoi."
    (tmp_path / rs.SCRIPT).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    rs.RunState(topic="x").save(tmp_path)
    _checks(raw).save(tmp_path / rs.FACTCHECK)
    edits = [
        Edit(scene=2, before="Personne ne comprend pourquoi.", after="Il cache la clé.", essential=True),
        Edit(scene=2, before="Il part.", after="Il s'en va.", essential=False),
    ]
    HookResult(script_hash="h", factcheck_hash="f", max_hook_words=9, entries=[_entry(1, edits)], finalists=[1]).save(
        tmp_path
    )
    settings = Settings()
    validate_stage(tmp_path, settings, "script")
    validate_stage(tmp_path, settings, "factcheck")
    return tmp_path


def states(run: Path) -> dict[str, str]:
    return {s.stage: s.status for s in stage_states(run, Settings())}


def test_a_run_validated_to_the_factcheck_opens_the_hook_stage(run: Path) -> None:
    assert states(run)["hook"] == "ready"
    assert states(run)["factcheck"] == "validated"


def test_keeping_the_current_hook_changes_nothing_and_costs_nothing(run: Path) -> None:
    before = (run / rs.SCRIPT).read_bytes()
    choice, _ = hook_choice.choose(run, Settings(), "current")
    assert (run / rs.SCRIPT).read_bytes() == before and choice.kept_current
    assert states(run)["hook"] == "to_validate" and states(run)["factcheck"] == "validated"
    assert hook_store.reverification(run, choice).status == "none"
    validate_stage(run, Settings(), "hook")
    assert states(run)["hook"] == "validated"
    assert not (run / "costs.jsonl").exists()


def test_a_finalist_with_one_edit_accepted_and_one_refused(run: Path) -> None:
    choice, _ = hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert raw["scenes"][0]["text"] == NEW_HOOK
    assert raw["scenes"][2]["text"] == "Il part. Il cache la clé."
    assert choice.accepted_edits == [0] and choice.refused_edits == [1]
    assert choice.changed_scenes == [0, 2]
    assert raw["scenes"][0]["claims"] == ["Une clé existe."]
    assert (run / "script.original.json").exists() and (run / hook_choice.HOOK_BEFORE).exists()


def test_the_hook_field_is_always_the_first_sentence_of_scene_zero(run: Path) -> None:
    hook_choice.choose(run, Settings(), "edited", 1, text="Il garde une clé, seul. Vraiment.", accepted_edits=[0])
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert raw["hook"] == "Il garde une clé, seul" == raw["scenes"][0]["text"].split(".")[0]
    hook_choice.revert(run, Settings())
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert raw["hook"] == "Il garde la clé"


def test_an_essential_edit_that_is_refused_blocks_the_finalist_and_writes_nothing(run: Path) -> None:
    before = (run / rs.SCRIPT).read_bytes()
    with pytest.raises(ValueError, match="indispensable"):
        hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[1])
    assert (run / rs.SCRIPT).read_bytes() == before and not (run / hook_store.HOOK_CHOICE).exists()


def test_an_edit_whose_passage_is_gone_cannot_be_accepted(run: Path) -> None:
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][2]["text"] = "Autre chose entièrement."
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="ne s'applique plus"):
        hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])


def test_only_a_finalist_can_be_chosen_and_no_scene_is_added_or_moved(run: Path) -> None:
    with pytest.raises(ValueError, match="finalistes"):
        hook_choice.choose(run, Settings(), "finalist", 99)
    count = len(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"])
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0, 1])
    assert len(json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"]) == count


def test_changed_scenes_make_the_factcheck_stale_and_only_those_are_checked_again(run: Path) -> None:
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    from video_pipeline.engines.factcheck.fact_checker import changed_scenes

    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert changed_scenes(raw, FactCheckReport.load(run / rs.FACTCHECK)) == [0, 2]
    assert states(run)["factcheck"] == "stale"
    with pytest.raises(ValueError, match="revérifiez"):
        validate_stage(run, Settings(), "hook")


def _recheck(run: Path, verdicts: dict[int, str]) -> None:
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    _checks(raw, verdicts).save(run / rs.FACTCHECK)


def test_confirmed_recheck_revalidates_the_factcheck_by_itself_and_the_hook_validates(run: Path) -> None:
    choice, _ = hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    _recheck(run, {})
    assert hook_store.reverification(run, choice).status == "ok"
    validate_stage(run, Settings(), "hook")
    assert states(run)["factcheck"] == "validated" and states(run)["hook"] == "validated"


def test_contested_recheck_keeps_the_stage_to_validate_with_the_scene_and_the_cause(run: Path) -> None:
    choice, _ = hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    _recheck(run, {0: "false"})
    found = hook_store.reverification(run, choice)
    assert found.status == "contested" and "Scène 1" in found.problems[0] and "fausse" in found.problems[0]
    with pytest.raises(ValueError, match="n'est pas confirmée"):
        validate_stage(run, Settings(), "hook")
    assert states(run)["hook"] == "to_validate"
    # The person may keep it, explicitly (like accept_factcheck); never by itself.
    validate_stage(run, Settings(), "hook", accept_factcheck=True)
    assert FactCheckReport.load(run / rs.FACTCHECK).accepted_by_user


def test_a_doubtful_claim_passes_only_with_the_legend_in_the_sentence(run: Path) -> None:
    choice, _ = hook_choice.choose(
        run, Settings(), "edited", 1, text="Selon la légende, il garde la clé.", accepted_edits=[0]
    )
    _recheck(run, {0: "doubtful"})
    assert hook_store.reverification(run, choice).status == "ok"
    hook_choice.revert(run, Settings())
    choice, _ = hook_choice.choose(run, Settings(), "edited", 1, text="Il garde la clé.", accepted_edits=[0])
    _recheck(run, {0: "doubtful"})
    assert hook_store.reverification(run, choice).status == "contested"


def test_going_back_restores_the_previous_text(run: Path) -> None:
    before = (run / rs.SCRIPT).read_bytes()
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    hook_choice.revert(run, Settings())
    assert json.loads((run / rs.SCRIPT).read_bytes()) == json.loads(before) and hook_store.read_choice(run) is None
    with pytest.raises(ValueError, match="texte d'avant"):
        hook_choice.revert(run, Settings())


def test_a_hand_edited_sentence_goes_through_the_free_filters_as_warnings(run: Path) -> None:
    choice, _ = hook_choice.choose(
        run,
        Settings(),
        "edited",
        1,
        text="En 1896, il garde cette clé de fer très lourde pour toujours et à jamais.",
        accepted_edits=[0],
    )
    assert any("commence par une année" in w for w in choice.warnings) and any("mots" in w for w in choice.warnings)


def test_an_invalid_script_after_the_choice_blocks_it(run: Path) -> None:
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][4]["text"] = ""
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    before = (run / rs.SCRIPT).read_bytes()
    with pytest.raises(ValueError):
        hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    assert (run / rs.SCRIPT).read_bytes() == before


# ------------------------------------------------------------- runs made before the stage


def test_a_run_validated_past_the_factcheck_without_hook_json_is_not_sent_back(run: Path) -> None:
    (run / rs.HOOK).unlink()
    (run / rs.VOICE).write_bytes(b"mp3")
    assert states(run)["hook"] == "skipped"
    assert states(run)["factcheck"] == "validated"
    assert states(run)["voice"] != "locked"
    with pytest.raises(ValueError, match="ne s'applique pas"):
        validate_stage(run, Settings(), "hook")


def test_a_run_stopped_at_each_stage_opens_and_continues(tmp_path: Path) -> None:
    raw = json.loads(json.dumps(EXAMPLE))
    (tmp_path / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    rs.RunState(topic="x").save(tmp_path)
    assert states(tmp_path)["hook"] == "locked"
    validate_stage(tmp_path, Settings(), "script")
    _checks(raw).save(tmp_path / rs.FACTCHECK)
    validate_stage(tmp_path, Settings(), "factcheck")
    assert states(tmp_path)["hook"] == "ready"
    hook_choice.choose(tmp_path, Settings(), "current")
    validate_stage(tmp_path, Settings(), "hook")
    assert states(tmp_path)["hook"] == "validated"


def test_the_stage_is_passed_when_the_engine_is_switched_off(run: Path) -> None:
    settings = Settings()
    settings.hook.enabled = False
    assert {s.stage: s.status for s in stage_states(run, settings)}["hook"] == "skipped"


# ----------------------------------------------------------------------------- API


def test_api_reads_the_finalists_chooses_and_asks_for_a_confirmation_to_recheck(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, workdir = app
    target = workdir / "output" / "20261215_100000_cle"
    target.mkdir(parents=True)
    make_run(target)
    view = http.get(f"/api/runs/{target.name}/hook").json()
    assert view["found"] and view["finalists"][0]["edits"][0]["applicable"] and view["choice"] is None
    refused = http.put(
        f"/api/runs/{target.name}/hook/choice", json={"kind": "finalist", "entry_id": 1, "accepted_edits": [1]}
    )
    assert refused.status_code == 422 and "indispensable" in refused.json()["detail"]
    ok = http.put(
        f"/api/runs/{target.name}/hook/choice", json={"kind": "finalist", "entry_id": 1, "accepted_edits": [0, 1]}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["reverification"]["status"] == "pending"
    from video_pipeline.workflow.planning import Plan, PlanItem

    def paid(*_a: Any, **_k: Any) -> Plan:
        plan = Plan(action="stage factcheck", usd_low=0.05, usd_high=0.05)
        plan.items.append(PlanItem(step="factcheck", label="Étape", count=1, usd_low=0.05, usd_high=0.05))
        return plan

    monkeypatch.setattr("video_pipeline.app.routes.hook.plan_stage", paid)
    again = http.post(f"/api/runs/{target.name}/hook/reverify", json={})
    assert again.status_code == 409 and again.json()["plan"]["items"], "paid: the plan, until confirmed"
    back = http.post(f"/api/runs/{target.name}/hook/revert")
    assert back.status_code == 200 and back.json()["choice"] is None


# ----------------------------------------------------------------------------- screen (#190)


def test_preview_counts_words_and_checks_without_writing(run: Path) -> None:
    before = (run / rs.SCRIPT).read_bytes()
    found = hook_choice.preview(run, Settings(), "edited", 1, text="Il garde la clé de fer.", accepted_edits=[0])
    assert found.words == 6 and found.max_words == 12 and found.check.valid and found.check.duration
    assert found.changed_scenes == [0, 2]
    assert (run / rs.SCRIPT).read_bytes() == before and not (run / hook_store.HOOK_CHOICE).exists()
    with pytest.raises(ValueError, match="indispensable"):
        hook_choice.preview(run, Settings(), "finalist", 1, accepted_edits=[])


def test_a_new_search_keeps_the_previous_finalists_to_look_at(run: Path) -> None:
    from video_pipeline.engines.hook.hook_engine import keep_previous, read_history

    assert read_history(run) == []
    keep_previous(run)
    keep_previous(run)
    history = read_history(run)
    assert len(history) == 2 and history[0][0].text == NEW_HOOK


def test_api_view_gives_the_plan_type_the_edit_counts_and_the_preview(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    target = workdir / "output" / "20261215_100000_cle"
    target.mkdir(parents=True)
    make_run(target)
    view = http.get(f"/api/runs/{target.name}/hook").json()
    card = view["finalists"][0]
    assert card["recipe_label"] == "Personnage éclairé"
    assert card["edit_count"] == 2 and card["essential_count"] == 1
    assert view["current_card"] is None and view["previous"] == []
    answer = http.post(
        f"/api/runs/{target.name}/hook/preview",
        json={"kind": "edited", "entry_id": 1, "text": "Il garde la clé.", "accepted_edits": [0]},
    )
    assert answer.status_code == 200 and answer.json()["words"] == 4
    refused = http.post(f"/api/runs/{target.name}/hook/preview", json={"kind": "finalist", "entry_id": 1})
    assert refused.status_code == 422


# ------------------------------------------------------------------ verdicts carried over, nothing paid (#465)


def _searched(run: Path, verdicts: dict[int, str] | None = None) -> None:
    """``hook.json`` as a real search leaves it: the report it read, and the author's check of each candidate."""
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    report = _checks(raw, verdicts)
    report.save(run / rs.FACTCHECK)
    validate_stage(run, Settings(), "script")
    validate_stage(run, Settings(), "factcheck", accept_factcheck=True)
    result = HookResult.load(run)
    assert result is not None
    result.factcheck_hash = text_digest(report.model_dump(mode="json"))
    author = AuthorCheck(
        ending_matches_payoff=False, image_gives_payoff=False, shows_cause=False, false_alone=False,
        answered_in_story=True, answered_with_edits=True,
    )  # fmt: skip
    for entry in result.entries:
        entry.author = author
    result.save(run)


def _files(run: Path) -> tuple[bytes, dict[str, Any]]:
    return (run / rs.SCRIPT).read_bytes(), FactCheckReport.load(run / rs.FACTCHECK).model_dump()


def _scene_zero(run: Path) -> list[ClaimCheck]:
    return [c for c in FactCheckReport.load(run / rs.FACTCHECK).checks if c.scene == 0]


@pytest.mark.parametrize("accepted", [[0], [0, 1]])
def test_a_finalist_takes_its_verdicts_over_and_asks_nothing(run: Path, accepted: list[int]) -> None:
    _searched(run)
    choice, _ = hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=accepted)
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    report = FactCheckReport.load(run / rs.FACTCHECK)
    assert changed_scenes(raw, report) == [] and report.script_hash == script_hash(raw)
    assert [(c.claim, c.verdict) for c in _scene_zero(run)] == [("Une clé existe.", "confirmed")]
    assert not report.accepted_by_user
    assert states(run)["factcheck"] == "validated"
    assert hook_store.reverification(run, choice).status == "ok"
    validate_stage(run, Settings(), "hook")
    assert not (run / "costs.jsonl").exists()


def test_the_persons_own_sentence_is_unverified_never_confirmed_and_does_not_block(run: Path) -> None:
    _searched(run)
    choice, _ = hook_choice.choose(
        run, Settings(), "edited", 1, text="Il garde la clé toute sa vie.", accepted_edits=[0]
    )
    [check] = _scene_zero(run)
    assert (check.claim, check.verdict) == ("Il garde la clé toute sa vie.", "unverified")
    assert check.explanation == "Phrase écrite par vous, non vérifiée." and not check.source_numbers
    assert hook_store.reverification(run, choice).status == "own_words"
    assert states(run)["factcheck"] == "validated"
    validate_stage(run, Settings(), "hook")
    assert not FactCheckReport.load(run / rs.FACTCHECK).accepted_by_user
    assert "Phrase écrite par vous" in (run / rs.FACTCHECK_REPORT).read_text(encoding="utf-8")
    assert not (run / "costs.jsonl").exists()


def test_a_sentence_typed_again_identically_is_the_finalist(run: Path) -> None:
    _searched(run)
    choice, _ = hook_choice.choose(run, Settings(), "edited", 1, text=" Il garde  la clé ", accepted_edits=[0])
    assert choice.kind == "finalist" and _scene_zero(run)[0].verdict == "confirmed"


def test_a_false_claim_elsewhere_still_blocks(run: Path) -> None:
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][3]["claims"] = ["Une autre chose."]
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    _searched(run, {3: "false"})
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    report = FactCheckReport.load(run / rs.FACTCHECK)
    assert [c.scene for c in report.false_claims] == [3]


@pytest.mark.parametrize("case", ["unconfirmed", "checked again", "edited by hand", "no author check"])
def test_a_paid_check_is_still_asked_when_the_verdicts_cannot_be_taken_over(run: Path, case: str) -> None:
    _searched(run, {1: "doubtful"} if case == "unconfirmed" else None)
    if case == "checked again":
        report = FactCheckReport.load(run / rs.FACTCHECK)
        report.checks[0].explanation = "autre réponse"
        report.save(run / rs.FACTCHECK)
    elif case == "edited by hand":
        raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
        raw["scenes"][3]["text"] = "Corrigée à la main."
        (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    elif case == "no author check":
        result = HookResult.load(run)
        assert result is not None
        result.entries[0].author = None
        result.save(run)
    choice, _ = hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    assert hook_store.reverification(run, choice).status == "pending"


def test_another_choice_and_going_back_start_from_the_original(run: Path) -> None:
    _searched(run)
    origin = _files(run)
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0, 1])
    hook_choice.choose(run, Settings(), "edited", 1, text="Il garde la clé seul.", accepted_edits=[0])
    assert _scene_zero(run)[0].verdict == "unverified"
    hook_choice.revert(run, Settings())
    assert json.loads((run / rs.SCRIPT).read_bytes()) == json.loads(origin[0])
    assert _files(run)[1] == origin[1]
    assert states(run)["factcheck"] == "validated"
    assert not (run / hook_choice.HOOK_BEFORE_CHECK).exists()


def test_a_hand_correction_between_two_choices_is_kept(run: Path) -> None:
    _searched(run)
    hook_choice.choose(run, Settings(), "finalist", 1, accepted_edits=[0])
    raw = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][3]["text"] = "Corrigée à la main."
    (run / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    assert hook_choice.base_of(run)[0] == raw


def test_checking_the_own_sentence_is_asked_for_and_paid_only_once_confirmed(app: Any) -> None:  # noqa: F811
    client, _, workdir = app
    client.put("/api/settings", json={"values": {"factcheck": {"enabled": True}}})
    run = workdir / "output" / "20260101_000000_hook"
    run.mkdir(parents=True)
    make_run(run)
    hook_choice.choose(run, Settings(), "edited", 1, text="Il garde la clé seul.", accepted_edits=[0])
    before = (run / rs.FACTCHECK).read_bytes()
    url = f"/api/runs/{run.name}/hook"
    view = client.get(url).json()
    assert view["reverification"]["status"] == "own_words" and view["check_usd"] > 0

    asked = client.post(f"{url}/reverify", json={})

    assert asked.status_code == 409 and asked.json()["plan"]["items"][0]["count"] == 1
    assert (run / rs.FACTCHECK).read_bytes() == before
