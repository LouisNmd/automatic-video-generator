"""What one click on a stage or on a part of a scene writes, under the run lock."""

from __future__ import annotations

from pathlib import Path

from ..core import run_files, run_state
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


def start_without_clip_if_none(run_dir: Path) -> None:
    """When the app draws or assembles, « nothing chosen to animate yet » is written (#223, #481).

    Without it the selection stays ``None`` (every scene). A run that already has clips keeps its selection: those
    clips were wanted. Validating a scene writes nothing here: it changes no price.
    """
    clips = run_dir / CLIPS_DIR
    if clips.is_dir() and any(clips.glob("scene_*.mp4")):
        return
    if (run_dir / run_state.SCRIPT).is_file():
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
    run_dir: Path, settings: Settings, index: int
) -> tuple[list[dict[str, ScenePartState]], int | None, list[StageState]]:
    """Every part of one scene at once: the states, the next scene to open and the stages."""
    with run_lock(run_dir, "validate"):
        states, next_scene = validate_scene(run_dir, settings, index)
        return states, next_scene, stage_states(run_dir, settings)


def scene_part_click(
    run_dir: Path, settings: Settings, index: int, part: str, reopen: bool
) -> tuple[list[dict[str, ScenePartState]], list[StageState]]:
    """Validate or reopen one part of a scene."""
    with run_lock(run_dir, "validate"):
        (reopen_part if reopen else validate_part)(run_dir, settings, index, part)
        return scene_states(run_dir, settings), stage_states(run_dir, settings)
