"""Automatic check of a drawing: accepted, or listed « à vérifier » with a reason in plain French (#179).

A refusal carries the sentence shown to the user (French) and the one in English for the model. No check here uses a
vision model: the user validates each picture by eye.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ....core.drawings import LayerKind
from ...motion2d.ambience import warm
from ...motion2d.foliage import foliage_mask
from ...motion2d.nature import water_mask
from ...motion2d.sky import cloud_mask, sky_mask
from .analysis import Image

__all__ = [
    "Inspection",
    "Refusal",
    "check_layer",
    "inspect_layer",
]


@dataclass(frozen=True)
class Refusal:
    """Why a drawing is refused. ``soft`` refusals never block the drawing."""

    code: str
    french: str
    english: str
    soft: bool = False
    #: What was measured when the check decided (share of green border, contact with each edge…): for the journal of
    #: the refusals (#257), never for the decision again.
    measures: dict[str, float] = field(default_factory=dict, compare=False, hash=False)


@dataclass(frozen=True)
class Inspection:
    """The verdict of a check and everything it measured, accepted or not."""

    refusals: list[Refusal]
    measures: dict[str, float]


#: A whole picture with nothing to animate (#290): listed « à vérifier », never blocking, never drawn again by itself.
NOTHING_MOVES = Refusal(
    "immobile",
    "aucune zone animable trouvée (ni nuage, ni eau, ni feuillage, ni lumière)",
    "Show a large cloudy sky, water, green foliage or lit windows around the characters.",
)


def _has_movable_zone(img: Image) -> bool:
    """Whether the engine finds, in the picture itself, something it could move."""
    sky = sky_mask(img)
    return (
        (sky is not None and cloud_mask(img, sky) is not None)  # an empty sky moves nothing: no cloud is added
        or water_mask(img) is not None
        or foliage_mask(img) is not None
        or bool(warm(img)[0].max() > 0)
    )


def inspect_layer(kind: LayerKind, img: Image) -> Inspection:
    """Check one drawing on its own, and say what was measured (the journal of the refusals, #257)."""
    if kind == "scene":
        return Inspection([] if _has_movable_zone(img) else [NOTHING_MOVES], {})
    return Inspection([], {})


def check_layer(kind: LayerKind, img: Image) -> list[Refusal]:
    """Check one drawing on its own. An empty list means accepted."""
    return inspect_layer(kind, img).refusals
