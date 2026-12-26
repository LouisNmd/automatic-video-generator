"""The picture that moves inside its frame: 2D scenes and clips in the « schéma animé » (#514). No network."""

from __future__ import annotations

import resource
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np

from tests.fixtures.diagram_drawings import Story
from video_pipeline.connectors import ffmpeg as runner
from video_pipeline.core import run_state as rs
from video_pipeline.core.clip_index import ClipsIndex
from video_pipeline.core.config import Settings
from video_pipeline.core.segments import SEGMENTS_DIR, SegmentsIndex
from video_pipeline.core.tools import ffmpeg
from video_pipeline.engines.diagram.camera import single_thread
from video_pipeline.engines.diagram.living import Living
from video_pipeline.engines.diagram.world import World
from video_pipeline.engines.montage.diagram_segments import DiagramInputs, render_diagram
from video_pipeline.engines.montage.diagram_sources import _Reader, still_frame_inputs
from video_pipeline.engines.montage.inputs import load_inputs
from video_pipeline.engines.montage.preview_state import PreviewState
from video_pipeline.engines.montage.scene_render import assemble_from_segments, render_scene

from .conftest import requires_ffmpeg
from .test_diagram_film import _short_run, _world
from .test_layers import run  # noqa: F401
from .test_motion2d_render import drawn  # noqa: F401

#: Red goes up by this much at each frame of the counting video.
_STEP = 3


def _counter(path: Path, frames: int, size: tuple[int, int] = (1080, 1920), fps: int = 30) -> Path:
    """A video whose red level says which frame it is."""
    source = f"color=black:s=108x192:r={fps},format=rgb24,geq=r='N*{_STEP}':g=0:b=0"
    command = [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", source, "-frames:v", str(frames)]
    command += ["-vf", f"scale={size[0]}:{size[1]}", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", str(path)]
    subprocess.run(command, check=True)
    return path


def _red(image: bytes | np.ndarray[Any, Any]) -> int:
    pixels = np.frombuffer(image, np.uint8) if isinstance(image, bytes) else image
    return int(np.median(pixels.reshape(-1, 3)[:, 2]))


@requires_ffmpeg
def test_frames_are_read_one_at_a_time_and_ffmpeg_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = _counter(tmp_path / "v.mp4", 20, (64, 64))
    started: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(popen(*a, **k)) or started[-1])

    every = list(runner.frames(video, (64, 64)))
    half = runner.frames(video, (64, 64))
    next(half)
    half.close()  # type: ignore[attr-defined]

    assert len(every) == 20 and [abs(_red(f) - k * _STEP) <= 2 for k, f in enumerate(every)] == [True] * 20
    assert all(process.returncode is not None for process in started)
    assert list(runner.frames(tmp_path / "none.mp4", (64, 64))) == []


@requires_ffmpeg
def test_one_frame_has_the_pixels_of_the_stream(tmp_path: Path) -> None:
    video = tmp_path / "v.mp4"
    subprocess.run(
        [ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x568:r=30", "-frames:v", "12", "-pix_fmt",
         "yuv420p", str(video)],
        check=True,
    )  # fmt: skip
    runner.frame_at(video, 7, tmp_path / "one.png", (1080, 1920))
    streamed = list(runner.frames(video, (1080, 1920)))[7]
    assert cv2.imread(str(tmp_path / "one.png")).tobytes() == streamed
    with pytest.raises(RuntimeError):
        runner.frame_at(video, 40, tmp_path / "none.png", (1080, 1920))


@requires_ffmpeg
def test_a_reader_holds_the_last_image_of_a_file_that_is_too_short(tmp_path: Path) -> None:
    reader = _Reader(_counter(tmp_path / "v.mp4", 5))
    images = [reader.read(k) for k in (0, 1, 4, 9, 2)]
    reader.close()
    assert [round(_red(image) / _STEP) for image in images if image is not None] == [0, 1, 4, 4, 2]


@pytest.mark.slow
def test_an_animation_that_gives_the_drawing_gives_the_still_pixels() -> None:
    story = Story("newton")
    still, alive = _world(story), _world(story)
    for i, block in enumerate(alive.blocks):
        first, count = round(alive.cuts[i] * 30), round((alive.cuts[i + 1] - alive.cuts[i]) * 30)
        block.picture.living = Living(first, count, 30, lambda _, image=story.drawings[i]: image)
    cut = round(still.cuts[1] * 30)
    with single_thread():
        for number in (10, cut - 6, cut + 3, round(still.cuts[3] * 30)):
            assert np.array_equal(alive.frame(number), still.frame(number)), number


@pytest.mark.slow
def test_a_clip_leaves_no_mark_at_a_place_of_its_picture() -> None:
    story = Story("newton")
    still = _world(story)
    moving = World(replace(still.inputs, moving=frozenset(range(len(still.blocks)))))
    clips = [block for block in moving.blocks if any(note.startswith("Clip :") for note in block.notes)]
    plan = [scene.sheet.figure for scene in story.plan.scenes.values()]
    assert len(clips) >= plan.count("magnifier") > 0 and moving.dives == {} != still.dives


@requires_ffmpeg
def test_the_preview_is_stale_when_a_clip_changes(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 2, seconds=1.0), Settings()
    settings.assembler.montage = "diagram"
    _with_clip(run_dir, settings, 1)
    before = PreviewState(settings, run_dir).fingerprint(0)
    _counter(run_dir / rs.CLIPS_DIR / "scene_01.mp4", 20)
    assert PreviewState(settings, run_dir).fingerprint(0) != before


def test_the_frame_of_an_animation_is_bounded_to_its_scene() -> None:
    living = Living(30, 60, 30, lambda _: None)
    assert [living.index(t) for t in (0.0, 1.0, 31 / 30, 2.0, 9.0)] == [0, 0, 1, 30, 59]


def _with_clip(run_dir: Path, settings: Settings, scene: int) -> None:
    """A counting video as the clip of ``scene``, exactly as long as the scene."""
    frames = load_inputs(settings, run_dir).frames[scene]
    (run_dir / rs.CLIPS_DIR).mkdir(exist_ok=True)
    _counter(run_dir / rs.CLIPS_DIR / f"scene_{scene:02d}.mp4", frames)
    (run_dir / rs.CLIPS_DIR / "index.json").write_text(ClipsIndex(selected=[scene]).model_dump_json(), "utf-8")


def _centre(inputs: DiagramInputs, scene: int, t: float) -> int:
    """The frame of the counting clip shown in the block of ``scene`` at ``t``."""
    frame = inputs.film.world.blocks[scene].picture.at(t)
    middle = frame.levels[0][
        frame.height // 2 - 20 : frame.height // 2 + 20, frame.width // 2 - 20 : frame.width // 2 + 20
    ]
    return round(int(np.median(middle[..., 2])) / _STEP)


@pytest.mark.slow
@requires_ffmpeg
def test_a_clip_plays_in_its_frame_at_the_right_instant(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 3, seconds=2.0), Settings()
    settings.assembler.montage = "diagram"
    _with_clip(run_dir, settings, 1)
    inputs = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), render_scene)
    start = inputs.frame_range(1).start / 30

    seen = [_centre(inputs, 1, t) for t in (start - 1, start, start + 1.0, start + 59 / 30, start + 3)]
    inputs.sources.close()

    assert seen == pytest.approx([0, 0, 30, 59, 59], abs=1)
    assert 1 not in inputs.film.world.dives and 2 not in inputs.film.world.dives


