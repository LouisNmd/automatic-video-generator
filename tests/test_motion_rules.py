"""Rules of ``shot.motion``, checked for a script written by Claude (``require_motion``)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.core.script_rules import validate_script

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))
GOOD_MOTION = "The king lifts his pen, holds it still for a moment, and his eyes slowly close."


def _with_motion(motion: str, characters: list[str] | None = None) -> Script:
    """Every scene has a valid motion, except scene 1 which gets ``motion``."""
    raw = copy.deepcopy(EXAMPLE)
    for scene in raw["scenes"]:
        scene["shot"]["motion"] = GOOD_MOTION
    raw["scenes"][1]["shot"]["motion"] = motion
    if characters is not None:
        raw["scenes"][1]["shot"]["characters"] = characters
    return Script.model_validate(raw)


def _problems(script: Script) -> list[str]:
    return validate_script(script, Settings(), require_motion=True)


def test_a_generated_scene_without_motion_is_refused() -> None:
    problems = _problems(Script.model_validate(EXAMPLE))
    assert any("shot.motion vide" in problem for problem in problems)


def test_a_motion_of_the_right_length_is_accepted() -> None:
    assert not [p for p in _problems(_with_motion(GOOD_MOTION)) if "shot.motion" in p]


def test_a_motion_that_is_too_short_or_too_long_is_refused() -> None:
    assert any("scène 1 : shot.motion fait 3 mots" in p for p in _problems(_with_motion("The king waves."))), (
        "too short"
    )
    long = " ".join(["word"] * 41)
    assert any("scène 1 : shot.motion fait 41 mots" in p for p in _problems(_with_motion(long))), "too long"


def test_a_character_named_in_the_motion_must_be_on_screen() -> None:
    script = _with_motion("The king lifts his pen while edward turns towards the window.", characters=["roi"])
    problems = [p for p in _problems(script) if "cité dans shot.motion" in p]
    assert problems == ["scène 1 : « edward » est cité dans shot.motion mais n'est pas dans shot.characters"]


def test_the_previous_format_is_still_valid_in_the_editor() -> None:
    assert not [p for p in validate_script(Script.model_validate(EXAMPLE), Settings()) if "motion" in p]


def test_the_system_prompt_asks_for_a_frame_and_a_motion() -> None:
    text = Path("prompts/script_system.txt").read_text(encoding="utf-8")
    assert "`frame`" in text and "`motion`" in text
    assert "bougent peu" not in text
