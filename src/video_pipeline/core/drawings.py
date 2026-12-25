"""What is remembered about the layer drawings of a run (``visuals/layers/index.json``) and their marks (#179).

The marks of a drawing are in ``visuals/layers/<name>.marks.json`` (``Marks``), next to the drawing.

Every path is relative to the ``visuals/layers`` folder and every coordinate is relative (0 to 1, x over the
width and y over the height of the drawing), so a run can be moved or its drawings upscaled without a rewrite.
Lengths are relative to the height of the drawing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .files import write_text_atomic

#: A mark below this confidence is not trusted: the app asks the user for a click (#181).
CONFIDENCE_THRESHOLD = 0.40

#: What a drawing is. The kind decides its prompt, its checks and its marks.
LayerKind = Literal[
    "lit_character",  # the characters in their place, lit from one side (#382)
    "decor",  # a place with no character
    "scene",  # a whole picture, place and characters together (#290)
    "lit_object",  # one object in the centre, lit from one side (#310)
    # Read-only: drawings of removed plans (#279, #296, and the cut-outs on green of #382). They stay in
    # the ``index.json`` of old runs (and their files on disk), but nothing plans, checks, redraws or lists them.
    "profile",
    "standing",
    "walker",
    "face",
    "face_closed",
    "crowd",
    "hand_held",
    "hand_open",
    "decor_object",
]

#: The kinds that only exist in old runs: loaded, never used.
LEGACY_KINDS: frozenset[str] = frozenset(
    {"profile", "standing", "walker", "face", "face_closed", "crowd", "hand_held", "hand_open", "decor_object"}
)

#: The drawings with a computed mark: the source of the light.
MARKED_KINDS: frozenset[str] = frozenset({"lit_character", "lit_object"})

#: ``kept``: refused by the automatic check, kept as it is by the person (#257): the check is then an opinion.
Origin = Literal["generated", "manual", "kept"]
MarkSource = Literal["computed", "click"]


class Mark(BaseModel):
    """A point of a drawing, with how much it can be trusted. A clicked mark is never recomputed."""

    x: float
    y: float
    confidence: float = Field(ge=0, le=1)
    source: MarkSource = "computed"

    @property
    def trusted(self) -> bool:
        return self.source == "click" or self.confidence >= CONFIDENCE_THRESHOLD


class Marks(BaseModel):
    """Marks computed from one drawing (or from a pair), written once next to it as ``<name>.json``."""

    #: Named points: ``crotch``, ``hip``, ``knee``, ``ankle``, ``eye_left``, ``neck``, ``object``, ``target``…
    points: dict[str, Mark] = Field(default_factory=dict)
    #: Named measures: ``step`` (relative to the height), ``height``, ``tilt`` (degrees)…
    values: dict[str, float] = Field(default_factory=dict)
    #: Named yes/no facts: ``free_hands``, ``accessory``, ``paper_cutout`` (legs not separable)…
    flags: dict[str, bool] = Field(default_factory=dict)
    #: Overall confidence of the marks of this drawing (the lowest of its points).
    confidence: float = Field(default=1.0, ge=0, le=1)

    def untrusted(self) -> list[str]:
        """Names of the points that need a click."""
        return sorted(name for name, mark in self.points.items() if not mark.trusted)


class LayerEntry(BaseModel):
    """One drawing: where it is, what it was made from and its marks."""

    #: Everything that decided the drawing (model, prompt, reference images): a different key means a new drawing.
    key: str
    kind: LayerKind
    #: File name relative to ``visuals/layers`` (``standing_edward.png``).
    file: str
    origin: Origin = "generated"
    sha256: str | None = None
    prompt: str = ""
    #: Why the automatic check refused the drawing, in French, once the second try was also refused. A drawing
    #: ``kept`` by the person keeps its reasons, as an opinion.
    refusals: list[str] = Field(default_factory=list)
    #: What the marks were computed from (hashes of the drawings): same key, nothing to compute again.
    marks_key: str | None = None
    #: Names of the scenes (indexes) that use this drawing.
    scenes: list[int] = Field(default_factory=list)

    @property
    def refused(self) -> bool:
        """Refused by the check and not kept by the person: it blocks its pair, its scenes and the next calls."""
        return bool(self.refusals) and self.origin != "kept"


class SceneLayers(BaseModel):
    """The drawings a scene uses and the still image composed from them."""

    recipe: str
    layers: list[str] = Field(default_factory=list)
    #: Hash of what the composed image was made from: same hash, nothing to compose again.
    composed_key: str | None = None


class LayersIndex(BaseModel):
    layers: dict[str, LayerEntry] = Field(default_factory=dict)
    scenes: dict[str, SceneLayers] = Field(default_factory=dict)


#: Where the drawings are, under ``visuals/``, and their index.
LAYERS_DIR = "layers"
INDEX = "index.json"


def marks_path(layers_dir: Path, entry: LayerEntry) -> Path:
    """The marks written next to a drawing."""
    return layers_dir / (Path(entry.file).stem + ".marks.json")


_NAMES = {"scene": "Scène {n}", "lit": "Scène {n}", "decor": "Décor, scène {n}", "object": "Objet, scène {n}"}
_KINDS = {"decor": "Décor", "object": "Objet", "lit_object": "Objet", "composed": "Image composée"}


def layer_name(layer_id: str, kind: str, scenes: list[int], cast: dict[str, str]) -> str:
    """What the app calls a drawing: a French name, never its identifier (#390).

    ``scenes`` counts from 0; ``cast`` gives the names of the characters, for the drawings of an older run.
    """
    prefix, _, rest = layer_id.partition(":")
    if rest in cast:
        return cast[rest]
    numbers = ", ".join(str(i + 1) for i in scenes) or (str(int(rest) + 1) if rest.isdigit() else "")
    if numbers and prefix in _NAMES:
        return _NAMES[prefix].format(n=numbers)
    label = _KINDS.get(kind, "Dessin")
    return f"{label}, scène {numbers}" if numbers else label


def load_marks(layers_dir: Path, entry: LayerEntry) -> Marks | None:
    """The marks written next to a drawing, or None when there are none (yet)."""
    path = marks_path(layers_dir, entry)
    if not path.exists():
        return None
    return Marks.model_validate_json(path.read_text(encoding="utf-8"))


#: A drawing whose file is this far from ``visuals/layers`` is the image of its scene (``../scene_03.png``, #475).
IN_PLACE = "../"


def relative_file(file: str) -> str:
    """The path of a drawing under the visuals folder (``scene_03.png`` or ``layers/scene_3.png``)."""
    return file.removeprefix(IN_PLACE) if file.startswith(IN_PLACE) else f"{LAYERS_DIR}/{file}"


#: Marks of the images a scene had before, by the digest of the image: going back to an image brings them back.
MARKS_KEPT = "marks_history.json"


class _Kept(BaseModel):
    images: dict[str, Marks] = Field(default_factory=dict)


def swap_marks(layers_dir: Path, entry: LayerEntry, previous: str | None, current: str) -> None:
    """The image of a drawing changes: set its marks aside and bring back those of the new image, if it had any.

    A mark or a protected zone says something about one picture only: kept on another it would point at nothing.
    """
    if previous is None or previous == current:
        return
    kept_path = layers_dir / MARKS_KEPT
    kept = _Kept.model_validate_json(kept_path.read_text(encoding="utf-8")) if kept_path.is_file() else _Kept()
    path = marks_path(layers_dir, entry)
    found = load_marks(layers_dir, entry)
    if found is not None:
        kept.images[previous] = found
    back = kept.images.get(current)
    if back is not None:
        write_text_atomic(path, back.model_dump_json(indent=2), make_parents=True)
    else:
        path.unlink(missing_ok=True)
    write_text_atomic(kept_path, kept.model_dump_json(indent=2), make_parents=True)
    entry.marks_key = None


def load_index(visuals_dir: Path) -> LayersIndex:
    path = visuals_dir / LAYERS_DIR / INDEX
    if not path.exists():
        return LayersIndex()
    return LayersIndex.model_validate(json.loads(path.read_text(encoding="utf-8")))


def save_index(visuals_dir: Path, index: LayersIndex) -> None:
    write_text_atomic(visuals_dir / LAYERS_DIR / INDEX, index.model_dump_json(indent=2), make_parents=True)
