"""The sound generation core kept for the ambiences (#152, #285). No network."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from video_pipeline import costs, sfx_audio, sfx_generator
from video_pipeline.config import Settings

from .conftest import make_tone, requires_ffmpeg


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
    monkeypatch.setattr("video_pipeline.sfx_generator.balances.elevenlabs_tier", lambda *a, **k: "starter")
    monkeypatch.setattr(sfx_generator, "sfx_audio_seconds", lambda path: 0.9)
    settings = Settings()
    settings.elevenlabs_api_key = "sk_test"
    settings.output_dir = tmp_path / "output"
    return settings


# ------------------------------------------------------------------ generating


def test_a_sound_is_written_with_its_note_and_one_cost_entry(eleven: Settings, tmp_path: Path) -> None:
    path = sfx_generator.generate_sfx(eleven, "  a soft whoosh ", 0.8)
    assert path.parent == tmp_path / "output" / "sons" and re.fullmatch(r"sfx_[0-9a-f]{8}\.mp3", path.name)
    assert path.read_bytes() == b"ID3fake-audio"
    note = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert note["prompt"] == "a soft whoosh" and note["model"] == "eleven_text_to_sound_v3"
    assert note["duration_requested"] == 0.8 and note["tier"] == "starter" and note["date"]
    (request,) = FakeEleven.calls
    assert request["text"] == "a soft whoosh" and request["duration_seconds"] == 0.8
    assert request["model_id"] == "eleven_text_to_sound_v3" and request["output_format"] == "mp3_44100_128"
    assert request["request_options"] == {"max_retries": 0}, "the SDK must not send a billed call again"
    entries = [
        json.loads(line) for line in (tmp_path / "data" / "costs.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["service"] == "elevenlabs" and entry["step"] == "sfx" and entry["source"] == "tarif"
    assert entry["quantity"] == {"seconds": 0.9, "characters": 40.0}
    assert entry["usd"] == pytest.approx(0.9 * 0.12 / 60)


def test_the_model_can_be_chosen_and_another_variant_is_another_file(eleven: Settings) -> None:
    FakeEleven.plan = [b"ID3one-sound", b"ID3two-sounds"]
    first = sfx_generator.generate_sfx(eleven, "a hit", 1.0, "eleven_text_to_sound_v2")
    second = sfx_generator.generate_sfx(eleven, "a hit", 1.0)
    assert first != second and first.exists() and second.exists()
    assert [c["model_id"] for c in FakeEleven.calls] == ["eleven_text_to_sound_v2", "eleven_text_to_sound_v3"]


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
    with pytest.raises(RuntimeError, match=re.escape(expected)):
        sfx_generator.generate_sfx(eleven, "x", 1.0)
    assert len(FakeEleven.calls) == 1, "an answer was received: the billed call is not repeated"


def test_only_a_connection_that_could_not_be_made_is_tried_again(
    eleven: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    FakeEleven.plan = [httpx.ConnectError("down"), b"ID3fake-audio"]
    sfx_generator.generate_sfx(eleven, "x", 1.0)
    assert len(FakeEleven.calls) == 2
    FakeEleven.calls, FakeEleven.plan = [], [httpx.ConnectError("down"), httpx.ConnectError("down")]
    with pytest.raises(RuntimeError, match="inaccessible"):
        sfx_generator.generate_sfx(eleven, "x", 1.0)
    assert len(FakeEleven.calls) == 2, "two tries, never more"


def test_a_missing_key_and_bad_requests_are_refused_before_any_call(eleven: Settings) -> None:
    for seconds, prompt in ((0.2, "x"), (31.0, "x"), (1.0, " ")):
        with pytest.raises(ValueError):
            sfx_generator.generate_sfx(eleven, prompt, seconds)
    eleven.elevenlabs_api_key = ""
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        sfx_generator.generate_sfx(eleven, "x", 1.0)
    assert FakeEleven.calls == []


def test_an_unreadable_tier_means_no_tier_never_an_error(eleven: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline import balances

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
    estimate = costs.estimate_sfx(settings, 3.0)
    assert estimate.usd_high == pytest.approx(0.006) and "0,12" not in estimate.detail
    assert settings.pricing.elevenlabs_sfx_price_date == "2026-12-11"
    assert settings.pricing.elevenlabs_sfx_price_source.startswith("https://elevenlabs.io/pricing")


# ------------------------------------------------------------------ preparing a sound


@requires_ffmpeg
def test_a_prepared_sound_is_levelled(tmp_path: Path) -> None:
    source = make_tone(tmp_path / "tone.mp3", 1.0)
    target = tmp_path / "out" / "tone.wav"
    sfx_audio.prepare_file(source, target, None, cut_silence=True)
    assert sfx_audio.peak_db(target) == pytest.approx(sfx_audio.PEAK_DB, abs=0.3)
