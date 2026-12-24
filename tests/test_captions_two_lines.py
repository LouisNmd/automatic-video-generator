"""Two lines of captions shown together (#315)."""

from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.montage.captions import build_ass, group_lines, group_words, height_problem


def _words(text: str) -> list[WordTiming]:
    return [WordTiming(text=t, start=i * 0.4, end=i * 0.4 + 0.3) for i, t in enumerate(text.split())]


def test_groups_and_lines():
    words = _words("le roi part ce soir. il rit")
    groups = group_words(words, 2, 16, lines=2)
    assert [len(g) for g in groups] == [4, 1, 2]
    assert [len(line) for line in group_lines(words[:3], 2, 16, lines=2)[0]] == [2, 1]
    assert [len(g) for g in group_words(words, 2, 16)] == [2, 2, 1, 2]


def test_one_event_per_word_with_two_lines():
    config = Settings().captions
    config.lines = 2
    text = build_ass(_words("le roi part vite"), config, (1080, 1920))
    events = [line for line in text.splitlines() if line.startswith("Dialogue")]
    assert len(events) == 4 and all(r"\N" in e for e in events)
    assert [r"\fscx80" in e for e in events] == [True, False, False, False]


def test_only_the_wide_group_gets_a_smaller_font():
    config = Settings().captions
    config.lines, config.font = 2, "Montserrat"  # Titan One is narrower: these words fit
    text = build_ass(_words("mm ww. mmmmmmm mmmmmmm"), config, (1080, 1920))
    styles = [line.split(",")[3] for line in text.splitlines() if line.startswith("Dialogue")]
    assert styles[:2] == ["Default", "Default"] and styles[2].startswith("Size")
    assert f"Style: {styles[2]}," in text


def test_too_high_is_only_reported_with_two_lines():
    config = Settings().captions
    config.margin_v = 900
    assert height_problem(config, (1080, 1920)) is None
    config.lines = 2
    assert height_problem(config, (1080, 1920))


def test_the_edit_fingerprint_only_moves_with_two_lines(tmp_path):
    from video_pipeline.workflow.fingerprints import edit_fingerprint

    settings = Settings()
    before = edit_fingerprint(tmp_path, settings)
    settings.captions.lines = 1
    assert edit_fingerprint(tmp_path, settings) == before
    settings.captions.lines = 2
    assert edit_fingerprint(tmp_path, settings) != before
