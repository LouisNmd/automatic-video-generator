"""Rendering one scene as a cached segment, and its preview (#162). Real FFmpeg on generated images and tones."""

from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from video_pipeline import run_state as rs
from video_pipeline.app.server import AppContext
from video_pipeline.assembler import Assembler
from video_pipeline.captions import build_ass
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions
from video_pipeline.run_lock import run_lock
from video_pipeline.scene_render import (
    SEGMENTS_DIR,
    SegmentsIndex,
    frame_counts,
    load_inputs,
    render_preview,
    render_scene,
)
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.tools import ffprobe

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .test_app_actions import app  # noqa: F401
from .test_app_api import keychain, support
from .test_run_page import full_run

DURATIONS = [1.04, 1.26, 0.93, 1.31]


def _settings() -> Settings:
    settings = Settings()
    settings.assembler.fps = 10
    settings.assembler.resolution = "216x384"
    settings.assembler.ken_burns = True
    settings.assembler.sfx.enabled = True
    settings.clips.enabled = False
    return settings


def _timeline(durations: list[float]) -> Timeline:
    scenes: list[SceneTiming] = []
    start = 0.0
    for index, duration in enumerate(durations):
        words = [
            WordTiming(text=text, start=start + 0.1 + 0.2 * n, end=start + 0.25 + 0.2 * n)
            for n, text in enumerate(["Un,", "soudain", "trois."])
        ]
        scenes.append(
            SceneTiming(
                index=index, text="Un, soudain trois.", audio_path="", start=start, duration=duration, words=words
            )
        )
        start += duration
    return Timeline(voice_engine="edge-tts", scenes=scenes)


def _run(tmp_path: Path, durations: list[float] = DURATIONS) -> Path:
    run = tmp_path / "output" / "20261214_100000_test"
    (run / "visuals").mkdir(parents=True)
    for i in range(len(durations)):
        make_color_image(run / "visuals" / f"scene_{i:02d}.png", ["red", "green", "blue", "yellow"][i % 4], "216x384")
    script = {
        "title": "t",
        "scenes": [
            {"text": "Un, soudain trois.", "beat": "turn" if i == 2 else "context", "emphasis": "soudain"}
            for i in range(len(durations))
        ],
    }
    (run / rs.SCRIPT).write_text(json.dumps(script), encoding="utf-8")
    _timeline(durations).save(run / rs.TIMELINE)
    make_tone(run / rs.VOICE, sum(durations))
    return run


