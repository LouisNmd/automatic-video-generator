from __future__ import annotations

import pytest

from video_pipeline.core.config import CaptionsConfig
from video_pipeline.core.timeline import WordTiming, estimate_words, words_from_characters
from video_pipeline.engines.montage.captions import build_ass, format_time, group_lines, group_words


def _words(*texts: str) -> list[WordTiming]:
    return [WordTiming(text=t, start=i * 0.5, end=i * 0.5 + 0.4) for i, t in enumerate(texts)]


def test_format_time() -> None:
    assert format_time(0) == "0:00:00.00"
    assert format_time(61.239) == "0:01:01.24"
    assert format_time(3600.5) == "1:00:00.50"


def test_groups_break_on_punctuation_and_size() -> None:
    groups = group_words(_words("En", "1936,", "le", "roi", "Edward", "abdique."), max_words=3, max_chars=18)
    assert [[w.text for w in g] for g in groups] == [["En", "1936,"], ["le", "roi", "Edward"], ["abdique."]]


def test_ass_highlights_the_spoken_word_and_escapes_braces() -> None:
    config = CaptionsConfig(words_per_group=3, max_chars_per_group=18)
    ass = build_ass(_words("le", "{roi}", "fou"), config, (1080, 1920))
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 3
    assert r"{\c&H00FFFF&\fscx115\fscy115}LE{\r} ROI FOU" in dialogues[0]
    assert r"LE {\c&H00FFFF&\fscx115\fscy115}ROI{\r} FOU" in dialogues[1]
    assert "Titan One,66" in ass


def test_words_from_elevenlabs_characters() -> None:
    chars = list("Le roi")
    starts = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
    ends = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    words = words_from_characters(chars, starts, ends, offset=10.0)
    assert [(w.text, w.start, round(w.end, 2)) for w in words] == [("Le", 10.0, 10.2), ("roi", 10.3, 10.6)]


def test_estimate_words_covers_the_scene() -> None:
    words = estimate_words("un deux trois", 5.0, 3.0)
    assert words[0].start == 5.0
    assert round(words[-1].end, 6) == 8.0


# ------------------------------------------------------------------ ticket #92: no control character in an ASS line

import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

from video_pipeline.core.config import Settings  # noqa: E402
from video_pipeline.core.timeline import SceneTiming, Timeline  # noqa: E402
from video_pipeline.engines.montage.captions import CaptionsGenerator, _check_event, _word  # noqa: E402

from .conftest import make_color_image, requires_ffmpeg  # noqa: E402


def _no_control(text: str) -> bool:
    return not any(ord(c) < 32 or ord(c) == 127 for c in text)


@pytest.mark.parametrize(("current", "key"), [(True, True), (False, True), (True, False), (False, False)])
def test_every_variant_of_a_word_is_free_of_control_characters(current: bool, key: bool) -> None:
    text = _word("lettre", CaptionsConfig(), current=current, key=key)
    assert _no_control(text), repr(text)
    if current or key:
        assert text.endswith(r"{\r}"), "the style is reset after the word (backslash + r, not a carriage return)"
    assert ("lettre" if key else "LETTRE") in text, "a key word keeps its own case"


def test_a_key_word_in_the_middle_of_a_group_keeps_one_line_and_the_words_after_it() -> None:
    config = CaptionsConfig(words_per_group=3, max_chars_per_group=30)
    ass = build_ass(_words("le", "roi", "abdique"), config, (1080, 1920), emphasized={1})
    lines = [line for line in ass.split("\n") if line.startswith("Dialogue:")]
    assert len(lines) == 3 and _no_control(ass.replace("\n", ""))
    assert "\r" not in ass
    for line in lines:
        assert line.count("{") == line.count("}"), line
        assert "ABDIQUE" in line and "LE" in line and "roi" in line, "the words after the key word are still there"
    assert all(r"\fnPlayball" in line for line in lines), "the key word keeps its font in every state"
    assert lines[0].count(r"{\r}") == 2, "the highlighted word and the key word are each reset"
    assert lines[1].count(r"{\r}") == 1, "the key word being spoken is reset once"


def test_the_guard_refuses_a_line_with_a_control_character() -> None:
    with pytest.raises(ValueError, match=r"U\+000D"):
        _check_event("Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\\c&H0&}MOT{\r}")
    with pytest.raises(ValueError, match="caractère de contrôle"):
        _check_event("Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,A\x08B")
    _check_event(r"Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\c&H0&}MOT{\r}")


def test_a_control_character_in_the_spoken_text_is_dropped_not_fatal() -> None:
    ass = build_ass(_words("mot\x08\x0c"), CaptionsConfig(), (1080, 1920))
    assert "MOT" in ass and _no_control(ass.replace("\n", ""))


