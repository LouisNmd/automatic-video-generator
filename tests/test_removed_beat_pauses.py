"""A take made with the removed ``voice.beat_pauses`` option is kept, never paid again (#452)."""

from __future__ import annotations

from pathlib import Path

from video_pipeline.engines.voice.voice_generator import VoiceGenerator, compose_take, scene_beats

from .test_voice import _settings, takes  # noqa: F401  (fixture)

TEXTS = ["Un deux.", "Trois quatre.", "Cinq six.", "Sept huit."]
BEATS: list[str | None] = ["hook", "hook", "context", "payoff"]


def test_the_key_of_a_take_made_with_pauses_is_still_recognised() -> None:
    generator = VoiceGenerator(_settings())
    paused = compose_take(TEXTS, generator.direction, BEATS)
    assert paused.count("\n\n") == 2
    key = generator._take_key(paused, "beat_pauses")
    assert generator.take_matches(key, TEXTS, BEATS)
    assert not generator.take_matches(key, [*TEXTS[:-1], "Autre texte."], BEATS)
    assert not generator.take_matches(key, TEXTS, ["hook"] * 4), "as before, the pauses followed the beats"
    assert generator.take_matches(generator._take_key(generator.take_text(TEXTS)), TEXTS, BEATS)


def test_a_video_voiced_with_pauses_is_not_voiced_again(takes: list[str], tmp_path: Path) -> None:  # noqa: F811
    generator = VoiceGenerator(_settings())
    generator.generate(TEXTS, tmp_path / "v", tmp_path / "voice.mp3", beats=BEATS)
    data = tmp_path / "v" / "take.json"
    paused_key = generator._take_key(compose_take(TEXTS, generator.direction, BEATS), "beat_pauses")
    data.write_text(data.read_text().replace(generator._take_key(takes[0]), paused_key))
    generator.generate(TEXTS, tmp_path / "v", tmp_path / "voice.mp3", beats=BEATS)
    assert len(takes) == 1


def test_scene_beats_is_tolerant() -> None:
    assert scene_beats([{"beat": "hook"}, {"beat": ""}, "x", {}]) == ["hook", None, None, None]
