"""The emotion a video aims at (#114): schema, validation, edits, suggestions, old scripts."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import EMOTION_LABELS, EMOTIONS, Script
from video_pipeline.core.script_rules import validate_script
from video_pipeline.engines.themes.theme_suggester import Theme, ThemeList, ThemeSuggester
from video_pipeline.workflow.editing import ScriptPatch, apply_patch

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
PROMPT = Path("prompts/script_system.txt").read_text(encoding="utf-8")


def test_the_schema_has_the_three_emotions_before_the_title() -> None:
    schema = Script.model_json_schema()
    fields = list(schema["properties"])
    assert fields.index("emotion") < fields.index("title"), "chosen before anything is written"
    assert fields.index("fit") < fields.index("emotion")
    options = json.dumps(schema["properties"]["emotion"])
    for emotion in EMOTIONS:
        assert emotion in options
    assert set(EMOTION_LABELS) == set(EMOTIONS)


def test_the_example_has_an_emotion_and_is_valid_for_a_script_just_written() -> None:
    script = Script.model_validate(EXAMPLE)
    assert script.emotion == "surprise"
    assert not any("emotion" in p for p in validate_script(script, Settings(), require_motion=True))


def test_an_unknown_emotion_is_refused() -> None:
    data = copy.deepcopy(EXAMPLE)
    data["emotion"] = "colère"
    with pytest.raises(ValueError):
        Script.model_validate(data)


def test_an_older_script_without_emotion_is_still_readable_and_never_blocked() -> None:
    data = copy.deepcopy(EXAMPLE)
    del data["emotion"]
    script = Script.model_validate(data)
    assert script.emotion is None
    assert validate_script(script, Settings()) == []  # a script edited by hand or an old one is never blocked
    assert any("emotion absente" in p for p in validate_script(script, Settings(), require_motion=True))


def test_the_app_can_set_change_and_clear_the_emotion() -> None:
    raw = copy.deepcopy(EXAMPLE)
    assert apply_patch(raw, ScriptPatch(emotion="awe"))["emotion"] == "awe"
    assert apply_patch(raw, ScriptPatch())["emotion"] == "surprise", "None = unchanged"
    assert "emotion" not in apply_patch(raw, ScriptPatch(emotion=""))
    with pytest.raises(ValueError, match="Émotion inconnue"):
        apply_patch(raw, ScriptPatch(emotion="indignation"))
    old = copy.deepcopy(EXAMPLE)
    del old["emotion"]
    assert "emotion" not in apply_patch(old, ScriptPatch(title="Autre titre")), "an old script stays without one"


def test_the_prompt_asks_for_an_emotion_with_the_guardrail() -> None:
    assert "`emotion`" in PROMPT and "awe (émerveillement), surprise ou tension" in PROMPT
    assert "jamais de colère fabriquée" in PROMPT.lower() or "Jamais de colère fabriquée" in PROMPT


class _LLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def parse(self, system: str, user: str, schema: type, **kwargs: Any) -> ThemeList:
        self.prompts += [system, user]
        if schema is not ThemeList:
            raise ValueError("pas de relecture")
        return ThemeList(themes=[Theme(title="Le roi", subject="S", angle="A", context="C", emotion="awe")])


def test_each_suggestion_tells_the_emotion_it_can_cause(tmp_path: Path) -> None:
    llm = _LLM()
    settings = Settings()
    settings.output_dir = tmp_path
    themes = ThemeSuggester(settings, llm).suggest(1).themes  # type: ignore[arg-type]
    assert themes[0].emotion == "awe"
    system = llm.prompts[0].lower()
    assert "émerveillement, surprise ou tension" in system and "pas de colère fabriquée" in system
    assert "emotion" in Theme.model_json_schema()["properties"]
    assert Theme(title="T", subject="S", angle="A", context="C").emotion == "surprise", (
        "an answer without emotion still loads"
    )


def test_the_run_detail_exposes_the_emotion(tmp_path: Path) -> None:
    from video_pipeline.app.run_detail import build_detail
    from video_pipeline.core import run_state as rs

    from .test_run_page import full_run

    run = full_run(tmp_path / "output")
    script = json.loads((run / rs.SCRIPT).read_text(encoding="utf-8"))
    assert build_detail(run, Settings()).emotion is None, "an older script has none"
    script["emotion"] = "tension"
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    assert build_detail(run, Settings()).emotion == "tension"
