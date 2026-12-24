"""What one click on a stage or on a part of a scene writes, under the run lock."""

from __future__ import annotations

from pathlib import Path

from ..core import run_files
from ..core.config import Settings
from ..core.run_lock import run_lock
from ..core.run_state import CLIPS_DIR
from ..engines.clips.generator import ClipGenerator
from .scene_actions import reopen_part, validate_part, validate_scene
from .scene_validation import ScenePartState, scene_states
from .validation import StageState, stage_states, validate_stage


def _start_with_no_scene_chosen(run_dir: Path) -> None:
    """Once the key frames are validated, the app starts the animation with no scene chosen.

    The engine's rule stays ``None`` = every scene (CLI, agents); only the app writes the explicit empty list,
    so that nothing is animated, and paid, before the user ticked the scenes. A choice already made is kept.
    """

    clips = run_dir / CLIPS_DIR
    if ClipGenerator.selection(clips) is None:
        count = len(run_files.read_script(run_dir).get("scenes") or [])
        ClipGenerator.set_selection(clips, [], count)


def _start_without_clip_if_none(run_dir: Path) -> None:
    """Validating an image one by one also means « nothing chosen to animate yet » (#223).

    Without it the selection stays ``None`` (every scene) and a later assembly would plan paid clips nobody asked
    for. A run that already has clips keeps its selection: those clips were wanted.
    """
    clips = run_dir / CLIPS_DIR
    if clips.is_dir() and any(clips.glob("scene_*.mp4")):
        return
    _start_with_no_scene_chosen(run_dir)


def validate_stage_click(run_dir: Path, settings: Settings, stage: str, accept_factcheck: bool) -> list[StageState]:
    """« Valider » of a stage. Raises ``ValueError`` when the stage cannot be validated."""
    with run_lock(run_dir, "validate"):
        states = validate_stage(run_dir, settings, stage, accept_factcheck)
        if stage == "keyframes":
            _start_with_no_scene_chosen(run_dir)
            states = stage_states(run_dir, settings)
    return states


def validate_scene_click(
    run_dir: Path, settings: Settings, index: int, image_made: bool
) -> tuple[list[dict[str, ScenePartState]], int | None, list[StageState]]:
    """Every part of one scene at once: the states, the next scene to open and the stages."""
    with run_lock(run_dir, "validate"):
        # Same rule as validating an image alone (#223), but only once the image exists: a refused
        # request writes nothing.
        if image_made:
            _start_without_clip_if_none(run_dir)
        states, next_scene = validate_scene(run_dir, settings, index)
        return states, next_scene, stage_states(run_dir, settings)


def scene_part_click(
    run_dir: Path, settings: Settings, index: int, part: str, reopen: bool
) -> tuple[list[dict[str, ScenePartState]], list[StageState]]:
    """Validate or reopen one part of a scene."""
    with run_lock(run_dir, "validate"):
        if part == "image" and not reopen:
            _start_without_clip_if_none(run_dir)
        (reopen_part if reopen else validate_part)(run_dir, settings, index, part)
        return scene_states(run_dir, settings), stage_states(run_dir, settings)
