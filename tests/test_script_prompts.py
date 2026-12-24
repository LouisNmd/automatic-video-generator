"""Prompts written by the user in the app: they replace the generated prompt, and nothing else changes."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.core.script_models import Script
from video_pipeline.engines.images.visuals.prompts import (
    common_prompt,
    generated_keyframe_prompt,
    generated_motion_prompt,
    keyframe_prompt,
    motion_prompt,
)
from video_pipeline.workflow.editing import (
    MAX_PROMPT_CHARS,
    ScenePatch,
    ScriptPatch,
    apply_patch,
    check_script,
    keep_original,
    read_original,
)

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _script() -> Script:
    return Script.model_validate(copy.deepcopy(EXAMPLE))


def test_a_user_image_prompt_replaces_the_generated_one_and_keeps_the_references() -> None:
    script = _script()
    scene = script.scenes[0].model_copy(update={"image_prompt": "A quiet royal study at dawn."})
    prompt = keyframe_prompt("style", script, scene)
    # The common part (style, palette, era) is always sent first (#293), then the text of the person.
    assert prompt.startswith(f"{common_prompt('style', script)} A quiet royal study at dawn.")
    assert "Reference image 1 shows" in prompt, "the characters are still sent as references"
    assert "Film frame" not in prompt, "the generated part is replaced"


def test_without_a_user_text_the_prompt_is_exactly_the_generated_one() -> None:
    script = _script()
    scene = script.scenes[0]
    assert keyframe_prompt("style", script, scene) == generated_keyframe_prompt("style", script, scene)
    blank = scene.model_copy(update={"image_prompt": "   ", "motion_prompt": ""})
    assert keyframe_prompt("style", script, blank) == generated_keyframe_prompt("style", script, blank)
    assert motion_prompt(script, blank) == generated_motion_prompt(script, blank)


def test_a_user_motion_prompt_keeps_the_silence_rule() -> None:
    script = _script()
    scene = script.scenes[0].model_copy(update={"motion_prompt": "Slow breath, the hand tightens."})
    prompt = motion_prompt(script, scene)
    assert prompt.startswith("Slow breath, the hand tightens.")
    assert "No speech" in prompt and "no on-screen text" in prompt


def test_claude_never_sees_the_editor_fields() -> None:
    schema = json.dumps(Script.model_json_schema())
    assert "image_prompt" not in schema and "motion_prompt" not in schema


def test_generation_writes_no_empty_editor_fields() -> None:
    dumped = Script.model_validate(copy.deepcopy(EXAMPLE)).model_dump(
        exclude={"scenes": {"__all__": {"image_prompt", "motion_prompt"}}}
    )
    assert all("image_prompt" not in scene for scene in dumped["scenes"])


def test_the_patch_sets_then_gives_back_the_generated_prompts() -> None:
    raw = copy.deepcopy(EXAMPLE)
    edited = apply_patch(raw, ScriptPatch(scenes=[ScenePatch(index=0, image_prompt="  Une cour.  ")]))
    assert edited["scenes"][0]["image_prompt"] == "Une cour."
    back = apply_patch(edited, ScriptPatch(scenes=[ScenePatch(index=0, image_prompt="", motion_prompt="")]))
    assert back["scenes"][0]["image_prompt"] is None and back["scenes"][0]["motion_prompt"] is None
    assert back["scenes"][1] == EXAMPLE["scenes"][1], "other scenes are untouched"


def test_the_script_before_the_first_edit_is_kept_once(tmp_path: Path) -> None:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    assert read_original(tmp_path) is None
    keep_original(tmp_path)
    (tmp_path / rs.SCRIPT).write_text(json.dumps({"title": "changé"}), encoding="utf-8")
    keep_original(tmp_path)
    assert read_original(tmp_path) == EXAMPLE, "the second edit does not overwrite the original"


def test_a_long_prompt_is_a_warning_not_a_refusal() -> None:
    raw = copy.deepcopy(EXAMPLE)
    raw["scenes"][0]["image_prompt"] = "x" * (MAX_PROMPT_CHARS + 1)
    check = check_script(raw, Settings())
    assert check.valid
    assert any("prompt d'image très long" in problem for problem in check.problems)


def test_audio_tags_are_directions_not_words() -> None:
    from video_pipeline.core.script_models import spoken_words, word_count

    assert spoken_words("Le roi [sighs] mange [laughs].") == ["Le", "roi", "mange."]
    script = _script()
    script.scenes[0] = script.scenes[0].model_copy(update={"text": "Il part [pause] pour toujours."})
    assert word_count(script) == sum(len(spoken_words(s.text)) for s in script.scenes)


def test_setting_and_palette_are_patched_and_a_wrong_palette_is_refused() -> None:
    raw = copy.deepcopy(EXAMPLE)
    edited = apply_patch(raw, ScriptPatch(setting="  France, 1789 ", palette="cold"))
    assert edited["setting"] == "France, 1789" and edited["palette"] == "cold"
    check = check_script({**edited, "palette": "neon"}, Settings())
    assert not check.valid
