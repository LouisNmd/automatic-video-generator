"""The 2D engine's core (#177): matte, layer pose, curves, FFmpeg writer, diagnostic render. No network."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from video_pipeline import check, motion2d
from video_pipeline.config import Settings
from video_pipeline.motion2d import curves, diagnostic
from video_pipeline.motion2d.layer import Canvas, camera, compose, mirror, opaque, pose, put, shadow, tint, upscale
from video_pipeline.motion2d.matte import matte
from video_pipeline.motion2d.writer import FrameWriter
from video_pipeline.tools import ffprobe

from .conftest import pixel_at, requires_ffmpeg


def _drawing() -> np.ndarray:
    """A character on a pure green background: red body, dark ink outline, an anti-aliased edge."""
    img = np.zeros((240, 200, 3), np.uint8)
    img[:] = (0, 255, 0)
    cv2.ellipse(img, (100, 120), (70, 100), 0, 0, 360, (40, 60, 200), -1, cv2.LINE_AA)
    cv2.ellipse(img, (100, 120), (70, 100), 0, 0, 360, (14, 14, 16), 5, cv2.LINE_AA)
    return img


def test_matte_keeps_the_inside_opaque_and_leaves_no_green() -> None:
    result = matte(_drawing())
    alpha = result.layer[..., 3]
    inside = np.zeros(alpha.shape, np.uint8)
    cv2.ellipse(inside, (100, 120), (60, 90), 0, 0, 360, 1, -1)
    assert (alpha[inside > 0] == 255).all(), "the inside of the drawing stays fully opaque"
    assert alpha[0, 0] == 0 and alpha[-1, -1] == 0, "the background is transparent"
    b, g, r, a = (result.layer[..., i].astype(int) for i in range(4))
    visible = a > 0
    assert (g[visible] <= np.maximum(r, b)[visible] + 2).all(), "no green left in the result"


def test_matte_edge_has_no_light_fringe() -> None:
    result = matte(_drawing())
    a = result.layer[..., 3].astype(float)
    edge = (a > 20) & (a < 235)
    assert edge.any()
    colors = result.layer[..., :3].astype(float)[edge] / (a[edge] / 255)[:, None]
    assert colors.max() < 110, "an anti-aliased edge takes the ink colour, never a light halo"


def test_matte_removes_dust() -> None:
    img = _drawing()
    img[5:9, 5:9] = (40, 60, 200)  # a 16-pixel speck
    assert matte(img).layer[7, 7, 3] == 0


def test_pose_puts_the_pivot_exactly_where_asked() -> None:
    layer = np.zeros((20, 20, 4), np.uint8)
    layer[:] = 255
    frame = np.zeros((100, 100, 3), np.uint8)
    put(frame, layer, pose(50, 40, px=10, py=10))
    assert frame[40, 50].tolist() == [255, 255, 255] and frame[30, 40].tolist() == [255, 255, 255]
    assert frame[29, 39].tolist() == [0, 0, 0] and frame[60, 50].tolist() == [0, 0, 0]


def test_rotation_keeps_the_pivot_still() -> None:
    layer = np.full((20, 20, 4), 255, np.uint8)
    for angle in (0, 33, 90, 180):
        frame = np.zeros((100, 100, 3), np.uint8)
        put(frame, layer, pose(50, 50, rot=angle, px=10, py=10))
        assert frame[50, 50].tolist() == [255, 255, 255], angle


def test_nothing_outside_the_frame_is_drawn_and_nothing_crashes() -> None:
    layer = np.full((20, 20, 4), 255, np.uint8)
    frame = np.zeros((50, 50, 3), np.uint8)
    put(frame, layer, pose(500, 500))
    put(frame, layer, pose(-500, -500))
    assert not frame.any()


def test_put_respects_opacity_and_clip() -> None:
    layer = np.full((10, 10, 4), 255, np.uint8)
    frame = np.zeros((20, 20, 3), np.uint8)
    put(frame, layer, pose(0, 0), opacity=0.5)
    assert 120 <= frame[5, 5, 0] <= 135
    frame[:] = 0
    clip = np.zeros((20, 20), np.uint8)
    clip[:, 5:] = 255
    put(frame, layer, pose(0, 0), clip=clip)
    assert frame[5, 2].tolist() == [0, 0, 0] and frame[5, 7].tolist() == [255, 255, 255]


def test_camera_zooms_around_its_focus_and_compose_applies_it_last() -> None:
    canvas = Canvas(100, 100)
    cam = camera(canvas, 2.0, 50, 50)
    assert cam @ [50, 50, 1] == pytest.approx([50, 50]) and cam @ [60, 50, 1] == pytest.approx([70, 50])
    m = compose(pose(10, 0), cam)
    assert m @ [0, 0, 1] == pytest.approx(cam @ [10, 0, 1])


def test_helpers_keep_the_alpha_premultiplied() -> None:
    layer = matte(_drawing()).layer
    for out in (upscale(layer, 1.5, 0.2), upscale(layer, 0.5), mirror(layer), tint(layer, (0.5, 0.5, 0.5))):
        assert (out[..., :3] <= out[..., 3:]).all()
    assert opaque(np.zeros((4, 4, 3), np.uint8))[..., 3].min() == 255
    assert shadow(60, 20).shape[2] == 4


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
            put(frame, np.full((30, 30, 4), 255, np.uint8), pose(10 + 6 * i, 96))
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
        "import sys, video_pipeline.main, video_pipeline.check, video_pipeline.motion2d; "
        "print('numpy' in sys.modules, 'cv2' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]
