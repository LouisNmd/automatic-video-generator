from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.assembler import Assembler
from video_pipeline.config import Settings
from video_pipeline.utils import probe_duration

from .conftest import make_color_image, make_tone, pixel_at, requires_ffmpeg


def test_command_bounds_every_image_and_does_not_halve_the_voice(tmp_path: Path) -> None:
    music = tmp_path / "music.mp3"
    music.write_bytes(b"")
    cmd = Assembler(Settings()).build_command(
        [tmp_path / "a.png", tmp_path / "b.png"],
        [2.0, 3.0],
        tmp_path / "voice.mp3",
        tmp_path / "captions.ass",
        tmp_path / "out.mp4",
        music,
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

    settings = Settings()
    settings.assembler.ken_burns = False
    out = Assembler(settings).assemble([red, blue], [2.0, 2.0], voice, captions, tmp_path / "out.mp4")

    assert probe_duration(out) == pytest.approx(4.0, abs=0.15)
    r, _g, b = pixel_at(out, 0.5, y=960)
    assert r > 200 and b < 60, "first scene should be red"
    r, _g, b = pixel_at(out, 3.5, y=960)
    assert b > 200 and r < 60, "second scene should be blue"


def test_ken_burns_alternates_zoom_direction() -> None:
    settings = Settings()
    settings.assembler.ken_burns_zoom = 0.1
    assembler = Assembler(settings)
    zoom_in = assembler._scene_filter(0, 3.0)
    zoom_out = assembler._scene_filter(1, 3.0)
    assert "zoompan=z='1+0.1*on/90'" in zoom_in
    assert "zoompan=z='1.1-0.1*on/90'" in zoom_out


def test_landscape_images_are_shown_whole_over_a_blur() -> None:
    assembler = Assembler(Settings())
    assert "boxblur" in assembler.still_filter(1600, 1000)
    assert "boxblur" not in assembler.still_filter(1000, 1600)
    settings = Settings()
    settings.visuals.fit = "cover"
    assert "boxblur" not in Assembler(settings).still_filter(1600, 1000)
