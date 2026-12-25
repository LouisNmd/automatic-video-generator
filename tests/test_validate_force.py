"""``video-gen validate --force`` (#352): unblock a video stuck by a bug, without repairing anything."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.cli import build_parser, run_command
from video_pipeline.core import run_state as rs
from video_pipeline.core.clip_index import ClipsIndex
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport, script_hash
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.scene_actions import reopen_part
from video_pipeline.workflow.validation import force_stage, stage_states, validate_stage

from .conftest import requires_ffmpeg
from .test_validation import _validate_in_order, pipe, statuses  # noqa: F401

pytestmark = requires_ffmpeg
Pipe = tuple[Pipeline, dict[str, list[Any]]]


def forced(run_dir: Path, pipeline: Pipeline) -> list[str]:
    return [view.stage for view in stage_states(run_dir, pipeline.settings) if view.forced]


def test_a_stale_stage_is_forced_until_a_file_changes(pipe: Pipe) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    _validate_in_order(pipeline.settings, run_dir, ["script", "factcheck", "voice", "cast", "keyframes"])
    raw = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    raw["scenes"][0]["shot"]["action"] += " under the rain"  # the key frame would be drawn again
    (run_dir / rs.SCRIPT).write_text(json.dumps(raw), encoding="utf-8")
    assert statuses(run_dir, pipeline.settings)["keyframes"] == "stale"

    result = pipeline.force_validate(run_dir, "keyframes")
    assert "keyframes" in result.forced and "keyframes" in result.redo  # said: running it again pays
    assert statuses(run_dir, pipeline.settings)["keyframes"] == "validated"
    assert "keyframes" in forced(run_dir, pipeline)
    assert "(validée de force)" in pipeline.status(run_dir)

    image = run_dir / rs.VISUALS_DIR / "scene_01.png"
    image.write_bytes(image.read_bytes() + b"x")
    assert statuses(run_dir, pipeline.settings)["keyframes"] == "stale"


def test_the_earlier_stages_are_forced_and_nothing_is_written_when_one_was_never_made(pipe: Pipe) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet", until="voice")
    with pytest.raises(ValueError, match=r"Personnages.*rien produit"):
        force_stage(run_dir, pipeline.settings, "cast")
    assert rs.RunState.load(run_dir).validations == {}
    args = build_parser().parse_args(["validate", str(run_dir), "voice", "--force"])
    assert run_command(args, pipeline.settings)["forced"] == ["script", "factcheck", "voice"]
    assert statuses(run_dir, pipeline.settings)["voice"] == "validated"
    validate_stage(run_dir, pipeline.settings, "voice")  # an ordinary validation takes the mark away
    assert not rs.RunState.load(run_dir).validations["voice"].forced


def test_false_facts_still_need_to_be_accepted(pipe: Pipe) -> None:  # noqa: F811
    pipeline, _ = pipe
    pipeline.settings.factcheck.enabled = True
    pipeline.settings.factcheck.block_on_false = True
    run_dir = pipeline.generate_assets("sujet", until="script")
    raw = pipeline._load_script(run_dir)
    check = ClaimCheck(scene=1, claim="Faux", verdict="false", explanation="non", correction="", source_numbers=[])
    FactCheckReport(script_hash=script_hash(raw), checks=[check], sources=[]).save(run_dir / rs.FACTCHECK)
    with pytest.raises(ValueError, match="accept-factcheck"):
        force_stage(run_dir, pipeline.settings, "factcheck")
    assert rs.RunState.load(run_dir).validations == {}
    assert force_stage(run_dir, pipeline.settings, "factcheck", True).forced == ["script", "factcheck"]


def test_the_assembly_locked_by_a_missing_image_is_only_unlocked(pipe: Pipe) -> None:  # noqa: F811
    pipeline, _ = pipe
    run_dir = pipeline.generate_assets("sujet")
    pipeline.settings.clips.enabled = True
    (run_dir / "clips").mkdir(exist_ok=True)
    ClipGenerator.save_index(run_dir / "clips", ClipsIndex(selected=[]))  # stills only: no clip is wanted
    _validate_in_order(pipeline.settings, run_dir, ["script", "factcheck", "voice", "cast"])
    for image in (run_dir / "visuals").glob("scene_01.*"):
        image.unlink()
    assert statuses(run_dir, pipeline.settings)["assemble"] == "locked"

    result = force_stage(run_dir, pipeline.settings, "assemble")
    assert result.unlocked and "assemble" not in result.forced
    got = statuses(run_dir, pipeline.settings)
    assert got["keyframes"] == "ready" and got["assemble"] == "ready", "the missing image is still to draw"
    reopen_part(run_dir, pipeline.settings, 0, "montage")
    reopen_part(run_dir, pipeline.settings, 0, "image")
    assert statuses(run_dir, pipeline.settings)["assemble"] == "locked"
    assert "keyframes" not in forced(run_dir, pipeline)


def test_an_old_manifest_loads(pipe: Pipe) -> None:  # noqa: F811
    old = rs.Validation.model_validate({"fingerprint": "a"})
    assert old.forced is False
