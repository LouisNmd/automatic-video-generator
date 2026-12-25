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

from video_pipeline.connectors.ffmpeg import probe_duration
from video_pipeline.core import tools
from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import CaptionsConfig, Settings, resource_path
from video_pipeline.core.emphasis import emphasis_problem, find_emphasis
from video_pipeline.core.segments import Effects, SceneEffects
from video_pipeline.core.text import normalize
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.montage.assembler import Assembler
from video_pipeline.engines.montage.caption_widths import ass_size, descent, key_size
from video_pipeline.engines.montage.captions import CaptionsGenerator, build_ass
from video_pipeline.engines.montage.effects import build_effects, key_words

from .conftest import make_color_image, requires_ffmpeg
from .render_video import render_video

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
    """Settings with every effect on, except the ones switched off by name (``punch=False``…)."""
    settings = Settings()
    settings.assembler.resolution = "270x480"  # same 9:16 ratio, 16 times fewer pixels (#214)
    settings.assembler.ken_burns = False
    settings.assembler.punch_in.enabled = off.get("punch", True)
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


def test_never_more_than_three_flashes_in_any_second() -> None:
    from video_pipeline.engines.montage.effects import limit_flashes, scene_starts

    starts = scene_starts([0.3] * 10)
    kept, warnings = limit_flashes(list(range(10)), starts)
    for first in kept:
        assert len([i for i in kept if 0 <= starts[i] - starts[first] <= 1.0]) <= 3
    assert kept[:3] == [0, 1, 2], "the first flashes of a window are the ones kept"
    assert len(warnings) == 1 and "pas plus de 3 flashs par seconde" in warnings[0]
    assert "scènes 4" in warnings[0] or "scène 4" in warnings[0]


def test_the_normal_flash_choice_is_left_alone() -> None:
    from video_pipeline.engines.montage.effects import limit_flashes, scene_starts

    starts = scene_starts([3.0, 3.0, 3.0, 3.0])
    assert limit_flashes([3, 1, 99, -1], starts) == ([1, 3], [])
    assert limit_flashes([], starts) == ([], [])


def test_removed_flashes_change_neither_the_cuts_nor_the_duration() -> None:
    timeline = _timeline([0.3] * 8)
    settings = _settings()
    crowded = build_effects(settings, timeline, _scenes(), AssemblyOptions(flash_scenes=list(range(1, 8))))
    plain = build_effects(settings, timeline, _scenes(), AssemblyOptions())
    assert len(crowded.scenes) == len(plain.scenes) == 8
    starts = [i * 0.3 for i in range(8)]
    on = [starts[i] for i, e in enumerate(crowded.scenes) if e.flash]
    assert on[:3] == starts[1:4] and len(on) < 7  # scene 0 never takes a flash (#110)
    assert all(len([x for x in on if 0 <= x - first <= 1.0]) <= 3 for first in on)
    assert any("flash retiré" in w for w in crowded.warnings)


def test_a_missing_key_word_gives_a_warning() -> None:
    effects = build_effects(_settings(), _timeline(), _scenes({1: "introuvable"}))
    assert effects.warnings == ["scène 2 : mot clé « introuvable » introuvable dans le texte lu"]
    assert key_words(_scenes({1: "introuvable"}), _timeline())[1] == effects.warnings


def test_assembly_options_are_tolerant(tmp_path: Path) -> None:
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    (tmp_path / "assembly.json").write_text("{not json", encoding="utf-8")
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions()
    AssemblyOptions(flash_scenes=[3]).save(tmp_path)
    assert AssemblyOptions.load(tmp_path) == AssemblyOptions(flash_scenes=[3])


# ------------------------------------------------------------------ the command


def _chains(settings: Settings, effects: Effects | None = None) -> list[str]:
    """The video filter of each scene, as its segment is drawn."""
    assembler = Assembler(settings)
    return [
        assembler._scene_filter(i, duration, effects.scenes[i] if effects else None)
        for i, duration in enumerate(DURATIONS)
    ]


def _graph(settings: Settings, effects: Effects | None = None, music: bool = False, tmp: Path = Path("/tmp")) -> str:
    """Every scene filter, then the audio graph of the final mix."""
    music_path = None
    if music:
        music_path = tmp / "music.mp3"
        music_path.write_bytes(b"")
    cmd = Assembler(settings).build_mux_command(
        tmp / "video.mp4", tmp / "voice.mp3", tmp / "out.mp4", sum(DURATIONS), music_path
    )
    return ";".join([*_chains(settings, effects), cmd[cmd.index("-filter_complex") + 1]])


def test_no_punch_in_on_the_first_scene_but_on_every_other_one() -> None:
    chains = _chains(_settings())
    assert "crop=w=iw/" not in chains[0], "the hook starts on a sharp, normal framing"
    assert all("crop=w=iw/1.08000" in chain for chain in chains[1:5]), "a tighter framing from the cut on"


def test_punch_in_can_be_switched_off() -> None:
    graph = _graph(_settings(punch=False))
    assert "zoompan" not in graph and "crop=w=iw/" not in graph


