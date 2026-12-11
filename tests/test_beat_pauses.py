"""A slightly longer breath between the beats of the story, in the single take (ticket #117)."""

from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.config import Settings
from video_pipeline.voice_generator import VoiceGenerator, compose_take, scene_beats, split_take

from .test_voice import CHAR, _alignment, _settings, takes  # noqa: F401  (fixture)

TEXTS = ["Un deux.", "Trois quatre.", "Cinq six.", "Sept huit."]
BEATS: list[str | None] = ["hook", "hook", "context", "payoff"]


def test_without_beats_the_take_is_unchanged() -> None:
    assert compose_take(TEXTS, "[calm]") == "[calm] Un deux.\nTrois quatre.\nCinq six.\nSept huit."


def test_a_blank_line_replaces_the_line_break_where_the_beat_changes() -> None:
    assert compose_take(TEXTS, "", BEATS) == "Un deux.\nTrois quatre.\n\nCinq six.\n\nSept huit."


def test_a_missing_beat_never_adds_a_pause() -> None:
    assert compose_take(TEXTS, "", [None, "hook", None, "payoff"]) == "\n".join(TEXTS)


def test_split_take_cuts_in_the_middle_of_a_longer_silence() -> None:
    take = compose_take(TEXTS, "", BEATS)
    scenes = split_take(TEXTS, _alignment(take), total=len(take) * CHAR, audio_path="take.mp3")
    for i in (1, 2):
        before_end = take.index(TEXTS[i - 1]) + len(TEXTS[i - 1])
        after_start = take.index(TEXTS[i])
        assert scenes[i].start == pytest.approx((before_end + after_start) * CHAR / 2)
        assert after_start - before_end == (2 if BEATS[i - 1] != BEATS[i] else 1)
    assert [w.text for w in scenes[2].words] == ["Cinq", "six."]
    assert scenes[3].end == pytest.approx(len(take) * CHAR)


def test_the_option_is_off_by_default_and_the_setting_is_labelled() -> None:
    from video_pipeline.app.settings_form import LABELS

    assert Settings().voice.beat_pauses is False
    assert "voice.beat_pauses" in LABELS


def test_the_option_changes_the_take_text_and_its_cache_key() -> None:
    off = VoiceGenerator(_settings())
    on_settings = _settings()
    on_settings.voice.beat_pauses = True
    on = VoiceGenerator(on_settings)
    assert off.take_text(TEXTS, BEATS) == "\n".join(TEXTS) or off.take_text(TEXTS, BEATS).count("\n\n") == 0
    assert on.take_text(TEXTS, BEATS).count("\n\n") == 2
    assert off._take_key(off.take_text(TEXTS, BEATS)) != on._take_key(on.take_text(TEXTS, BEATS))


def test_the_key_of_an_existing_take_does_not_change_when_the_option_is_off() -> None:
    generator = VoiceGenerator(_settings())
    text = "Un deux."
    assert generator._take_key(text) == VoiceGenerator(_settings())._take_key(text)
    on_settings = _settings()
    on_settings.voice.beat_pauses = True
    assert generator._take_key(text) != VoiceGenerator(on_settings)._take_key(text)


def test_the_generator_voices_the_beats_when_asked(takes: list[str], tmp_path: Path) -> None:  # noqa: F811
    settings = _settings()
    settings.voice.beat_pauses = True
    timeline = VoiceGenerator(settings).generate(TEXTS, tmp_path / "v", tmp_path / "voice.mp3", beats=BEATS)
    assert "\n\n" in takes[0]
    assert [s.text for s in timeline.scenes] == TEXTS


def test_scene_beats_is_tolerant() -> None:
    assert scene_beats([{"beat": "hook"}, {"beat": ""}, "x", {}]) == ["hook", None, None, None]
