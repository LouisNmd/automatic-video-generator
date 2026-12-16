"""Cost of each API call: quantities read from simulated answers, price list, one entry per billed call."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from video_pipeline import costs
from video_pipeline.clips import ClipGenerator
from video_pipeline.config import Settings
from video_pipeline.llm import LLMClient
from video_pipeline.visuals.ai_image import GeminiImageGenerator
from video_pipeline.voice_generator import VoiceGenerator

from .conftest import requires_ffmpeg
from .test_clips import FakeSand, _example, _keyframes, _settings
from .test_visuals import FakeResponse


def _entries(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Calls outside a run go to the working folder's journal."""
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    return tmp_path / "data"


# ------------------------------------------------------------------ Claude


def _message(**usage: Any) -> SimpleNamespace:
    return SimpleNamespace(id="msg_1", usage=SimpleNamespace(**usage))


def test_claude_tokens_and_web_searches_are_priced(data: Path) -> None:
    settings = Settings()
    response = _message(
        input_tokens=1000,
        output_tokens=500,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
        server_tool_use=SimpleNamespace(web_search_requests=2),
    )
    costs.record_claude(settings, "claude-sonnet-5-5", response)
    (entry,) = _entries(data / costs.COSTS)
    # 1000 × 2 $/M + 500 × 10 $/M + 2 searches × 10 $/1000
    assert entry["usd"] == pytest.approx(0.002 + 0.005 + 0.02)
    assert entry["quantity"] == {"input_tokens": 1000, "output_tokens": 500, "web_search_requests": 2}
    assert entry["source"] == "tarif" and entry["pricing_version"] == "2026-12-08"
    assert entry["run"] is None and entry["request_id"] == "msg_1"


def test_haiku_long_prompts_use_the_higher_tier() -> None:
    settings = Settings()
    short = costs.claude_usd(settings, "claude-haiku-5-5", {"input_tokens": 100_000, "output_tokens": 1000})
    long = costs.claude_usd(settings, "claude-haiku-5-5", {"input_tokens": 100_001, "output_tokens": 1000})
    assert short == pytest.approx(0.01 + 0.0005)
    assert long == pytest.approx(100_001 * 0.5 / 1e6 + 1000 * 2.5 / 1e6)
    unknown = costs.claude_usd(settings, "claude-sonnet-9", {"input_tokens": 1_000_000})
    assert unknown == pytest.approx(2.0), "an unknown model is priced like its family"


def test_llm_calls_are_recorded_in_the_run_of_the_current_step(tmp_path: Path) -> None:
    settings = Settings()
    settings.anthropic_api_key = "k"
    client = LLMClient(settings)
    answer = SimpleNamespace(
        id="msg_2",
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="ok")],
        usage=SimpleNamespace(input_tokens=10, output_tokens=20, server_tool_use=None),
    )
    client._client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kwargs: answer))  # type: ignore[assignment]
    run = tmp_path / "20261208_run"
    run.mkdir()
    with costs.context(run, "script"):
        assert client.complete("system", "user") == "ok"
    (entry,) = _entries(run / costs.COSTS)
    assert entry["run"] == "20261208_run" and entry["step"] == "script" and entry["service"] == "claude"


# ------------------------------------------------------------------ ElevenLabs


class _RawTTS:
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers

    def convert_with_timestamps(self, **options: Any) -> SimpleNamespace:
        data = SimpleNamespace(audio_base_64=base64.b64encode(b"mp3").decode(), alignment=None)
        return SimpleNamespace(headers=self.headers, data=data)


