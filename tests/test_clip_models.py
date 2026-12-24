"""Catalogue des modèles d'animation : requêtes, durées, prix et réutilisation entre modèles.

Aucun appel réseau : les requêtes HTTP sont interceptées par monkeypatch.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests

from video_pipeline.connectors.clip_providers import make_client
from video_pipeline.core import costs
from video_pipeline.core.clip_models import EXTRA_MODELS, catalog, get_model
from video_pipeline.core.config import Settings
from video_pipeline.engines.clips.generator import ClipGenerator, clip_length
from video_pipeline.workflow import estimates


class _Response:
    status_code = 200
    text = ""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def json(self) -> dict[str, Any]:
        return self.payload

    def raise_for_status(self) -> None:
        return None


def _settings() -> Settings:
    settings = Settings()
    settings.wavespeed_api_key = "ws"
    settings.clips.poll_interval = 0
    return settings


def test_catalogue_lists_magi_first_then_the_extra_ones() -> None:
    models = catalog(_settings())
    assert list(models) == ["magi-2", *(m.id for m in EXTRA_MODELS)]
    assert models["magi-2"].label == "MAGI-2"
    assert len({m.id for m in models.values()}) == len(models), "ids are unique"


def test_every_extra_model_has_a_documented_price_and_date() -> None:
    for model in EXTRA_MODELS:
        assert model.price_per_second > 0
        assert model.pricing_source.startswith("https://wavespeed.ai/models/"), model.id
        assert model.pricing_date, model.id
        assert model.min_duration < model.max_duration


def test_unknown_model_is_refused_with_the_choices() -> None:
    with pytest.raises(ValueError, match=r"Modèle d'animation inconnu : 'nope' \(choix : magi-2, kling-v4.0"):
        get_model(_settings(), "nope")


def test_no_model_means_the_default_one() -> None:
    settings = _settings()
    assert get_model(settings).id == settings.clips.model == "magi-2"


def test_the_default_can_be_an_extra_model_without_changing_magi() -> None:
    settings = _settings()
    settings.clips.model = "kling-v4.0"
    default = get_model(settings)
    assert default.id == "kling-v4.0"
    assert default.path == "kwaivgi/kling-v4.0/image-to-video", "the Kling endpoint, not MAGI-2's"
    assert catalog(settings)["magi-2"].path == "sand-ai/magi-2/image-to-video"


@pytest.mark.parametrize("model", EXTRA_MODELS, ids=lambda m: m.id)
def test_clip_length_stays_within_the_model_durations(model: Any) -> None:
    settings = _settings()
    assert clip_length(0.5, settings, model) == model.min_duration
    assert clip_length(1000, settings, model) == model.max_duration
    scene = (model.min_duration + model.max_duration) / 2
    assert clip_length(scene, settings, model) == round(scene + settings.clips.margin + 0.49)


@pytest.mark.parametrize("model", EXTRA_MODELS, ids=lambda m: m.id)
def test_request_body_is_the_model_options_plus_image_prompt_and_duration(
    model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: int) -> _Response:
        sent.append({"url": url, "json": json})
        return _Response({"code": 200, "data": {"id": "task-1"}})

    monkeypatch.setattr(requests, "post", fake_post)
    client = make_client(_settings(), model=model)
    assert client._submit("un mouvement", "https://cdn/frame.png", model.min_duration) == "task-1"

    assert sent[0]["url"] == f"https://api.wavespeed.ai/api/v3/{model.path}"
    assert sent[0]["json"] == {
        "image": "https://cdn/frame.png",
        "prompt": "un mouvement",
        "duration": model.min_duration,
        **model.options,
    }


def test_default_model_request_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings()
    sent: list[dict[str, Any]] = []

    def fake_post(url: str, headers: dict[str, str], json: dict[str, Any], timeout: int) -> _Response:
        sent.append({"url": url, "json": json})
        return _Response({"code": 200, "data": {"id": "task-1"}})

    monkeypatch.setattr(requests, "post", fake_post)
    make_client(settings)._submit("p", "https://cdn/f.png", 5)
    assert sent[0]["url"] == "https://api.wavespeed.ai/api/v3/sand-ai/magi-2/image-to-video"
    assert sent[0]["json"] == {
        "image": "https://cdn/f.png",
        "prompt": "p",
        "duration": 5,
        "aspect_ratio": "9:16",
        "generate_audio": False,
    }


def test_the_price_of_a_clip_follows_the_model() -> None:
    settings = _settings()
    kling = get_model(settings, "kling-v4.0")
    estimate = estimates.estimate_clips(settings, 10, kling.price_per_second)
    assert estimate.usd_low == round(10 * 0.1413, 2)
    assert estimate.detail == "10 s × 0.141 $"
    assert costs.clip_usd(settings, 10) == pytest.approx(10 * settings.clips.price_per_second)


def test_a_clip_made_with_another_model_is_reused_not_paid_again() -> None:
    """The cache key depends on the model; the base (prompt + key frame) does not, so a switch reuses the clip."""
    settings = _settings()
    client = make_client(settings)
    gen = ClipGenerator(settings, client=client)
    frame = Path(__file__)  # any existing file: its hash is what matters
    prompt = "un mouvement"
    kling = get_model(settings, "kling-v4.0")
    default = get_model(settings)
    assert gen._key(prompt, frame, kling, client) != gen._key(prompt, frame, default, client)
    assert ClipGenerator._base(prompt, frame) == ClipGenerator._base(prompt, frame)
    assert ClipGenerator._base(prompt, frame) != ClipGenerator._base("autre", frame)