def test_assembling_rebuilds_captions_from_the_script_and_the_timeline(tmp_path: Path) -> None:
    """A run made with the bug is corrected by the next assembly: captions.ass is never reused as it is."""
    from video_pipeline.core import run_state as rs
    from video_pipeline.workflow.pipeline import Pipeline

    run = tmp_path / "run"
    run.mkdir()
    (run / rs.CAPTIONS).write_text(
        "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\\c&H2D5AFF&LETTRE{\r\n", "utf-8"
    )
    timeline = Timeline(
        voice_engine="test",
        scenes=[
            SceneTiming(index=0, text="une lettre", audio_path="", start=0, duration=1, words=_words("une", "lettre"))
        ],
    )
    pipeline = Pipeline(Settings())
    state = rs.RunState(topic="t")
    pipeline._step_captions(run, state, timeline)
    assert "\r" not in (run / rs.CAPTIONS).read_text(encoding="utf-8")


@pytest.mark.slow
@requires_ffmpeg
def test_libass_still_shows_the_words_after_a_key_word(tmp_path: Path) -> None:
    """Rendered for real: the key word being spoken must not hide the other words of its group.

    (With the carriage-return bug, the libass of the CI machine did not show the symptom of the ticket: this test
    is a non-regression check on a real render, the unit tests above are the ones that catch the bug.)
    """
    config = CaptionsConfig(words_per_group=3, max_chars_per_group=40, margin_v=300)
    words = [
        WordTiming(text="ALPHA", start=0.0, end=0.9),
        WordTiming(text="BRAVO", start=1.0, end=1.9),
        WordTiming(text="CHARLIE", start=2.0, end=2.9),
    ]
    widths = {}
    for name, emphasized in (("plain", set()), ("key", {0})):
        ass = tmp_path / f"{name}.ass"
        ass.write_text(build_ass(words, config, (360, 640), emphasized), encoding="utf-8")
        image = make_color_image(tmp_path / "bg.png", "black", "360x640")
        raw = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-loop",
                "1",
                "-t",
                "1",
                "-i",
                str(image),
                "-vf",
                f"ass=filename={ass}:fontsdir=assets/fonts",
                "-ss",
                "0.5",
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ],
            capture_output=True,
            check=True,
        ).stdout
        columns = [x for x in range(360) if any(raw[y * 360 + x] > 60 for y in range(640))]
        widths[name] = (max(columns) - min(columns)) if columns else 0
    assert widths["plain"] > 100
    assert widths["key"] >= 0.8 * widths["plain"], f"words after the key word vanished: {widths}"


def test_generator_writes_a_clean_file(tmp_path: Path) -> None:
    timeline = Timeline(
        voice_engine="test",
        scenes=[
            SceneTiming(
                index=0,
                text="une lettre arrive",
                audio_path="",
                start=0,
                duration=2,
                words=_words("une", "lettre", "arrive"),
            )
        ],
    )
    out = CaptionsGenerator(Settings()).generate(
        timeline, tmp_path / "c.ass", [{"text": "une lettre arrive", "emphasis": "lettre"}]
    )
    assert "\r" not in out.read_text(encoding="utf-8")


def _timeline(words: list[WordTiming], split: int | None = None):  # type: ignore[no-untyped-def]
    from video_pipeline.core.timeline import SceneTiming, Timeline

    parts = [words] if split is None else [words[:split], words[split:]]
    scenes = [
        SceneTiming(
            index=i, text=" ".join(w.text for w in part), audio_path="x", start=part[0].start, duration=1.0, words=part
        )
        for i, part in enumerate(parts)
    ]
    return Timeline(voice_engine="t", scenes=scenes)


def test_reading_speed_flags_a_fast_group_with_its_scene() -> None:
    from video_pipeline.engines.montage.captions import reading_speed

    slow = [WordTiming(text="Le", start=0.0, end=0.5), WordTiming(text="roi", start=0.5, end=1.0)]
    # 17 characters shown in 0.4 s: far above 20 characters per second.
    fast = [
        WordTiming(text="Constantinople", start=1.0, end=1.2),
        WordTiming(text="abdique.", start=1.2, end=1.4),
    ]
    issues = reading_speed(_timeline(slow + fast, split=2), CaptionsConfig(words_per_group=2, max_chars_per_group=30))
    assert [i.scene for i in issues] == [1]
    assert issues[0].worst.text == "CONSTANTINOPLE ABDIQUE" and issues[0].worst.cps > 20
    assert "mot plus court" in issues[0].message
    assert "scène 2" in issues[0].message and "CONSTANTINOPLE ABDIQUE" in issues[0].message


def test_reading_speed_accepts_a_slow_group_and_respects_the_limit() -> None:
    from video_pipeline.engines.montage.captions import reading_speed

    words = [WordTiming(text="Le", start=0.0, end=0.4), WordTiming(text="roi", start=0.4, end=1.0)]
    assert reading_speed(_timeline(words), CaptionsConfig()) == []
    # 5 characters in 1.0 s = 5 cps: flagged only with a stricter limit.
    assert reading_speed(_timeline(words), CaptionsConfig(max_cps=4))


