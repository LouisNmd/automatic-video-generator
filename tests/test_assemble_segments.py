"""The final video from the scene segments is the same montage as the one-pass assembly (#163). Real FFmpeg."""

from __future__ import annotations

import array
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import run_state as rs
from video_pipeline.assembler import Assembler
from video_pipeline.captions import build_ass
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions
from video_pipeline.scene_render import SEGMENTS_DIR, assemble_from_segments, load_inputs
from video_pipeline.tools import ffmpeg, ffprobe
from video_pipeline.validation import _edit_choices

from .conftest import make_clip, make_color_image, make_tone, pixel_at, requires_ffmpeg
from .test_scene_render import DURATIONS, _frames, _run, _settings, _stream_seconds, _timeline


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
    AssemblyOptions(flash_scenes=[2], camera_moves={1: "left", 3: "out"}, whoosh_scenes=[1, 3]).save(run)
    return run, settings


def _one_pass(settings: Settings, run: Path, out: Path, music: Path | None = None) -> Path:
    inputs = load_inputs(settings, run)
    visuals = [v for v in inputs.visuals if v is not None]
    Assembler(settings).assemble(
        visuals,
        [scene.duration for scene in inputs.timeline.scenes],
        run / rs.VOICE,
        run / rs.CAPTIONS,
        out,
        music,
        inputs.clips,
        inputs.effects,
    )
    return out


def _pcm(path: Path) -> array.array[int]:
    raw = subprocess.run(
        [ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    samples: array.array[int] = array.array("h")
    samples.frombytes(raw)
    return samples


def _psnr(a: Path, b: Path) -> float:
    result = subprocess.run(
        [ffmpeg(), "-v", "info", "-i", str(a), "-i", str(b), "-lavfi", "psnr", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    match = re.search(r"average:([\d.]+|inf)", result.stderr)
    assert match, result.stderr[-500:]
    return float("inf") if match.group(1) == "inf" else float(match.group(1))


@pytest.mark.slow
@requires_ffmpeg
def test_the_two_assemblies_have_the_same_frames_duration_cuts_and_audio(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path)
    music = make_tone(run / "music.mp3", 5.0)
    old = _one_pass(settings, run, run / "old.mp4", music)
    new = assemble_from_segments(settings, run, run / "new.mp4", music)

    assert abs(_frames(old) - _frames(new)) <= 1
    total = sum(DURATIONS)
    assert _frames(new) == round(total * settings.assembler.fps)
    assert _stream_seconds(old, "v:0") == pytest.approx(_stream_seconds(new, "v:0"), abs=0.11)
    assert _stream_seconds(old, "a:0") == pytest.approx(_stream_seconds(new, "a:0"), abs=0.05)

    # The cuts: the colour just before and just after each cut is the same in both videos.
    fps = settings.assembler.fps
    width, height = settings.assembler.size
    x, y = width // 2, height // 3
    starts = [sum(DURATIONS[:i]) for i in range(1, len(DURATIONS))]
    for start in starts:
        for shift in (-1.5, 1.5):
            at = start + shift / fps
            a, b = pixel_at(old, at, x, y), pixel_at(new, at, x, y)
            assert all(abs(p - q) <= 24 for p, q in zip(a, b, strict=True)), f"cut at {start:.2f}: {a} vs {b}"

    # The audio: same length and the same samples, up to the codec (same filters, same encoder).
    first, second = _pcm(old), _pcm(new)
    assert abs(len(first) - len(second)) <= 8000 // 20
    count = min(len(first), len(second))
    mean_error = sum(abs(first[i] - second[i]) for i in range(0, count, 7)) / (count // 7)
    assert mean_error < 400, mean_error  # 16-bit samples: a shifted sound or music would give thousands

    psnr = _psnr(old, new)
    assert psnr > 28, f"the videos differ too much: {psnr:.1f} dB"


@pytest.mark.slow
@requires_ffmpeg
def test_the_equivalence_holds_without_effects_and_without_a_clip(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path, with_clip=False)
    settings.assembler.sfx.enabled = False
    settings.assembler.punch_in.enabled = False
    settings.assembler.impact.enabled = False
    AssemblyOptions().save(run)
    old = _one_pass(settings, run, run / "old.mp4")
    new = assemble_from_segments(settings, run, run / "new.mp4")
    assert abs(_frames(old) - _frames(new)) <= 1
    assert _stream_seconds(old, "a:0") == pytest.approx(_stream_seconds(new, "a:0"), abs=0.05)
    assert _psnr(old, new) > 28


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

        monkeypatch.setattr("video_pipeline.scene_render.subprocess.run", counting)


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


@requires_ffmpeg
def test_switching_the_setting_does_not_change_the_edit_fingerprint(tmp_path: Path) -> None:
    settings = Settings()
    settings.assembler.from_segments = True
    on = _edit_choices(tmp_path, settings)
    settings.assembler.from_segments = False
    assert _edit_choices(tmp_path, settings) == on


@pytest.mark.slow
@requires_ffmpeg
def test_the_run_keeps_only_relative_paths_and_the_segments_stay_in_their_folder(tmp_path: Path) -> None:
    run, settings = _full_run(tmp_path)
    assemble_from_segments(settings, run, run / "final.mp4")
    for name in ("index.json", "concat.txt"):
        assert str(tmp_path) not in (run / SEGMENTS_DIR / name).read_text(encoding="utf-8")
    assert _frames(run / "final.mp4") > 0 and ffprobe()


def test_the_one_pass_filter_graph_is_unchanged_by_the_audio_extraction() -> None:
    """The audio graph is shared; the one-pass assembly still puts the voice on input 0 and the sounds after."""
    settings = _settings()
    graph = Assembler(settings)._build_filter_complex([1.0, 1.0], Path("c.ass"), has_music=True)
    assert "[0:a]volume=1.0,asplit=2[voice][voice_key]" in graph and "[3:a]volume=" in graph
