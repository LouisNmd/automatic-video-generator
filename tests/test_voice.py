from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.connectors.ffmpeg import probe_duration
from video_pipeline.core.config import Settings
from video_pipeline.core.timeline import WordTiming
from video_pipeline.engines.voice.voice_generator import Alignment, VoiceGenerator, compose_take, split_take

from .conftest import make_tone, requires_ffmpeg

CHAR = 0.05  # seconds per character in the fake takes


def _fake_tts(seconds: float):
    def tts(self: VoiceGenerator, text: str, output_path: Path, *args: object) -> list[WordTiming]:
        make_tone(output_path, seconds)
        return [WordTiming(text=w, start=i * 0.3, end=i * 0.3 + 0.25) for i, w in enumerate(text.split())]

    return tts


def _alignment(text: str) -> Alignment:
    """Every character, tags included (as Eleven v4 returns them), lasts CHAR seconds."""
    return Alignment(list(text), [i * CHAR for i in range(len(text))], [(i + 1) * CHAR for i in range(len(text))])


@pytest.fixture
def takes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def synthesize(self: VoiceGenerator, text: str, voice_id: str) -> tuple[bytes, Alignment]:
        calls.append(text)
        audio = make_tone(tmp_path / f"take_{len(calls)}.mp3", len(text) * CHAR)
        return audio.read_bytes(), _alignment(text)

    monkeypatch.setattr(VoiceGenerator, "synthesize", synthesize)
    return calls


def _settings() -> Settings:
    settings = Settings()
    settings.use_elevenlabs = True
    settings.elevenlabs_api_key = "test"
    return settings


# ------------------------------------------------------------- single take


def test_take_text_puts_the_direction_first_and_one_scene_per_line() -> None:
    assert compose_take([" Un deux. ", "Trois."], "[calm]") == "[calm] Un deux.\nTrois."
    assert compose_take(["Un."], "") == "Un."


def test_split_take_cuts_between_sentences_and_drops_tags() -> None:
    texts = ["Le roi abdique.", "Son frère [sighs] règne."]
    take = compose_take(texts, "[warm narration]")
    scenes = split_take(texts, _alignment(take), total=len(take) * CHAR, audio_path="take.mp3")

    first_end = take.index("abdique.") + len("abdique.")
    second_start = take.index("Son")
    assert scenes[0].start == 0
    # The image changes halfway through the gap between the two sentences.
    assert scenes[1].start == pytest.approx((first_end * CHAR + second_start * CHAR) / 2)
    assert scenes[1].end == pytest.approx(len(take) * CHAR)
    assert [w.text for w in scenes[0].words] == ["Le", "roi", "abdique."]
    assert [w.text for w in scenes[1].words] == ["Son", "frère", "règne."]  # no tag in the captions
    assert scenes[0].words[0].start == pytest.approx(take.index("Le") * CHAR)


def test_split_take_without_timings_shares_the_duration() -> None:
    scenes = split_take(["aaaa", "bb"], None, total=6.0, audio_path="t.mp3")
    assert [round(s.duration, 2) for s in scenes] == [3.75, 2.25]
    assert scenes[1].words[0].start == pytest.approx(3.75)


@requires_ffmpeg
def test_whole_script_is_read_in_one_take_and_reused(tmp_path: Path, takes: list[str]) -> None:
    settings = _settings()
    texts = ["Ce roi a tout quitté par amour.", "Janvier 1936."]
    timeline = VoiceGenerator(settings).generate(texts, tmp_path / "v", tmp_path / "voice.mp3")

    assert takes == [compose_take(texts, settings.voice.direction)]
    assert timeline.voice_engine == "elevenlabs"
    assert [s.text for s in timeline.scenes] == texts
    assert timeline.words[0].text == "Ce"
    assert probe_duration(tmp_path / "voice.mp3") == pytest.approx(timeline.duration, abs=0.1)

    VoiceGenerator(settings).generate(texts, tmp_path / "v", tmp_path / "voice.mp3")
    assert len(takes) == 1, "unchanged text: the take is reused"
    VoiceGenerator(settings).generate(texts, tmp_path / "v", tmp_path / "voice.mp3", force={1})
    assert len(takes) == 2, "a forced scene redoes the whole take"
    VoiceGenerator(settings).generate([texts[0], "Février 1936."], tmp_path / "v", tmp_path / "voice.mp3")
    assert len(takes) == 3


