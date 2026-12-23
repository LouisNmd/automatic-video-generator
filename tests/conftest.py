"""Shared test helpers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def make_color_image(path: Path, color: str, size: str = "640x480") -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s={size}", "-frames:v", "1", str(path)],
        check=True,
    )
    return path


def make_clip(path: Path, color: str, seconds: float, size: str = "360x640") -> Path:
    """A silent H.264 clip of one colour."""
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s={size}:r=24:d={seconds}",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
    )
    return path


def make_tone(path: Path, seconds: float) -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=d={seconds}", str(path)],
        check=True,
    )
    return path


def pixel_at(video: Path, seconds: float, x: int = 540, y: int = 300) -> tuple[int, int, int]:
    """Return the RGB value of one pixel of the frame shown at ``seconds``."""
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(seconds),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"crop=2:2:{x}:{y}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return raw[0], raw[1], raw[2]


@pytest.fixture(autouse=True)
def _no_depth_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The depth model may or may not be on the machine (#422): the tests that want one ask for a fake."""
    monkeypatch.setenv("VIDEO_GEN_DEPTH_MODEL", "/nonexistent/depth-model.onnx")


@pytest.fixture(autouse=True)
def _no_balance_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The low-balance alert of paid confirmations (#125) reads provider balances: no test may reach the network."""
    import requests

    class Offline(requests.Session):
        def get(self, *args: object, **kwargs: object) -> requests.Response:  # type: ignore[override]
            raise requests.ConnectionError("réseau coupé dans les tests")

    monkeypatch.setattr("video_pipeline.app.balances_api.new_session", lambda: Offline())


@pytest.fixture(autouse=True)
def _own_app_support(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI reads the app's ``settings.json`` (#313): no test may see the one of the developer's machine."""
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path_factory.mktemp("app_support")))
