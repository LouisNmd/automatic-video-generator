"""Shared test helpers."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

requires_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


_LOCAL = ("127.0.0.1", "::1", "localhost")


@pytest.fixture(autouse=True)
def no_outside_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that forgets to fake a connector fails here instead of calling (and paying) the real service.

    A proxy on this machine counts as outside: it would carry the call on.
    """
    real = socket.socket.connect
    proxies = {urlsplit(v).port for k, v in os.environ.items() if k.lower() in ("http_proxy", "https_proxy")}

    def connect(self: socket.socket, address: Any) -> None:
        if self.family in (socket.AF_INET, socket.AF_INET6) and (address[0] not in _LOCAL or address[1] in proxies):
            raise OSError(f"appel réseau interdit dans les tests : {address[0]}")
        real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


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
def _no_balance_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The low-balance alert of paid confirmations (#125) reads provider balances: no test may reach the network."""
    import requests

    class Offline(requests.Session):
        def get(self, *args: object, **kwargs: object) -> requests.Response:  # type: ignore[override]
            raise requests.ConnectionError("réseau coupé dans les tests")

    monkeypatch.setattr("video_pipeline.app.routes.balances.new_session", lambda: Offline())


@pytest.fixture(autouse=True)
def _own_app_support(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI reads the app's ``settings.json`` (#313): no test may see the one of the developer's machine."""
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(tmp_path_factory.mktemp("app_support")))
