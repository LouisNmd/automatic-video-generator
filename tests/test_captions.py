from __future__ import annotations

from video_pipeline.captions import build_ass, format_time, group_words
from video_pipeline.config import CaptionsConfig
from video_pipeline.timeline import WordTiming, estimate_words, words_from_characters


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
    assert "Montserrat,90" in ass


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
