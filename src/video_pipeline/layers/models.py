"""What is remembered about the layer drawings of a run (``visuals/layers/index.json``) and their marks (#179).

The marks of a drawing are in ``visuals/layers/<name>.marks.json`` (``Marks``), next to the drawing.

Every path is relative to the ``visuals/layers`` folder and every coordinate is relative (0 to 1, x over the
width and y over the height of the drawing), so a run can be moved or its drawings upscaled without a rewrite.
Lengths are relative to the height of the drawing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: A mark below this confidence is not trusted: the app asks the user for a click (#181).
CONFIDENCE_THRESHOLD = 0.40

#: What a drawing is. The kind decides its prompt, its checks and its marks.
LayerKind = Literal[
    "walker",  # one character, strict side profile, caught mid-stride, on green
    "profile",  # one character or animal in profile, standing or arriving, on green
    "standing",  # one character standing, on green
    "face",  # a face or bust, front, eyes open
    "face_closed",  # the same, eyes closed (pair of ``face``)
    "crowd",  # a row of people on green (far row, near row)
    "decor",  # a place with no character
    # Read-only: drawings of the « gesture » plan, removed in #279. They stay in the ``index.json`` of old runs (and
    # their files on disk), but nothing plans, checks, redraws or lists them any more.
    "hand_held",
    "hand_open",
    "decor_object",
]

#: The kinds that only exist in old runs (#279): loaded, never used.
LEGACY_KINDS: frozenset[str] = frozenset({"hand_held", "hand_open", "decor_object"})

#: The kinds drawn on a flat green background and cut out by the matte.
CUTOUT_KINDS: frozenset[str] = frozenset({"walker", "profile", "standing", "face", "face_closed", "crowd"})
#: The kinds that are the second drawing of a pair and take the first one as reference.
PAIR_KINDS: dict[str, str] = {"face_closed": "face"}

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
    #: File name relative to ``visuals/layers`` (``walker_edward.png``).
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
