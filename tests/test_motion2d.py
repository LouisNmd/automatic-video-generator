"""The 2D engine's core (#177): curves, FFmpeg writer, diagnostic render. No network."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from video_pipeline.core.config import Settings
from video_pipeline.core.tools import ffprobe
from video_pipeline.engines import motion2d
from video_pipeline.engines.motion2d import curves, diagnostic
from video_pipeline.engines.motion2d.layer import Canvas
from video_pipeline.engines.motion2d.writer import FrameWriter
from video_pipeline.workflow import check

from .conftest import pixel_at, requires_ffmpeg


def test_curves() -> None:
    assert curves.smooth(0) == 0 and curves.smooth(1) == 1 and curves.smooth(0.5) == pytest.approx(0.5)
    assert curves.smoother(-1) == 0 and curves.smoother(2) == 1
    assert curves.ease_out(0.5) > 0.5 > curves.ease_in(0.5)
    assert curves.lerp(2, 4, 0.25) == 2.5
    assert curves.spring(-1) == 0 and curves.spring(0.25) > 0
    assert max(curves.spring(t / 100) for t in range(200)) > 1, "a spring overshoots, a little"


def _frames(path: Path) -> int:
    out = subprocess.run(
        [
            ffprobe(),
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(out.stdout.strip())


def _render(target: Path, frames: int = 12) -> Path:
    canvas = Canvas(108, 192)
    with FrameWriter(target, canvas, 12, frames) as writer:
        for i in range(frames):
            frame = np.zeros((192, 108, 3), np.uint8)
            frame[81:111, max(0, i * 6 - 5) : i * 6 + 25] = 255
            writer.write(frame)
    return target


@requires_ffmpeg
def test_writer_writes_exactly_the_frames_asked_and_is_deterministic(tmp_path: Path) -> None:
    a, b = _render(tmp_path / "a.mp4"), _render(tmp_path / "b.mp4")
    assert _frames(a) == 12
    assert hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest()
    assert not list(tmp_path.glob("*.new.mp4")), "no temporary file is left behind"
    assert sum(pixel_at(a, 0.0, 20, 110)) > 600 and sum(pixel_at(a, 0.8, 20, 110)) < 100, "the square moved on"


@requires_ffmpeg
def test_writer_refuses_a_wrong_count_and_keeps_nothing(tmp_path: Path) -> None:
    canvas = Canvas(108, 192)
    target = tmp_path / "x.mp4"
    with pytest.raises(RuntimeError, match=r"3 images écrites sur 5"), FrameWriter(target, canvas, 12, 5) as writer:
        for _ in range(3):
            writer.write(np.zeros((192, 108, 3), np.uint8))
    assert not target.exists() and not list(tmp_path.iterdir())
    with FrameWriter(target, canvas, 12, 1) as writer:
        with pytest.raises(ValueError, match="Image de"):
            writer.write(np.zeros((10, 10, 3), np.uint8))
        writer.write(np.zeros((192, 108, 3), np.uint8))
        with pytest.raises(ValueError, match="Trop d'images"):
            writer.write(np.zeros((192, 108, 3), np.uint8))
    assert target.exists()


@requires_ffmpeg
def test_diagnostic_renders_one_second_and_reports_the_figures(tmp_path: Path) -> None:
    settings = Settings()
    settings.assembler.resolution = "216x384"
    settings.assembler.fps = 10
    first = diagnostic.render_check(settings, tmp_path / "d1.mp4")
    second = diagnostic.render_check(settings, tmp_path / "d2.mp4")
    assert first["frames"] == 10 and first["size"] == "216x384" and first["bytes"] > 0
    assert first["peak_memory_mb"] > 0 and first["seconds"] >= 0
    assert (tmp_path / "d1.mp4").read_bytes() == (tmp_path / "d2.mp4").read_bytes() and second["frames"] == 10
    assert _frames(tmp_path / "d1.mp4") == 10
    assert pixel_at(tmp_path / "d1.mp4", 0.0, 216 // 2, 380) != pixel_at(tmp_path / "d1.mp4", 0.0, 216 // 2, 100)


def test_check_report_gets_the_engine_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(diagnostic, "report_lines", lambda settings: ["Moteur 2D     : NumPy x, OpenCV y"])
    monkeypatch.setattr(check, "report", lambda root, env: "base")
    assert check.run().splitlines()[-1].startswith("Moteur 2D")


def test_missing_numpy_or_opencv_gives_a_clear_french_message(monkeypatch: pytest.MonkeyPatch) -> None:
    real = motion2d.importlib.import_module

    def fake(name: str, *args: object) -> object:
        if name == "cv2":
            raise ImportError("No module named 'cv2'")
        return real(name, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(motion2d.importlib, "import_module", fake)
    with pytest.raises(motion2d.MotionUnavailableError, match=r"opencv-python-headless.*macOS 15"):
        motion2d.require()
    assert "INDISPONIBLE" in diagnostic.report_lines(Settings())[0]


@pytest.mark.slow
def test_the_rest_of_the_program_never_loads_numpy_or_opencv() -> None:
    code = (
        "import sys, video_pipeline.main, video_pipeline.workflow.check, video_pipeline.engines.motion2d; "
        "print('numpy' in sys.modules, 'cv2' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]
