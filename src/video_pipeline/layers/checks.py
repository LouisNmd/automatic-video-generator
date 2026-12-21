"""Automatic check of a layer drawing: accepted, or refused with a reason in plain French (#179).

A refusal carries the sentence shown to the user (French) and the one added to the prompt of the second try
(English: the model reads English). No check here uses a vision model; the decor, for instance, cannot be checked
for the absence of a character without one: the user validates it by eye.

The thresholds come from the 22 drawings of rounds 3 to 5 (all usable) and from the prototype ``check.py``. No
drawing was ever refused by Gemini in those rounds, so none of the thresholds was tuned on a refusal.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from ..motion2d import matte as _matte
from ..motion2d.ambience import warm
from ..motion2d.foliage import foliage_mask
from ..motion2d.nature import water_mask
from ..motion2d.sky import cloud_mask, sky_mask
from .analysis import Image, alpha_mask, bbox, components
from .models import CUTOUT_KINDS, LayerKind

__all__ = [
    "Inspection",
    "Refusal",
    "check_layer",
    "inspect_layer",
    "matte_of",
]

#: At least this share of the border of a cut-out drawing is flat green.
MIN_GREEN_BORDER = 0.35
#: A decor is only taken for a leftover green sheet when this share of its bottom edge is green as well: a street or a
#: fence under a green sky has a ground at the bottom (nothing green there on Louis's drawings), a flat sheet does not.
MIN_GREEN_GROUND = 0.5
#: A second element is another « element » when it is bigger than this share of the biggest one.
SECOND_ELEMENT = 0.05
#: Edges a cut-out may touch, by kind.
EDGES: dict[str, frozenset[str]] = {
    # A subject seen from the waist up (« plan américain »): the picture may cut it at the bottom.
    "standing": frozenset({"bas"}),
}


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


def matte_of(img: Image) -> Image:
    """Cut a green-background drawing out (premultiplied BGRA)."""
    return _matte.matte(img).layer


def _border_green(img: Image) -> tuple[Image, float]:
    """The border pixels that are green, and their share of the border."""
    h, w = img.shape[:2]
    edge = np.concatenate(
        [
            img[: max(4, h // 48)].reshape(-1, 3),
            img[:, : max(4, w // 90)].reshape(-1, 3),
            img[:, -max(4, w // 90) :].reshape(-1, 3),
        ]
    ).astype(np.int32)
    green = edge[:, 1] - np.maximum(edge[:, 0], edge[:, 2]) > 150
    return np.asarray(edge[green], dtype=np.int32), float(green.mean())


def _green_border(img: Image) -> Image | None:
    """The border pixels that are green, or None when too few are."""
    pixels, share = _border_green(img)
    return None if share < MIN_GREEN_BORDER else pixels


def _common(kind: str, img: Image, layer: Image) -> tuple[list[Refusal], dict[str, float]]:
    """Flat green background, a single element, nothing cut by the edges; and what was measured on the way."""
    refusals: list[Refusal] = []
    pixels, share = _border_green(img)
    measures: dict[str, float] = {"bord_vert_part": round(share, 4)}
    if share < MIN_GREEN_BORDER:
        return [
            Refusal(
                "fond",
                "fond vert absent ou non uni",
                "The background must be a flat pure green (#00FF00) all around the drawing.",
            )
        ], measures
    deviation = float(np.median(np.abs(pixels - np.array([0, 255, 0])).max(1)))
    measures["ecart_median_vert"] = round(deviation, 2)
    if deviation > 40:
        refusals.append(
            Refusal("fond", "fond vert non uni", "The green background must be perfectly flat and uniform.")
        )
    mask = alpha_mask(layer)
    if not mask.any():
        return [
            *refusals,
            Refusal("vide", "rien n'est dessiné sur le fond vert", "Draw the requested elements."),
        ], measures
    found = components(mask)
    if len(found) > 1:
        measures["second_sur_premier"] = round(found[1][1] / found[0][1], 4)
    if len(found) > 1 and found[1][1] > SECOND_ELEMENT * found[0][1]:
        refusals.append(
            Refusal(
                "elements",
                "plusieurs éléments séparés (un seul est attendu)",
                "Draw one single element, not several separate ones.",
            )
        )
    h, w = mask.shape
    left, top, right, bottom = bbox(mask)
    touched = set()
    if top <= 3:
        touched.add("haut")
    if bottom >= h - 3:
        touched.add("bas")
    if left <= 3:
        touched.add("gauche")
    if right >= w - 3:
        touched.add("droite")
    # How long the drawing touches each edge, as a share of that side (the band is the one of the test above).
    measures["contact_haut"] = round(float(mask[:4].any(0).mean()), 4)
    measures["contact_bas"] = round(float(mask[-4:].any(0).mean()), 4)
    measures["contact_gauche"] = round(float(mask[:, :4].any(1).mean()), 4)
    measures["contact_droite"] = round(float(mask[:, -4:].any(1).mean()), 4)
    allowed = set(EDGES.get(kind, frozenset()))
    cut = set(touched - allowed)
    if cut:
        refusals.append(
            Refusal(
                "bord",
                f"dessin coupé par le bord ({', '.join(sorted(cut))})",
                "Keep the whole drawing inside the picture, with a margin of green on every side.",
            )
        )
    return refusals, measures


def _green_ground(img: Image) -> bool:
    """Whether the bottom edge of a picture is green too (a leftover cut-out sheet), not a ground."""
    strip = img[-max(4, img.shape[0] // 48) :].reshape(-1, 3).astype(np.int32)
    return float(np.mean(strip[:, 1] - np.maximum(strip[:, 0], strip[:, 2]) > 150)) >= MIN_GREEN_GROUND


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
    if kind == "decor":
        if _green_border(img) is not None and _green_ground(img):
            return _with_measures(
                [
                    Refusal(
                        "fond",
                        "le décor est resté sur fond vert de détourage",
                        "Draw a complete place, filling the whole picture, with no flat green background.",
                    )
                ],
                {"bord_vert_part": round(_border_green(img)[1], 4)},
            )
        return Inspection([], {})
    if kind == "scene":
        return Inspection([] if _has_movable_zone(img) else [NOTHING_MOVES], {})
    if kind not in CUTOUT_KINDS:
        return Inspection([], {})
    layer = matte_of(img)
    refusals, measures = _common(kind, img, layer)
    return _with_measures(refusals, measures)


def _with_measures(refusals: list[Refusal], measures: dict[str, float]) -> Inspection:
    return Inspection([replace(r, measures=dict(measures)) for r in refusals], measures)


def check_layer(kind: LayerKind, img: Image) -> list[Refusal]:
    """Check one drawing on its own. An empty list means accepted."""
    return inspect_layer(kind, img).refusals
