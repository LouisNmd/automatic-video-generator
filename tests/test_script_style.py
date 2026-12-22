"""The style pass on a new script and the « writing style » setting (#369). No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from video_pipeline import run_state as rs
from video_pipeline.app import editing
from video_pipeline.config import ProjectConfig, Settings
from video_pipeline.planning import plan_new_video
from video_pipeline.script_rewrite import RewriteAnswer
from video_pipeline.script_style import fact_problem, numbers_in

from .test_script_review import CLEAR, WritingLLM, _generate, _proposed, _script


def test_numbers_are_the_same_in_words_and_digits() -> None:
    assert numbers_in("En mille neuf cent quatre, un homme court dix-sept kilomètres.") == {1904, 17}
    assert numbers_in("En 1904, il court 17 kilomètres.") == {1904, 17}


def test_fact_guard() -> None:
    names = {"Lorz", "Saint-Louis"}
    before = "À Saint-Louis, Lorz court neuf kilomètres."
    assert fact_problem(before, "Lorz, à Saint-Louis, avale neuf kilomètres.", names) is None
    assert fact_problem("Puis il monte.", "Puis Lorz monte.", names) is None  # a name of the script for a pronoun
    assert "nombre" in str(fact_problem(before, "À Saint-Louis, Lorz court dix kilomètres.", names))
    assert "Saint-Louis" in str(fact_problem(before, "Là-bas, Lorz court neuf kilomètres.", names))
    assert "Boston" in str(fact_problem(before, "À Saint-Louis puis Boston, Lorz court neuf kilomètres.", names))


def test_writing_style_is_limited_and_may_be_empty() -> None:
    assert ProjectConfig(writing_style="").writing_style == ""
    with pytest.raises(ValidationError, match="1000 caractères"):
        ProjectConfig(writing_style="a" * 1001)


def test_the_prompt_no_longer_asks_for_choppy_sentences() -> None:
    prompt = Path("prompts/script_system.txt").read_text(encoding="utf-8")
    for old in ("une phrase courte, deux au maximum", "Phrases courtes, verbes", "Points pour les phrases courtes"):
        assert old not in prompt
    assert "Newton" not in prompt


def test_the_hook_follows_scene_one_after_a_manual_edit(tmp_path: Path) -> None:
    raw = {"hook": "Ancienne accroche", "scenes": [{"text": "Ancienne accroche. Suite."}]}
    (tmp_path / "script.json").write_text(json.dumps(raw), encoding="utf-8")
    editing.save_script(tmp_path, {"hook": "Ancienne accroche", "scenes": [{"text": "Nouvelle accroche ? Suite."}]})
    assert json.loads((tmp_path / "script.json").read_text(encoding="utf-8"))["hook"] == "Nouvelle accroche"


def _run(tmp_path: Path, style: RewriteAnswer | Exception, settings: Settings | None = None) -> tuple[Any, WritingLLM]:
    llm = WritingLLM([_script()], [CLEAR])
    llm.style = style
    return _generate(tmp_path, llm, settings), llm


def test_the_new_text_is_kept_with_its_trigger_and_the_hook_follows(tmp_path: Path) -> None:
    text = "Un roi repose sa plume. Car il vient de renoncer à tout un empire."
    data, llm = _run(tmp_path, RewriteAnswer(scenes=[_proposed(0, text, trigger="plume")]))
    assert data["scenes"][0]["text"] == text and data["scenes"][0]["staging"]["trigger"] == "plume"
    assert data["scenes"][0]["emphasis"] == "plume"
    assert data["hook"] == "Un roi repose sa plume"
    assert llm.calls == ["script", "style", "review"]
    draft = json.loads((tmp_path / rs.DRAFT_SCRIPT).read_text(encoding="utf-8"))
    assert draft["scenes"][0]["text"] != text


@pytest.mark.parametrize(
    "text",
    [
        "Angleterre, janvier 1937, et Edward VIII devient roi.",  # another year
        "En janvier 1936, là-bas, un prince devient roi.",  # names lost
    ],
)
def test_a_scene_whose_facts_move_keeps_its_first_text(tmp_path: Path, text: str) -> None:
    data, _ = _run(tmp_path, RewriteAnswer(scenes=[_proposed(1, text)]))
    assert data["scenes"][1]["text"] == _script().scenes[1].text


def test_a_broken_rule_or_a_failed_call_keeps_the_draft(tmp_path: Path) -> None:
    long = _script().scenes[0].text + " " + "et encore " * 20
    for style in (RewriteAnswer(scenes=[_proposed(0, long)]), RuntimeError("panne")):
        data, _ = _run(tmp_path, style)
        assert data["scenes"][0]["text"] == _script().scenes[0].text


def test_the_pass_can_be_switched_off_and_the_style_reaches_the_calls(tmp_path: Path) -> None:
    settings = Settings()
    settings.project.writing_style = "Très conté, merci."
    _, llm = _run(tmp_path, RewriteAnswer(scenes=[]), settings)
    assert all("Très conté, merci." in llm.users[i] for i in (0, 1))
    settings.project.style_pass = False
    _, llm = _run(tmp_path, RewriteAnswer(scenes=[]), settings)
    assert llm.calls == ["script", "review"] and not (tmp_path / rs.DRAFT_SCRIPT).exists()


def test_the_pass_is_in_the_estimate_of_a_new_video() -> None:
    settings = Settings()
    with_pass = plan_new_video(settings)
    settings.project.style_pass = False
    without = plan_new_video(settings)
    assert "Passe de style" in str(with_pass) and "Passe de style" not in str(without)