def _fake_elevenlabs(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    import elevenlabs.client

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.text_to_speech = SimpleNamespace(with_raw_response=_RawTTS(headers))

    monkeypatch.setattr(elevenlabs.client, "ElevenLabs", FakeClient)


@pytest.mark.parametrize(
    ("headers", "quantity"),
    [
        ({"character-cost": "123", "request-id": "req-9"}, {"characters": 123}),
        ({"x-character-count": "120"}, {"characters": 120}),
        ({}, {"characters_sent": 11}),
    ],
)
@pytest.mark.slow
def test_elevenlabs_characters_come_from_the_headers(
    data: Path, monkeypatch: pytest.MonkeyPatch, headers: dict[str, str], quantity: dict[str, float]
) -> None:
    _fake_elevenlabs(monkeypatch, headers)
    settings = Settings()
    settings.elevenlabs_api_key = "k"
    audio, _ = VoiceGenerator(settings).synthesize("Hello world", "voice")
    assert audio == b"mp3"
    (entry,) = _entries(data / costs.COSTS)
    assert entry["quantity"] == quantity and entry["model"] == "eleven_v4"
    assert entry["usd"] == pytest.approx(next(iter(quantity.values())) * 0.08 / 1000)


# ------------------------------------------------------------------ Gemini


def _gemini_answer(**extra: Any) -> dict[str, Any]:
    encoded = base64.b64encode(b"img").decode()
    return {
        "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": encoded}}]}}],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 1290, "thoughtsTokenCount": 200},
        "responseId": "resp-1",
        **extra,
    }


def test_gemini_images_are_priced_by_size(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse(200, _gemini_answer()))
    settings = Settings()
    settings.gemini_api_key = "k"
    with costs.scene(3):
        GeminiImageGenerator(settings).generate("prompt", tmp_path / "out.png")
    (entry,) = _entries(data / costs.COSTS)
    assert entry["usd"] == pytest.approx(0.067 + 1000 * 0.5 / 1e6 + 200 * 3 / 1e6)
    assert entry["quantity"]["images"] == 1 and entry["scene"] == 3 and entry["model"].endswith("(1K)")

    settings.visuals.image_size = "2K"
    assert costs.estimate_images(settings, 10).usd == pytest.approx(1.01)


def test_a_price_given_by_the_api_wins(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse(200, _gemini_answer(cost=0.5)))
    settings = Settings()
    settings.gemini_api_key = "k"
    GeminiImageGenerator(settings).generate("prompt", tmp_path / "out.png")
    (entry,) = _entries(data / costs.COSTS)
    assert entry["source"] == "api" and entry["usd"] == 0.5


# ------------------------------------------------------------------ clips


@pytest.mark.slow
@requires_ffmpeg
def test_a_resumed_clip_task_is_counted_once(tmp_path: Path) -> None:
    settings = _settings()
    sand = FakeSand(settings)
    gen = ClipGenerator(settings, client=sand)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    sand.still_running = {"scene_01-1"}
    with pytest.raises(RuntimeError):
        gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    sand.still_running = set()
    gen.generate(script, frames, [3.0] * count, tmp_path / "clips")

    entries = _entries(tmp_path / costs.COSTS)
    assert len(entries) == count == len(sand.created)
    assert {e["request_id"] for e in entries} == {task for task, _ in sand.created}
    seconds = sum(length for _, length in sand.created)
    assert sum(e["usd"] for e in entries) == pytest.approx(seconds * 0.08)
    assert all(e["service"] == "sandai" and e["run"] == tmp_path.name for e in entries)


# ------------------------------------------------------------------ robustness


def test_a_recording_failure_never_breaks_a_step(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(run_dir: Path | None) -> Path:
        raise OSError("disque plein")

    monkeypatch.setattr(costs, "journal_path", broken)
    assert costs.record("gemini", 0.1) is None
    costs.record_claude(Settings(), "claude-sonnet-5-5", object())  # no usage at all


def test_cost_events_reach_the_listener(data: Path) -> None:
    from video_pipeline import events

    received: list[events.Event] = []
    with events.listening(received.append):
        costs.record("wavespeed", 0.4, quantity={"seconds": 5})
    assert received[0]["type"] == "cost" and received[0]["usd"] == 0.4


def test_estimates() -> None:
    settings = Settings()
    assert costs.estimate_voice(settings, 800).usd == pytest.approx(0.064)
    assert costs.estimate_clips(settings, 60).usd == pytest.approx(4.8)
    factcheck = costs.estimate_claude(settings, "factcheck")
    assert 0 < factcheck.usd_low < factcheck.usd_high
    settings.use_elevenlabs = False
    assert costs.estimate_voice(settings, 800).usd == 0