def test_reading_speed_gives_one_warning_per_scene_with_the_worst_group() -> None:
    from video_pipeline.engines.montage.captions import reading_speed

    words = [
        WordTiming(text="Le", start=0.0, end=2.0),
        WordTiming(text="roi.", start=2.0, end=4.0),
        WordTiming(text="Il", start=4.0, end=4.05),
        WordTiming(text="fuit.", start=4.05, end=4.3),
        WordTiming(text="Très", start=4.3, end=4.35),
        WordTiming(text="vite.", start=4.35, end=4.4),
    ]
    timeline = _timeline(words, split=2)
    (issue,) = reading_speed(timeline, CaptionsConfig(max_cps=20))
    assert (issue.scene, issue.count, issue.worst.text) == (1, 2, "TRÈS VITE")
    assert "2 groupes" in issue.message and "ralentissez" in issue.message
    assert reading_speed(timeline, CaptionsConfig(warn_reading=False)) == []


def test_reading_speed_ignores_audio_tags() -> None:
    from video_pipeline.engines.montage.captions import reading_speed

    words = [
        WordTiming(text="[whispering]", start=0.0, end=0.05),
        WordTiming(text="Salut", start=0.05, end=1.0),
    ]
    assert reading_speed(_timeline(words), CaptionsConfig()) == []


def test_captions_file_is_unchanged_by_the_reading_check() -> None:
    config = CaptionsConfig(words_per_group=2, max_chars_per_group=16)
    words = _words("Le", "roi", "fou")
    assert build_ass(words, config, (1080, 1920)) == build_ass(words, CaptionsConfig(max_cps=1), (1080, 1920))


SENTENCES = (
    "En 1666, la peste ferme l'université de Cambridge. Isaac Newton se réfugie dans sa maison natale. "
    "Il perce un trou dans ses volets. Un mince rayon traverse alors la pièce ; il y place un prisme : "
    "la lumière blanche se décompose en couleurs ! Personne ne le croit… Et pourtant, qui avait raison ?"
)


def _lines(max_words: int, max_chars: int, lines: int = 2) -> list[list[str]]:
    groups = group_lines(_words(*SENTENCES.split()), max_words, max_chars, lines)
    return [[" ".join(w.text for w in line) for line in group] for group in groups]


def test_two_lines_are_filled_with_many_words_per_group() -> None:
    groups = _lines(8, 16)  # Louis's settings: the characters close a line long before the words (#408)
    assert groups[0] == ["En 1666,", "la peste ferme"]
    assert sum(len(g) == 2 for g in groups) > len(groups) / 2
    assert ["Il perce un trou", "dans ses volets."] in groups


@pytest.mark.parametrize("max_words", range(1, 11))
@pytest.mark.parametrize("max_chars", [10, 16, 22, 30])
def test_every_word_is_shown_once_within_the_limits_of_its_line(max_words: int, max_chars: int) -> None:
    groups = _lines(max_words, max_chars)
    assert [w for g in groups for line in g for w in line.split()] == SENTENCES.split()
    for group in groups:
        assert 1 <= len(group) <= 2
        for line in group:
            assert len(line.split()) <= max_words and (len(line) <= max_chars or len(line.split()) == 1)
        assert not any(w.endswith((".", "!", "?", "…")) for w in " ".join(group).split()[:-1])
    assert any(len(g) == 2 for g in groups)


def test_one_line_is_cut_as_before() -> None:
    assert [g[0] for g in _lines(2, 16, lines=1)][:3] == ["En 1666,", "la peste", "ferme"]


def test_the_next_scene_never_opens_a_second_line() -> None:
    words = _words("un", "deux", "trois", "quatre")
    starts = frozenset({id(words[2])})
    assert [len(g) for g in group_lines(words, 2, 30, 2, starts)] == [1, 1]
    assert [len(g) for g in group_lines(words, 4, 30, 2, starts)] == [1], "it may still finish the line"
    assert [len(g) for g in group_lines(words, 2, 30, 2)] == [2]


def test_a_key_word_on_the_second_line_is_placed_there() -> None:
    config = CaptionsConfig(lines=2, words_per_group=8, max_chars_per_group=16)
    ass = build_ass(_words("En", "1666,", "la", "peste", "ferme"), config, (1080, 1920), {3})
    first, second = ass.splitlines()[-2:]
    assert "1666" in first and "peste" not in first and "peste" in second
    assert int(first.split("pos(540,")[1].split(")")[0]) < int(second.split("pos(540,")[1].split(")")[0])


@requires_ffmpeg
def test_two_lines_of_text_are_drawn_with_eight_words_per_group(tmp_path: Path) -> None:
    config = CaptionsConfig(lines=2, words_per_group=8, max_chars_per_group=16, margin_v=200, font_size=80)
    ass = tmp_path / "c.ass"
    ass.write_text(build_ass(_words("En", "1666,", "la", "peste", "ferme"), config, (1080, 1920)), "utf-8")
    image = make_color_image(tmp_path / "bg.png", "black", "1080x1920")
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-loop",
            "1",
            "-t",
            "1",
            "-i",
            str(image),
            "-vf",
            f"ass=filename={ass}:fontsdir=assets/fonts",
            "-ss",
            "0.1",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    lit = [any(v > 100 for v in raw[y * 1080 : (y + 1) * 1080]) for y in range(1920)]
    blocks = sum(1 for y in range(1, 1920) if lit[y] and not lit[y - 1])
    assert blocks == 2
