"""Clarity of the script: the plan of the story (``essentials``) and the « naive viewer » reading (ticket #80).

No network: Claude is replaced by fakes that record what they were sent.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline import costs
from video_pipeline import run_state as rs
from video_pipeline.app import run_detail
from video_pipeline.app.server import AppContext
from video_pipeline.config import Settings
from video_pipeline.llm import LLMClient
from video_pipeline.pipeline import Pipeline
from video_pipeline.planning import plan_new_video
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import ESSENTIALS_COUNT, Script, validate_script
from video_pipeline.script_review import (
    KIND_LABELS,
    Review,
    ReviewIssue,
    ReviewRecord,
    ScriptReviewer,
    spoken_texts,
    texts_hash,
)
from video_pipeline.script_rewrite import ProposedScene, Rewrite, RewriteAnswer, apply_rewrite, build_proposal

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_run_page import full_run

EXAMPLE = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _generated() -> dict[str, Any]:
    """The example, as a script just written by Claude: every scene has a motion."""
    data = copy.deepcopy(EXAMPLE)
    for scene in data["scenes"]:
        scene["shot"]["motion"] = "The king lifts his pen, holds it still, and his eyes close slowly."
    return data


def _script(**changes: Any) -> Script:
    data = _generated()
    data.update(changes)
    return Script.model_validate(data)


def _problem(script: Script) -> list[str]:
    return [p for p in validate_script(script, Settings(), require_motion=True) if "essentials" in p]


# ------------------------------------------------------------------ essentials


def test_a_script_without_essentials_stays_valid_unless_just_written() -> None:
    old = copy.deepcopy(EXAMPLE)
    del old["essentials"]
    script = Script.model_validate(old)
    assert script.essentials == []
    assert validate_script(script, Settings()) == []
    assert any("essentials" in p for p in validate_script(script, Settings(), require_motion=True))


def test_the_example_plan_is_valid_for_a_script_just_written() -> None:
    assert _problem(_script()) == []


def test_essentials_need_four_to_seven_informations() -> None:
    low, high = ESSENTIALS_COUNT
    essentials = _generated()["essentials"]
    assert any("essentials" in p for p in _problem(_script(essentials=essentials[: low - 1])))
    too_many = [*essentials, *essentials][: high + 1]
    assert any("essentials" in p for p in _problem(_script(essentials=too_many)))
    assert _problem(_script(essentials=essentials[:low])) == []


def test_an_information_must_point_to_an_existing_scene() -> None:
    essentials = copy.deepcopy(_generated()["essentials"])
    essentials[0]["scenes"] = []
    assert any("aucune scène" in p for p in _problem(_script(essentials=essentials)))
    essentials[0]["scenes"] = [99]
    assert any("inexistantes : 99" in p for p in _problem(_script(essentials=essentials)))


def test_essentials_come_before_scenes_in_the_schema_given_to_claude() -> None:
    fields = list(Script.model_json_schema()["properties"])
    assert fields.index("essentials") < fields.index("scenes")


# ------------------------------------------------------------------ the reviewer


class SpyLLM:
    def __init__(self, review: Review | None = None) -> None:
        self.review = review or Review(summary="Un roi renonce au trône par amour.", issues=[], clear=True)
        self.calls: list[tuple[str, Any, type, dict[str, Any]]] = []

    def parse(self, system: str, user: Any, schema: type, **kwargs: Any) -> Any:
        self.calls.append((system, user, schema, kwargs))
        return self.review.model_copy(deep=True)


def test_the_reviewer_sees_only_the_spoken_texts_then_the_plan() -> None:
    script = _generated()
    script["scenes"][1]["text"] = "[sighs] Angleterre, janvier 1936. Edward VIII devient roi."
    llm = SpyLLM()
    ScriptReviewer(Settings(), llm).review(script)  # type: ignore[arg-type]
    (_, user, schema, kwargs) = llm.calls[0]
    assert schema is Review and kwargs["model"] == Settings().review.model
    first, second = user[0]["text"], user[1]["text"]
    assert "Scène 1 : Angleterre, janvier 1936. Edward VIII devient roi." in first
    assert "[sighs]" not in first
    everything = first + second
    for hidden in (
        script["title"],
        script["setting"],
        "Close-up",
        script["scenes"][0]["shot"]["action"],
    ):
        assert hidden not in first, hidden
    assert "Edward VIII renonce au trône" in second and "Edward VIII renonce au trône" not in first
    assert "Sujet" not in everything


def test_without_a_plan_only_the_texts_are_sent() -> None:
    script = _generated()
    del script["essentials"]
    del script["title"]
    llm = SpyLLM()
    ScriptReviewer(Settings(), llm).review(script)  # type: ignore[arg-type]
    assert len(llm.calls[0][1]) == 1


def test_a_reading_is_sanitised() -> None:
    review = Review(
        summary="s",
        issues=[ReviewIssue(scene=99, kind="who", explanation="e", suggestion="s")],
        clear=True,
        missed_essentials=[1, 1, 42],
    )
    result = ScriptReviewer(Settings(), SpyLLM(review)).review(_generated())  # type: ignore[arg-type]
    assert result.issues == [] and result.missed_essentials == [1]
    assert result.clear is False, "a missed piece of the plan is a finding"


def test_texts_hash_follows_the_spoken_texts_and_the_title() -> None:
    a = _generated()
    b = copy.deepcopy(a)
    b["scenes"][0]["shot"]["frame"] = "Another frame"
    assert texts_hash(a) == texts_hash(b)
    b["title"] = "Autre titre 😨"
    assert texts_hash(a) != texts_hash(b), "a new title has to be read again"
    b["title"] = a["title"]
    b["scenes"][3]["text"] = "Une autre phrase."
    assert texts_hash(a) != texts_hash(b)
    assert spoken_texts({"scenes": [{"text": "[sighs] Bonjour  toi."}]}) == ["Bonjour toi."]


# ------------------------------------------------------------------ generation with a reading


class WritingLLM:
    """Answers scripts and readings in order; records every call."""

    def __init__(self, scripts: list[Script], reviews: list[Review | Exception]) -> None:
        self.scripts = scripts
        self.reviews = reviews
        self.calls: list[str] = []
        self.users: list[str] = []
        self.style: RewriteAnswer | Exception = RewriteAnswer(scenes=[])

    def parse(self, system: str, user: Any, schema: type, **_: Any) -> Any:
        self.users.append(str(user))
        if schema is RewriteAnswer:
            self.calls.append("style")
            if isinstance(self.style, Exception):
                raise self.style
            return self.style
        if schema is Review:
            self.calls.append("review")
            answer = self.reviews.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        self.calls.append("script" if "Voici le script" not in str(user) else "rewrite")
        return self.scripts.pop(0)


CLEAR = Review(summary="Clair.", issues=[], clear=True)
UNCLEAR = Review(
    summary="Un roi s'en va.",
    issues=[ReviewIssue(scene=3, kind="who", explanation="Qui est elle ?", suggestion="Nomme Wallis.")],
    clear=False,
)


def _generate(tmp_path: Path, llm: WritingLLM, settings: Settings | None = None) -> dict[str, Any]:
    generator = ScriptGenerator(settings or Settings(), llm=llm)  # type: ignore[arg-type]
    return generator.generate("Edward VIII", tmp_path / "script.json")


def _record(tmp_path: Path) -> ReviewRecord:
    record = ReviewRecord.load(tmp_path / rs.REVIEW)
    assert record is not None
    return record


def test_generation_reads_the_script_but_never_rewrites_it(tmp_path: Path) -> None:
    llm = WritingLLM([_script()], [UNCLEAR])
    data = _generate(tmp_path, llm)
    assert llm.calls == ["script", "style", "review"]
    record = _record(tmp_path)
    assert record.rewritten is False and record.review.issues and record.texts_hash == texts_hash(data)


def _read_run(tmp_path: Path, review: Review) -> Path:
    run = tmp_path / "20261208_run"
    run.mkdir()
    (run / rs.SCRIPT).write_text(json.dumps(_generated()), encoding="utf-8")
    rs.RunState(topic="Un roi").save(run)
    ReviewRecord(review=review, texts_hash=texts_hash(_generated())).save(run / rs.REVIEW)
    return run


def _proposed(index: int, text: str, depends_on: list[int] | None = None, trigger: str = "") -> ProposedScene:
    return ProposedScene(
        index=index, text=text, claims=[], emphasis=None, trigger=trigger, depends_on=depends_on or [], reason=""
    )


def _fake_rewrite(monkeypatch: pytest.MonkeyPatch, answer: RewriteAnswer) -> list[tuple[bool, str]]:
    asked: list[tuple[bool, str]] = []

    def rewrite(
        self: ScriptGenerator,
        script: Script,
        review: Review | None,
        topic: str,
        brief: str = "",
        instructions: str = "",
    ) -> RewriteAnswer:
        asked.append((review is not None, instructions))
        return answer

    monkeypatch.setattr(ScriptGenerator, "rewrite_points", rewrite)
    monkeypatch.setattr(ScriptGenerator, "__init__", lambda self, settings, llm=None, attempts=3: None)
    return asked


def test_the_asked_rewrite_is_only_a_proposal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = RewriteAnswer(scenes=[_proposed(3, "Elle s'appelle Wallis Simpson. Américaine, divorcée.")])
    asked = _fake_rewrite(monkeypatch, answer)
    run = _read_run(tmp_path, UNCLEAR)
    result = Pipeline(Settings()).rewrite_points(run)
    assert asked == [(True, "")] and result["refused"] is None
    assert [s["index"] for s in result["scenes"]] == [3] and result["scenes"][0]["after"].startswith("Elle s'appelle")
    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == json.dumps(_generated()), "nothing is applied"


def test_instructions_need_no_reading_and_can_leave_the_points_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _fake_rewrite(monkeypatch, RewriteAnswer(scenes=[_proposed(2, "Une phrase neuve.")]))
    run = _read_run(tmp_path, UNCLEAR)
    Pipeline(Settings()).rewrite_points(run, "scène 3 plus vive", include_points=False)
    (run / rs.REVIEW).unlink()
    result = Pipeline(Settings()).rewrite_points(run, "scène 3 plus vive")
    assert asked == [(False, "scène 3 plus vive")] * 2 and result["instructions"] == "scène 3 plus vive"
    with pytest.raises(ValueError, match="1000"):
        Pipeline(Settings()).rewrite_points(run, "a" * 1001)


def test_linked_scenes_are_one_group_and_go_stale_with_their_neighbours() -> None:
    raw = _generated()
    answer = RewriteAnswer(scenes=[_proposed(2, "Un.", [3, 42]), _proposed(3, "Deux."), _proposed(6, "Trois.", [99])])
    proposal = build_proposal(raw, answer, "", hook_locked=False, hook_flagged=False)
    group = proposal.group_of(3)
    assert [s.index for s in group] == [2, 3] and [s.index for s in proposal.group_of(6)] == [6]
    applied = apply_rewrite(raw, group)
    assert [applied["scenes"][i]["text"] for i in (2, 3)] == ["Un.", "Deux."]
    assert applied["scenes"][6] == raw["scenes"][6]
    assert not proposal.outdated(applied, proposal.group_of(6))
    raw["scenes"][4]["text"] = "Changée à la main."
    assert proposal.outdated(raw, group) and not proposal.outdated(raw, proposal.group_of(6))


def test_a_chosen_hook_is_only_rewritten_when_asked() -> None:
    answer = RewriteAnswer(scenes=[_proposed(0, "Autre accroche."), _proposed(2, "Un.")])
    for instructions, expected in (("plus de tension", [2]), ("accroche plus courte", [0, 2])):
        proposal = build_proposal(_generated(), answer, instructions, hook_locked=True, hook_flagged=False)
        assert [s.index for s in proposal.scenes] == expected


def test_the_word_the_action_falls_on_stays_in_the_text() -> None:
    raw = _generated()
    raw["scenes"][1]["staging"] = {"trigger": "disparu"}
    proposal = build_proposal(
        raw, RewriteAnswer(scenes=[_proposed(1, "Le roi abdique.", trigger="absent")]), "x", False, False
    )
    assert apply_rewrite(raw, proposal.scenes)["scenes"][1]["staging"]["trigger"] == "abdique"


def test_an_old_proposal_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "rewrite.json"
    path.write_text(json.dumps({"scenes": [{"index": 0, "before": "a", "after": "b"}]}), encoding="utf-8")
    loaded = Rewrite.load(path)
    assert loaded is not None and loaded.instructions == "" and loaded.scenes[0].depends_on == []


def test_the_prompt_carries_the_instruction_and_the_whole_script() -> None:
    llm = WritingLLM([RewriteAnswer(scenes=[])], [])
    generator = ScriptGenerator(Settings(), llm=llm)
    script = Script.model_validate(_generated())
    prompts: list[str] = []
    llm.parse = lambda system, prompt, model, **kwargs: prompts.append(prompt) or RewriteAnswer(scenes=[])  # type: ignore[method-assign]
    generator.rewrite_points(script, None, "Un roi", instructions="scène 3 plus vive")
    assert "scène 3 plus vive" in prompts[0] and "Il signale ces points" not in prompts[0]
    assert all(json.dumps(s.text, ensure_ascii=False)[1:-1] in prompts[0] for s in script.scenes)


def test_no_rewrite_without_a_finding(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="rien"):
        Pipeline(Settings()).rewrite_points(_read_run(tmp_path, CLEAR))


def test_an_old_settings_key_is_ignored() -> None:
    assert Settings.model_validate({"review": {"auto_rewrite": True}}).review.enabled


def test_a_failing_reading_never_blocks_the_script(tmp_path: Path) -> None:
    (tmp_path / rs.REVIEW).write_text("{}", encoding="utf-8")  # the reading of a previous script
    llm = WritingLLM([_script()], [RuntimeError("réseau coupé")])
    data = _generate(tmp_path, llm)
    assert len(data["scenes"]) == len(EXAMPLE["scenes"]) and (tmp_path / "script.json").exists()
    assert not (tmp_path / rs.REVIEW).exists(), "an old reading would describe another script"


def test_the_reading_can_be_switched_off(tmp_path: Path) -> None:
    settings = Settings()
    settings.review.enabled = False
    llm = WritingLLM([_script()], [])
    _generate(tmp_path, llm, settings)
    assert llm.calls == ["script", "style"] and not (tmp_path / rs.REVIEW).exists()


# ------------------------------------------------------------------ the review command


class _Ctx:
    def __init__(self, stream: Any) -> None:
        self.stream = stream

    def __enter__(self) -> Any:
        return self.stream

    def __exit__(self, *exc: object) -> None:
        return None


def _fake_parse_client(settings: Settings, review: Review) -> LLMClient:
    settings.anthropic_api_key = "k"
    client = LLMClient(settings)
    response = SimpleNamespace(
        id="msg_9",
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=review.model_dump_json())],
        usage=SimpleNamespace(input_tokens=3000, output_tokens=500, server_tool_use=None),
    )
    stream = SimpleNamespace(get_final_message=lambda: response)
    client._client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kwargs: _Ctx(stream)))  # type: ignore[assignment]
    return client


def test_review_command_saves_the_reading_and_records_its_cost(tmp_path: Path) -> None:
    run = tmp_path / "20261208_run"
    run.mkdir()
    (run / rs.SCRIPT).write_text(json.dumps(_generated()), encoding="utf-8")
    settings = Settings()
    pipeline = Pipeline(settings)
    pipeline._reviewer = ScriptReviewer(settings, _fake_parse_client(settings, UNCLEAR))
    result = pipeline.review(run)
    assert result["review"]["issues"][0]["scene"] == 3
    assert ReviewRecord.load(run / rs.REVIEW) is not None
    entries = [json.loads(line) for line in (run / costs.COSTS).read_text(encoding="utf-8").splitlines()]
    assert [(e["step"], e["service"]) for e in entries] == [("script", "claude")]
    assert (run / rs.SCRIPT).read_text(encoding="utf-8") == json.dumps(_generated()), "nothing is rewritten"


def test_plans_include_the_reading_when_switched_on() -> None:
    settings = Settings()
    assert any(item.step == "review" for item in plan_new_video(settings).items)
    settings.review.enabled = False
    assert not any(item.step == "review" for item in plan_new_video(settings).items)


# ------------------------------------------------------------------ the app


def _with_reading(run: Path, review: Review, rewritten: bool = False) -> None:
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    script["essentials"] = [
        {"fact": "Le roi abdique.", "scenes": [0]},
        {"fact": "Il aime une divorcée.", "scenes": [1]},
    ]
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    ReviewRecord(review=review, texts_hash=texts_hash(script), rewritten=rewritten).save(run / rs.REVIEW)


def test_the_run_page_exposes_the_plan_and_the_reading(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    _with_reading(
        run,
        Review(
            summary="Un roi part.",
            issues=[ReviewIssue(scene=1, kind="unknown_word", explanation="e", suggestion="s")],
            clear=False,
            missed_essentials=[1],
        ),
        rewritten=True,
    )
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["essentials"] == [
        {"fact": "Le roi abdique.", "scenes": [0]},
        {"fact": "Il aime une divorcée.", "scenes": [1]},
    ]
    review = detail["review"]
    assert review["summary"] == "Un roi part." and review["rewritten"] is True and review["outdated"] is False
    assert review["issues"][0]["scene"] == 1 and review["issues"][0]["kind_label"] == "mot inconnu"
    assert review["missed"] == ["Il aime une divorcée."]


def test_the_reading_is_outdated_after_a_hand_edit_but_never_invalidates_the_script(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _, workdir = app
    run = full_run(workdir / "output")
    _with_reading(run, CLEAR)
    http.post(f"/api/runs/{run.name}/stages/script/validate", json={"accept_factcheck": True})
    stages = {s["stage"]: s["status"] for s in http.get(f"/api/runs/{run.name}").json()["stages"]}
    assert stages["script"] == "validated"
    # Reading again (or deleting the reading) changes nothing for the stage.
    ReviewRecord(review=UNCLEAR, texts_hash="other").save(run / rs.REVIEW)
    after = http.get(f"/api/runs/{run.name}").json()
    assert {s["stage"]: s["status"] for s in after["stages"]}["script"] == "validated"
    assert after["review"]["outdated"] is True


def test_a_run_without_reading_has_none(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    detail = http.get(f"/api/runs/{run.name}").json()
    assert detail["review"] is None and detail["essentials"] == []


def test_reading_again_is_paid_so_it_asks_first(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, ctx, workdir = app
    run = full_run(workdir / "output")
    first = http.post(f"/api/runs/{run.name}/script/review", json={})
    assert first.status_code == 409
    plan = first.json()["plan"]
    assert plan["paid"] is True and plan["items"][0]["step"] == "review"
    assert ctx.jobs.running_for(run.name) is None
    started = http.post(f"/api/runs/{run.name}/script/review", json={"confirmed": True})
    assert started.status_code == 200, started.text
    assert started.json()["command"][:2] == ["review", str(run)]
    ctx.jobs.wait(started.json()["id"], timeout=20)


def test_reading_is_refused_when_switched_off(app: tuple[TestClient, AppContext, Path]) -> None:  # noqa: F811
    http, _, workdir = app
    run = full_run(workdir / "output")
    assert http.put("/api/settings", json={"values": {"review": {"enabled": False}}}).status_code == 200
    response = http.post(f"/api/runs/{run.name}/script/review", json={"confirmed": True})
    assert response.status_code == 422 and "désactivée" in response.json()["detail"]


def test_build_detail_never_fails_on_a_broken_reading(tmp_path: Path) -> None:
    run = tmp_path / "20261208_run"
    run.mkdir()
    (run / rs.SCRIPT).write_text(json.dumps(_generated()), encoding="utf-8")
    (run / rs.REVIEW).write_text("not json", encoding="utf-8")
    assert run_detail.build_detail(run, Settings()).review is None


def test_the_settings_form_knows_the_new_section() -> None:
    from video_pipeline.app import settings_form

    assert "review" in settings_form.SECTIONS
    assert {"review.enabled", "review.model"} <= set(settings_form.LABELS)


# ------------------------------------------------------------------ the scroll test of the hook (#109)


def _hook(**problems: str) -> Any:
    from video_pipeline.script_review import HookCheck, HookReading

    def check(name: str) -> HookCheck:
        if name in problems:
            return HookCheck(ok=False, problem=problems[name], suggestion=f"Dire mieux ({name}).")
        return HookCheck(ok=True)

    return HookReading(
        single_question=check("single_question"),
        without_sound=check("without_sound"),
        true_as_said=check("true_as_said"),
    )


def test_each_negative_answer_of_the_hook_test_becomes_an_issue_of_scene_0() -> None:
    review = Review(
        summary="s",
        issues=[],
        clear=True,
        hook=_hook(single_question="Deux questions.", without_sound="Dépend du ton.", true_as_said="Exagéré."),
    )
    result = ScriptReviewer(Settings(), SpyLLM(review)).review(_generated())  # type: ignore[arg-type]
    assert {i.kind for i in result.issues} == {"hook_question", "hook_silent", "hook_untrue"}
    assert all(i.scene == 0 for i in result.issues)
    by_kind = {i.kind: i for i in result.issues}
    assert by_kind["hook_question"].explanation == "Deux questions."
    assert by_kind["hook_untrue"].suggestion == "Dire mieux (true_as_said)."
    assert result.clear is False, "a failed hook test is a finding like any other"
    assert result.hook is not None and not result.hook.single_question.ok, "the answers are kept"


def test_a_good_hook_adds_no_issue_and_an_old_reading_without_hook_still_loads() -> None:
    good = Review(summary="s", issues=[], clear=True, hook=_hook())
    assert ScriptReviewer(Settings(), SpyLLM(good)).review(_generated()).issues == []  # type: ignore[arg-type]
    old = Review.model_validate({"summary": "s", "issues": [], "clear": True})
    assert old.hook is None
    assert ScriptReviewer(Settings(), SpyLLM(old)).review(_generated()).clear is True  # type: ignore[arg-type]


def test_an_issue_the_reader_already_listed_is_not_repeated() -> None:
    listed = ReviewIssue(scene=0, kind="hook_silent", explanation="Déjà dit.", suggestion="s")
    review = Review(summary="s", issues=[listed], clear=False, hook=_hook(without_sound="Dépend du ton."))
    result = ScriptReviewer(Settings(), SpyLLM(review)).review(_generated())  # type: ignore[arg-type]
    assert [i.kind for i in result.issues] == ["hook_silent"] and result.issues[0].explanation == "Déjà dit."


def test_the_hook_test_is_in_the_same_call_and_in_the_schema() -> None:
    from video_pipeline.script_review import SYSTEM

    llm = SpyLLM()
    ScriptReviewer(Settings(), llm).review(_generated())  # type: ignore[arg-type]
    assert len(llm.calls) == 1, "no extra call: the questions are part of the existing reading"
    assert "UNE seule question" in SYSTEM and "sous-titre" in SYSTEM
    assert "hook" in Review.model_json_schema()["properties"]


def test_the_title_is_sent_last_and_the_reviewer_is_asked_about_honesty() -> None:
    script = _generated()
    llm = SpyLLM()
    ScriptReviewer(Settings(), llm).review(script)  # type: ignore[arg-type]
    (system, user, _, _) = llm.calls[0]
    assert script["title"] not in user[0]["text"], "the title is never mixed with the spoken texts"
    assert script["title"] in user[-1]["text"] and "Titre affiché" in user[-1]["text"]
    assert "misleading" in system and "partie 2" in system


def test_a_misleading_title_is_a_finding_like_the_others() -> None:
    review = Review(
        summary="s",
        issues=[
            ReviewIssue(scene=0, kind="misleading", explanation="Le titre dit 39 jours, la voix 20.", suggestion="x")
        ],
        clear=True,
    )
    result = ScriptReviewer(Settings(), SpyLLM(review)).review(_generated())  # type: ignore[arg-type]
    assert [i.kind for i in result.issues] == ["misleading"] and result.clear is False
    assert KIND_LABELS["misleading"] == "titre ou accroche trompeur"


# ------------------------------------------------------------------ phases of the writing (#229)


def _phases(tmp_path: Path, llm: WritingLLM, settings: Settings | None = None) -> list[str]:
    from video_pipeline import events

    seen: list[str] = []
    with events.listening(lambda e: seen.append(str(e["phase"])) if e["type"] == "progress" and "phase" in e else None):
        _generate(tmp_path, llm, settings)
    return seen


def test_phases_of_a_clear_script_are_writing_then_review(tmp_path: Path) -> None:
    assert _phases(tmp_path, WritingLLM([_script()], [CLEAR])) == ["writing", "style", "review"]


def test_phases_after_a_refused_script_start_a_new_writing_with_its_attempt_number(tmp_path: Path) -> None:
    from video_pipeline import events

    broken = Script.model_validate({**_generated(), "scenes": _generated()["scenes"][:2]})
    details: list[tuple[str, str]] = []
    with events.listening(lambda e: details.append((e["phase"], e["detail"])) if "phase" in e else None):
        _generate(tmp_path, WritingLLM([broken, _script()], [CLEAR]))
    assert [p for p, _ in details][:4] == ["writing", "writing", "style", "review"]
    assert "2/3" in details[1][1]


def test_without_a_listener_nothing_is_emitted_and_the_result_is_the_same(tmp_path: Path) -> None:
    data = _generate(tmp_path, WritingLLM([_script()], [CLEAR]))
    assert data["scenes"], "the script is written exactly as before"


def test_a_progress_event_without_phase_has_no_phase_key() -> None:
    from video_pipeline import events

    seen: list[dict[str, Any]] = []
    with events.listening(seen.append):
        events.progress("voice", "Prise en cours")
        events.progress("script", "Écriture", phase="writing")
    assert "phase" not in seen[0] and seen[1]["phase"] == "writing"


def test_the_api_asks_before_rewriting_and_accepts_a_group_at_once(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    client, _context, workdir = app
    run = _read_run(workdir / "output", UNCLEAR)
    (run / rs.REVIEW).unlink()
    url = f"/api/runs/{run.name}/script/rewrite"
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"instructions": "a" * 1001}).status_code == 422
    assert client.post(url, json={"instructions": "plus vif"}).status_code == 409

    proposal = build_proposal(
        _generated(),
        RewriteAnswer(scenes=[_proposed(2, "Un.", [3]), _proposed(3, "Deux.")]),
        "plus vif",
        hook_locked=False,
        hook_flagged=False,
    )
    (run / "rewrite.json").write_text(proposal.model_dump_json(), encoding="utf-8")
    changed = _generated()
    changed["scenes"][4]["text"] = "Changée à la main."
    (run / rs.SCRIPT).write_text(json.dumps(changed), encoding="utf-8")
    assert client.post(f"{url}/accept", json={"scene": 3}).status_code == 409
    assert json.loads((run / rs.SCRIPT).read_text(encoding="utf-8")) == changed, "nothing is written"

    (run / rs.SCRIPT).write_text(json.dumps(_generated()), encoding="utf-8")
    assert client.post(f"{url}/accept", json={"scene": 3}).status_code == 200
    saved = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))["scenes"]
    assert [saved[2]["text"], saved[3]["text"]] == ["Un.", "Deux."]
