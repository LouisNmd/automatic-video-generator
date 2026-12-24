"""The « Ambiance » stage (#407): time, place and palette settled before any drawing is paid."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core.run_state import RunState
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.validation import stage_states, validate_stage

from .conftest import requires_ffmpeg
from .test_validation import pipe  # noqa: F401


def _statuses(pipeline: Pipeline, run_dir: Path) -> dict[str, str]:
    return {view.stage: view.status for view in stage_states(run_dir, pipeline.settings)}


def _validate(pipeline: Pipeline, run_dir: Path, *stages: str) -> None:
    for stage in stages:
        validate_stage(run_dir, pipeline.settings, stage)


def _edit(run_dir: Path, **fields: Any) -> None:
    raw = json.loads((run_dir / "script.json").read_text("utf-8"))
    (run_dir / "script.json").write_text(json.dumps(raw | fields), "utf-8")


@requires_ffmpeg
def test_mood_is_validated_after_the_voice_and_holds_the_characters(pipe: Any) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="voice")
    assert _statuses(pipeline, run_dir)["mood"] == "to_validate"
    _validate(pipeline, run_dir, "script", "factcheck", "voice")
    assert _statuses(pipeline, run_dir)["cast"] == "locked"
    with pytest.raises(ValueError, match="Ambiance"):
        validate_stage(run_dir, pipeline.settings, "cast")
    pipeline.resume(run_dir, until="cast")
    # Characters drawn outside the order (CLI): the stage has no object, as for a run made before it.
    assert _statuses(pipeline, run_dir)["mood"] == "skipped"


@requires_ffmpeg
def test_a_validated_mood_stays_and_goes_stale_with_the_palette(pipe: Any) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="voice")
    _validate(pipeline, run_dir, "script", "factcheck", "voice", "mood")
    pipeline.resume(run_dir, until="cast")
    _validate(pipeline, run_dir, "cast")
    assert _statuses(pipeline, run_dir)["mood"] == "validated"
    _edit(run_dir, palette="cold")
    states = {view.stage: view for view in stage_states(run_dir, pipeline.settings)}
    assert states["mood"].status == "stale"
    assert states["mood"].stale_reason == "Ambiance modifiée depuis la validation"


@requires_ffmpeg
def test_an_old_video_with_characters_is_not_blocked(pipe: Any) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="cast")
    assert "mood" not in RunState.load(run_dir).validations
    _validate(pipeline, run_dir, "script", "factcheck", "voice", "cast")
    got = _statuses(pipeline, run_dir)
    assert got["mood"] == "skipped" and got["cast"] == "validated"
