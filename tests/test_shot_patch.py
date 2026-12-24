"""The app's shot edits: the frame and the motion are separate, and a frame edit drops the old ``action``."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from video_pipeline.core.script_models import Script
from video_pipeline.workflow.editing import ScenePatch, ScriptPatch, ShotPatch, apply_patch

EXAMPLE: dict[str, Any] = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def test_a_motion_edit_leaves_the_frame_alone() -> None:
    raw = copy.deepcopy(EXAMPLE)
    raw["scenes"][0]["shot"] = {
        "frame": "A hand on a desk.",
        "motion": "",
        "characters": [],
        "camera": "static",
        "light": "",
    }
    edited = apply_patch(raw, ScriptPatch(scenes=[ScenePatch(index=0, shot=ShotPatch(motion="The hand lifts a pen."))]))
    shot = edited["scenes"][0]["shot"]
    assert shot["frame"] == "A hand on a desk." and shot["motion"] == "The hand lifts a pen."


def test_a_frame_edit_on_an_old_script_drops_its_action() -> None:
    raw = copy.deepcopy(EXAMPLE)
    edited = apply_patch(raw, ScriptPatch(scenes=[ScenePatch(index=0, shot=ShotPatch(frame="A quiet study."))]))
    shot = edited["scenes"][0]["shot"]
    assert shot["frame"] == "A quiet study."
    assert "action" not in shot
    Script.model_validate(edited)  # still a valid script, with no motion yet


def test_the_motion_of_an_old_script_is_empty_until_written() -> None:
    script = Script.model_validate(copy.deepcopy(EXAMPLE))
    assert all(scene.shot.motion == "" for scene in script.scenes)
