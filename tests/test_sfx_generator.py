"""The sound generation core kept for the ambiences (#152, #285). No network."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from video_pipeline.connectors import elevenlabs
from video_pipeline.core.config import Settings
from video_pipeline.workflow import estimates


class ApiError(Exception):
    def __init__(self, status_code: int, body: Any = None) -> None:
        super().__init__(f"status {status_code}")
        self.status_code, self.body = status_code, body


class FakeEleven:
    """Stands for ``elevenlabs.client.ElevenLabs``: remembers every request, answers or fails as told."""

    calls: ClassVar[list[dict[str, Any]]] = []
    plan: ClassVar[list[Any]] = []

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.text_to_sound_effects = SimpleNamespace(with_raw_response=SimpleNamespace(convert=self._convert))

    @contextmanager
    def _convert(self, **kwargs: Any) -> Iterator[Any]:
        FakeEleven.calls.append(kwargs)
        step = FakeEleven.plan.pop(0) if FakeEleven.plan else b"ID3fake-audio"
        if isinstance(step, Exception):
            raise step
        yield SimpleNamespace(data=iter([step[:4], step[4:]]), headers={"character-cost": "40", "request-id": "r1"})


@pytest.fixture
def eleven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    FakeEleven.calls, FakeEleven.plan = [], []
    monkeypatch.setattr("elevenlabs.client.ElevenLabs", FakeEleven)
    monkeypatch.setenv("VIDEO_GEN_DATA", str(tmp_path / "data"))
    settings = Settings()
    settings.elevenlabs_api_key = "sk_test"
    settings.output_dir = tmp_path / "output"
    return settings


# ------------------------------------------------------------------ the billed call (used by the ambiences)


def test_one_request_is_sent_and_the_sdk_never_repeats_it(eleven: Settings) -> None:
    audio, headers = elevenlabs.sound(eleven, "a soft whoosh", 0.8, "eleven_text_to_sound_v3")
    assert audio == b"ID3fake-audio" and headers["character-cost"] == "40"
    (request,) = FakeEleven.calls
    assert request["text"] == "a soft whoosh" and request["duration_seconds"] == 0.8
    assert request["model_id"] == "eleven_text_to_sound_v3" and request["output_format"] == "mp3_44100_128"
    assert request["request_options"] == {"max_retries": 0}, "the SDK must not send a billed call again"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "refuse la clé"),
        (422, "reformulez-la (Prompt too violent)"),
        (429, "réessayez dans un moment"),
        (500, "code 500"),
    ],
)
def test_a_refusal_is_explained_and_never_sent_again(eleven: Settings, status: int, expected: str) -> None:
    FakeEleven.plan = [ApiError(status, {"detail": {"message": "Prompt too violent"}})]
    with pytest.raises(ApiError) as refused:
        elevenlabs.sound(eleven, "x", 1.0, "eleven_text_to_sound_v3")
    assert expected in elevenlabs.explain_sound(refused.value)
    assert len(FakeEleven.calls) == 1, "an answer was received: the billed call is not repeated"


def test_only_a_connection_that_could_not_be_made_is_tried_again(eleven: Settings) -> None:
    import httpx
    import requests

    FakeEleven.plan = [httpx.ConnectError("down"), b"ID3fake-audio"]
    elevenlabs.sound(eleven, "x", 1.0, "eleven_text_to_sound_v3")
    assert len(FakeEleven.calls) == 2
    FakeEleven.calls, FakeEleven.plan = [], [httpx.ConnectError("down"), httpx.ConnectError("down")]
    with pytest.raises(requests.ConnectionError):
        elevenlabs.sound(eleven, "x", 1.0, "eleven_text_to_sound_v3")
    assert len(FakeEleven.calls) == 2, "two tries, never more"


def test_an_unreadable_tier_means_no_tier_never_an_error(eleven: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline.connectors import balances

    monkeypatch.undo()  # the real function, with a session that fails
    FakeEleven.calls, FakeEleven.plan = [], []

    class Down:
        def get(self, *a: Any, **k: Any) -> Any:
            import requests

            raise requests.ConnectionError("down")

    assert balances.elevenlabs_tier(Down(), "key") == ""  # type: ignore[arg-type]
    assert balances.elevenlabs_tier(Down(), "") == ""  # type: ignore[arg-type]


# ------------------------------------------------------------------ the cost estimate


def test_the_estimate_is_the_seconds_at_the_posted_price() -> None:
    settings = Settings()
    estimate = estimates.estimate_sfx(settings, 3.0)
    assert estimate.usd_high == pytest.approx(0.006) and "0,12" not in estimate.detail
    assert settings.pricing.elevenlabs_sfx_price_date == "2026-12-11"
    assert settings.pricing.elevenlabs_sfx_price_source.startswith("https://elevenlabs.io/pricing")
