"""The shot is split in two: the first frame (``frame``) and what happens in the scene (``motion``).

Scripts of the previous format have one ``action``: it is read as the frame, so their prompts, their
cache keys and their clips do not change. The schema given to Claude shows ``frame`` and ``motion`` only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.core.script_rules import validate_script
from video_pipeline.engines.images.visuals.prompts import generated_keyframe_prompt

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _shot_schema() -> dict[str, Any]:
    return Script.model_json_schema()["$defs"]["Shot"]


def test_an_action_from_the_previous_format_is_the_first_frame() -> None:
    script = Script.model_validate(EXAMPLE)
    shot = script.scenes[0].shot
    assert shot.frame == EXAMPLE["scenes"][0]["shot"]["action"]
    assert shot.motion == ""


def test_a_saved_script_has_a_frame_and_a_motion_but_no_action() -> None:
    dumped = Script.model_validate(EXAMPLE).model_dump(mode="json")
    for scene in dumped["scenes"]:
        assert "action" not in scene["shot"]
        assert set(scene["shot"]) >= {"frame", "motion", "characters", "camera", "light"}


def test_the_schema_given_to_claude_asks_for_a_frame_and_a_motion() -> None:
    shot = _shot_schema()
    assert {"frame", "motion"} <= set(shot["required"])
    assert "action" not in shot["properties"]


def test_a_new_script_keeps_its_frame_and_motion() -> None:
    raw = json.loads(json.dumps(EXAMPLE))
    raw["scenes"][0]["shot"] = {
        "frame": "Close-up: a trembling hand puts down a pen.",
        "motion": "The hand slowly lifts the pen and holds it still.",
        "characters": ["edward"],
        "camera": "static",
        "light": "grey window light",
    }
    shot = Script.model_validate(raw).scenes[0].shot
    assert shot.frame.startswith("Close-up")
    assert shot.motion.startswith("The hand")


def test_the_key_frame_prompt_of_an_old_script_is_unchanged() -> None:
    script = Script.model_validate(EXAMPLE)
    prompt = generated_keyframe_prompt("style", script, script.scenes[0])
    assert f"Film frame: {EXAMPLE['scenes'][0]['shot']['action'].rstrip('.')}." in prompt


def test_an_empty_frame_is_a_problem() -> None:
    raw = json.loads(json.dumps(EXAMPLE))
    raw["scenes"][0]["shot"] = {"frame": "  ", "motion": "", "characters": [], "camera": "static", "light": ""}
    problems = validate_script(Script.model_validate(raw), Settings())
    assert any("shot.frame vide" in problem for problem in problems)
