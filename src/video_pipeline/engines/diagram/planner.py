"""The sheet of each scene, written by Claude (#515): ``diagram/plan.json``.

One text request for the video, then a second one for the refused scenes only, with the exact reasons. What is still
wrong becomes a plain picture. A sheet written by hand is never replaced, nor is one whose sentence did not change.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, ValidationError

from ...connectors.claude import LLMClient
from ...core.config import Settings
from ...core.diagram_check import numbers_in, plan_problems
from ...core.diagram_plan import DiagramPlan, Figure, Link, SceneEntry, Sheet, Sightings, Verdict, cleaned
from ...core.prompt_files import load_system_prompt
from ...core.timeline import Timeline


# The answer: every field required and no union, to stay within the limits of the structured outputs.
class _Node(BaseModel):
    kind: Literal["none", "object", "character", "text"]
    name: str


class _Pair(BaseModel):
    left: str
    sign: Literal["=", "≠"]
    right: str


class _Point(BaseModel):
    mark: str
    caption: str


class _Bar(BaseModel):
    name: str
    height: float
    shown: str


class _Planned(BaseModel):
    index: int
    figure: Figure
    link: Link
    triggers: list[str]
    text: str
    date: str
    focus: str
    title: str
    belief: str
    verdict: Verdict
    kind: Literal["", "towards", "refuses", "against"]
    left: _Node
    right: _Node
    pairs: list[_Pair]
    points: list[_Point]
    between: str
    value: int
    before: str
    unit: str
    bars: list[_Bar]
    together: bool
    direction: Literal["", "split", "gather"]
    source: str
    items: list[str]


class _Answer(BaseModel):
    scenes: list[_Planned]


def wanted(plan: DiagramPlan, scenes: Sequence[Mapping[str, Any]], forced: Collection[int]) -> list[int]:
    """The scenes whose sheet is to be written: none yet, another sentence, or asked again. Never one by hand."""
    found = []
    for i, scene in enumerate(scenes):
        entry = plan.scenes.get(str(i))
        if entry is None or (entry.by != "hand" and (i in forced or entry.text != scene.get("text"))):
            found.append(i)
    return found


def _sheet(planned: _Planned) -> Sheet:
    data = planned.model_dump(exclude={"index"})
    data["bars"] = [bar for bar in data["bars"] if bar["height"] > 0]
    return cleaned(Sheet.model_validate(data))


def _idea(script: Mapping[str, Any], name: str) -> str:
    idea = (script.get("plan") or {}).get(name) or {}
    return str(idea.get("sentence") or "")


def request(script: Mapping[str, Any], sightings: Sightings, plan: DiagramPlan, todo: Sequence[int]) -> str:
    """The text of the request: the cast, the story, each scene, and what is already chosen."""
    cast = ", ".join(f"{c.get('id')} ({c.get('name')})" for c in script.get("cast") or []) or "personne"
    lines = [f"Distribution : {cast}", f"Époque et lieu : {script.get('setting') or 'non précisé'}"]
    for name, label in (("belief", "Croyance de départ"), ("proof", "Preuve")):
        if _idea(script, name):
            lines.append(f"{label} : {_idea(script, name)}")
    for i, scene in enumerate(script.get("scenes") or []):
        text = str(scene.get("text", ""))
        seen = ", ".join(thing.name for thing in sightings.scene(i).objects) or "aucun"
        present = ", ".join((scene.get("shot") or {}).get("characters") or []) or "aucun"
        lines += [
            f"\nScène {i} (beat {scene.get('beat') or '?'}) :",
            f"  phrase dite : {text}",
            f"  objets visibles : {seen}",
            f"  personnages : {present}",
        ]
        years = sorted(n for n in numbers_in(text) if 1000 <= n <= 2100)
        if years:
            lines.append(f"  année dite : {', '.join(map(str, years))}")
        if i not in todo:
            chosen = plan.sheet(i).model_dump(mode="json", exclude_defaults=True)
            lines.append(f"  déjà choisi, ne pas changer : {json.dumps(chosen, ensure_ascii=False)}")
    lines.append(f"\nRends la fiche des scènes {', '.join(map(str, todo))}, et d'elles seules.")
    return "\n".join(lines)


def write_plan(
    settings: Settings,
    script: Mapping[str, Any],
    timeline: Timeline,
    sightings: Sightings,
    plan: DiagramPlan,
    todo: Sequence[int],
    llm: LLMClient | None = None,
    refusals: dict[int, list[str]] | None = None,
) -> DiagramPlan:
    """``plan`` with the sheets of the ``todo`` scenes; unchanged, without a call, when there is none.

    ``refusals`` receives what was refused at the first try (the measure reads it).

    Raises:
        RuntimeError: with a French message when Claude gave nothing usable.
    """
    if not todo:
        return plan
    llm = llm or LLMClient(settings)
    scenes = list(script.get("scenes") or [])
    ids = [str(c.get("id")) for c in script.get("cast") or []]
    system = load_system_prompt("diagram_plan_system.txt")
    user = request(script, sightings, plan, todo)
    budget = max(settings.llm.max_tokens, 12_000 + 600 * len(todo))

    def ask(text: str, among: Collection[int]) -> dict[int, Sheet]:
        answer = llm.parse(system, text, _Answer, max_tokens=budget)
        found = {}
        for planned in answer.scenes:
            if planned.index not in among:
                continue
            try:
                found[planned.index] = _sheet(planned)
            except ValidationError as e:  # pragma: no cover - the answer already follows the schema
                logger.warning(f"Schéma, scène {planned.index + 1} : fiche illisible ({e})")
        return found

    sheets = ask(user, todo)
    if not sheets:
        raise RuntimeError("Claude n'a rendu aucune fiche. Rien n'a été enregistré du plan : relancez.")

    def merged() -> DiagramPlan:
        result = plan.model_copy(deep=True)
        for i, sheet in sheets.items():
            result.scenes[str(i)] = SceneEntry(sheet=sheet, text=str(scenes[i].get("text", "")))
        return result

    def refused() -> dict[int, list[str]]:
        found = plan_problems(merged(), scenes, timeline, sightings, ids)
        return {
            i: found.get(i, []) if i in sheets else ["fiche absente"] for i in todo if i in found or i not in sheets
        }

    again = refused()
    if refusals is not None:
        refusals.update(again)
    if again:
        listed = "\n".join(f"- scène {i} : {' ; '.join(reasons)}" for i, reasons in again.items())
        for line in listed.split("\n"):
            logger.info(f"Schéma, refus au premier essai {line}")
        retry = f"{user}\n\nTes fiches des scènes suivantes ne respectaient pas les règles :\n{listed}\n"
        retry += f"Rends seulement les scènes {', '.join(map(str, again))}."
        try:
            sheets.update(ask(retry, again))
        except Exception as e:  # the first answer is paid for: it is kept
            logger.warning(f"Schéma : second essai impossible ({e})")

    # Until nothing is refused: a belief whose verdict fell is no longer decided. A plain picture never is.
    while wrong := {i: reasons for i, reasons in refused().items() if i not in sheets or sheets[i].figure != "picture"}:
        for i, reasons in wrong.items():
            logger.warning(f"Schéma, scène {i + 1} : image seule ({' ; '.join(reasons)})")
            sheets[i] = Sheet(link=sheets[i].link if i in sheets else "")
    return merged()
