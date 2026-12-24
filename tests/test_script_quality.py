from __future__ import annotations

import copy
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.core.script_rules import validate_script
from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport, script_hash
from video_pipeline.engines.script.script_generator import ScriptGenerator
from video_pipeline.engines.script.script_review import Review
from video_pipeline.workflow.pipeline import FactCheckBlocked, Pipeline

EXAMPLE = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def test_example_script_is_valid() -> None:
    assert validate_script(Script.model_validate(EXAMPLE), Settings()) == []


def test_too_short_script_is_rejected() -> None:
    short = Script.model_validate({**EXAMPLE, "scenes": EXAMPLE["scenes"][:2]})
    problems = validate_script(short, Settings())
    assert any("scènes" in p for p in problems)
    assert any("mots" in p for p in problems)


def test_long_scene_and_long_hook_are_rejected() -> None:
    scenes = [dict(scene) for scene in EXAMPLE["scenes"]]
    scenes[3]["text"] = " ".join(["mot"] * 25)
    scenes[0]["text"] = "Un hook beaucoup trop long qui n'en finit pas de traîner avant son premier point final. Suite."
    problems = validate_script(Script.model_validate({**EXAMPLE, "scenes": scenes}), Settings())
    assert any("scène 3" in p and "25 mots" in p for p in problems)
    assert any("hook" in p for p in problems)


def _script(**changes: object) -> Script:
    data = json.loads(json.dumps(EXAMPLE))
    data.update(changes)
    return Script.model_validate(data)


@pytest.mark.parametrize("title", ["Il a perdu sa couronne", "Il a tout quitté 😨", "Coup de foudre ❤️"])
def test_a_title_needs_no_emoji_and_may_keep_one(title: str) -> None:
    assert validate_script(_script(title=title), Settings()) == []


def test_a_script_that_follows_the_prompt_is_written_once(tmp_path: Path) -> None:
    prompt = (Path(__file__).parents[1] / "prompts/script_system.txt").read_text(encoding="utf-8")
    assert "sans emoji" in next(line for line in prompt.splitlines() if line.startswith("Titre (`title`)"))
    assert "sans emoji" in (Script.model_fields["title"].description or "")
    answered = copy.deepcopy(EXAMPLE)  # its title follows that instruction
    for scene in answered["scenes"]:
        scene["shot"]["motion"] = "The king lifts his pen, holds it still, and his eyes close slowly."
    llm = FakeLLM([Script.model_validate(answered)])
    settings = Settings()
    settings.project.style_pass = False
    data = ScriptGenerator(settings, llm=llm).generate("Edward VIII", tmp_path / "script.json")  # type: ignore[arg-type]
    assert len(llm.prompts) == 1 and data["title"] == EXAMPLE["title"]
    assert not any(unicodedata.category(c) == "So" for c in data["title"])


def test_hook_opens_on_the_image_not_on_a_date() -> None:
    scenes = json.loads(json.dumps(EXAMPLE["scenes"]))
    scenes[0]["text"] = "En 1936, un roi pose sa plume. Il renonce à tout."
    problems = validate_script(_script(scenes=scenes), Settings())
    assert any("date" in p for p in problems)


def test_beats_follow_the_story_order() -> None:
    scenes = json.loads(json.dumps(EXAMPLE["scenes"]))
    scenes[0]["beat"] = "context"
    scenes[5]["beat"] = "context"  # back to context after the stakes
    scenes[-2]["beat"] = scenes[-1]["beat"] = "turn"
    problems = " | ".join(validate_script(_script(scenes=scenes), Settings()))
    assert "première scène doit être le hook" in problems
    assert "dernière scène doit être la chute" in problems
    assert "scène 5" in problems and "revient en arrière" in problems
    assert "absents : hook, payoff" in problems


def test_shots_use_known_characters_and_the_cast_stays_small() -> None:
    scenes = json.loads(json.dumps(EXAMPLE["scenes"]))
    scenes[2]["shot"]["characters"] = ["edward", "napoleon"]
    cast = json.loads(json.dumps(EXAMPLE["cast"]))
    cast.append({**cast[0], "id": "Wallis Bis"})
    problems = " | ".join(validate_script(_script(scenes=scenes, cast=cast), Settings()))
    assert "scène 2 : personnages absents de cast : napoleon" in problems
    assert "5 personnages" in problems and "« Wallis Bis » invalide" in problems
    duplicated = validate_script(_script(cast=[cast[0], cast[0]]), Settings())
    assert any("en double" in p for p in duplicated)


def test_the_default_format_favours_short_scenes() -> None:
    settings = Settings()
    assert settings.project.scene_count[0] >= 10
    assert settings.project.max_scene_words <= 18
    assert settings.voice.elevenlabs_model == "eleven_v4"


