"""The plan of the « schéma animé » edit: what each scene shows besides its drawing, and where things are in it.

Two files of a run, both optional and in ``diagram/``:

* ``plan.json``: one :class:`Sheet` per scene (figure, words, spoken word that triggers it, word on the next arrow);
* ``sightings.json``: the boxes of the useful objects and of the heads of each drawing.

Without them the video is still made: every scene is then a plain framed picture (figure ``picture``).
Pure data: no NumPy, no network. The same flat sheet is written by Claude, kept in the run, sent to the front and read
by the renderer: a field that a figure does not use stays empty.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from .files import read_model, write_json_atomic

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


@dataclass(frozen=True)
class FigureSpec:
    """What one figure is called on screen, what it is for and the fields of a sheet it uses."""

    label: str
    purpose: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()


#: The checks, the prompt and the screen all read this table.
FIGURES: dict[str, FigureSpec] = {
    "label": FigureSpec("Repère", "nommer une personne, un lieu, une chose", ("text",), ("date", "focus")),
    "question": FigureSpec("Question", "accroche, relance", ("text",), ("date", "focus")),
    "magnifier": FigureSpec("Loupe", "montrer l'objet dont on parle", ("focus", "text"), ("date",)),
    "measure": FigureSpec("Mesure", "donner la taille d'un objet visible", ("focus", "text"), ("date",)),
    "belief": FigureSpec(
        "Idée à trancher",
        "poser une idée qu'une scène suivante tranchera",
        ("belief", "title", "text"),
        ("date", "focus"),
    ),
    "verdict": FigureSpec("Verdict", "trancher cette idée", ("belief", "verdict"), ("date", "focus")),
    "relation": FigureSpec(
        "Qui fait quoi à qui",
        "une action entre deux personnes ou objets",
        ("kind", "left", "right", "text"),
        ("date",),
    ),
    "equation": FigureSpec("Égal ou différent", "une identité, une opposition", ("pairs",), ("date", "focus")),
    "timeline": FigureSpec("Frise", "deux dates, un avant et un après", ("points",), ("between", "focus")),
    "number": FigureSpec("Grand nombre", "un chiffre fort", ("value", "unit"), ("before", "date", "focus")),
    "comparison": FigureSpec(
        "Comparaison", "deux grandeurs côte à côte", ("bars",), ("title", "together", "date", "focus")
    ),
    "list": FigureSpec(
        "Un tout et ses parties",
        "se séparer, se rassembler",
        ("direction", "source", "items"),
        ("date", "focus"),
    ),
    "picture": FigureSpec("Image seule", "rien à schématiser, ou repli", (), ("date", "focus")),
}
#: Kept whatever the figure.
COMMON_FIELDS = ("figure", "link", "triggers")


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
    #: The sentence of ``proposed``.
    proposed_text: str = ""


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
    #: Boxes placed by hand on an earlier drawing: proposed again, to be confirmed (#516).
    previous: list[Thing] = Field(default_factory=list)
    #: The entry was made by hand before Claude ever read this drawing: it is still to be read.
    unread: bool = False

    def find(self, name: str) -> Thing | None:
        return next((o for o in self.objects if o.name == name), None)


def read_on(seen: SceneSighting, digest: str) -> SceneSighting:
    """``seen``, empty when its boxes were read on another drawing than the one whose SHA-256 is ``digest``."""
    if seen.drawing and seen.drawing != digest:
        return SceneSighting()
    return seen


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


def cleaned(sheet: Sheet) -> Sheet:
    """``sheet`` without the fields its figure does not use: they are emptied, never refused."""
    spec = FIGURES[sheet.figure]
    kept = {*COMMON_FIELDS, *spec.required, *spec.optional}
    data: dict[str, Any] = {name: value for name, value in sheet if name in kept}
    return Sheet(**data)


def load_plan(run_dir: Path) -> DiagramPlan:
    """The plan of the run; an empty one when the file is absent or broken."""
    return read_model(plan_path(run_dir), DiagramPlan) or DiagramPlan()


def load_sightings(run_dir: Path) -> Sightings:
    return read_model(sightings_path(run_dir), Sightings) or Sightings()


def save_plan(run_dir: Path, plan: DiagramPlan) -> None:
    scenes = {
        key: entry.model_copy(
            update={"sheet": cleaned(entry.sheet), "proposed": entry.proposed and cleaned(entry.proposed)}
        )
        for key, entry in plan.scenes.items()
    }
    _save(plan_path(run_dir), plan.model_copy(update={"scenes": scenes}))


def save_sightings(run_dir: Path, sightings: Sightings) -> None:
    _save(sightings_path(run_dir), sightings)


def _save(path: Path, model: BaseModel) -> None:
    write_json_atomic(path, model.model_dump(mode="json", exclude_defaults=True), make_parents=True)
