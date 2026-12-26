"""The punchy edit (ticket #82): punch-in, camera moves, key words, flash, sound design, ducking.

The rule that matters: **no effect moves an image against the voice**. Every effect lives inside its scene or on the
audio, so the total duration and the instant of every cut are the same with and without effects.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.core import tools
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import CaptionsConfig, Settings, resource_path
from video_pipeline.core.emphasis import emphasis_problem, find_emphasis
from video_pipeline.core.text import normalize
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.montage.caption_widths import ass_size, descent, key_size
from video_pipeline.engines.montage.captions import CaptionsGenerator, build_ass
from video_pipeline.engines.montage.key_words import key_words

from .conftest import requires_ffmpeg

FPS = 30
COLORS = ["red", "blue", "green", "yellow", "magenta"]
DURATIONS = [1.0, 1.2, 1.1, 1.3, 1.0]


def _timeline(durations: list[float] = DURATIONS) -> Timeline:
    """One scene per duration, each « un deux trois » spoken in its first second."""
    scenes: list[SceneTiming] = []
    start = 0.0
    for index, duration in enumerate(durations):
        words = [
            WordTiming(text=text, start=start + 0.1 + 0.2 * n, end=start + 0.25 + 0.2 * n)
            for n, text in enumerate(["Un,", "soudain", "trois."])
        ]
        scenes.append(
            SceneTiming(
                index=index, text="Un, soudain trois.", audio_path="", start=start, duration=duration, words=words
            )
        )
        start += duration
    return Timeline(voice_engine="test", scenes=scenes)


def _scenes(emphasis: dict[int, str] | None = None, turn: int = 3) -> list[dict[str, Any]]:
    emphasis = emphasis or {}
    return [
        {"text": "Un, soudain trois.", "beat": "turn" if i == turn else "context", "emphasis": emphasis.get(i)}
        for i in range(len(DURATIONS))
    ]


def _settings(**off: bool) -> Settings:
    """Settings with every effect on, except the ones switched off by name (``ducking=False``)."""
    settings = Settings()
    settings.assembler.resolution = "270x480"  # same 9:16 ratio, 16 times fewer pixels (#214)
    settings.assembler.ducking.enabled = off.get("ducking", True)
    return settings


# ------------------------------------------------------------------ words and key words


def test_words_are_compared_without_case_accents_or_punctuation() -> None:
    assert normalize("Soudain,") == normalize("SOUDAIN") == "soudain"
    assert normalize("Élève !") == "eleve"
    words = [WordTiming(text=t, start=i, end=i + 0.5) for i, t in enumerate(["Il", "était", "Soudain,", "là"])]
    assert find_emphasis(words, "soudain") == 2
    assert find_emphasis(words, "etait soudain") == 1
    assert find_emphasis(words, "demain") is None
    assert find_emphasis(words, "  ") is None


def test_a_key_word_must_be_in_the_text_and_short() -> None:
    assert emphasis_problem("Il perd tout, soudain.", "soudain") is None
    assert emphasis_problem("Il perd tout, soudain.", "") is None
    assert "n'est pas dans le texte" in (emphasis_problem("Il perd tout.", "soudain") or "")
    assert "3 au plus" in (emphasis_problem("a b c d", "a b c d") or "")


# ------------------------------------------------------------------ the plan of the effects


def test_a_missing_key_word_gives_a_warning() -> None:
    warnings = key_words(_scenes({1: "introuvable"}), _timeline())[1]
    assert warnings == ["scène 2 : mot clé « introuvable » introuvable dans le texte lu"]


def test_assembly_options_are_tolerant(tmp_path: Path) -> None:
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    (tmp_path / "assembly.json").write_text("{not json", encoding="utf-8")
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    AssemblyOptions(flash_scenes=[3]).save(tmp_path)
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions(flash_scenes=[3])


# ------------------------------------------------------------------ the command


def _graph(settings: Settings, music: bool = False, tmp: Path = Path("/tmp")) -> str:
    """The audio graph of the final mix."""
    music_path = None
    if music:
        music_path = tmp / "music.mp3"
        music_path.write_bytes(b"")
    cmd = Assembler(settings).build_mux_command(
        tmp / "video.mp4", tmp / "voice.mp3", tmp / "out.mp4", sum(DURATIONS), music_path
    )
    return cmd[cmd.index("-filter_complex") + 1]


def test_ducking_only_exists_with_music(tmp_path: Path) -> None:
    assert "sidechaincompress" not in _graph(_settings(), tmp=tmp_path)
    with_music = _graph(_settings(), music=True, tmp=tmp_path)
    assert (
        "volume=0.3" in with_music
        and "sidechaincompress=threshold=0.1:ratio=3.0" in with_music
        and "asplit=2[voice][voice_key]" in with_music
    )
    assert "sidechaincompress" not in _graph(_settings(ducking=False), music=True, tmp=tmp_path)


# ------------------------------------------------------------------ captions


def _words(*texts: str) -> list[WordTiming]:
    return [WordTiming(text=t, start=i * 0.5, end=i * 0.5 + 0.4) for i, t in enumerate(texts)]


def test_the_key_word_is_only_told_apart_by_its_font() -> None:
    settings = Settings()
    marked = build_ass(_words("Il", "Perd", "tout."), settings.captions, (1080, 1920), {1})
    used = set(re.findall(r"(\{\\r\\fnPlayball[^}]*\})([^{]*)", marked))
    assert used == {(r"{\r\fnPlayball\fs132\b0\c&HFFFFFF&}", "Perd")}, "same font, white, own case, in every state"
    assert "PERD" not in marked and r"\pos(540,1270)" not in marked


def test_captions_without_a_key_word_do_not_change() -> None:
    settings = Settings()
    words = _words("Il", "perd", "tout.", "Puis", "rien.")
    other = settings.captions.model_copy(update={"emphasis_font": ""})
    plain = build_ass(words, settings.captions, (1080, 1920))
    assert plain == build_ass(words, other, (1080, 1920)) and "pos" not in plain


def test_the_other_words_keep_their_baseline_beside_a_key_word() -> None:
    settings = Settings()
    settings.captions.lines = 2
    marked = build_ass(_words("Il", "perd", "tout", "vite."), settings.captions, (1080, 1920), {2})
    main = ass_size(settings.captions.font, settings.captions.font_size)
    bottom = 1920 - settings.captions.margin_v
    ys = {int(y) for y in re.findall(r"\\pos\(540,(\d+)\)", marked)}
    big = key_size("Playball", main)
    lower = bottom + round(descent("Playball", big) - descent(settings.captions.font, main))
    upper = min(ys)
    assert max(ys) == lower
    assert bottom - main - 25 < upper < bottom - main  # raised a little, only above a calligraphy (#477)


def test_a_long_key_word_still_fits_the_screen() -> None:
    settings = Settings()
    words = _words("Anticonstitutionnellementissimement,", "oui.")
    assert "Size" in build_ass(words, settings.captions, (1080, 1920), {0})


def test_neighbouring_key_words_share_one_run_of_the_font() -> None:
    settings = Settings()
    settings.captions.words_per_group = 3
    settings.captions.max_chars_per_group = 30
    marked = build_ass(_words("la", "reine", "Elizabeth"), settings.captions, (1080, 1920), {1, 2})
    assert "}reine Elizabeth{" in marked


def _yellow_rows(tmp_path: Path, content: str) -> tuple[int, int]:
    """Top and bottom rows of the highlighted (yellow) word on a rendered frame."""
    import cv2

    (tmp_path / "c.ass").write_text(content, encoding="utf-8")
    fonts = Path("assets/fonts").resolve()
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1", "-vf",
         f"ass=c.ass:fontsdir={fonts}", "-ss", "0.2", "-frames:v", "1", "c.png"],
        cwd=tmp_path, check=True,
    )  # fmt: skip
    frame = cv2.imread(str(tmp_path / "c.png"))
    yellow = (frame[:, :, 2] > 200) & (frame[:, :, 1] > 200) & (frame[:, :, 0] < 90)
    rows = yellow.any(axis=1).nonzero()[0]
    return int(rows[0]), int(rows[-1])


@requires_ffmpeg
# A calligraphy on the second line raises the first one (#477): (2, 3) is covered by the test of the inks.
@pytest.mark.parametrize(("lines", "key"), [(1, 1), (2, 1)])
def test_the_rendered_words_do_not_move_when_a_key_word_appears(tmp_path: Path, lines: int, key: int) -> None:
    settings = Settings()
    settings.captions.lines = lines
    words = _words("Il", "perd", "tout", "vite.")[: 2 * lines]
    size = (1080, 1920)
    later = [w.model_copy(update={"start": w.start * 2, "end": w.end * 2}) for w in words]
    plain = _yellow_rows(tmp_path, build_ass(later, settings.captions, size))
    marked = _yellow_rows(tmp_path, build_ass(later, settings.captions, size, {key}))
    assert abs(plain[0] - marked[0]) <= 1 and abs(plain[1] - marked[1]) <= 1


def test_old_key_word_settings_are_ignored() -> None:
    old = {"emphasis_color": "&H2D5AFF&", "emphasis_scale": 135}
    assert CaptionsConfig.model_validate(old).emphasis_font == "Playball"


# --------------------------------------------------------------------------- exact rules and edges (#215)


def test_a_key_group_is_found_at_the_very_end_and_as_the_whole_sentence() -> None:
    def spoken(*texts: str) -> list[WordTiming]:
        return [WordTiming(text=t, start=i * 0.3, end=i * 0.3 + 0.2) for i, t in enumerate(texts)]

    words = spoken("Un", "grand", "roi")
    assert find_emphasis(words, "grand roi") == 1, "a group that ends the sentence is found"
    assert find_emphasis(words, "Un grand roi") == 0, "so is a group that is the whole sentence"
    assert find_emphasis(words, "roi") == 2
    assert find_emphasis(words, "un grand roi énorme") is None, "longer than what was said"
    assert find_emphasis(words, "  ") is None and find_emphasis(words, "") is None
    assert find_emphasis([], "roi") is None


@pytest.mark.parametrize(("group", "expected"), [("soudain trois", [1, 2]), ("Un soudain trois", [0, 1, 2])])
def test_every_word_of_a_key_group_is_found(group: str, expected: list[int]) -> None:
    assert key_words(_scenes({0: group}), _timeline())[0] == {0: expected}


def test_a_number_written_in_digits_is_in_the_font_when_part_of_the_group(tmp_path: Path) -> None:
    words = [
        WordTiming(text=t, start=i * 0.4, end=i * 0.4 + 0.3) for i, t in enumerate(["en", "mille", "neuf", "cent"])
    ]
    timeline = Timeline(
        scenes=[SceneTiming(index=0, start=0, duration=2.0, words=words, text="", audio_path=str(tmp_path))],
        voice_engine="test",
    )
    settings = Settings()
    settings.captions.digits = True
    CaptionsGenerator(settings).generate(timeline, tmp_path / "c.ass", [{"emphasis": "neuf cent"}])
    written = (tmp_path / "c.ass").read_text(encoding="utf-8")
    assert re.search(r"\\fnPlayball[^}]*\}1900", written)


@requires_ffmpeg
@pytest.mark.parametrize(
    "text", [("la Tour", "Eiffel"), ("le savant naturaliste", "Charles Darwin"), ("Thomas Pesquet", "regarde")]
)
def test_two_lines_never_touch_beside_the_calligraphy(tmp_path: Path, text: tuple[str, str]) -> None:
    """Each line is rendered alone: their inks must not share a row."""
    settings = Settings()
    settings.captions.lines = 2
    settings.captions.words_per_group = 3
    settings.captions.max_chars_per_group = 22
    size = settings.assembler.size
    spoken = f"{text[0]}, {text[1]}".split()
    words = [WordTiming(text=t, start=i * 0.4, end=i * 0.4 + 0.3) for i, t in enumerate(spoken)]
    keys = {
        i
        for i, w in enumerate(spoken)
        if w.rstrip(",") in ["la", "Tour", "Eiffel", "Charles", "Darwin", "Thomas", "Pesquet"]
    }
    document = build_ass(words, settings.captions, size, keys)
    head, events = document.split("Effect, Text\n")
    upper, lower = events.splitlines()[:2]
    rows = []
    for event in (upper, lower):
        (tmp_path / "one.ass").write_text(
            head + "Effect, Text\n" + event.replace(r"{\fscx80\fscy80\t(0,80,\fscx100\fscy100)}", "") + "\n"
        )
        rows.append(_ink_rows(tmp_path / "one.ass", size))
    assert max(rows[0]) < min(rows[1])


def _ink_rows(captions: Path, size: tuple[int, int]) -> list[int]:
    fonts = resource_path("assets/fonts")
    out = subprocess.run(
        [tools.ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", f"color=black:s={size[0]}x{size[1]}:d=1",
         "-vf", f"ass={captions}:fontsdir={fonts}", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return [y for y in range(size[1]) if max(out[y * size[0] : (y + 1) * size[0]]) > 60]
