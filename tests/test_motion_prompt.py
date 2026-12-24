"""The animation prompt of a scene: the whole action when the scene has a motion, the previous prompt otherwise.

A script of the previous format (no motion) must keep exactly its previous prompt: its clips are not
made again, and nothing is paid for them.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.visuals.prompts import generated_motion_prompt, motion_prompt

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))

PREVIOUS_PROMPT = (
    "2D cel-animated shot in the exact style of the first frame: bold ink outlines, crosshatch shading, "
    "flat painted background, same character design and palette. Close-up: a hand. "
    "Limited animation: held pose with subtle movement (breath, blink, hand, hair, cloth, smoke, snow). "
    "Static camera. Cinematic framing. Characters keep the same faces and clothes for the whole shot. "
    "No speech, no lip-sync, no on-screen text, no logos, no watermark."
)


def _script(motion: str | None = None, camera: str = "static") -> Script:
    raw = copy.deepcopy(EXAMPLE)
    scene = raw["scenes"][0]
    scene["shot"] = {"action": "Close-up: a hand.", "characters": [], "camera": camera, "light": ""}
    if motion is not None:
        scene["shot"] = {
            "frame": "Close-up: a hand.",
            "motion": motion,
            "characters": [],
            "camera": camera,
            "light": "",
        }
    return Script.model_validate(raw)


def test_a_scene_of_the_previous_format_keeps_its_prompt() -> None:
    script = _script()
    assert generated_motion_prompt(script, script.scenes[0]) == PREVIOUS_PROMPT
    assert motion_prompt(script, script.scenes[0]) == PREVIOUS_PROMPT


def test_a_scene_with_a_motion_animates_the_whole_action() -> None:
    script = _script(motion="The hand lifts a pen and holds it still.")
    prompt = generated_motion_prompt(script, script.scenes[0])
    assert "Starting from the first frame: The hand lifts a pen and holds it still." in prompt
    assert "Play the whole action in one continuous take, then end on a held pose." in prompt
    assert "Limited animation" not in prompt
    assert "No speech, no lip-sync" in prompt


def test_the_previous_prompt_can_be_forced_for_a_comparison() -> None:
    script = _script(motion="The hand lifts a pen and holds it still.")
    assert generated_motion_prompt(script, script.scenes[0], "legacy") == PREVIOUS_PROMPT


def test_a_motion_written_by_the_user_still_replaces_the_generated_one() -> None:
    script = _script(motion="The hand lifts a pen.")
    scene = script.scenes[0].model_copy(update={"motion_prompt": "Slow breath, the hand tightens."})
    prompt = motion_prompt(script, scene)
    assert prompt.startswith("Slow breath, the hand tightens.")
    assert "No speech, no lip-sync" in prompt
