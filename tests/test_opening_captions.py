"""The first scene's whole sentence on screen from the first frame; the title option is gone (#191)."""

from __future__ import annotations

import json
import re
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

from video_pipeline.core.assembly_options import AssemblyOptions
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import SceneTiming, Timeline, WordTiming
from video_pipeline.engines.montage.captions import (
    CaptionsGenerator,
    build_ass,
    opening_layout,
    opening_of,
    opening_problems,
    reading_speed,
)
from video_pipeline.engines.voice.voice_generator import probe_duration
from video_pipeline.workflow.fingerprints import _edit_choices

from .conftest import make_color_image, make_tone, requires_ffmpeg
from .render_video import render_video


def _words(text: str, start: float, step: float = 0.4) -> list[WordTiming]:
    return [
        WordTiming(text=w, start=round(start + i * step, 2), end=round(start + i * step + step - 0.05, 2))
        for i, w in enumerate(text.split())
    ]


def _timeline(first: str = "Il garde une clé de fer.", second: str = "Personne ne sait pourquoi il part.") -> Timeline:
    one = _words(first, 0.1)
    end_one = one[-1].end + 0.2
    two = _words(second, end_one + 0.1)
    return Timeline(
        voice_engine="test",
        scenes=[
            SceneTiming(index=0, text=first, audio_path="a", start=0.0, duration=end_one, words=one),
            SceneTiming(index=1, text=second, audio_path="b", start=end_one, duration=3.0, words=two),
        ],
    )


def _events(ass: str) -> list[tuple[float, float, str, str]]:
    found = []
    for line in ass.split("[Events]")[1].splitlines():
        match = re.match(r"Dialogue: \d+,(\d+):(\d+):([\d.]+),(\d+):(\d+):([\d.]+),(\w+),,0,0,0,,(.*)", line)
        if match:
            g = match.groups()
            found.append(
                (
                    int(g[0]) * 3600 + int(g[1]) * 60 + float(g[2]),
                    int(g[3]) * 3600 + int(g[4]) * 60 + float(g[5]),
                    g[6],
                    g[7],
                )
            )
    return found


def _ass(timeline: Timeline, settings: Settings | None = None) -> str:
    settings = settings or Settings()
    return build_ass(timeline.words, settings.captions, settings.assembler.size, None, opening_of(timeline))


def test_the_first_text_is_visible_at_zero_and_only_one_text_is_active_at_a_time() -> None:
    timeline = _timeline()
    events = _events(_ass(timeline))
    assert events[0][0] == 0.0, "the sentence is readable on the very first frame"
    first_end = timeline.scenes[0].start + timeline.scenes[0].duration
    in_first = [e for e in events if e[0] < first_end - 0.01]
    # Each event takes over from the previous one: never two texts on screen together.
    for before, after in pairwise(in_first):
        assert before[1] <= after[0] + 0.011
    assert in_first[-1][1] == pytest.approx(first_end, abs=0.011), "the sentence stays to the end of the scene"
    for event in in_first:
        for word in ("IL", "GARDE", "UNE", "CLÉ", "DE", "FER"):
            assert word in event[3], "the whole sentence is in every event"


def test_the_spoken_word_takes_the_usual_colour_and_the_others_do_not() -> None:
    events = _events(_ass(_timeline()))
    config = Settings().captions
    assert config.highlight_color in events[1][3]
    assert events[1][3].count(config.highlight_color) == 1


def test_the_groups_of_two_words_restart_at_scene_two() -> None:
    timeline = _timeline()
    events = _events(_ass(timeline))
    first_end = timeline.scenes[0].start + timeline.scenes[0].duration
    later = [e for e in events if e[0] >= first_end - 0.01]
    assert later and all(len(re.sub(r"\{[^}]*\}", "", e[3]).split()) <= 2 for e in later)
    assert re.sub(r"\{[^}]*\}", "", later[0][3]).split() == ["PERSONNE", "NE"]


def test_the_other_scenes_have_exactly_the_captions_they_had_before() -> None:
    timeline = _timeline()
    settings = Settings()
    before = build_ass(timeline.scenes[1].words, settings.captions, settings.assembler.size)
    after = _events(_ass(timeline))
    first_end = timeline.scenes[0].start + timeline.scenes[0].duration
    kept = [e for e in after if e[0] >= first_end - 0.01]
    assert [e[3] for e in kept] == [e[3] for e in _events(before)]


def test_nine_long_words_shrink_the_font_a_little_and_never_go_beyond_three_lines() -> None:
    settings = Settings()
    words = _words("extraordinairement incontestablement anticonstitutionnellement merveilleux formidablement", 0.0)
    layout = opening_layout(words, settings.captions, settings.assembler.size)
    assert layout.font_size <= settings.captions.font_size
    nine = _words("Le roi mangeait des sandwichs en pleine tempête sans jamais", 0.0)
    layout = opening_layout(nine, settings.captions, settings.assembler.size)
    assert len(layout.lines) <= 3 and layout.warning is None
    assert sorted(i for line in layout.lines for i in line) == list(range(len(nine))), "never cut, nothing lost"


def test_an_accroche_of_twelve_words_fits_in_three_lines() -> None:
    settings = Settings()
    for sentence in (
        "Pourquoi un tribunal du Moyen Âge a-t-il condamné une truie à mort ?",
        "Pour peindre des montres, ces ouvrières avalent du poison sans le savoir.",
        "Comment cette adolescente a-t-elle survécu à une chute de trois mille mètres ?",
    ):
        layout = opening_layout(_words(sentence, 0.0), settings.captions, settings.assembler.size)
        assert len(layout.lines) <= 3 and layout.warning is None
        assert len(layout.lines[-1]) > 1, "no « ? » alone on the last line"