@pytest.mark.slow
@requires_ffmpeg
def test_the_segment_of_a_source_has_no_camera(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 2, seconds=2.0), Settings()
    inputs = load_inputs(settings, run_dir)
    still_settings, still = still_frame_inputs(settings, inputs)
    assert still_settings.assembler.punch_in.enabled is False and settings.assembler.punch_in.enabled
    assert [(s.camera_move, s.flash, s.transition) for s in still.effects.scenes] == [("none", False, False)] * 2
    segment = render_scene(still_settings, run_dir, 1, still)
    images = list(runner.frames(segment.path, (216, 384)))
    assert np.abs(np.frombuffer(images[0], np.uint8).astype(int) - np.frombuffer(images[-1], np.uint8)).mean() < 1.0


@pytest.mark.slow
@requires_ffmpeg
def test_a_clip_scene_is_the_same_alone_and_in_the_whole_video(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 3, seconds=2.0), Settings()
    settings.assembler.montage = "diagram"
    _with_clip(run_dir, settings, 1)
    assemble_from_segments(settings, run_dir, run_dir / "final.mp4")
    target = run_dir / SEGMENTS_DIR / "diagram_02.mp4"  # shows the last image of the clip of its neighbour
    whole, key = target.read_bytes(), SegmentsIndex.load(run_dir / SEGMENTS_DIR).diagram["2"].key

    alone = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), render_scene)
    render_diagram(run_dir, 2, alone, force=True)

    assert target.read_bytes() == whole and alone.key(2) == key
    assert (run_dir / SEGMENTS_DIR / "sources" / "last_01.png").is_file()
    assert not (run_dir / SEGMENTS_DIR / "scene_01.mp4").exists()  # the classic segments are left alone


@pytest.mark.slow
@requires_ffmpeg
def test_a_2d_scene_lives_in_its_frame_and_memory_stays_level(drawn: tuple[Settings, Path]) -> None:  # noqa: F811
    settings, run_dir = drawn
    settings.assembler.montage = "diagram"
    inputs = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), render_scene)
    assert inputs.sources.animated and not inputs.sources.clips
    scene = min(inputs.sources.animated)
    frames = inputs.frame_range(scene)
    picture = inputs.film.world.blocks[scene].picture
    first = picture.at(frames.start / settings.assembler.fps).levels[0]
    later = picture.at((frames.stop - 2) / settings.assembler.fps).levels[0]
    assert not np.array_equal(first, later)
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    segment = render_diagram(run_dir, scene, inputs)
    assert segment.frames == len(frames) and not inputs.sources.notes
    assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before < 400_000  # kilobytes


@pytest.mark.slow
@requires_ffmpeg
def test_an_animation_that_cannot_be_made_leaves_the_drawing_and_says_it(tmp_path: Path) -> None:
    run_dir, settings = _short_run(tmp_path / "run", 2, seconds=1.0), Settings()
    settings.assembler.montage = "diagram"
    _with_clip(run_dir, settings, 1)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("panne")

    inputs = DiagramInputs(settings, run_dir, load_inputs(settings, run_dir), fail)
    render_diagram(run_dir, 1, inputs)

    notes = SegmentsIndex.load(run_dir / SEGMENTS_DIR).diagram["1"].notes
    assert any("Animation indisponible" in note for note in notes), notes
