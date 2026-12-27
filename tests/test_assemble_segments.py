"""The final video from the segments of the montage (#163, #513): what is redone when something changes. Real FFmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.connectors import ffmpeg as ffmpeg_runner
from video_pipeline.core import events
from video_pipeline.core.config import Settings
from video_pipeline.core.segments import SEGMENTS_DIR
from video_pipeline.core.tools import ffmpeg, ffprobe
from video_pipeline.engines.montage.progress import AssemblyProgress
from video_pipeline.engines.montage.scene_render import assemble_from_segments

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_scene_render import _frames, _run, _settings


def _full_run(tmp_path: Path) -> tuple[Path, Settings]:
    """4 scenes with a picture and a clip each, and captions."""
    return _run(tmp_path), _settings()


class _Calls:
    """Counts the FFmpeg runs by kind: a segment, the captioned video, the audio mix."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.segments = self.captioned = self.mux = 0
        real = subprocess.Popen

        def counting(cmd: Any, *args: Any, **kwargs: Any) -> Any:
            # Every run goes through Popen; the frames piped by the engines are not counted here.
            if isinstance(cmd, list) and cmd and "ffmpeg" in str(cmd[0]) and "rawvideo" not in cmd:
                if "-an" in cmd and "-frames:v" in cmd:  # the pictures taken from a clip
                    self.segments += 1
                elif "concat" in cmd:
                    self.captioned += 1
                elif "-filter_complex" in cmd and "copy" in cmd:
                    self.mux += 1
            return real(cmd, *args, **kwargs)

        monkeypatch.setattr("video_pipeline.connectors.ffmpeg.subprocess.Popen", counting)


@pytest.mark.slow
@requires_ffmpeg
def test_a_new_music_only_mixes_the_audio_and_a_new_scene_redoes_one_segment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, settings = _full_run(tmp_path)
    calls = _Calls(monkeypatch)
    assemble_from_segments(settings, run, run / "final.mp4")
    first = (calls.segments, calls.captioned, calls.mux)
    assert first == (4, 1, 1)

    assemble_from_segments(settings, run, run / "final.mp4")
    assert (calls.segments, calls.captioned, calls.mux) == (4, 1, 2)  # nothing changed: only the audio pass

    music = make_tone(run / "music.mp3", 5.0)
    assemble_from_segments(settings, run, run / "final.mp4", music)
    assert (calls.segments, calls.captioned, calls.mux) == (4, 1, 3)  # music alone: no segment, no video encoding

    make_color_image(run / "visuals" / "scene_03.png", "white", "216x384")
    assemble_from_segments(settings, run, run / "final.mp4", music)
    assert (calls.captioned, calls.mux) == (2, 4)  # the captioned video and the audio again


@pytest.mark.slow
@requires_ffmpeg
def test_the_run_keeps_only_relative_paths_and_the_segments_stay_in_their_folder(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path)
    assemble_from_segments(settings, run, run / "final.mp4")
    for name in ("index.json", "concat.txt"):
        assert str(tmp_path) not in (run / SEGMENTS_DIR / name).read_text(encoding="utf-8")
    assert _frames(run / "final.mp4") > 0 and ffprobe()


def _assembled(settings: Settings, run: Path) -> list[tuple[str, float]]:
    """The sentences and fractions of one assembly."""
    seen: list[dict[str, Any]] = []
    with events.listening(seen.append):
        assemble_from_segments(settings, run, run / "final.mp4")
    return [(e["detail"], e["fraction"]) for e in seen if e["type"] == "progress"]


@pytest.mark.slow
@requires_ffmpeg
def test_one_progress_from_zero_to_one_that_never_goes_back(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path)
    first = _assembled(settings, run)
    values = [value for _, value in first]
    assert values == sorted(values) and values[0] == 0.0 and values[-1] == 1.0
    assert all(value < 1 for value in values[:-1])
    labels = list(dict.fromkeys(label for label, _ in first))
    assert labels == ["Préparation des images", *(f"Scène {n} sur 4" for n in range(1, 5)), labels[-2], "Son"]
    assert labels[-2] == "Sous-titres et encodage" and "image " not in " ".join(labels)
    # The captions are followed while they are encoded.
    assert len({value for label, value in first if label == "Sous-titres et encodage"}) > 1

    # Everything up to date: straight to the end.
    again = _assembled(settings, run)
    assert [label for label, _ in again][-2:] == ["Son", "Son"] and again[-1][1] == 1.0

    # Only the captions changed: the bar starts from 0 and the encoding fills it, without a jump at the start.
    captions = run / "captions.ass"
    captions.write_text(captions.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    third = _assembled(settings, run)
    assert min(value for label, value in third if label == "Sous-titres et encodage") == 0.0


def test_the_tracker_is_bounded_and_sends_only_real_changes() -> None:
    seen: list[float] = []
    with events.listening(lambda event: seen.append(event["fraction"])):
        progress = AssemblyProgress()
        progress.span(0.0)
        progress.advance(10)  # nothing to do: no division by zero
        progress.span(1000, share=0.5)
        for _ in range(1500):
            progress.advance(1)
        assert progress.value == 0.5
        progress.span(10)
        progress.advance(100)
        assert progress.value == 0.99  # not 100 % before the video is in place
        progress.finish()
    assert seen == sorted(seen) and seen[-1] == 1.0 and len(seen) < 160


@requires_ffmpeg
def test_a_reported_ffmpeg_failure_keeps_its_message(tmp_path: Path) -> None:
    frames: list[int] = []
    result = ffmpeg_runner.run_reporting([ffmpeg(), "-v", "error", "-i", str(tmp_path / "rien.mp4")], frames.append)
    assert result.returncode != 0 and "rien.mp4" in result.stderr and not frames
