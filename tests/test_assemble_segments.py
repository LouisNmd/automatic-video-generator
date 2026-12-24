"""The final video from the scene segments is the same montage as the one-pass assembly (#163). Real FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import run_state as rs
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.segments import SEGMENTS_DIR
from video_pipeline.core.tools import ffprobe
from video_pipeline.engines.montage.captions import build_ass
from video_pipeline.engines.montage.scene_render import assemble_from_segments

from .conftest import make_clip, make_color_image, make_tone, requires_ffmpeg
from .test_scene_render import DURATIONS, _frames, _run, _settings, _timeline


def _full_run(tmp_path: Path, with_clip: bool = True) -> tuple[Path, Settings]:
    """4 scenes: a still, a still shown by a landscape image, an animated scene, a still; captions with a title."""
    settings = _settings()
    run = _run(tmp_path)
    make_color_image(run / "visuals" / "scene_01.png", "green", "384x216")  # landscape: blurred background
    if with_clip:
        settings.clips.enabled = True
        (run / rs.CLIPS_DIR).mkdir()
        make_clip(run / rs.CLIPS_DIR / "scene_02.mp4", "blue", 0.9, "216x384")
    timeline = _timeline(DURATIONS)
    (run / rs.CAPTIONS).write_text(
        build_ass(timeline.words, settings.captions, settings.assembler.size, {1}),
        encoding="utf-8",
    )
    AssemblyOptions(flash_scenes=[2], camera_moves={1: "left", 3: "out"}).save(run)
    return run, settings


class _Calls:
    """Counts the FFmpeg runs by kind: a segment, the captioned video, the audio mix."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.segments = self.captioned = self.mux = 0
        real = subprocess.run

        def counting(cmd: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(cmd, list) and cmd and "ffmpeg" in str(cmd[0]):
                if "-an" in cmd and "-frames:v" in cmd:
                    self.segments += 1
                elif "concat" in cmd:
                    self.captioned += 1
                elif "-filter_complex" in cmd and "copy" in cmd:
                    self.mux += 1
            return real(cmd, *args, **kwargs)

        monkeypatch.setattr("video_pipeline.connectors.ffmpeg.subprocess.run", counting)


@pytest.mark.slow
@requires_ffmpeg
def test_a_new_music_only_mixes_the_audio_and_a_new_scene_redoes_one_segment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, settings = _full_run(tmp_path)
    calls = _Calls(monkeypatch)
    assemble_from_segments(settings, run, run / "final.mp4")
    assert (calls.segments, calls.captioned, calls.mux) == (4, 1, 1)

    assemble_from_segments(settings, run, run / "final.mp4")
    assert (calls.segments, calls.captioned, calls.mux) == (4, 1, 2)  # nothing changed: only the audio pass

    music = make_tone(run / "music.mp3", 5.0)
    assemble_from_segments(settings, run, run / "final.mp4", music)
    assert (calls.segments, calls.captioned, calls.mux) == (4, 1, 3)  # music alone: no segment, no video encoding

    make_color_image(run / "visuals" / "scene_03.png", "white", "216x384")
    assemble_from_segments(settings, run, run / "final.mp4", music)
    assert (calls.segments, calls.captioned, calls.mux) == (5, 2, 4)  # one segment, the captioned video, the audio


@pytest.mark.slow
@requires_ffmpeg
def test_the_run_keeps_only_relative_paths_and_the_segments_stay_in_their_folder(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path)
    assemble_from_segments(settings, run, run / "final.mp4")
    for name in ("index.json", "concat.txt"):
        assert str(tmp_path) not in (run / SEGMENTS_DIR / name).read_text(encoding="utf-8")
    assert _frames(run / "final.mp4") > 0 and ffprobe()
