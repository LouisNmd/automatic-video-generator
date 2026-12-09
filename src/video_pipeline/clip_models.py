"""The catalogue of image-to-video models that can animate a key frame.

Each model is one entry: where it is served, the durations it accepts, the
fixed fields of its request, and its price per second. A price is only listed
when it was read in the provider's own documentation (``pricing_source``,
``pricing_date``): nothing is estimated. The default model is
``clips.model`` (MAGI-2 today), priced by ``clips.price_per_second``.

Adding a model: read its page and its ``llms.txt`` (input fields, durations,
price for the resolution we pin), add one entry here, then a test with the
exact request body. A model whose price is resolution-dependent is pinned to
one resolution in ``options``, and its price is the price of that resolution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import Settings

#: What WaveSpeedAI charges for MAGI-2 is the same as Sand AI; kept in ``settings.clips`` for the price.
#: Id of MAGI-2 in the catalogue, whatever ``clips.model`` says (it is the id of its clips in the cache).
MAGI_ID = "magi-2"
#: Image-to-video endpoint of MAGI-2 on WaveSpeedAI (the same path is used for every MAGI-2 clip).
MAGI_PATH = "sand-ai/magi-2/image-to-video"
MAGI_SOURCE = "réglage clips.price_per_second (MAGI-2, 0,08 $/s, relevé le 8 décembre 2026)"


@dataclass(frozen=True)
class ClipModel:
    """One image-to-video model, as the generator uses it."""

    id: str
    label: str
    #: ``wavespeed`` or ``sandai`` (the only provider serving MAGI-2 directly).
    provider: str
    #: WaveSpeedAI endpoint path, after ``/api/v3/`` (not used by Sand AI).
    path: str
    min_duration: int
    max_duration: int
    price_per_second: float
    #: Fixed fields sent with every request, next to ``image``, ``prompt`` and ``duration``.
    options: dict[str, Any] = field(default_factory=dict)
    #: Where the price was read, and when (``AAAA-MM-JJ``).
    pricing_source: str = ""
    pricing_date: str = ""


def _wavespeed(
    id: str,
    label: str,
    path: str,
    durations: tuple[int, int],
    price: float,
    options: dict[str, Any],
    source: str,
    date: str,
) -> ClipModel:
    return ClipModel(
        id=id,
        label=label,
        provider="wavespeed",
        path=path,
        min_duration=durations[0],
        max_duration=durations[1],
        price_per_second=price,
        options=options,
        pricing_source=source,
        pricing_date=date,
    )


#: Models other than the default, each checked on its WaveSpeedAI page (fields and prices).
EXTRA_MODELS: tuple[ClipModel, ...] = (
    # Documented price 0,1413 $/s at 720p (list price 0,157 $/s, discount included).
    _wavespeed(
        "kling-v4.0",
        "Kling 4.0",
        "kwaivgi/kling-v4.0/image-to-video",
        (3, 30),
        0.1413,
        {"resolution": "720p", "aspect_ratio": "9:16"},
        "https://wavespeed.ai/models/kwaivgi/kling-v4.0/image-to-video",
        "2026-12-09",
    ),
    # Documented price 0,09 $/s at 720p, without audio (generate_audio defaults to true).
    _wavespeed(
        "wan-3.0",
        "Wan 3.0",
        "alibaba/wan-3.0/image-to-video",
        (2, 30),
        0.09,
        {"resolution": "720p", "aspect_ratio": "9:16", "generate_audio": False},
        "https://wavespeed.ai/models/alibaba/wan-3.0/image-to-video",
        "2026-12-07",
    ),
    # Documented price 0,04 $/s at 768p. The aspect ratio follows the key frame; prompt expansion off.
    _wavespeed(
        "minimax-h3",
        "MiniMax H3",
        "wavespeed-ai/minimax-h3/image-to-video",
        (3, 15),
        0.04,
        {"resolution": "768p", "enable_prompt_expansion": False},
        "https://wavespeed.ai/models/wavespeed-ai/minimax-h3/image-to-video",
        "2026-12-04",
    ),
    # Documented price 0,096 $/s at 720p, without audio.
    _wavespeed(
        "seedance-2.0-mini",
        "Seedance 2.0 Mini",
        "bytedance/seedance-2.0-mini/image-to-video",
        (4, 15),
        0.096,
        {"resolution": "720p", "aspect_ratio": "9:16", "generate_audio": False},
        "https://wavespeed.ai/models/bytedance/seedance-2.0-mini/image-to-video",
        "2026-12-09",
    ),
)


def catalog(settings: Settings) -> dict[str, ClipModel]:
    """Every model that can be chosen, by id. MAGI-2 is always ``magi-2``; ``clips.model`` picks the default."""
    magi = ClipModel(
        id=MAGI_ID,
        label="MAGI-2",
        provider=settings.clips.provider.strip().lower(),
        path=MAGI_PATH,
        min_duration=settings.clips.min_duration,
        max_duration=settings.clips.max_duration,
        price_per_second=settings.clips.price_per_second,
        options={"aspect_ratio": "9:16", "generate_audio": False},
        pricing_source=MAGI_SOURCE,
        pricing_date="2026-12-08",
    )
    models = {magi.id: magi}
    for model in EXTRA_MODELS:
        models.setdefault(model.id, model)
    return models


def get_model(settings: Settings, model_id: str | None = None) -> ClipModel:
    """The model called ``model_id`` (the default one when None).

    Raises:
        ValueError: for an unknown id, with the list of the valid ones (French message).
    """
    models = catalog(settings)
    if model_id is None:
        model_id = settings.clips.model
    if model_id not in models:
        raise ValueError(f"Modèle d'animation inconnu : {model_id!r} (choix : {', '.join(models)})")
    return models[model_id]
