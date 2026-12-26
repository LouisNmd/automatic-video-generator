"""The plan of the « schéma animé » edit: what each scene shows besides its drawing, and where things are in it.

Two files of a run, both optional and in ``diagram/``:

* ``plan.json``: one :class:`Sheet` per scene (figure, words, spoken word that triggers it, word on the next arrow);
* ``sightings.json``: the boxes of the useful objects and of the heads of each drawing.

Without them the video is still made: every scene is then a plain framed picture (figure ``picture``).
Pure data: no NumPy, no network. The same flat sheet is written by Claude, kept in the run, sent to the front and read
by the renderer: a field that a figure does not use stays empty.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

DIAGRAM_DIR = "diagram"
PLAN = "plan.json"
SIGHTINGS = "sightings.json"

Figure = Literal[
    "label", "question", "magnifier", "measure", "belief", "verdict", "relation",
    "equation", "timeline", "number", "comparison", "list", "picture",
]  # fmt: skip
#: Word written on the arrow that **leaves** the scene; empty = an arrow without a word.
Link = Literal["", "PUIS", "ALORS", "DONC", "MAIS", "OR", "CAR", "RÉSULTAT", "PREUVE"]
Verdict = Literal["", "VRAI", "FAUX", "TRAHI"]

#: x0, y0, x1, y1 in thousandths of the drawing, whatever its size.
Box = tuple[
    Annotated[int, Field(ge=0, le=1000)],
    Annotated[int, Field(ge=0, le=1000)],
    Annotated[int, Field(ge=0, le=1000)],
    Annotated[int, Field(ge=0, le=1000)],
]

#: Figures shown with a large picture: the only ones allowed for the opening.
LARGE: frozenset[str] = frozenset({"label", "question", "magnifier", "measure", "picture"})
MAX_WORDS, MAX_CHARS = 5, 26


class Node(BaseModel):
    """One side of a relation: an object of this scene's drawing, a character of the cast (its id), or a word."""

    kind: Literal["none", "object", "character", "text"] = "none"
    name: str = ""


class Pair(BaseModel):
    left: str
    sign: Literal["=", "≠"]
    right: str


class Point(BaseModel):
    #: A year (``1862``), a gap from the point before (``+6``) or a name.
    mark: str
    caption: str = ""


class Bar(BaseModel):
    name: str
    #: Relative height, any unit: the tallest bar takes the whole height.
    height: float = Field(gt=0)
    #: Text above the bar, if any (``× 5``).
    shown: str = ""


class Sheet(BaseModel):
    figure: Figure = "picture"
    link: Link = ""
    #: Words of the sentence, as spoken, in order: the figure appears on the first, its next part on the second.
    triggers: list[str] = Field(default_factory=list)
    text: str = ""
    #: A year said in the scene, stamped in red on the picture (any figure but ``timeline``).
    date: str = ""
    #: Name of an object of ``sightings.json``: what the magnifier shows, and what the framing keeps.
    focus: str = ""
    #: belief: the small heading (« ON CROIT »). comparison: the heading of the bars.
    title: str = ""
    #: belief and verdict: the same id on both. The verdict strikes or confirms the text of its belief.
    belief: str = ""
    verdict: Verdict = ""
    kind: Literal["", "towards", "refuses", "against"] = ""
    left: Node = Field(default_factory=Node)
    right: Node = Field(default_factory=Node)
    pairs: list[Pair] = Field(default_factory=list)
    points: list[Point] = Field(default_factory=list)
    #: timeline: the word between two names (« AVANT »). Two years get « + N ANS » by themselves.
    between: str = ""
    value: int = 0
    before: str = ""
    unit: str = ""
    bars: list[Bar] = Field(default_factory=list)
    #: The bars grow together rather than one after the other.
    together: bool = False
    #: list: the source splits into the items, or the items gather into the source.
    direction: Literal["", "split", "gather"] = ""
    source: str = ""
    items: list[str] = Field(default_factory=list)


class SceneEntry(BaseModel):
    sheet: Sheet = Field(default_factory=Sheet)
    by: Literal["claude", "hand"] = "claude"
    #: Claude's sheet, kept when the person writes another one (« Revenir à la proposition »).
    proposed: Sheet | None = None
    #: The sentence the sheet was written for: another sentence makes it out of date.
    text: str = ""


class DiagramPlan(BaseModel):
    version: int = 1
    #: By scene number, from 0, as a string.
    scenes: dict[str, SceneEntry] = Field(default_factory=dict)

    def sheet(self, index: int) -> Sheet:
        entry = self.scenes.get(str(index))
        return entry.sheet if entry else Sheet()


class Thing(BaseModel):
    #: 1 to 3 French words, lower case, no article. The same object has the same name in every scene.
    name: str
    box: Box
    by: Literal["claude", "hand"] = "claude"


class SceneSighting(BaseModel):
    #: SHA-256 of the drawing the boxes were read on: another drawing makes them out of date.
    drawing: str = ""
    objects: list[Thing] = Field(default_factory=list)
    #: Whole heads (hair, hat and beard included), the largest first.
    heads: list[Box] = Field(default_factory=list)

    def find(self, name: str) -> Thing | None:
        return next((o for o in self.objects if o.name == name), None)


class CharacterSighting(BaseModel):
    drawing: str = ""
    head: Box


class Sightings(BaseModel):
    version: int = 1
    scenes: dict[str, SceneSighting] = Field(default_factory=dict)
    characters: dict[str, CharacterSighting] = Field(default_factory=dict)

    def scene(self, index: int) -> SceneSighting:
        return self.scenes.get(str(index)) or SceneSighting()


def plan_path(run_dir: Path) -> Path:
    return run_dir / DIAGRAM_DIR / PLAN


def sightings_path(run_dir: Path) -> Path:
    return run_dir / DIAGRAM_DIR / SIGHTINGS