@requires_ffmpeg
def test_speed_is_applied_with_ffmpeg_for_eleven_v4(tmp_path: Path, takes: list[str]) -> None:
    settings = _settings()
    settings.voice.speed = 1.25
    texts = ["Une phrase assez longue pour durer.", "Et une autre."]
    timeline = VoiceGenerator(settings).generate(texts, tmp_path / "v", tmp_path / "voice.mp3")
    natural = len(takes[0]) * CHAR
    assert probe_duration(tmp_path / "voice.mp3") == pytest.approx(natural / 1.25, abs=0.15)
    assert timeline.duration == pytest.approx(natural / 1.25, abs=0.15)
    assert timeline.words[0].start == pytest.approx(takes[0].index("Une") * CHAR / 1.25)


@requires_ffmpeg
def test_elevenlabs_failure_falls_back_to_edge_tts_for_every_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(self: VoiceGenerator, text: str, voice_id: str) -> tuple[bytes, Alignment]:
        raise RuntimeError("quota exceeded")

    monkeypatch.setattr(VoiceGenerator, "synthesize", failing)
    monkeypatch.setattr(VoiceGenerator, "_edge_tts", _fake_tts(0.5))
    timeline = VoiceGenerator(_settings()).generate(["a", "b", "c"], tmp_path / "v", tmp_path / "voice.mp3")
    assert timeline.voice_engine == "edge-tts"
    assert len(timeline.scenes) == 3


def test_request_options_follow_the_model() -> None:
    settings = _settings()
    v4 = VoiceGenerator(settings).request_options("Bonjour", "voice")
    assert v4["model_id"] == "eleven_v4" and v4["language_code"] == "fr"
    assert v4["voice_settings"].speed is None and v4["voice_settings"].stability == settings.voice.stability
    assert "previous_text" not in v4

    settings.voice.elevenlabs_model = "eleven_multilingual_v2"
    settings.voice.speed = 1.1
    generator = VoiceGenerator(settings)
    v2 = generator.request_options("Bonjour", "voice")
    assert "language_code" not in v2 and v2["voice_settings"].speed == 1.1
    assert generator.direction == "", "multilingual v2 would read the tag aloud"


def test_voice_settings_change_the_take_key() -> None:
    a, b = _settings(), _settings()
    b.voice.stability = 0.3
    assert VoiceGenerator(a)._take_key("t") != VoiceGenerator(b)._take_key("t")
    b = _settings()
    b.elevenlabs_voice_id = "autre"
    assert VoiceGenerator(a)._take_key("t") != VoiceGenerator(b)._take_key("t")


# ----------------------------------------------------------------- edge-tts


@requires_ffmpeg
def test_edge_tts_scenes_are_joined_and_timed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(VoiceGenerator, "_edge_tts", _fake_tts(1.0))
    settings = Settings()
    settings.use_elevenlabs = False
    timeline = VoiceGenerator(settings).generate(
        ["Un deux", "trois quatre cinq"], tmp_path / "v", tmp_path / "voice.mp3"
    )

    pause = settings.voice.scene_pause
    assert timeline.voice_engine == "edge-tts"
    assert timeline.scenes[1].start == pytest.approx(1.0 + pause, abs=0.05)
    assert timeline.scenes[1].words[0].start == pytest.approx(timeline.scenes[1].start)
    assert probe_duration(tmp_path / "voice.mp3") == pytest.approx(timeline.duration, abs=0.1)


def test_speed_changes_the_edge_tts_cache_key() -> None:
    slow, fast = Settings(), Settings()
    slow.voice.speed, fast.voice.speed = 1.0, 1.15
    assert VoiceGenerator(slow)._cache_key("texte") != VoiceGenerator(fast)._cache_key("texte")


def test_speed_is_sent_to_edge_tts_as_a_rate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class FakeCommunicate:
        def __init__(self, text: str, voice: str, **kwargs: object) -> None:
            seen.update(kwargs)

        async def stream(self):  # type: ignore[no-untyped-def]
            yield {"type": "audio", "data": b"x"}

    monkeypatch.setattr("edge_tts.Communicate", FakeCommunicate)
    settings = Settings()
    settings.voice.speed = 1.1
    VoiceGenerator(settings)._edge_tts("texte", tmp_path / "a.mp3")
    assert seen["rate"] == "+10%"


# ------------------------------------------------------------------- voices


def test_voice_listing_shows_how_to_listen_and_add() -> None:
    from video_pipeline.engines.voice.voices import format_voice

    text = format_voice(
        1,
        {
            "name": "Nicolas",
            "accent": "parisian",
            "age": "middle_aged",
            "use_case": "narrative_story",
            "description": "Voix chaude  de conteur",
            "preview_url": "https://p",
            "public_owner_id": "own",
            "voice_id": "vid",
            "free_users_allowed": False,
        },
    )
    assert "Nicolas (parisian, middle aged, narrative story)" in text
    assert "video-gen voices --add own vid" in text and "écouter : https://p" in text
    assert "offres payantes" in text
