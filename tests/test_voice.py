from __future__ import annotations

from pathlib import Path

import pytest

from video_pipeline.config import Settings
from video_pipeline.timeline import WordTiming
from video_pipeline.utils import probe_duration
from video_pipeline.voice_generator import VoiceGenerator

from .conftest import make_tone, requires_ffmpeg


def _fake_tts(seconds: float):
    def tts(self: VoiceGenerator, text: str, output_path: Path, *args: object) -> list[WordTiming]:
        make_tone(output_path, seconds)
        return [WordTiming(text=w, start=i * 0.3, end=i * 0.3 + 0.25) for i, w in enumerate(text.split())]

    return tts


@requires_ffmpeg
def test_scenes_are_joined_and_timed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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


@requires_ffmpeg
def test_elevenlabs_failure_redoes_every_scene_with_edge_tts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def failing(self: VoiceGenerator, text: str, *args: object) -> list[WordTiming]:
        calls.append(text)
        if len(calls) == 2:
            raise RuntimeError("quota exceeded")
        return _fake_tts(0.5)(self, text, *args)

    monkeypatch.setattr(VoiceGenerator, "_elevenlabs", failing)
    monkeypatch.setattr(VoiceGenerator, "_edge_tts", _fake_tts(0.5))
    settings = Settings()
    settings.use_elevenlabs = True
    settings.elevenlabs_api_key = "test"
    # tenacity retries _elevenlabs once; the patched function has no retry.
    timeline = VoiceGenerator(settings).generate(["a", "b", "c"], tmp_path / "v", tmp_path / "voice.mp3")
    assert timeline.voice_engine == "edge-tts"
    assert len(timeline.scenes) == 3


def test_speed_changes_the_cache_key() -> None:
    slow, fast = Settings(), Settings()
    slow.voice.speed, fast.voice.speed = 1.0, 1.15
    for engine in ("elevenlabs", "edge-tts"):
        assert VoiceGenerator(slow)._cache_key(engine, "texte") != VoiceGenerator(fast)._cache_key(engine, "texte")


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
