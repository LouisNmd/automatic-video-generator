"""Automatic check of a layer drawing: accepted, or refused with a reason in plain French (#179).

A refusal carries the sentence shown to the user (French) and the one added to the prompt of the second try
(English: the model reads English). No check here uses a vision model; the decor, for instance, cannot be checked
for the absence of a character without one: the user validates it by eye.

The thresholds come from the 22 drawings of rounds 3 to 5 (all usable) and from the prototype ``check.py``. No
drawing was ever refused by Gemini in those rounds, so none of the thresholds was tuned on a refusal.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import cv2
import numpy as np

from ..motion2d import matte as _matte
from .analysis import Image, Mask, alpha_mask, bbox, components, difference, largest
from .models import CUTOUT_KINDS, PAIR_KINDS, LayerKind

__all__ = [
    "Inspection",
    "Refusal",
    "check_layer",
    "check_pair",
    "inspect_layer",
    "inspect_pair",
    "matte_of",
    "thumb_mask",
]

#: At least this share of the border of a cut-out drawing is flat green.
MIN_GREEN_BORDER = 0.35
#: A decor is only taken for a leftover green sheet when this share of its bottom edge is green as well: a street or a
#: fence under a green sky has a ground at the bottom (nothing green there on Louis's drawings), a flat sheet does not.
MIN_GREEN_GROUND = 0.5
#: A second element is another « element » when it is bigger than this share of the biggest one.
SECOND_ELEMENT = 0.05
#: A walker is taller than this many times its width.
WALKER_ASPECT = 1.4
#: Width of the bust (share of the picture) from which its sides may touch the edges.
WIDE_BUST = 0.85
#: A changed zone smaller than this share of the picture is « empty », bigger than the per-kind maximum is « huge ».
MIN_CHANGED = 2e-4
#: The object of a decor pair is put down by the hand: the centre of the change must be at least this low (#267).
MIN_OBJECT_Y = 0.40
MAX_CHANGED: dict[str, float] = {"face_closed": 0.06, "hand_open": 0.30, "decor_object": 0.08}
#: Share of the picture that may differ outside the changed zone.
MAX_OUTSIDE = 0.05  # share of the changed pixels that may lie outside the main changes
MAIN_CHANGE_SHARE = 0.25  # a change is a main one when it is at least this fraction of the biggest
#: The thumb is at least this share of the hand.
MIN_THUMB = 0.03
#: The most a hand's sleeve may touch one of the **sides** of the picture, as a share of the height of that side
#: (#258). Gemini draws the arm on the diagonal: the sleeve runs off the top **and** off a side, while the hand and
#: the object stay well inside. Measured with the real checks on two drawings of Louis (768 × 1376, December 16, 2026):
#: the crank handle touches the right side over 23 % of its height, the statuette the left side over 21.5 % (top: 35 %
#: and 23 %); the two prototype hands touch no side. 40 % leaves room for a wider sleeve while a wrist or a hand cut
#: by the side (the whole arm along the edge) stays refused. The bottom is never allowed. To be calibrated with the
#: report of the refusals (``video-gen layers RUN --report``, measure ``contact_gauche`` / ``contact_droite``).
MAX_SIDE_CONTACT = 0.40
#: The kinds whose sleeve may leave the picture by a side (within ``MAX_SIDE_CONTACT``).
SLEEVE_KINDS: frozenset[str] = frozenset({"hand_held", "hand_open"})
#: Edges a cut-out may touch, by kind.
EDGES: dict[str, frozenset[str]] = {
    "face": frozenset({"bas"}),
    "face_closed": frozenset({"bas"}),
    "hand_held": frozenset({"haut", "gauche", "droite"}),
    "hand_open": frozenset({"haut", "gauche", "droite"}),
    "crowd": frozenset({"bas", "gauche", "droite"}),
    # A subject seen from the waist up (« plan américain »): the picture may cut it at the bottom.
    "standing": frozenset({"bas"}),
}


#: What the second try of a hand is told when the check cut the drawing: the prompt of a hand asks for a sleeve
#: « coming from the top of the picture », so « a margin of green on every side » would contradict it (#258).
SLEEVE_EDGE_REASON = (
    "The hand and the held object stay fully inside the picture with a green margin; "
    "only the sleeve may run off the top or a side edge, never the bottom."
)


@dataclass(frozen=True)
class Refusal:
    """Why a drawing is refused. ``soft`` refusals never ask for a second try (the walker becomes a paper cut-out)."""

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
    if kind != "crowd" and len(found) > 1 and found[1][1] > SECOND_ELEMENT * found[0][1]:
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
    if kind in ("face", "face_closed") and (right - left) >= WIDE_BUST * w:
        allowed |= {"gauche", "droite"}
    cut = set(touched - allowed)
    if kind in SLEEVE_KINDS:
        # A sleeve may leave by a side, but not along it: too long a contact is the hand or the wrist being cut.
        cut |= {
            side for side in ("gauche", "droite") if side in touched and measures[f"contact_{side}"] > MAX_SIDE_CONTACT
        }
    if cut:
        refusals.append(
            Refusal(
                "bord",
                f"dessin coupé par le bord ({', '.join(sorted(cut))})",
                SLEEVE_EDGE_REASON
                if kind in SLEEVE_KINDS
                else "Keep the whole drawing inside the picture, with a margin of green on every side.",
            )
        )
    return refusals, measures


def _walker(layer: Image) -> list[Refusal]:
    """A walker: taller than wide, with empty space between the legs. Both refusals make it a paper cut-out."""
    from .marks import walker_rig

    mask = alpha_mask(layer)
    left, top, right, bottom = bbox(mask)
    if (bottom - top) < WALKER_ASPECT * (right - left):
        return [
            Refusal(
                "aspect",
                "personnage plus large que haut : pas un marcheur debout de profil (papier découpé)",
                "The character must be taller than wide, seen in strict side profile.",
                soft=True,
            )
        ]
    if walker_rig(layer) is None:
        return [
            Refusal(
                "jambes",
                "jambes non séparées : pas de vide vert entre les deux jambes (papier découpé)",
                "Leave empty green between the two legs, from the crotch to the ground.",
                soft=True,
            )
        ]
    return []


def _green_ground(img: Image) -> bool:
    """Whether the bottom edge of a picture is green too (a leftover cut-out sheet), not a ground."""
    strip = img[-max(4, img.shape[0] // 48) :].reshape(-1, 3).astype(np.int32)
    return float(np.mean(strip[:, 1] - np.maximum(strip[:, 0], strip[:, 2]) > 150)) >= MIN_GREEN_GROUND


def inspect_layer(kind: LayerKind, img: Image) -> Inspection:
    """Check one drawing on its own, and say what was measured (the journal of the refusals, #257)."""
    if kind == "decor" or kind == "decor_object":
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
    if kind not in CUTOUT_KINDS:
        return Inspection([], {})
    layer = matte_of(img)
    refusals, measures = _common(kind, img, layer)
    if kind == "walker" and not any(not r.soft and r.code != "bord" for r in refusals):
        refusals += _walker(layer)
        left, top, right, bottom = bbox(alpha_mask(layer))
        measures["hauteur_sur_largeur"] = round((bottom - top) / max(1, right - left), 3)
    return _with_measures(refusals, measures)


def _with_measures(refusals: list[Refusal], measures: dict[str, float]) -> Inspection:
    return Inspection([replace(r, measures=dict(measures)) for r in refusals], measures)


def check_layer(kind: LayerKind, img: Image) -> list[Refusal]:
    """Check one drawing on its own. An empty list means accepted."""
    return inspect_layer(kind, img).refusals


def thumb_mask(held: Image, opened: Image) -> Mask:
    """What does not move between the closed and the open hand: the thumb, kept over the object by the render."""
    hand_open = matte_of(opened)
    steady = np.asarray(cv2.GaussianBlur(cv2.absdiff(held, opened).max(2), (5, 5), 0) <= 22, dtype=np.bool_)
    still = (steady & alpha_mask(hand_open)).astype(np.uint8)
    k = int(max(5, round(held.shape[0] * 0.011))) | 1
    cleaned = cv2.morphologyEx(still, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    return largest(np.asarray(cleaned > 0, dtype=np.bool_))


def inspect_pair(kind: LayerKind, first: Image, second: Image) -> Inspection:
    """Check the second drawing of a pair against the first, and say what was measured (#257)."""
    if kind not in PAIR_KINDS:
        return Inspection([], {})
    if first.shape != second.shape:
        return _with_measures(
            [
                Refusal(
                    "taille",
                    "les deux dessins de la paire n'ont pas la même taille",
                    "Keep exactly the same framing and size as the reference image.",
                )
            ],
            {},
        )
    changed = difference(first, second)
    fraction = float(changed.mean())
    measures: dict[str, float] = {"part_changee": round(fraction, 5)}
    if fraction < MIN_CHANGED:
        return _with_measures(
            [
                Refusal(
                    "identique",
                    "les deux dessins de la paire sont identiques : rien n'a changé",
                    "Actually make the requested change; the two drawings must differ there.",
                )
            ],
            measures,
        )
    if fraction > MAX_CHANGED[kind]:
        return _with_measures(
            [
                Refusal(
                    "trop",
                    "trop de choses ont changé entre les deux dessins de la paire",
                    "Change only the requested detail. Everything else must stay exactly the same.",
                )
            ],
            measures,
        )
    k = int(max(15, round(first.shape[0] * 0.04))) | 1
    # The zone is made of the main changes (closed, then widened a little; two eyes are two changes): small
    # changes scattered elsewhere are "the rest of the drawing" that moved.
    closed = np.asarray(
        cv2.morphologyEx(changed.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)) > 0, dtype=np.bool_
    )
    parts = components(closed)
    kept = np.zeros_like(closed)
    for part, area in parts:
        if area >= MAIN_CHANGE_SHARE * parts[0][1]:
            kept |= part
    zone = np.asarray(cv2.dilate(kept.astype(np.uint8), np.ones((k, k), np.uint8)) > 0, dtype=np.bool_)
    outside = float((changed & ~zone).sum()) / max(1, int(changed.sum()))
    measures["part_hors_zone"] = round(outside, 4)
    refusals: list[Refusal] = []
    if outside > MAX_OUTSIDE:
        refusals.append(
            Refusal(
                "reste",
                "le reste du dessin a changé en dehors de la zone modifiée",
                "Same position, same size, same outlines, same colours, same background, except the requested change.",
            )
        )
    if kind == "decor_object" and kept.any():
        rows = np.where(kept.any(axis=1))[0]
        centre = (rows[0] + rows[-1]) / 2 / first.shape[0]
        measures["centre_zone_y"] = round(float(centre), 4)
        if centre < MIN_OBJECT_Y:
            refusals.append(
                Refusal(
                    "haut",
                    "l'objet est dessiné trop haut (au mur ou dans le ciel) : "
                    "il doit être posé sur une table ou au sol",
                    "Put the object on a table or on the ground, in the lower part of the picture, clearly visible; "
                    "not on a wall, a shelf high up or in a picture.",
                )
            )
    if kind == "hand_open":
        hand = matte_of(second)
        area = int(alpha_mask(hand).sum())
        thumb = int(thumb_mask(first, second).sum())
        if area:
            measures["pouce_sur_main"] = round(thumb / area, 4)
        if area and thumb < MIN_THUMB * area:
            refusals.append(
                Refusal(
                    "pouce",
                    "le pouce a bougé entre les deux dessins : il doit rester exactement au même endroit",
                    "The thumb must not move at all: same place, same shape, same size as in the reference.",
                )
            )
    return _with_measures(refusals, measures)


def check_pair(kind: LayerKind, first: Image, second: Image) -> list[Refusal]:
    """Check the second drawing of a pair against the first (same size, same everything but one change)."""
    return inspect_pair(kind, first, second).refusals
