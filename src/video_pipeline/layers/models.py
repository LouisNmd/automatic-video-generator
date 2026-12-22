"""What is remembered about the layer drawings of a run (``visuals/layers/index.json``) and their marks (#179).

The marks of a drawing are in ``visuals/layers/<name>.marks.json`` (``Marks``), next to the drawing.

Every path is relative to the ``visuals/layers`` folder and every coordinate is relative (0 to 1, x over the
width and y over the height of the drawing), so a run can be moved or its drawings upscaled without a rewrite.
Lengths are relative to the height of the drawing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

#: A mark below this confidence is not trusted: the app asks the user for a click (#181).
CONFIDENCE_THRESHOLD = 0.40

#: What a drawing is. The kind decides its prompt, its checks and its marks.
LayerKind = Literal[
    "profile",  # one character or animal in profile, standing or arriving, on green
    "standing",  # one character standing, on green
    "decor",  # a place with no character
    "scene",  # a whole picture, place and characters together, no green (#290)
    "lit_object",  # one object in the centre, lit from one side, no green (#310)
    # Read-only: drawings of removed plans (« gesture » in #279; crossing, crowd and close-up in #296). They stay in
    # the ``index.json`` of old runs (and their files on disk), but nothing plans, checks, redraws or lists them.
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
    {"walker", "face", "face_closed", "crowd", "hand_held", "hand_open", "decor_object"}
)

#: The kinds drawn on a flat green background and cut out by the matte.
CUTOUT_KINDS: frozenset[str] = frozenset({"profile", "standing"})

#: The drawings with computed marks (the ground point of a cut-out, the source of a lit object).
MARKED_KINDS: frozenset[str] = CUTOUT_KINDS | {"lit_object"}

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
