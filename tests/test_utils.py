from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from video_pipeline.config import load_settings
from video_pipeline.llm import extract_json
from video_pipeline.utils import escape_filter_path

from .conftest import requires_ffmpeg


def test_extract_json_ignores_text_around() -> None:
    assert extract_json('Voici :\n{"a": 1}\nFin') == {"a": 1}


def test_extract_json_raises_value_error() -> None:
    with pytest.raises(ValueError):
        extract_json("pas de json")


def test_env_is_read_when_settings_are_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("USE_ELEVENLABS", "false")
    settings = load_settings()
    assert settings.log_level == "DEBUG"
    assert settings.use_elevenlabs is False
    assert settings.assembler.size == (1080, 1920)


@requires_ffmpeg
def test_escaped_path_is_accepted_by_ffmpeg(tmp_path: Path) -> None:
    folder = tmp_path / "run: l'été, [x]; y"
    folder.mkdir()
    captions = folder / "captions.ass"
    captions.write_text(Path("examples/captions_example.ass").read_text(encoding="utf-8"), encoding="utf-8")
    graph = f"[0:v]ass=filename={escape_filter_path(captions)}[v]"
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=1080x1920:d=1",
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-frames:v",
            "1",
            str(tmp_path / "o.png"),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
