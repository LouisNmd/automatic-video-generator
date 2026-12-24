"""Common style and description of an image are two parts of the key frame prompt (#293)."""

from __future__ import annotations

import json
from pathlib import Path

from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.visuals.prompts import (
    NO_TEXT,
    common_prompt,
    generated_keyframe_prompt,
    keyframe_prompt,
    scene_cast,
)

STYLE = "Flat cartoon."


def _script() -> Script:
    path = Path(__file__).parent.parent / "examples" / "script_example.json"
    return Script.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_a_scene_without_its_own_text_keeps_the_generated_prompt() -> None:
    script = _script()
    for scene in script.scenes:
        assert keyframe_prompt(STYLE, script, scene) == generated_keyframe_prompt(STYLE, script, scene)


def test_the_text_of_a_scene_no_longer_replaces_the_common_part() -> None:
    script = _script()
    scene = next(s for s in script.scenes if scene_cast(script, s)).model_copy(
        update={"image_prompt": "A quiet study."}
    )
    prompt = keyframe_prompt(STYLE, script, scene)

    common = common_prompt(STYLE, script)
    assert common.startswith(STYLE) and script.setting in common
    assert prompt.startswith(f"{common} A quiet study. ")
    assert prompt.index("A quiet study.") < prompt.index("reference images") < prompt.index(NO_TEXT)
    assert prompt.endswith(f"Vertical 9:16 cinematic frame. {NO_TEXT}")


def test_a_text_written_from_the_whole_prompt_does_not_get_the_common_part_twice() -> None:
    script = _script()
    scene = script.scenes[0]
    edited = scene.model_copy(update={"image_prompt": generated_keyframe_prompt(STYLE, script, scene) + " At dusk."})
    prompt = keyframe_prompt(STYLE, script, edited)

    assert prompt.count(STYLE) == 1
    assert prompt.count(NO_TEXT) == 1
    assert prompt.count("Vertical 9:16") == 1


def test_a_blank_text_is_no_text() -> None:
    script = _script()
    scene = script.scenes[0].model_copy(update={"image_prompt": "   "})
    assert keyframe_prompt(STYLE, script, scene) == generated_keyframe_prompt(STYLE, script, scene)
