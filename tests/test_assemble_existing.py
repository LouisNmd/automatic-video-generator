"""The assembly of the app pays for nothing (#481): it mounts what the run holds, whatever the state of its scenes.

No network: the paid connectors are the fakes of test_validation, and every call they get is counted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.workflow.pipeline import Pipeline
from video_pipeline.workflow.readiness import readiness

from .conftest import requires_ffmpeg
from .test_validation import pipe  # noqa: F401

Pipe = tuple[Pipeline, dict[str, list[Any]]]


def _edit(run_dir: Path, change: Any) -> None:
    script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    change(script)
    (run_dir / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")


def _forbid_paid_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("appel payant pendant l'assemblage")

    monkeypatch.setattr(ClipGenerator, "generate", forbidden)


@requires_ffmpeg
def test_outdated_image_and_missing_clip_are_assembled_as_they_are(
    pipe: Pipe,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, calls = pipe
    pipeline.settings.clips.enabled = True
    run_dir = pipeline.generate_assets("sujet")
    drawn, read = len(calls["images"]), len(calls["tts"])
    _edit(run_dir, lambda s: s["scenes"][1]["shot"].update(frame="the king stands in a new doorway"))
    ClipGenerator.set_selection(run_dir / rs.CLIPS_DIR, [0], 3)
    found = readiness(run_dir, pipeline.settings)
    assert found.outdated_images == [1] and found.missing_clips == [0] and not found.missing_images
    _forbid_paid_calls(monkeypatch)

    video = pipeline.assemble(run_dir, existing=True)

    assert video.exists()
    assert (len(calls["images"]), len(calls["tts"])) == (drawn, read)


@requires_ffmpeg
def test_a_scene_without_image_stops_the_assembly_and_is_named(
    pipe: Pipe,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, calls = pipe
    run_dir = pipeline.generate_assets("sujet")
    drawn = len(calls["images"])
    for image in (run_dir / rs.VISUALS_DIR).glob("scene_02.*"):
        image.unlink()
    _forbid_paid_calls(monkeypatch)
    with pytest.raises(ValueError, match="Il manque l'image de la scène 3"):
        pipeline.assemble(run_dir, existing=True)
    assert len(calls["images"]) == drawn


@requires_ffmpeg
def test_a_voice_to_read_again_stops_the_assembly(
    pipe: Pipe,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline, calls = pipe
    run_dir = pipeline.generate_assets("sujet")
    take = run_dir / rs.VOICE_DIR / "take.json"
    take.parent.mkdir(exist_ok=True)
    take.write_text(json.dumps({"key": "une autre prise"}), encoding="utf-8")
    read = len(calls["tts"])
    _forbid_paid_calls(monkeypatch)
    with pytest.raises(ValueError, match="La voix est à refaire"):
        pipeline.assemble(run_dir, existing=True)
    assert len(calls["tts"]) == read
