"""ffmpeg and ffprobe are found without relying on the terminal's PATH."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import video_pipeline
from video_pipeline.core import tools


def _fake_binary(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FFMPEG_PATH", raising=False)
    monkeypatch.delenv("FFPROBE_PATH", raising=False)


def test_explicit_path_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binary = _fake_binary(tmp_path / "custom", "ffmpeg")
    monkeypatch.setenv("FFMPEG_PATH", str(binary))
    assert tools.ffmpeg() == str(binary.resolve())
    monkeypatch.setenv("FFMPEG_PATH", str(tmp_path / "custom"))  # a folder works too
    assert tools.ffmpeg() == str(binary.resolve())


def test_binaries_shipped_in_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binary = _fake_binary(tmp_path / "bundle" / "bin", "ffprobe")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    assert tools.ffprobe() == str(binary.resolve())


def test_binaries_next_to_the_python_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binary = _fake_binary(tmp_path / "venv" / "bin", "ffmpeg")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "venv" / "bin" / "python3"))
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    assert tools.ffmpeg() == str(binary.resolve())


def test_path_is_the_last_resort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python3"))
    monkeypatch.setattr(sys, "argv", ["video-gen"])
    monkeypatch.setattr(tools.shutil, "which", lambda name: f"/somewhere/{name}")
    assert tools.ffmpeg() == "/somewhere/ffmpeg"


def test_missing_binaries_raise_a_french_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python3"))
    monkeypatch.setattr(sys, "argv", ["video-gen"])
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    assert tools.missing_tools() == ["ffmpeg", "ffprobe"]
    with pytest.raises(tools.ToolNotFoundError, match="FFmpeg est introuvable") as error:
        tools.ffprobe()
    assert "brew" not in str(error.value)


def test_no_command_calls_ffmpeg_by_its_bare_name() -> None:
    """Every command line must start with tools.ffmpeg() / tools.ffprobe() (an app has no PATH)."""
    source = Path(video_pipeline.__file__).parent
    offenders = [
        f"{path.name}:{n}"
        for path in source.rglob("*.py")
        if path.name != "tools.py"
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if '"ffmpeg",' in line or '"ffprobe",' in line or '["ffmpeg"' in line or '["ffprobe"' in line
    ]
    assert offenders == []
