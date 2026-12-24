"""What each connector sends again, and what it never does (#447): a paid call must not be billed twice.

The answers are the ones every connector had before being gathered in ``connectors/``: a different number here is a
change of behaviour, not of structure.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import requests

from video_pipeline.connectors import (
    balances,
    claude,
    clip_providers,
    downloads,
    edge_tts,
    elevenlabs,
    gemini,
    wikimedia,
)
from video_pipeline.core.config import Settings


class ApiError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"status {status_code}")
        self.status_code, self.body = status_code, None


class Response:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code, self.payload, self.text, self.headers = status_code, payload or {}, "", {}

    def json(self) -> Any:
        return self.payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)  # type: ignore[arg-type]


def outcome(failure: str) -> Any:
    """What the fake service does: cut the line, or answer with this status."""
    if failure == "network":
        raise requests.ConnectionError("down")
    return Response(int(failure), {"data": {"id": "t1", "status": "created"}, "candidates": []})


def settings() -> Settings:
    values = Settings()
    values.gemini_api_key = values.wavespeed_api_key = values.elevenlabs_api_key = values.anthropic_api_key = "k"
    return values


def no_wait(monkeypatch: pytest.MonkeyPatch, *functions: Callable[..., Any]) -> None:
    for function in functions:
        monkeypatch.setattr(function.retry, "sleep", lambda _: None)  # type: ignore[attr-defined]


def count(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str, failure: str) -> list[int]:
    calls: list[int] = []

    def fake(*_: Any, **__: Any) -> Any:
        calls.append(1)
        return outcome(failure)

    monkeypatch.setattr(owner, name, fake)
    return calls


def attempt(call: Callable[[], Any]) -> None:
    with contextlib.suppress(Exception):  # only the number of requests matters here
        call()


@pytest.mark.parametrize(("failure", "sent"), [("network", 3), ("429", 3), ("500", 3), ("400", 1), ("200", 1)])
def test_gemini(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    client = gemini.GeminiClient(settings())
    no_wait(monkeypatch, gemini.GeminiClient._request)
    calls = count(monkeypatch, requests, "post", failure)
    attempt(lambda: client._request([]))
    assert len(calls) == sent


@pytest.mark.parametrize(("failure", "sent"), [("network", 1), ("429", 4), ("500", 1), ("200", 1)])
def test_a_clip_task_is_only_sent_again_after_429(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    client = clip_providers.WaveSpeedClient(settings(), sleep=lambda _: None)
    client.min_gap = client.read_gap = 0
    no_wait(monkeypatch, clip_providers.WaveSpeedClient._submit)
    calls = count(monkeypatch, requests, "post", failure)
    attempt(lambda: client._submit("p", "https://image", 5))
    assert len(calls) == sent


@pytest.mark.parametrize(("failure", "sent"), [("network", 5), ("429", 5), ("500", 5), ("400", 1), ("200", 1)])
def test_a_clip_read_is_free_and_tried_again(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    client = clip_providers.WaveSpeedClient(settings(), sleep=lambda _: None)
    client.min_gap = client.read_gap = 0
    no_wait(monkeypatch, clip_providers.WaveSpeedClient.get)
    calls = count(monkeypatch, requests, "get", failure)
    attempt(lambda: client.get("t1"))
    assert len(calls) == sent


def fake_eleven(monkeypatch: pytest.MonkeyPatch, failure: str) -> list[int]:
    """One SDK whose every method counts, then fails as told (``200``: an answer the caller cannot read)."""
    import httpx

    calls: list[int] = []

    def call(*_: Any, **__: Any) -> Any:
        calls.append(1)
        if failure == "network":
            raise httpx.ConnectError("down")
        if failure != "200":
            raise ApiError(int(failure))
        return SimpleNamespace(voices=[], voice_id="v", data=None, headers={})

    anything = SimpleNamespace(convert=call, convert_with_timestamps=call, compose=call)
    sdk = SimpleNamespace(
        text_to_speech=SimpleNamespace(with_raw_response=anything),
        text_to_sound_effects=SimpleNamespace(with_raw_response=anything),
        music=SimpleNamespace(with_raw_response=anything),
        voices=SimpleNamespace(share=call, get_shared=call),
    )
    monkeypatch.setattr(elevenlabs, "make_client", lambda _: sdk)
    return calls


@pytest.mark.parametrize(("failure", "sent"), [("network", 2), ("429", 1), ("500", 1)])
@pytest.mark.parametrize("billed", ["sound", "music"])
def test_a_sound_or_a_music_is_never_billed_twice(
    monkeypatch: pytest.MonkeyPatch, billed: str, failure: str, sent: int
) -> None:
    calls = fake_eleven(monkeypatch, failure)
    extra = ("mp3_44100_128",) if billed == "music" else ()
    attempt(lambda: getattr(elevenlabs, billed)(settings(), "p", 5.0, "model", *extra))
    assert len(calls) == sent


@pytest.mark.parametrize("failure", ["network", "429", "500"])
def test_speech_keeps_its_two_attempts(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    no_wait(monkeypatch, elevenlabs.speech)
    calls = fake_eleven(monkeypatch, failure)
    attempt(lambda: elevenlabs.speech("k", {}, lambda _: None))
    assert len(calls) == 2


@pytest.mark.parametrize("failure", ["network", "429", "500", "200"])
def test_the_voice_library_is_asked_once(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    calls = fake_eleven(monkeypatch, failure)
    attempt(lambda: elevenlabs.add_voice(settings(), "owner", "voice"))
    assert len(calls) == 1


@pytest.mark.parametrize(("fails", "sent"), [(True, 2), (False, 1)])
def test_the_fallback_voice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: bool, sent: int) -> None:
    import edge_tts as library

    calls: list[int] = []

    class Voice:
        def __init__(self, *_: Any, **__: Any) -> None:
            calls.append(1)

        async def stream(self) -> Any:
            if fails:
                raise OSError("down")
            yield {"type": "audio", "data": b"a"}

    no_wait(monkeypatch, edge_tts.speak)
    monkeypatch.setattr(library, "Communicate", Voice)
    attempt(lambda: edge_tts.speak("t", "voice", "+0%", tmp_path / "a.mp3"))
    assert len(calls) == sent


@pytest.mark.parametrize(("failure", "sent"), [("network", 1), ("429", 1), ("500", 1), ("200", 1)])
def test_claude_adds_no_attempt_to_the_sdk(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    """The SDK keeps its own default retries (never given ``max_retries``); the connector adds none."""
    built: list[dict[str, Any]] = []
    calls: list[int] = []

    def stream(**_: Any) -> Any:
        calls.append(1)
        raise ApiError(0 if failure == "network" else int(failure))

    def sdk(**options: Any) -> Any:
        built.append(options)
        return SimpleNamespace(messages=SimpleNamespace(stream=stream))

    monkeypatch.setattr(claude.anthropic, "Anthropic", sdk)
    attempt(lambda: claude.LLMClient(settings()).research("s", "u"))
    assert built == [{"api_key": "k"}] and len(calls) == sent


@pytest.mark.parametrize(("failure", "sent"), [("network", 2), ("429", 1), ("500", 1), ("200", 1)])
def test_wikimedia(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    no_wait(monkeypatch, wikimedia._get)
    calls = count(monkeypatch, requests, "get", failure)
    attempt(lambda: wikimedia._get("https://commons"))
    assert len(calls) == sent


@pytest.mark.parametrize(("failure", "sent"), [("network", 2), ("429", 1), ("500", 1), ("200", 1)])
def test_balances(monkeypatch: pytest.MonkeyPatch, failure: str, sent: int) -> None:
    no_wait(monkeypatch, balances._get)
    session = balances.new_session()
    calls = count(monkeypatch, session, "get", failure)
    attempt(lambda: balances._get(session, "https://service"))
    assert len(calls) == sent


@pytest.mark.parametrize("failure", ["network", "429", "500"])
def test_a_download_is_left_for_the_next_click(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str) -> None:
    calls = count(monkeypatch, requests, "get", failure)
    target = tmp_path / "file"
    attempt(lambda: downloads.fetch("https://github.com/f", 10, "0", target, lambda _: None, lambda: False))
    assert len(calls) == 1


def test_a_call_that_was_not_faked_cannot_leave_the_machine() -> None:
    with pytest.raises(requests.ConnectionError):
        requests.get("https://93.184.216.34/", timeout=2)
