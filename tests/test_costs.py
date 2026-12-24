"""Cost of each API call: quantities read from simulated answers, price list, one entry per billed call."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from video_pipeline.connectors.claude import LLMClient
from video_pipeline.core import costs
from video_pipeline.core.config import Settings
from video_pipeline.engines.clips.generator import ClipGenerator
from video_pipeline.engines.images.visuals.ai_image import GeminiImageGenerator
from video_pipeline.engines.voice.voice_generator import VoiceGenerator
from video_pipeline.workflow import estimates

from .conftest import requires_ffmpeg
from .test_clips import FakeClips, _example, _keyframes, _settings
from .test_visuals import FakeResponse


class _Stream:
    """What ``messages.stream`` returns: a context manager whose final message is the answer."""

    def __init__(self, message: Any) -> None:
        self.message = message

    def __enter__(self) -> _Stream:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def get_final_message(self) -> Any:
        return self.message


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
    assert entry["source"] == "tarif" and entry["pricing_version"] == "2026-12-24"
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
    client._client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kwargs: _Stream(answer)))  # type: ignore[assignment]
    run = tmp_path / "20261208_run"
    run.mkdir()
    with costs.context(run, "script"):
        assert client.research("system", "user", max_searches=1)[0] == "ok"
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
    assert estimates.estimate_images(settings, 10).usd == pytest.approx(1.01)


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
    maker = FakeClips(settings)
    gen = ClipGenerator(settings, client=maker)
    script = _example()
    count = len(script["scenes"])
    frames = _keyframes(tmp_path, count)
    maker.still_running = {"scene_01-1"}
    with pytest.raises(RuntimeError):
        gen.generate(script, frames, [3.0] * count, tmp_path / "clips")
    maker.still_running = set()
    gen.generate(script, frames, [3.0] * count, tmp_path / "clips")

    entries = _entries(tmp_path / costs.COSTS)
    assert len(entries) == count == len(maker.created)
    assert {e["request_id"] for e in entries} == {task for task, _ in maker.created}
    seconds = sum(length for _, length in maker.created)
    assert sum(e["usd"] for e in entries) == pytest.approx(seconds * 0.08)
    assert all(e["service"] == "wavespeed" and e["run"] == tmp_path.name for e in entries)


# ------------------------------------------------------------------ robustness


def test_a_recording_failure_never_breaks_a_step(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(run_dir: Path | None) -> Path:
        raise OSError("disque plein")

    monkeypatch.setattr(costs, "journal_path", broken)
    assert costs.record("gemini", 0.1) is None
    costs.record_claude(Settings(), "claude-sonnet-5-5", object())  # no usage at all


def test_cost_events_reach_the_listener(data: Path) -> None:
    from video_pipeline.core import events

    received: list[events.Event] = []
    with events.listening(received.append):
        costs.record("wavespeed", 0.4, quantity={"seconds": 5})
    assert received[0]["type"] == "cost" and received[0]["usd"] == 0.4


def test_estimates() -> None:
    settings = Settings()
    assert estimates.estimate_voice(settings, 800).usd == pytest.approx(0.064)
    assert estimates.estimate_clips(settings, 60).usd == pytest.approx(4.8)
    factcheck = estimates.estimate_claude(settings, "factcheck")
    assert 0 < factcheck.usd_low < factcheck.usd_high
    settings.use_elevenlabs = False
    assert estimates.estimate_voice(settings, 800).usd == 0


# --------------------------------------------------------------------------- exact amounts and edges (#215)


def test_a_million_tokens_cost_exactly_their_price_and_a_model_is_priced_like_its_family() -> None:
    settings = Settings()
    assert costs._per_million(1_000_000, 2.0) == 2.0
    assert costs._per_million(500_000, 10.0) == 5.0
    sonnet = costs.claude_price(settings, "claude-sonnet-5-5")
    haiku = costs.claude_price(settings, "claude-haiku-5-5")
    assert costs.claude_price(settings, "claude-haiku-9-9") == haiku, "an unknown haiku costs like haiku"
    assert costs.claude_price(settings, "claude-sonnet-9-9") == sonnet
    assert costs.claude_price(settings, "claude-unknown-1") == sonnet, "no family: the default model's price"


def test_a_sound_effect_and_a_music_cost_their_seconds_at_the_rate_per_minute(data: Path) -> None:
    settings = Settings()
    settings.pricing.elevenlabs_sfx_per_minute = 6.0
    settings.pricing.elevenlabs_music_per_minute = 12.0
    assert costs.elevenlabs_sfx_usd(settings, 30) == 3.0
    assert costs.elevenlabs_music_usd(settings, 30) == 6.0
    costs.record_elevenlabs_sfx(settings, "m", {"character-cost": "40"}, 1.23456)
    costs.record_elevenlabs_music(settings, "m", {}, 2.34567)
    sfx, music = _entries(data / costs.COSTS)
    assert sfx["quantity"] == {"seconds": 1.23, "characters": 40.0} and sfx["usd"] == pytest.approx(1.23456 * 0.1)
    assert music["quantity"] == {"seconds": 2.35} and music["usd"] == pytest.approx(2.34567 * 0.2)


def test_gemini_counts_only_the_text_output_and_the_thoughts_and_records_every_quantity(data: Path) -> None:
    settings = Settings()
    pricing = settings.pricing
    usage = {
        "promptTokenCount": 1000,
        "candidatesTokenCount": 2000,
        "thoughtsTokenCount": 300,
        "candidatesTokensDetails": [
            {"modality": "IMAGE", "tokenCount": 1290},
            {"modality": "text", "tokenCount": 200},
        ],
    }
    per_image = pricing.gemini_image_by_size[settings.visuals.image_size]
    expected = (
        2 * per_image
        + 1000 * pricing.gemini_input_per_million / 1e6
        + (200 + 300) * pricing.gemini_text_output_per_million / 1e6
    )
    assert costs.gemini_usd(settings, usage, 2) == pytest.approx(expected), "image tokens are in the image price"
    costs.record_gemini(settings, "gemini", {"usageMetadata": usage}, 2)
    (entry,) = _entries(data / costs.COSTS)
    assert entry["quantity"] == {
        "images": 2.0,
        "prompt_tokens": 1000.0,
        "output_tokens": 2000.0,
        "thoughts_tokens": 300.0,
    }
    assert entry["usd"] == pytest.approx(expected)


def test_estimates_are_shown_before_paying_with_their_rounding_and_their_words() -> None:
    settings = Settings()
    sfx = estimates.estimate_sfx(settings, 12.5)
    assert sfx.usd == round(costs.elevenlabs_sfx_usd(settings, 12.5), 4)
    music = estimates.estimate_music(settings, 90, "music_v1")
    assert music.detail.endswith("(music_v1), facturation à confirmer") and "90 s" in music.detail
    assert estimates.estimate_music(settings, 30).detail.count(settings.music.model) == 1
    clips = estimates.estimate_clips(settings, 7, price=0.0833)
    assert clips.usd == 0.58 and clips.detail == "7 s × 0.083 $", "rounded to the cent, never more"


def test_the_claude_estimates_follow_their_documented_token_counts() -> None:
    """Characterisation: the numbers of tokens an estimate assumes are the ones in the docstrings (#215).

    They are guesses by nature; pinning them means that retuning one is a decision (this test changes with it) and
    not an accident that makes the confirmation dialog show another cost.
    """
    settings = Settings()

    def usd(model: str, i: int, o: int) -> float:
        return costs.claude_usd(settings, model, {"input_tokens": i, "output_tokens": o})

    motion = estimates.estimate_motion(settings, 10)
    model = settings.llm.model
    assert motion.usd_low == round(usd(model, 5_000, 1_500), 3)
    assert motion.usd_high == round(3 * usd(model, 10_000, 3_000), 3)
    assert "10 scène(s)" in motion.detail
    assert estimates.estimate_motion(settings, 20).usd_high > motion.usd_high

    one = usd(settings.review.model, 3_000, 1_000)
    assert estimates.estimate_review(settings).usd_high == round(one, 3)
    assert estimates.estimate_rewrite(settings).usd_high > one

    suggest = estimates.estimate_suggest(settings, 8)
    assert 0.03 < suggest.usd_low < suggest.usd_high < 0.3
    assert estimates.estimate_suggest(settings, 20).usd_high > suggest.usd_high
    script = estimates.estimate_claude(settings, "script")
    assert script.usd_low == round(usd(model, 6_000, 4_000), 3)
    assert script.usd_high == round(3 * usd(model, 12_000, settings.llm.max_tokens), 3)
    fact = estimates.estimate_claude(settings, "factcheck")
    searches = settings.factcheck.max_searches
    web = settings.pricing.web_search_per_1000 / 1000
    assert fact.usd_low == round(usd(settings.factcheck.model, 4_000, 3_000) + -(-searches // 2) * web, 3)
    assert fact.usd_high == round(2 * usd(settings.factcheck.model, 8_000, settings.llm.max_tokens) + searches * web, 3)


def test_the_hook_estimate_follows_the_engine_guards() -> None:
    from video_pipeline.engines.hook.hook_engine import MAX_AUTHOR_CHECKS, MAX_RANKED

    settings = Settings()

    def one(i: int, o: int) -> float:
        return costs.claude_usd(settings, settings.hook.model, {"input_tokens": i, "output_tokens": o})

    estimate = estimates.estimate_hook(settings, author_checks=MAX_AUTHOR_CHECKS, ranked=MAX_RANKED)
    candidates = one(6_000, 20_000)
    editor = one(2_500, 2_000)  # the separate reader (#442)
    low = candidates + editor + 6 * one(800, 300) + 3 * one(4_000, 500) + 6 * one(500, 60)
    high = (
        candidates
        + editor
        + (settings.hook.candidates + 1) * one(800, 300)
        + MAX_AUTHOR_CHECKS * one(4_000, 500)
        + MAX_RANKED * (MAX_RANKED - 1) * one(500, 60)
    )
    assert (estimate.usd_low, estimate.usd_high) == (round(low, 3), round(high, 3))
    assert estimate.usd_low < estimate.usd_high


def test_a_claude_answer_given_as_a_mapping_or_as_an_object_is_recorded_the_same_way(data: Path) -> None:
    settings = Settings()
    usage = {"input_tokens": 1000, "output_tokens": 500}
    costs.record_claude(settings, "claude-sonnet-5-5", _message(**usage))
    costs.record_claude(settings, "claude-sonnet-5-5", {"id": "m2", "usage": usage})
    costs.record_claude(settings, "claude-sonnet-5-5", {"id": "m3", "usage": usage, "cost": 0.5})
    plain, mapped, priced = _entries(data / costs.COSTS)
    assert plain["usd"] == pytest.approx(0.007) and mapped["usd"] == pytest.approx(0.007)
    assert plain["source"] == mapped["source"] == "tarif"
    assert priced["usd"] == 0.5 and priced["source"] == "api", "a price given by the service wins"


def test_a_web_search_turn_paused_by_the_api_is_billed_every_time_and_the_sources_are_ranked(tmp_path: Path) -> None:
    """Each call of a long search is a paid call: a paused turn is recorded once per answer (#215)."""
    settings = Settings()
    settings.anthropic_api_key = "k"
    client = LLMClient(settings)

    def cite(url: str) -> SimpleNamespace:
        return SimpleNamespace(url=url, title=f"T {url}")

    def found(url: str) -> SimpleNamespace:
        return SimpleNamespace(url=url, title=f"F {url}")

    searched = SimpleNamespace(type="web_search_tool_result", content=[found("https://a"), found("https://b")])
    paused = SimpleNamespace(
        id="m1",
        stop_reason="pause_turn",
        content=[searched, SimpleNamespace(type="text", text="Début. ", citations=[cite("https://b")])],
        usage=SimpleNamespace(
            input_tokens=10, output_tokens=20, server_tool_use=SimpleNamespace(web_search_requests=1)
        ),
    )
    final = SimpleNamespace(
        id="m2",
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="Fin.", citations=[cite("https://b"), cite("https://c")])],
        usage=SimpleNamespace(input_tokens=5, output_tokens=7, server_tool_use=None),
    )
    answers = iter([paused, final])
    client._client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kwargs: _Stream(next(answers))))  # type: ignore[assignment]
    run = tmp_path / "20261208_run"
    run.mkdir()
    with costs.context(run, "factcheck"):
        text, sources = client.research("system", "user")
    assert text == "Début. Fin."
    # Most cited first (b twice, c once), then the pages found but never cited (a).
    assert [s["url"] for s in sources] == ["https://b", "https://c", "https://a"]
    assert sources[0]["title"] == "T https://b" and sources[2]["title"] == "F https://a"
    entries = _entries(run / costs.COSTS)
    assert [e["request_id"] for e in entries] == ["m1", "m2"], "both answers are billed"
    assert entries[0]["quantity"]["web_search_requests"] == 1
