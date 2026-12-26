"""What the app shows to edit a sheet (#516): the fields of each figure, their French labels and limits.

The front knows no rule of the « schéma animé »: it draws what this table says.
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel

from ..core.diagram_plan import FIGURES, MAX_CHARS, MAX_WORDS, Link


class Choice(BaseModel):
    value: str
    label: str


class Column(BaseModel):
    name: str
    label: str
    #: ``text``, ``sign`` or ``number``.
    kind: Literal["text", "sign", "number"] = "text"
    upper: bool = True
    choices: list[Choice] = []


class FieldSpec(BaseModel):
    name: str
    label: str
    #: ``text``, ``date``, ``object``, ``choice``, ``number``, ``check``, ``rows``, ``words``, ``node`` or ``belief``.
    kind: str
    required: bool = False
    upper: bool = True
    choices: list[Choice] = []
    #: rows and words: the columns of a line, and how many lines.
    columns: list[Column] = []
    min_rows: int = 0
    max_rows: int = 0


class FigureView(BaseModel):
    figure: str
    label: str
    purpose: str
    fields: list[FieldSpec]
    #: How many spoken words trigger it, and the ``direction`` values that need another number.
    triggers: int = 1
    triggers_by_direction: dict[str, int] = {}


def _choices(*pairs: tuple[str, str]) -> list[Choice]:
    return [Choice(value=value, label=label) for value, label in pairs]


_SIGNS = _choices(("=", "est"), ("≠", "n'est pas"))
_NODES = _choices(("none", "Rien"), ("character", "Un personnage"), ("object", "Un objet"), ("text", "Un mot"))

_FIELDS: dict[str, FieldSpec] = {
    "text": FieldSpec(name="text", label="Étiquette", kind="text"),
    "date": FieldSpec(name="date", label="Date", kind="date", upper=False),
    "focus": FieldSpec(name="focus", label="Objet", kind="object", upper=False),
    "title": FieldSpec(name="title", label="Titre", kind="text"),
    "verdict": FieldSpec(
        name="verdict",
        label="Verdict",
        kind="choice",
        upper=False,
        choices=_choices(("VRAI", "Vrai"), ("FAUX", "Faux"), ("TRAHI", "Trahi")),
    ),
    "belief": FieldSpec(name="belief", label="Idée tranchée", kind="belief", upper=False),
    "kind": FieldSpec(
        name="kind",
        label="Action",
        kind="choice",
        upper=False,
        choices=_choices(("towards", "Donne, veut, envoie"), ("refuses", "Repoussé"), ("against", "S'opposent")),
    ),
    "left": FieldSpec(name="left", label="À gauche (agit)", kind="node", upper=False, choices=_NODES),
    "right": FieldSpec(name="right", label="À droite (subit)", kind="node", upper=False, choices=_NODES),
    "pairs": FieldSpec(
        name="pairs",
        label="Comparaisons",
        kind="rows",
        columns=[
            Column(name="left", label="Gauche"),
            Column(name="sign", label="Signe", kind="sign", upper=False, choices=_SIGNS),
            Column(name="right", label="Droite"),
        ],
        min_rows=1,
        max_rows=2,
    ),
    "points": FieldSpec(
        name="points",
        label="Moments",
        kind="rows",
        columns=[Column(name="mark", label="Année, +6 ou nom"), Column(name="caption", label="Légende")],
        min_rows=2,
        max_rows=2,
    ),
    "between": FieldSpec(name="between", label="Mot entre les deux", kind="text"),
    "value": FieldSpec(name="value", label="Nombre", kind="number", upper=False),
    "unit": FieldSpec(name="unit", label="Ce qu'on compte", kind="text"),
    "before": FieldSpec(name="before", label="Avant le nombre", kind="text"),
    "bars": FieldSpec(
        name="bars",
        label="Grandeurs",
        kind="rows",
        columns=[
            Column(name="name", label="Nom"),
            Column(name="height", label="Proportion", kind="number", upper=False),
            Column(name="shown", label="Chiffre montré"),
        ],
        min_rows=2,
        max_rows=3,
    ),
    "together": FieldSpec(name="together", label="Elles grandissent ensemble", kind="check", upper=False),
    "direction": FieldSpec(
        name="direction",
        label="Sens",
        kind="choice",
        upper=False,
        choices=_choices(("split", "Le tout se sépare"), ("gather", "Les parties se rassemblent")),
    ),
    "source": FieldSpec(name="source", label="Le tout", kind="text"),
    "items": FieldSpec(name="items", label="Parties", kind="words", min_rows=2, max_rows=6),
}

LINKS = [Choice(value=value, label=value or "aucun mot") for value in get_args(Link)]


def figures() -> list[FigureView]:
    """The thirteen figures with the fields of each, required ones first."""
    views = []
    for figure, spec in FIGURES.items():
        # The identifier of an idea is given by the server: only the verdict picks one, by its text.
        hidden = {"belief"} if figure == "belief" else set()
        fields = [_FIELDS[n].model_copy(update={"required": True}) for n in spec.required if n not in hidden]
        fields += [_FIELDS[n] for n in spec.optional]
        views.append(
            FigureView(
                figure=figure,
                label=spec.label,
                purpose=spec.purpose,
                fields=fields,
                triggers=2 if figure == "equation" else 1,
                triggers_by_direction={"gather": 2} if figure == "list" else {},
            )
        )
    return views


__all__ = ["LINKS", "MAX_CHARS", "MAX_WORDS", "Choice", "FieldSpec", "FigureView", "figures"]
