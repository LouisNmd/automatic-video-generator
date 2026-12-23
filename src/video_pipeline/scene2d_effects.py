"""The effects of a 2D scene a person may tick, and how strong they are (#381). Pure data: no NumPy, no OpenCV.

Without a choice the engine decides alone, from the words of the script and from the picture, exactly as before.
What each effect can do on a given drawing is only known by the engine: it writes it in
``visuals/layers/effects.json`` when it renders the scene, tied to the drawings it looked at; the app only reads it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from .layers.beam_place import beam_path
from .layers.models import INDEX, LAYERS_DIR, LayersIndex, marks_path
from .motion2d import ENGINE_VERSION

__all__ = [
    "EFFECTS",
    "EFFECT_IDS",
    "INTENSITIES",
    "BeamShape",
    "Effect",
    "Seen",
    "drawing_signature",
    "normalize",
    "read_seen",
    "write_seen",
]

SEEN = "effects.json"
ADDED, DRAWN = "Ajoutés à l'image", "Animent ce qui est dessiné"


@dataclass(frozen=True)
class Effect:
    id: str
    label: str
    group: str


#: The single registry. Its order is the order of the screen; the order of drawing is the engine's.
EFFECTS = (
    Effect("dust", "Poussière", ADDED),
    Effect("flicker", "Lumière qui vacille", ADDED),
    Effect("cloud_shadow", "Ombre de nuage", ADDED),
    Effect("vignette", "Respiration", ADDED),
    Effect("snow", "Neige", ADDED),
    Effect("rain", "Pluie", ADDED),
    Effect("beam", "Faisceau de lumière", DRAWN),
    Effect("candles", "Bougies", DRAWN),
    Effect("water", "Eau", DRAWN),
    Effect("foliage", "Feuillage", DRAWN),
    Effect("clouds", "Nuages", DRAWN),
    Effect("birds", "Oiseaux", DRAWN),
    Effect("windows", "Fenêtres allumées", DRAWN),
    Effect("smoke", "Fumée", DRAWN),
)
EFFECT_IDS = tuple(effect.id for effect in EFFECTS)
#: « Intensité », percent: 100 is the engine's own strength.
INTENSITIES = tuple(range(25, 176, 25))


def normalize(ids: Iterable[str]) -> list[str]:
    """Known ids, once each, in the registry's order; snow and rain exclude each other (the snow stays)."""
    wanted = set(ids)
    if "snow" in wanted:
        wanted.discard("rain")
    return [i for i in EFFECT_IDS if i in wanted]


class BeamShape(BaseModel):
    """A beam as the screen draws it: from its source to its arrival, in shares of the drawing."""

    x1: float
    y1: float
    x2: float
    y2: float
    #: Half its width, as a share of the width of the drawing.
    half: float


class Seen(BaseModel):
    """What the engine found when it rendered a scene."""

    #: :func:`drawing_signature` of what it looked at.
    drawing: str
    #: The effects it plays by itself on this scene.
    automatic: list[str] = Field(default_factory=list)
    #: ``id → why it cannot be played on this drawing`` (French).
    unavailable: dict[str, str] = Field(default_factory=dict)
    #: The beams that would be played (#401); None for a render made before they were written down.
    beams: list[BeamShape] | None = None


class _File(BaseModel):
    scenes: dict[str, Seen] = Field(default_factory=dict)


def drawing_signature(visuals: Path, scene: int) -> str:
    """What the findings of a scene depend on: the engine that looked, its plan, its drawings and their marks."""
    folder = visuals / LAYERS_DIR
    try:
        index = LayersIndex.model_validate_json((folder / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    mine = index.scenes.get(str(scene))
    if mine is None:
        return ""
    digest = hashlib.sha256(f"{ENGINE_VERSION}:{mine.recipe}".encode())
    for layer_id in mine.layers:
        entry = index.layers.get(layer_id)
        if entry is not None:
            for path in (folder / entry.file, marks_path(folder, entry), beam_path(folder, entry.file)):
                if path.is_file():
                    digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


def _load(visuals: Path) -> _File:
    try:
        return _File.model_validate_json((visuals / LAYERS_DIR / SEEN).read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError):
        return _File()


def read_seen(visuals: Path, scene: int) -> Seen | None:
    """What is known of the scene's drawing as it is now, else None."""
    seen = _load(visuals).scenes.get(str(scene))
    return seen if seen is not None and seen.drawing == drawing_signature(visuals, scene) else None


def write_seen(
    visuals: Path,
    scene: int,
    automatic: Iterable[str],
    unavailable: dict[str, str],
    beams: list[BeamShape] | None = None,
) -> None:
    data = _load(visuals)
    data.scenes[str(scene)] = Seen(
        drawing=drawing_signature(visuals, scene),
        automatic=normalize(automatic),
        unavailable=unavailable,
        beams=beams,
    )
    path = visuals / LAYERS_DIR / SEEN
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
