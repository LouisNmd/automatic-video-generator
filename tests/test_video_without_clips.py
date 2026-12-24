"""A video with no AI clip goes all the way to « Publication » (#223). No network."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from video_pipeline.app.server import AppContext
from video_pipeline.core import run_state as rs
from video_pipeline.core.config import Settings
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.workflow.planning import plan_run
from video_pipeline.workflow.scene_validation import validate_part
from video_pipeline.workflow.validation import stage_states, validate_stage

from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support  # noqa: F401
from .test_scene_validation import _clip, _mk, _no_factcheck, _no_redo, _run, _validated_upstream  # noqa: F401


def _stages(run: Path, settings: Settings) -> dict[str, str]:
    return {view.stage: view.status for view in stage_states(run, settings)}


def _all_2d(run: Path, settings: Settings) -> None:
    """Every image and every montage validated one by one, with no clip chosen."""
    ClipGenerator.set_selection(_mk(run), [], 3)
    for i in range(3):
        validate_part(run, settings, i, "image")
    for i in range(3):
        validate_part(run, settings, i, "montage")


def test_no_scene_animated_makes_clips_pointless_and_unlocks_assemble(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    _all_2d(run, settings)
    stages = _stages(run, settings)
    assert stages["keyframes"] == "validated"
    assert stages["clips"] == "skipped"
    assert stages["assemble"] == "ready"


def test_an_assembled_video_can_be_validated_and_opens_publication(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    _all_2d(run, settings)
    (run / rs.FINAL).write_bytes(b"video")
    assert _stages(run, settings)["assemble"] == "to_validate"
    validate_stage(run, settings, "assemble")
    stages = _stages(run, settings)
    assert stages["assemble"] == "validated"
    assert stages["publish"] == "ready"


def test_a_scene_back_in_clip_mode_makes_the_animation_count_again(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    _all_2d(run, settings)
    ClipGenerator.set_selection(_mk(run), [1], 3)
    stages = _stages(run, settings)
    assert stages["clips"] != "skipped"
    assert stages["assemble"] == "locked"


def test_a_mixed_video_still_waits_for_its_clip(tmp_path: Path) -> None:
    run = _run(tmp_path)
    (run / rs.FINAL).unlink()
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    ClipGenerator.set_selection(_mk(run), [1], 3)
    for i in range(3):
        validate_part(run, settings, i, "image")
    for i in (0, 2):
        validate_part(run, settings, i, "montage")
    stages = _stages(run, settings)
    assert stages["clips"] != "skipped"
    assert stages["assemble"] == "locked"


def test_the_plan_of_an_empty_selection_has_no_clip_and_no_empty_list(tmp_path: Path) -> None:
    run = _run(tmp_path)
    ClipGenerator.set_selection(_mk(run), [], 3)
    plan = plan_run(run, Settings(), "assemble")
    notes = " ".join(plan.notes)
    assert "Seules les scènes  " not in notes
    assert "Aucune scène n'est choisie" in notes
    assert not [item for item in plan.items if item.step == "clips"]
    assert not plan.scenes


def test_validating_one_image_in_the_app_fixes_an_empty_selection(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _run(workdir)
    for clip in (run / rs.CLIPS_DIR).glob("scene_*.mp4") if (run / rs.CLIPS_DIR).is_dir() else []:
        clip.unlink()
    assert ClipGenerator.selection(run / rs.CLIPS_DIR) is None
    base = f"/api/runs/{run.name}/scenes"
    assert http.post(f"{base}/0/image/validate").status_code == 200
    assert ClipGenerator.selection(run / rs.CLIPS_DIR) == []


def test_a_run_that_already_has_clips_keeps_its_selection(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = _run(workdir)
    _clip(run, 1)
    base = f"/api/runs/{run.name}/scenes"
    assert http.post(f"{base}/0/image/validate").status_code == 200
    assert ClipGenerator.selection(run / rs.CLIPS_DIR) is None


@pytest.mark.parametrize("part", ["image"])
def test_the_existing_validation_by_stage_is_unchanged(tmp_path: Path, part: str) -> None:
    """A run validated stage by stage, with no scene validation, keeps its states."""
    run = _run(tmp_path)
    settings = _no_factcheck()
    _validated_upstream(run, settings)
    assert _stages(run, settings)["clips"] != "skipped"