class FakeLLM:
    def __init__(self, answers: list[Script]) -> None:
        self.answers = answers
        self.prompts: list[str] = []

    def parse(self, system: str, user: Any, schema: type, **_: Any) -> Any:
        if schema is Review:  # the reading of the script: not what these tests are about
            return Review(summary="Clair.", issues=[], clear=True)
        self.prompts.append(user)
        return self.answers.pop(0)


def test_generator_retries_with_the_problems(tmp_path: Path) -> None:
    bad = Script.model_validate({**EXAMPLE, "scenes": EXAMPLE["scenes"][:2]})
    # A script written by Claude has a motion for each scene (required for a generated script).
    answered = copy.deepcopy(EXAMPLE)
    for scene in answered["scenes"]:
        scene["shot"]["motion"] = "The king lifts his pen, holds it still, and his eyes close slowly."
    good = Script.model_validate(answered)
    llm = FakeLLM([bad, good])
    settings = Settings()
    settings.project.style_pass = False
    data = ScriptGenerator(settings, llm=llm).generate("Edward VIII", tmp_path / "script.json")  # type: ignore[arg-type]
    assert len(llm.prompts) == 2
    assert "corrige" in llm.prompts[1]
    # The example is in the previous format: the saved script is in the new one, its action becomes the frame.
    assert [scene["shot"]["frame"] for scene in data["scenes"]] == [
        scene["shot"]["action"] for scene in EXAMPLE["scenes"]
    ]
    assert all("action" not in scene["shot"] for scene in data["scenes"])


def _report(script: dict[str, Any], verdict: str) -> FactCheckReport:
    return FactCheckReport(
        script_hash=script_hash(script),
        checks=[ClaimCheck(scene=1, claim="x", verdict=verdict, explanation="y", correction="", source_numbers=[1])],  # type: ignore[arg-type]
        sources=[{"title": "Wikipédia", "url": "https://fr.wikipedia.org/wiki/Édouard_VIII"}],
    )


class FakeChecker:
    def __init__(self, verdict: str) -> None:
        self.verdict = verdict
        self.calls = 0

    def check(self, script: dict[str, Any], previous: FactCheckReport | None = None) -> FactCheckReport:
        self.calls += 1
        return _report(script, self.verdict)


def _run_with_script(tmp_path: Path) -> tuple[Pipeline, Path]:
    settings = Settings()
    settings.output_dir = tmp_path
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    rs.RunState(topic="t").save(run_dir)
    (run_dir / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    return Pipeline(settings), run_dir


def test_false_claim_blocks_before_the_voice_until_accepted(tmp_path: Path) -> None:
    pipe, run_dir = _run_with_script(tmp_path)
    checker = FakeChecker("false")
    pipe._fact_checker = checker  # type: ignore[assignment]
    state = rs.RunState.load(run_dir)

    with pytest.raises(FactCheckBlocked, match="scène 1"):
        pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    assert rs.RunState.load(run_dir).steps["factcheck"].status == "failed"
    assert "Wikipédia" in (run_dir / rs.FACTCHECK_REPORT).read_text(encoding="utf-8")

    # Accepting reuses the stored report: no new (paid) search.
    report = pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=True)
    assert report is not None and report.accepted_by_user
    assert checker.calls == 1
    assert rs.RunState.load(run_dir).steps["factcheck"].status == "done"


def test_editing_the_text_triggers_a_new_check(tmp_path: Path) -> None:
    pipe, run_dir = _run_with_script(tmp_path)
    checker = FakeChecker("confirmed")
    pipe._fact_checker = checker  # type: ignore[assignment]
    state = rs.RunState.load(run_dir)
    pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    assert checker.calls == 1
    edited = json.loads(json.dumps(EXAMPLE))
    edited["scenes"][0]["text"] = "Autre texte."
    pipe._step_factcheck(run_dir, state, edited, force=False, accept=False)
    assert checker.calls == 2


def test_a_new_check_gets_the_previous_report_unless_forced(tmp_path: Path) -> None:
    """Editing a scene checks only that scene (previous report given); ``regenerate factcheck`` checks all."""
    pipe, run_dir = _run_with_script(tmp_path)
    seen: list[FactCheckReport | None] = []

    class Spy(FakeChecker):
        def check(self, script: dict[str, Any], previous: FactCheckReport | None = None) -> FactCheckReport:
            seen.append(previous)
            return super().check(script, previous)

    pipe._fact_checker = Spy("confirmed")  # type: ignore[assignment]
    state = rs.RunState.load(run_dir)
    pipe._step_factcheck(run_dir, state, EXAMPLE, force=False, accept=False)
    edited = json.loads(json.dumps(EXAMPLE))
    edited["scenes"][0]["text"] = "Autre texte."
    pipe._step_factcheck(run_dir, state, edited, force=False, accept=False)
    edited["scenes"][0]["text"] = "Encore un autre texte."
    pipe._step_factcheck(run_dir, state, edited, force=True, accept=False)
    assert seen[0] is None and seen[1] is not None and seen[2] is None
