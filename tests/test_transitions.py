"""The slide between two scenes (#306): same frames, same cuts, only the first frames of the arriving scene change."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.montage.effects import build_effects
from video_pipeline.engines.montage.inputs import load_inputs
from video_pipeline.engines.montage.scene_render import assemble_from_segments, render_scene, transitioned
from video_pipeline.engines.montage.transitions import limit_transitions, suggestions
from video_pipeline.workflow.fingerprints import edit_fingerprint

from .conftest import requires_ffmpeg
from .test_scene_render import DURATIONS, _frames, _run, _settings


def _pixel(path: Path, frame: int) -> tuple[int, int, int]:
    """The colour (RGB) near the left edge of one frame."""
    out = subprocess.run(
        [ffmpeg(), "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{frame}),crop=2:2:4:190,scale=1:1",
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return out.stdout[0], out.stdout[1], out.stdout[2]


def test_at_most_one_slide_every_three_cuts_and_none_on_the_first_scene() -> None:
    kept, warnings = limit_transitions([0, 1, 2, 4, 8], 9)
    assert kept == [1, 4, 8] and len(warnings) == 2
    assert suggestions(["hook", "context", "stakes", "stakes", "turn"]) == [1, 4]


def test_a_flash_is_ignored_on_a_cut_that_slides(tmp_path: Path) -> None:
    from video_pipeline.core.timeline import Timeline

    run = _run(tmp_path)
    timeline = Timeline.load(run / "timeline.json")
    effects = build_effects(_settings(), timeline, [], AssemblyOptions(flash_scenes=[2], transition_scenes=[2]))
    assert effects.scenes[2].transition and not effects.scenes[2].flash
    assert any("flash ignoré" in w for w in effects.warnings)


def test_no_slide_leaves_the_edit_fingerprint_as_it_was(tmp_path: Path) -> None:
    run = _run(tmp_path)
    before = edit_fingerprint(run, _settings())
    AssemblyOptions(transition_scenes=[]).save(run)
    assert edit_fingerprint(run, _settings()) == before
    AssemblyOptions(transition_scenes=[1]).save(run)
    assert edit_fingerprint(run, _settings()) != before


@pytest.mark.slow
@requires_ffmpeg
def test_the_slide_keeps_every_frame_and_starts_on_the_scene_before(tmp_path: Path) -> None:
    settings = _settings()
    settings.assembler.transition_frames = 4
    run = _run(tmp_path)
    AssemblyOptions(transition_scenes=[1]).save(run)
    inputs = load_inputs(settings, run)
    segment = render_scene(settings, run, 1, inputs)
    shown = transitioned(settings, run, segment, inputs)
    assert shown.name == "trans_01.mp4" and _frames(shown) == segment.frames
    red = _pixel(shown, 0)  # scene 1 is red, scene 2 green
    assert red[0] > 180 and red[1] < 80
    assert _pixel(shown, 6)[1] > 80 and _pixel(shown, 6)[0] < 80
    made = shown.stat().st_mtime_ns
    assert transitioned(settings, run, segment, inputs).stat().st_mtime_ns == made  # cached

    captions = run / "captions.ass"
    captions.write_text("[Script Info]\nScriptType: v4.00+\n", encoding="utf-8")
    final = assemble_from_segments(settings, run, run / "final.mp4")
    assert abs(_frames(final) - round(sum(DURATIONS) * settings.assembler.fps)) <= 1