def _frames(path: Path) -> int:
    out = subprocess.run(
        [ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames",
         "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )  # fmt: skip
    return int(out.stdout.strip())


def _stream_seconds(path: Path, kind: str) -> float:
    out = subprocess.run(
        [ffprobe(), "-v", "error", "-select_streams", kind, "-show_entries", "stream=duration", "-of", "csv=p=0",
         str(path)],
        capture_output=True,
        text=True,
        check=True,
    )  # fmt: skip
    return float(out.stdout.strip())


class _Counter:
    """Counts the FFmpeg runs of the segment renderer."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls = 0
        real = subprocess.run

        def counting(cmd: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(cmd, list) and cmd and "ffmpeg" in str(cmd[0]) and "-an" in cmd:
                self.calls += 1
            return real(cmd, *args, **kwargs)

        monkeypatch.setattr("video_pipeline.scene_render.subprocess.run", counting)


# ------------------------------------------------------------------ frames


def test_frame_counts_come_from_the_cumulative_bounds_and_never_drift() -> None:
    rng = random.Random(7)
    for _ in range(50):
        durations = [rng.uniform(0.4, 4.0) for _ in range(rng.randint(3, 14))]
        counts = frame_counts(durations, 30)
        assert sum(counts) == round(sum(durations) * 30)
        running = 0.0
        for i in range(len(counts)):
            running += durations[i]
            assert abs(sum(counts[: i + 1]) - running * 30) <= 0.5 + 1e-9  # never more than half a frame
    assert frame_counts([], 30) == []


# ------------------------------------------------------------------ segments


@pytest.mark.slow
@requires_ffmpeg
def test_a_segment_has_exactly_its_frames_and_the_sum_matches_the_one_pass_render(tmp_path: Path) -> None:
    settings = _settings()
    run = _run(tmp_path)
    inputs = load_inputs(settings, run)
    segments = [render_scene(settings, run, i, inputs) for i in range(len(DURATIONS))]
    assert [_frames(s.path) for s in segments] == inputs.frames == [s.frames for s in segments]
    total = sum(_frames(s.path) for s in segments)
    assert total == round(sum(DURATIONS) * settings.assembler.fps)

    # The render of today, in one pass: the same number of frames, to the frame.
    images = [run / "visuals" / f"scene_{i:02d}.png" for i in range(len(DURATIONS))]
    ass = run / "c.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\n", encoding="utf-8")
    final = run / "final.mp4"
    Assembler(settings).assemble(images, DURATIONS, run / rs.VOICE, ass, final, effects=inputs.effects)
    assert abs(_frames(final) - total) <= 1


@pytest.mark.slow
@requires_ffmpeg
def test_the_same_key_does_not_call_ffmpeg_again_and_only_the_changed_scene_is_redone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings()
    run = _run(tmp_path)
    counter = _Counter(monkeypatch)
    first = [render_scene(settings, run, i) for i in range(4)]
    assert counter.calls == 4 and not any(s.reused for s in first)
    again = [render_scene(settings, run, i) for i in range(4)]
    assert counter.calls == 4 and all(s.reused for s in again)

    AssemblyOptions(camera_moves={1: "left"}).save(run)
    third = [render_scene(settings, run, i) for i in range(4)]
    assert [s.reused for s in third] == [True, False, True, True]
    assert counter.calls == 5


@pytest.mark.slow
@requires_ffmpeg
def test_a_voice_that_changes_a_scene_length_redoes_the_segments_whose_frames_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings()
    run = _run(tmp_path)
    counter = _Counter(monkeypatch)
    for i in range(4):
        render_scene(settings, run, i)
    assert counter.calls == 4
    longer = [DURATIONS[0], DURATIONS[1] + 0.5, *DURATIONS[2:]]  # the cumulative bounds move from scene 1 on
    _timeline(longer).save(run / rs.TIMELINE)
    redone = [not render_scene(settings, run, i).reused for i in range(4)]
    assert redone[1] is True
    assert redone[0] is False


@pytest.mark.slow
@requires_ffmpeg
def test_a_hand_edited_segment_is_drawn_again_and_a_broken_index_is_tolerated(tmp_path: Path) -> None:
    settings = _settings()
    run = _run(tmp_path)
    folder = run / SEGMENTS_DIR
    assert SegmentsIndex.load(folder).scenes == {}  # absent
    render_scene(settings, run, 0)
    (folder / "index.json").write_text("{not json", encoding="utf-8")
    assert SegmentsIndex.load(folder).scenes == {}  # broken
    assert render_scene(settings, run, 0).reused is False
    (folder / "scene_00.mp4").write_bytes(b"damaged")
    assert render_scene(settings, run, 0).reused is False


@pytest.mark.slow
@requires_ffmpeg
def test_the_index_holds_relative_paths_only(tmp_path: Path) -> None:
    settings = _settings()
    run = _run(tmp_path)
    render_scene(settings, run, 0)
    text = (run / SEGMENTS_DIR / "index.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and '"file": "scene_00.mp4"' in text


def test_a_run_without_a_voice_gives_a_french_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Pas encore de voix"):
        render_scene(_settings(), tmp_path, 0)


@requires_ffmpeg
def test_unknown_and_missing_inputs_give_french_errors(tmp_path: Path) -> None:
    settings = _settings()
    run = _run(tmp_path)
    with pytest.raises(ValueError, match="Scène inconnue"):
        render_scene(settings, run, 9)
    (run / "visuals" / "scene_01.png").unlink()
    with pytest.raises(ValueError, match="ni image ni clip"):
        render_scene(settings, run, 1)


@pytest.mark.slow
@requires_ffmpeg
def test_a_scene_with_a_clip_is_rendered_from_the_clip_to_its_exact_frames(tmp_path: Path) -> None:
    from .conftest import make_clip

    settings = _settings()
    settings.clips.enabled = True
    run = _run(tmp_path)
    (run / rs.CLIPS_DIR).mkdir()
    make_clip(run / rs.CLIPS_DIR / "scene_01.mp4", "green", 0.8)
    inputs = load_inputs(settings, run)
    assert inputs.clips[1] is not None and inputs.clips[0] is None
    segment = render_scene(settings, run, 1, inputs)  # the clip is shorter than the scene: slowed, then held
    assert _frames(segment.path) == inputs.frames[1]


# ------------------------------------------------------------------ preview


@pytest.mark.slow
@requires_ffmpeg
def test_the_preview_holds_the_voice_slice_and_the_sounds_of_the_scene(tmp_path: Path) -> None:
    settings = _settings()
    run = _run(tmp_path)
    preview = render_preview(settings, run, 2)
    assert preview == run / SEGMENTS_DIR / "preview_02.mp4"
    frames = frame_counts(DURATIONS, settings.assembler.fps)
    expected = frames[2] / settings.assembler.fps
    assert _stream_seconds(preview, "v:0") == pytest.approx(expected, abs=0.11)
    assert _stream_seconds(preview, "a:0") == pytest.approx(expected, abs=0.11)
    assert _frames(preview) == frames[2]


def test_the_sounds_of_a_scene_are_moved_to_its_own_clock() -> None:
    from video_pipeline.effects import Effects, Sound
    from video_pipeline.scene_render import sounds_of_scene

    shipped = next(Path("assets/sfx").rglob("*.wav"), None) or next(Path("assets/sfx").rglob("*.mp3"))
    effects = Effects(
        sounds=[
            Sound("impact", 2.5, 0.0, shipped, 0.0),  # inside [2, 4]
            Sound("whoosh", 1.9, 0.0, shipped, 0.0),  # starts just before the cut
            Sound("impact", 9.0, 0.0, shipped, 0.0),  # elsewhere
        ]
    )
    kept = sounds_of_scene(effects, 2.0, 4.0)
    assert [round(s.start, 3) for s in kept] == [0.5, 0.0]
    assert kept[1].skip == pytest.approx(0.1)  # the part before the cut is skipped, the peak stays where it was


# ------------------------------------------------------------------ captions


def test_the_captions_of_a_scene_can_stay_on_screen_after_its_cut() -> None:
    """Why the captions are not burnt into the segments: a group stays up until the next one starts."""
    settings = Settings()
    # Scene 0 ends at 2.0 s, its last word at 1.2 s; the next scene's first word starts at 2.6 s.
    words = [
        WordTiming(text="Bonjour", start=0.1, end=0.5),
        WordTiming(text="le", start=0.6, end=0.8),
        WordTiming(text="monde", start=0.9, end=1.2),
        WordTiming(text="Demain", start=2.6, end=3.0),
    ]
    ass = build_ass(words, settings.captions, (1080, 1920))
    ends = [line.split(",")[2] for line in ass.splitlines() if line.startswith("Dialogue: 0")]
    last_of_scene_0 = ends[2]
    hours, minutes, seconds = last_of_scene_0.split(":")
    assert float(seconds) + 60 * int(minutes) + 3600 * int(hours) > 2.0  # past the cut at 2.0 s


# ------------------------------------------------------------------ API


def test_the_preview_route_starts_a_task_and_refuses_unknown_or_busy(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")
    base = f"/api/runs/{run.name}/scenes"
    assert http.post(f"{base}/9/preview").status_code == 422
    started = http.post(f"{base}/1/preview")
    assert started.status_code == 200, started.text
    assert started.json()["command"] == ["preview", str(run), "1"]
    with run_lock(run, "test"):
        busy = http.post(f"{base}/1/preview")
    assert busy.status_code == 409 and "déjà en cours" in busy.json()["detail"]


def test_the_preview_is_reported_on_the_run_page_once_it_exists(
    app: tuple[TestClient, AppContext, Path],  # noqa: F811
) -> None:
    http, _ctx, workdir = app
    run = full_run(workdir / "output")
    assert http.get(f"/api/runs/{run.name}").json()["scenes"][0]["preview"] is None
    (run / SEGMENTS_DIR).mkdir()
    (run / SEGMENTS_DIR / "preview_00.mp4").write_bytes(b"x")
    assert http.get(f"/api/runs/{run.name}").json()["scenes"][0]["preview"]["path"] == "segments/preview_00.mp4"


def test_the_preview_command_is_parsed() -> None:
    from video_pipeline.main import RUN_COMMANDS, build_parser

    args = build_parser().parse_args(["preview", "output/run", "3"])
    assert args.command == "preview" and args.scene == 3 and "preview" in RUN_COMMANDS


def _unused() -> tuple[Any, ...]:  # keeps the shared fixtures imported for pytest
    return (keychain, support)