def test_a_sentence_too_long_for_three_lines_is_kept_whole_with_a_warning() -> None:
    settings = Settings()
    timeline = _timeline("anticonstitutionnellement incontestablement extraordinairement " * 3 + "merveilleux.")
    assert opening_problems(timeline, settings.captions, settings.assembler.size)
    ass = _ass(timeline)
    assert ass.count("ANTICONSTITUTIONNELLEMENT") >= 3, "nothing is cut"
    assert "Style: Opening" in ass


def test_an_apostrophe_quotes_and_a_number_do_not_break_the_events() -> None:
    timeline = _timeline("L'homme dit « non » à 37 gardes.")
    ass = _ass(timeline)
    assert "L'HOMME" in ass and "«" in ass and "37" in ass
    for _, _, _, text in _events(ass):
        assert "\r" not in text and "\n" not in text


def test_the_reading_speed_of_the_first_sentence_is_over_the_whole_scene() -> None:
    settings = Settings()
    fast = _timeline("Un très long début de phrase qui se lit vite en une seconde.")
    fast.scenes[0].duration = 1.0
    fast.scenes[0].words = _words("Un très long début de phrase qui se lit vite en une seconde.", 0.0, 0.05)
    issues = reading_speed(fast, settings.captions)
    assert issues and issues[0].scene == 0 and issues[0].worst.cps > issues[0].limit
    assert not reading_speed(_timeline(), settings.captions)


def test_there_is_no_title_any_more_anywhere() -> None:
    settings = Settings()
    assert not hasattr(settings.captions, "title_seconds")
    assert "Style: Title" not in _ass(_timeline())
    assert not hasattr(AssemblyOptions(), "title")


def test_an_old_assembly_file_with_a_title_is_read_and_the_value_ignored(tmp_path: Path) -> None:
    (tmp_path / "assembly.json").write_text(
        json.dumps({"title": True, "flash_scenes": [1], "sfx": None}), encoding="utf-8"
    )
    options = AssemblyOptions.load(tmp_path)
    assert options.flash_scenes == [1] and not hasattr(options, "title")


def test_the_montage_fingerprint_of_a_run_without_a_title_is_what_it_was(tmp_path: Path) -> None:
    """The edit fingerprint keeps the shape of before (« title » false): a validated Montage is not sent back."""
    (tmp_path / "script.json").write_text(json.dumps({"title": "Un titre"}), encoding="utf-8")
    first = _edit_choices(tmp_path, Settings())
    (tmp_path / "assembly.json").write_text(json.dumps({"title": False}), encoding="utf-8")
    assert _edit_choices(tmp_path, Settings()) == first
    (tmp_path / "assembly.json").write_text(json.dumps({"title": True}), encoding="utf-8")
    assert _edit_choices(tmp_path, Settings()) != first, "a run that had the title keeps the fingerprint it had"


def test_the_generator_writes_the_first_sentence_whole(tmp_path: Path) -> None:
    generator = CaptionsGenerator(Settings())
    generator.generate(_timeline(), tmp_path / "a.ass", None)
    text = (tmp_path / "a.ass").read_text(encoding="utf-8")
    assert "Dialogue: 0,0:00:00.00" in text and "Style: Title" not in text


def _frame_white(video: Path, seconds: float) -> int:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(video), "-frames:v", "1", "-vf",
         "crop=1080:500:0:1000", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip
    return sum(1 for i in range(0, len(raw), 3) if min(raw[i : i + 3]) > 200)


@pytest.mark.slow
@requires_ffmpeg
def test_the_first_half_second_shows_the_sentence_and_the_length_and_cuts_do_not_change(tmp_path: Path) -> None:
    image = make_color_image(tmp_path / "blue.png", "blue", size="1080x1920")
    voice = make_tone(tmp_path / "voice.mp3", 4)
    settings = Settings()
    settings.assembler.ken_burns = False
    timeline = _timeline()
    with_opening = tmp_path / "opening.ass"
    CaptionsGenerator(settings).generate(timeline, with_opening, None)
    # The same words as the groups of two words only, as before this ticket.
    old = tmp_path / "old.ass"
    old.write_text(build_ass(timeline.words, settings.captions, settings.assembler.size), encoding="utf-8")
    new_video = render_video(settings, [image], [4.0], voice, with_opening, tmp_path / "new.mp4")
    old_video = render_video(settings, [image], [4.0], voice, old, tmp_path / "old.mp4")
    assert probe_duration(new_video) == pytest.approx(probe_duration(old_video), abs=0.05)
    assert _frame_white(new_video, 0.05) > 1500, "the sentence is there from the first moments"
    assert _frame_white(old_video, 0.05) < _frame_white(new_video, 0.05), "the old captions showed nothing at 0.1 s"


def test_the_quality_panel_reports_a_long_first_scene_a_silent_start_and_a_long_sentence() -> None:
    from video_pipeline.workflow.quality import opening_warnings

    settings = Settings()
    assert opening_warnings(settings, _timeline()) == []
    slow = _timeline()
    slow.scenes[0].duration = 5.0
    slow.scenes[0].words = _words("Il garde une clé de fer.", 0.9, 0.5)
    messages = [w.message for w in opening_warnings(settings, slow)]
    assert any("plus de 4 s" in m for m in messages) and any("silence avant le premier mot" in m for m in messages)
    long = _timeline("anticonstitutionnellement incontestablement extraordinairement " * 3 + "merveilleux.")
    assert any("lignes" in w.message for w in opening_warnings(settings, long))
    assert all(w.rule == "R1" for w in opening_warnings(settings, long))