def test_the_camera_moves_follow_a_fixed_sequence_and_are_deterministic() -> None:
    settings = Settings()
    settings.assembler.punch_in.enabled = False
    assembler = Assembler(settings)
    chains = [assembler._scene_filter(i, 3.0) for i in range(5)]
    assert chains == [assembler._scene_filter(i, 3.0) for i in range(5)]
    assert "x='iw/2-(iw/zoom/2)'" in chains[0] and "x='iw/2-(iw/zoom/2)'" in chains[1], "in and out stay centred"
    assert "x='iw*" in chains[2] and "x='iw*" in chains[3] and chains[2] != chains[3], "left and right pan"
    assert chains[4] == chains[0], "the sequence starts again"
    assert [assembler._camera(i, 3.0, None, True).move for i in range(5)] == ["in", "out", "left", "right", "in"]
    settings.assembler.ken_burns_moves = ["out"]
    assert Assembler(settings)._camera(0, 3.0, None, True).move == "out"


def test_a_clip_gets_the_framing_after_fitting() -> None:
    chain = Assembler(Settings())._clip_filter(1.0, 1.0, 2, SceneEffects(flash=True))
    assert chain.index("trim=duration") < chain.index("crop=w=iw/1.08000") < chain.index("fade=type=in")
    assert "zoompan" not in chain, "a fixed framing is a plain crop: nothing moves, nothing shakes"
    assert "zoompan" not in Assembler(Settings())._clip_filter(1.0, 1.0, 0)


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


# ------------------------------------------------------------------ real renders


def _images(tmp_path: Path) -> list[Path]:
    return [make_color_image(tmp_path / f"{c}.png", c, "270x480") for c in COLORS]


def _silent_voice(path: Path, seconds: float) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            str(seconds),
            str(path),
        ],
        check=True,
    )
    return path


def _empty_captions(path: Path) -> Path:
    path.write_text(build_ass([], Settings().captions, (1080, 1920)), encoding="utf-8")
    return path


def _render(
    tmp_path: Path,
    name: str,
    settings: Settings,
    flashes: list[int] | None = None,
    key_words: dict[int, str] | None = None,
) -> Path:
    out = tmp_path / f"{name}.mp4"
    render_video(
        settings,
        _images(tmp_path),
        DURATIONS,
        _silent_voice(tmp_path / "voice.wav", sum(DURATIONS)),
        _empty_captions(tmp_path / "c.ass"),
        out,
        options=AssemblyOptions(flash_scenes=flashes or []),
        scenes=_scenes(key_words or {}),
    )
    return out


def _frames(video: Path) -> list[tuple[int, int, int]]:
    """Mean colour of the top of every frame (the captions are at the bottom)."""
    raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video), "-vf", "crop=iw:ih/4:0:0,scale=1:1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]


NAMED = {
    "red": (255, 0, 0),
    "blue": (0, 0, 255),
    "green": (0, 128, 0),
    "yellow": (255, 255, 0),
    "magenta": (255, 0, 255),
}


def _label(pixel: tuple[int, int, int]) -> str:
    candidates = {**NAMED, "white": (255, 255, 255)}
    return min(candidates, key=lambda name: sum((a - b) ** 2 for a, b in zip(pixel, candidates[name], strict=True)))


def _cuts(video: Path) -> list[int]:
    """Frame of each change of picture: the first frame that is not the colour of the scene before."""
    labels = [_label(p) for p in _frames(video)]
    return [i for i in range(1, len(labels)) if labels[i] != labels[i - 1] and labels[i - 1] in NAMED]


@pytest.mark.slow
@requires_ffmpeg
def test_effects_change_neither_the_duration_nor_the_cuts(tmp_path: Path) -> None:
    plain_settings = _settings(punch=False, ducking=False)
    plain = _render(tmp_path, "plain", plain_settings)
    fancy = _render(tmp_path, "fancy", _settings(), [2], {1: "soudain", 3: "trois"})
    assert probe_duration(fancy) == pytest.approx(probe_duration(plain), abs=1 / FPS)
    assert probe_duration(fancy) == pytest.approx(sum(DURATIONS), abs=0.1)
    expected = [round(sum(DURATIONS[:i]) * FPS) for i in range(1, len(DURATIONS))]
    assert _cuts(plain) == pytest.approx(expected, abs=1)
    assert _cuts(fancy) == _cuts(plain), "every cut falls on the same frame with and without effects"
    assert len(_frames(fancy)) == len(_frames(plain))


@pytest.mark.slow
@requires_ffmpeg
def test_the_flash_is_white_at_the_start_of_the_chosen_scene_and_only_there(tmp_path: Path) -> None:
    settings = _settings()
    labels = [_label(p) for p in _frames(_render(tmp_path, "fancy", settings, [2]))]
    start = round(sum(DURATIONS[:2]) * FPS)
    assert labels[start] == "white", "the flash starts on the first frame of the scene"
    assert "white" not in labels[start + settings.assembler.flash.frames + 1 :]
    assert "white" not in labels[:start]
    assert labels[start + 8] == "green", "and the scene shows its own picture after it"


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


def test_the_flash_warning_is_singular_for_one_flash_and_plural_for_more() -> None:
    from video_pipeline.engines.montage.effects import limit_flashes

    starts = [0.0, 0.2, 0.4, 0.6, 5.0]
    kept, one = limit_flashes([0, 1, 2, 3], starts)
    assert len(kept) == 3 and one == [
        "flash retiré en scène 4 : pas plus de 3 flashs par seconde (sécurité pour les personnes photosensibles)"
    ]
    starts = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
    kept, several = limit_flashes([0, 1, 2, 3, 4, 5], starts)
    assert len(kept) == 3
    assert several == [
        "flash retirés en scènes 4, 5, 6 : pas plus de 3 flashs par seconde "
        "(sécurité pour les personnes photosensibles)"
    ]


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
