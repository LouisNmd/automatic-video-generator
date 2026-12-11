"""Optional varied pacing: short stakes, a longer scene before the payoff (ticket #116)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.config import Settings
from video_pipeline.rhythm import pacing_problems
from video_pipeline.script_generator import ScriptGenerator
from video_pipeline.script_models import Script, validate_script

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _script(stakes_words: int, before_payoff_words: int) -> Script:
    data = copy.deepcopy(EXAMPLE)
    for scene in data["scenes"]:
        if scene["beat"] == "stakes":
            scene["text"] = " ".join(["mot"] * stakes_words) + "."
    payoff = next(i for i, s in enumerate(data["scenes"]) if s["beat"] == "payoff")
    data["scenes"][payoff - 1]["text"] = " ".join(["mot"] * before_payoff_words) + "."
    return Script.model_validate(data)


def test_the_default_is_regular_and_changes_nothing() -> None:
    settings = Settings()
    assert settings.project.pacing == "regular"
    assert pacing_problems(_script(11, 4), "regular") == []
    prompt = ScriptGenerator(settings, llm=object())._user_prompt("Le roi")  # type: ignore[arg-type]
    assert "Rythme varié" not in prompt


def test_varied_asks_the_model_for_short_stakes_and_warns_about_the_clip_minimum() -> None:
    settings = Settings()
    settings.project.pacing = "varied"
    prompt = ScriptGenerator(settings, llm=object())._user_prompt("Le roi")  # type: ignore[arg-type]
    assert "Rythme varié" in prompt and "montée de stakes" in prompt
    assert f"{settings.clips.min_duration} secondes" in prompt


def test_varied_refuses_a_scene_before_the_payoff_that_is_not_longer_than_the_stakes() -> None:
    problems = pacing_problems(_script(8, 9), "varied")
    assert len(problems) == 1 and "rythme varié" in problems[0]


def test_varied_accepts_short_stakes_then_a_longer_scene() -> None:
    assert pacing_problems(_script(7, 16), "varied") == []


def test_a_script_written_by_claude_is_checked_only_in_varied_mode() -> None:
    script = _script(11, 8)
    regular = Settings()
    varied = Settings()
    varied.project.pacing = "varied"
    assert not any("rythme varié" in p for p in validate_script(script, regular, require_motion=True))
    assert any("rythme varié" in p for p in validate_script(script, varied, require_motion=True))
    # A script edited by hand is never blocked by it.
    assert not any("rythme varié" in p for p in validate_script(script, varied))


def test_the_setting_has_a_french_label() -> None:
    from video_pipeline.app.settings_form import LABELS

    assert LABELS["project.pacing"][0] == "Rythme des scènes"
