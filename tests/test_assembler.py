from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.assembler import Assembler, split_duration
from video_pipeline.config import Settings
from video_pipeline.utils import probe_duration

from .conftest import make_color_image, make_tone, pixel_at, requires_ffmpeg


def test_split_duration_sums_to_total_and_follows_text_length() -> None:
    durations = split_duration(["court", "un texte beaucoup plus long que le premier"], 10.0)
    assert sum(durations) == pytest.approx(10.0)
    assert durations[1] > durations[0]
    assert all(d >= 1.0 for d in durations)


def test_split_duration_handles_short_audio() -> None:
    durations = split_duration(["a", "b", "c", "d"], 2.0)
    assert sum(durations) == pytest.approx(2.0)
    assert all(d > 0 for d in durations)


def test_command_bounds_every_image_and_does_not_halve_the_voice(tmp_path: Path) -> None:
    music = tmp_path / "music.mp3"
    music.write_bytes(b"")
    cmd = Assembler(Settings()).build_command(
        [tmp_path / "a.png", tmp_path / "b.png"], [2.0, 3.0],
        tmp_path / "voice.mp3", tmp_path / "captions.ass", tmp_path / "out.mp4", music,
    )
    assert cmd.count("-loop") == 2
    assert "2.000" in cmd and "3.000" in cmd
    assert cmd[cmd.index("-stream_loop") + 1] == "-1"
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "normalize=0" in graph
    assert "setsar=1" in graph


@requires_ffmpeg
def test_render_shows_each_scene_image(tmp_path: Path) -> None:
    red = make_color_image(tmp_path / "red.png", "red")
    blue = make_color_image(tmp_path / "blue.png", "blue")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    captions = tmp_path / "captions.ass"
    captions.write_text(Path("examples/captions_example.ass").read_text(encoding="utf-8"), encoding="utf-8")

    out = Assembler(Settings()).assemble([red, blue], [2.0, 2.0], voice, captions, tmp_path / "out.mp4")

    assert probe_duration(out) == pytest.approx(4.0, abs=0.15)
    r, g, b = pixel_at(out, 0.5)
    assert r > 200 and b < 60, "first scene should be red"
    r, g, b = pixel_at(out, 3.5)
    assert b > 200 and r < 60, "second scene should be blue"
