"""A short title at the top during the hook, an option of the Montage stage (ticket #115)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from video_pipeline.assembler import Assembler
from video_pipeline.captions import CaptionsGenerator, build_ass, printable_title
from video_pipeline.config import Settings
from video_pipeline.effects import AssemblyOptions
from video_pipeline.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.voice_generator import probe_duration

from .conftest import make_color_image, make_tone, requires_ffmpeg


def _timeline() -> Timeline:
    words = [WordTiming(text="Un", start=0.2, end=0.5), WordTiming(text="deux.", start=0.6, end=1.0)]
    scene = SceneTiming(index=0, text="Un deux.", audio_path="v.mp3", start=0.0, duration=4.0, words=words)
    return Timeline(voice_engine="test", scenes=[scene])


def test_the_title_loses_its_emoji_and_every_ass_control_character() -> None:
    assert printable_title("Elle a mangé du dentifrice 😨") == "Elle a mangé du dentifrice"
    assert printable_title("Le roi {\\an5} a 37° de fièvre ⚔️") == "Le roi an5 a 37° de fièvre"
    assert printable_title("Cafe" + chr(0x301) + " \U0001f920") == "Café"  # decomposed accent is recomposed


def test_without_a_title_the_captions_are_the_same_as_before() -> None:
    config = Settings().captions
    plain = build_ass(_timeline().words, config, (1080, 1920))
    assert "Dialogue: 1" not in plain
    assert build_ass(_timeline().words, config, (1080, 1920), title="") == plain
    assert build_ass(_timeline().words, config, (1080, 1920), title="🤠") == plain  # nothing drawable left


def test_the_title_is_an_event_of_the_first_seconds_at_the_top() -> None:
    config = Settings().captions
    ass = build_ass(_timeline().words, config, (1080, 1920), title="Il a arnaqué le mauvais cow-boy 🤠")
    line = next(line for line in ass.splitlines() if line.startswith("Dialogue: 1"))
    assert line.endswith(",Il a arnaqué le mauvais cow-boy")
    assert ",0:00:00.00,0:00:02.00,Title," in line
    style = next(line for line in ass.splitlines() if line.startswith("Style: Title"))
    assert f",8,80,80,{config.title_margin_v}," in style, "top centre, under the status bar of the platforms"


def test_it_is_off_by_default_and_the_pipeline_reads_the_option(tmp_path: Path) -> None:
    from video_pipeline.pipeline import Pipeline

    assert AssemblyOptions().title is False
    (tmp_path / "script.json").write_text(json.dumps({"title": "Un titre 🤠"}), encoding="utf-8")
    assert Pipeline._screen_title(tmp_path) is None
    AssemblyOptions(title=True).save(tmp_path)
    assert Pipeline._screen_title(tmp_path) == "Un titre 🤠"


def test_the_generator_writes_the_title_only_when_given(tmp_path: Path) -> None:
    generator = CaptionsGenerator(Settings())
    generator.generate(_timeline(), tmp_path / "a.ass", None, "Mon titre 🤠")
    generator.generate(_timeline(), tmp_path / "b.ass", None)
    assert "Mon titre" in (tmp_path / "a.ass").read_text(encoding="utf-8")
    assert "Title," not in (tmp_path / "b.ass").read_text(encoding="utf-8").split("[Events]")[1]


def _white_in_band(video: Path, seconds: float) -> int:
    """Number of near-white pixels in the band of the frame where the title is written."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(video), "-frames:v", "1", "-vf",
         "crop=1080:200:0:230", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return sum(1 for i in range(0, len(raw), 3) if min(raw[i : i + 3]) > 200)


@requires_ffmpeg
def test_the_title_is_on_screen_during_the_two_first_seconds_only(tmp_path: Path) -> None:
    image = make_color_image(tmp_path / "red.png", "red", size="1080x1920")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    settings = Settings()
    settings.assembler.ken_burns = False
    settings.captions.margin_v = 100  # key words never reach the band under test
    plain = tmp_path / "plain.ass"
    titled = tmp_path / "titled.ass"
    generator = CaptionsGenerator(settings)
    generator.generate(Timeline(voice_engine="t", scenes=[]), plain)
    generator.generate(Timeline(voice_engine="t", scenes=[]), titled, None, "Un titre bien visible")
    assembler = Assembler(settings)
    with_title = assembler.assemble([image], [4.0], voice, titled, tmp_path / "with.mp4")
    without = assembler.assemble([image], [4.0], voice, plain, tmp_path / "without.mp4")

    assert _white_in_band(with_title, 1.0) > 300, "title present at 1 s"
    assert _white_in_band(with_title, 3.0) == 0, "title gone at 3 s"
    assert _white_in_band(without, 1.0) == 0
    assert probe_duration(with_title) == pytest.approx(probe_duration(without), abs=0.05)
